"""Isolated real Home Assistant Core 2026.9.1 tests; never connect to live HA.

Run separately with the pinned HA dependency; the default dependency-free tests
intentionally do not discover this directory (it is not a Python package).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry, entity_registry
from homeassistant.util.file import WriteError

from custom_components.uninus_device_monitor.alerting_ha import (
    AlertRuntime,
    async_register_alerting_websocket,
)
from custom_components.uninus_device_monitor.const import DOMAIN


def rule(**overrides):
    result = {
        "id": "framework-temperature",
        "name": "Isolated temperature fixture",
        "entity_id": "sensor.framework_temperature",
        "enabled": True,
        "operator": "above",
        "threshold": 35,
        "minimum": None,
        "maximum": None,
        "duration_seconds": 0,
        "cooldown_seconds": 60,
        "severity": "warning",
        "notify_on_recovery": False,
        "action": {
            "service": "persistent_notification.create",
            "data": {"message": "Isolated framework fixture"},
        },
    }
    result.update(overrides)
    from scope_fixtures import KEYS

    result.setdefault("monitored_key", KEYS.get(result["entity_id"]))
    if result["action"] is not None:
        result["action"] = dict(result["action"], target=result["action"].get("target", {}))
    return result


class RealCoreRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory(
            prefix="device-monitor-framework-", dir=os.environ.get("TMPDIR")
        )
        self.hass = HomeAssistant(self.directory.name)
        self.runtime = AlertRuntime(self.hass)
        self.calls = []

        @callback
        def notification(call):
            path = Path(self.directory.name, ".storage", f"{DOMAIN}.alerting")
            # The actual service registry cannot be reached before durable intent.
            document = json.loads(path.read_text(encoding="utf-8"))["data"]
            last = document["alerts"][-1]
            self.assertTrue(
                last["action_status"] == "pending" or last["recovery_action_status"] == "pending",
                "Durable intent must precede every dispatch",
            )
            self.calls.append(dict(call.data))

        self.notification = notification
        self.hass.services.async_register("persistent_notification", "create", notification)
        await self.runtime.async_start()
        from scope_fixtures import seed_scope

        self.admin = await seed_scope(self.hass, self.runtime.engine)

    async def asyncTearDown(self):
        await self.runtime.async_shutdown()
        await self.hass.async_block_till_done()
        await self.hass.async_stop(force=True)
        await asyncio.to_thread(self.directory.cleanup)

    async def test_real_state_events_store_service_and_restart_without_replay(self):
        await self.runtime.async_save_rule(rule(), 0, owner_id=self.admin.id)
        self.hass.states.async_set("sensor.framework_temperature", "36")
        await self.hass.async_block_till_done()
        first = self.runtime.engine.snapshot()
        self.assertEqual("active", first["alerts"][0]["status"])
        self.assertEqual("succeeded", first["alerts"][0]["action_status"])
        self.assertEqual(1, len(self.calls))
        await self.runtime.async_shutdown()
        await self.hass.async_stop(force=True)
        self.hass = HomeAssistant(self.directory.name)
        device_registry.async_setup(self.hass)
        await device_registry.async_get(self.hass).async_load()
        await entity_registry.async_get(self.hass).async_load()
        self.hass.services.async_register("persistent_notification", "create", self.notification)
        self.hass.states.async_set("sensor.framework_temperature", "36")
        self.runtime = AlertRuntime(self.hass)
        await self.runtime.async_start()
        self.assertEqual(
            first["alerts"][0]["id"], self.runtime.engine.snapshot()["alerts"][0]["id"]
        )
        self.assertEqual(1, len(self.calls), "Restart must not replay active actions")
        self.hass.states.async_set("sensor.framework_temperature", "unavailable")
        await self.hass.async_block_till_done()
        interrupted = self.runtime.engine.snapshot()["alerts"][0]
        self.assertEqual("active", interrupted["status"])
        self.assertEqual("source_unavailable", interrupted["reason"])
        self.hass.states.async_set("sensor.framework_temperature", "35")
        await self.hass.async_block_till_done()
        self.assertEqual("resolved", self.runtime.engine.snapshot()["alerts"][0]["status"])
        self.hass.states.async_set("sensor.framework_temperature", "37")
        await self.hass.async_block_till_done()
        self.assertEqual(
            "suppressed", self.runtime.engine.snapshot()["alerts"][-1]["action_status"]
        )
        self.assertEqual(1, len(self.calls))

    async def test_real_store_corrupt_json_remains_unavailable_across_restart(self):
        await self.runtime.async_shutdown()
        path = Path(self.directory.name, ".storage", f"{DOMAIN}.alerting")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{bad json", encoding="utf-8")
        with self.assertLogs("homeassistant", level="ERROR"):
            for _ in range(2):
                self.runtime = AlertRuntime(self.hass)
                await self.runtime.async_start()
                snapshot = self.runtime.engine.snapshot()
                self.assertFalse(snapshot["available"])
                self.assertTrue(snapshot["error"])
                await self.runtime.async_shutdown()
        self.assertTrue(path.exists() or list(path.parent.glob(path.name + ".corrupt.*")))

    async def test_core_swallowed_write_error_cannot_authorize_notification(self):
        await self.runtime.async_save_rule(rule(), 0, owner_id=self.admin.id)
        store = self.runtime.engine.store.store
        with (
            patch.object(store, "_async_write_data", side_effect=WriteError("isolated failure")),
            self.assertLogs("homeassistant.helpers.storage", level="ERROR"),
        ):
            self.hass.states.async_set("sensor.framework_temperature", "36")
            await self.hass.async_block_till_done()
        self.assertFalse(self.runtime.engine.snapshot()["available"])
        self.assertEqual("storage_unavailable", self.runtime.engine.snapshot()["error"])
        self.assertEqual([], self.calls)
        path = Path(self.directory.name, ".storage", f"{DOMAIN}.alerting")
        self.assertEqual([], json.loads(path.read_text(encoding="utf-8"))["data"]["alerts"])

    async def test_real_websocket_dispatch_enforces_permissions_revision_and_readback(self):
        self.hass.data[DOMAIN] = {"alerting_runtime": self.runtime}
        async_register_alerting_websocket(self.hass)
        viewer_user = await self.hass.auth.async_create_user("Isolated viewer")
        connections = []

        def connect(administrator):
            output = []
            user = self.admin if administrator else viewer_user
            self.assertEqual(administrator, user.is_admin)
            connection = ActiveConnection(
                logging.getLogger(__name__), self.hass, output.append, user, None, "127.0.0.1"
            )
            connections.append(connection)
            return connection, output

        async def request(connection, output, msg):
            before = len(output)
            connection.async_handle(msg)
            await self.hass.async_block_till_done(wait_background_tasks=True)
            self.assertEqual(before + 1, len(output), "Each request must produce a new response")
            response = output[-1]
            response = json.loads(response) if isinstance(response, (str, bytes)) else response
            self.assertEqual(msg["id"], response["id"])
            return response

        try:
            admin, output = connect(True)
            saved = await request(
                admin,
                output,
                {
                    "id": 1,
                    "type": f"{DOMAIN}/save_rule",
                    "expected_revision": 0,
                    "rule": rule(enabled=False),
                },
            )
            self.assertTrue(saved["success"])
            self.assertEqual([rule(enabled=False)], saved["result"]["rules"])
            fresh = await request(admin, output, {"id": 2, "type": f"{DOMAIN}/alerting"})
            self.assertEqual(saved["result"], fresh["result"])
            conflict = await request(
                admin,
                output,
                {
                    "id": 3,
                    "type": f"{DOMAIN}/delete_rule",
                    "expected_revision": 0,
                    "rule_id": rule()["id"],
                },
            )
            self.assertEqual("conflict", conflict["error"]["code"])
            denied_action = await request(
                admin,
                output,
                {
                    "id": 4,
                    "type": f"{DOMAIN}/save_rule",
                    "expected_revision": 1,
                    "rule": rule(action={"service": "switch.turn_on", "data": {}}),
                },
            )
            self.assertEqual("validation_error", denied_action["error"]["code"])
            viewer, output = connect(False)
            for index, (operation, fields) in enumerate(
                [
                    ("alerting", {}),
                    ("save_rule", {"expected_revision": 1, "rule": rule()}),
                    ("delete_rule", {"expected_revision": 1, "rule_id": rule()["id"]}),
                ],
                1,
            ):
                denied = await request(
                    viewer,
                    output,
                    {
                        "id": index,
                        "type": f"{DOMAIN}/{operation}",
                        **fields,
                    },
                )
                self.assertFalse(denied["success"])
                self.assertEqual("unauthorized", denied["error"]["code"])
                self.assertNotIn("result", denied)
            self.assertEqual([rule(enabled=False)], self.runtime.engine.snapshot()["rules"])
            self.assertEqual([], self.calls)
        finally:
            for connection in connections:
                connection.async_handle_close()

    async def test_direct_core_stop_cleans_once_listener_without_dispatch(self):
        from homeassistant.const import EVENT_HOMEASSISTANT_STOP, EVENT_STATE_CHANGED

        await self.runtime.async_save_rule(rule(duration_seconds=10), 0, owner_id=self.admin.id)
        self.hass.states.async_set("sensor.framework_temperature", "36")
        await self.hass.async_block_till_done()
        self.runtime.subscribe(lambda: None)
        track = self.runtime.unsubscribers[-1].__self__
        self.assertFalse(track._timer_handle.cancelled())
        self.assertTrue(self.runtime.engine.pending)

        # Do not pre-shutdown the runtime: Core removes a once-listener before
        # invoking its callback, so cancelling that same listener again is invalid.
        with self.assertNoLogs("homeassistant.core", level="ERROR"):
            await self.hass.async_stop(force=True)
            await self.hass.async_block_till_done()
        self.assertTrue(self.runtime.engine.stopped)
        self.assertTrue(track._timer_handle.cancelled())
        self.assertEqual([], self.runtime.unsubscribers)
        self.assertFalse(self.runtime.listeners)
        self.assertFalse(self.runtime.tasks)
        self.assertFalse(self.runtime.pending_observations)
        self.assertFalse(self.runtime.engine.pending)
        listeners = self.hass.bus.async_listeners()
        self.assertNotIn(EVENT_STATE_CHANGED, listeners)
        self.assertNotIn(EVENT_HOMEASSISTANT_STOP, listeners)
        before = self.runtime.engine.snapshot()
        self.hass.states.async_set("sensor.framework_temperature", "37")
        await self.runtime._tick(None)
        self.runtime.stop()
        await self.runtime.async_shutdown()
        await self.runtime.async_shutdown()
        await self.hass.async_block_till_done()
        self.assertEqual(before, self.runtime.engine.snapshot())
        self.assertEqual([], self.calls)

    async def test_actual_core_timer_registration_is_removed_on_shutdown(self):
        await self.runtime.async_save_rule(
            rule(duration_seconds=10, action=None), 0, owner_id=self.admin.id
        )
        instant = [0.0]
        self.runtime.monotonic = lambda: instant[0]
        self.hass.states.async_set("sensor.framework_temperature", "36")
        await self.hass.async_block_till_done()
        self.assertEqual([], self.runtime.engine.snapshot()["alerts"])
        instant[0] = 10.0
        # Inspect and invoke the actual Core-registered TimerHandle, not _tick.
        # Private timer details are deliberately confined to this pinned Core test.
        track = self.runtime.unsubscribers[-1].__self__
        self.assertEqual(5.0, track.seconds)
        self.assertEqual(self.runtime._tick, track.action)
        first_handle = track._timer_handle
        self.assertFalse(first_handle.cancelled())
        try:
            first_handle._run()
            await self.hass.async_block_till_done(wait_background_tasks=True)
        finally:
            # Manual firing does not remove the original timer from the loop heap.
            first_handle.cancel()
        self.assertIsNot(first_handle, track._timer_handle)
        self.assertFalse(track._timer_handle.cancelled())
        self.assertEqual(1, len(self.runtime.engine.snapshot()["alerts"]))
        await self.runtime.async_shutdown()
        self.assertTrue(track._timer_handle.cancelled())
        before = self.runtime.engine.snapshot()
        self.hass.states.async_set("sensor.framework_temperature", "20")
        await self.hass.async_block_till_done()
        self.assertEqual(before, self.runtime.engine.snapshot())
        self.assertEqual([], self.runtime.unsubscribers)
        self.assertFalse(self.runtime.tasks)

    async def test_recovery_notification_fires_once_and_never_repeats_on_steady_normal(self):
        await self.runtime.async_save_rule(
            rule(notify_on_recovery=True, cooldown_seconds=0), 0, owner_id=self.admin.id
        )
        self.hass.states.async_set("sensor.framework_temperature", "36")
        await self.hass.async_block_till_done()
        self.assertEqual(1, len(self.calls))
        self.assertEqual("succeeded", self.runtime.engine.snapshot()["alerts"][0]["action_status"])
        self.hass.states.async_set("sensor.framework_temperature", "30")
        await self.hass.async_block_till_done()
        alert = self.runtime.engine.snapshot()["alerts"][0]
        self.assertEqual("resolved", alert["status"])
        self.assertEqual("recovered", alert["reason"])
        self.assertEqual("succeeded", alert["recovery_action_status"])
        self.assertEqual(2, len(self.calls), "Recovery fires exactly once on the transition")
        self.assertEqual(
            self.calls[0], self.calls[1], "Recovery reuses the same service channel payload"
        )
        path = Path(self.directory.name, ".storage", f"{DOMAIN}.alerting")
        stored = json.loads(path.read_text(encoding="utf-8"))["data"]["alerts"][0]
        self.assertEqual("succeeded", stored["recovery_action_status"])
        for state in ("30", "29", "31"):
            self.hass.states.async_set("sensor.framework_temperature", state)
            await self.hass.async_block_till_done()
        self.assertEqual(2, len(self.calls), "Steady normal must never repeat a recovery")

    async def test_recovery_zero_calls_when_not_opted_in(self):
        await self.runtime.async_save_rule(rule(), 0, owner_id=self.admin.id)
        self.hass.states.async_set("sensor.framework_temperature", "36")
        await self.hass.async_block_till_done()
        self.assertEqual(1, len(self.calls))
        self.hass.states.async_set("sensor.framework_temperature", "30")
        await self.hass.async_block_till_done()
        alert = self.runtime.engine.snapshot()["alerts"][0]
        self.assertEqual("resolved", alert["status"])
        self.assertEqual("none", alert["recovery_action_status"])
        self.assertEqual(1, len(self.calls), "Default rules must never fire recovery")
        self.hass.states.async_set("sensor.framework_temperature", "30")
        await self.hass.async_block_till_done()
        self.assertEqual(1, len(self.calls))

    async def test_recovery_reuses_the_rule_cooldown_window(self):
        await self.runtime.async_save_rule(
            rule(notify_on_recovery=True, cooldown_seconds=300), 0, owner_id=self.admin.id
        )
        self.hass.states.async_set("sensor.framework_temperature", "36")
        await self.hass.async_block_till_done()
        self.assertEqual(1, len(self.calls))
        self.hass.states.async_set("sensor.framework_temperature", "30")
        await self.hass.async_block_till_done()
        alert = self.runtime.engine.snapshot()["alerts"][0]
        self.assertEqual("resolved", alert["status"])
        self.assertEqual("suppressed", alert["recovery_action_status"])
        self.assertEqual(1, len(self.calls), "Recovery inside the cooldown window is suppressed")
        path = Path(self.directory.name, ".storage", f"{DOMAIN}.alerting")
        stored = json.loads(path.read_text(encoding="utf-8"))["data"]["alerts"][0]
        self.assertEqual("suppressed", stored["recovery_action_status"])

    async def test_legacy_shape_storage_restarts_normalized_without_quarantine(self):
        # An install persisted before M5-B2: rules lack notify_on_recovery and
        # alerts lack recovery_action_status. Upgrade must load, never quarantine.
        await self.runtime.async_save_rule(rule(), 0, owner_id=self.admin.id)
        self.hass.states.async_set("sensor.framework_temperature", "36")
        await self.hass.async_block_till_done()
        self.assertEqual(1, len(self.calls))
        await self.runtime.async_shutdown()
        await self.hass.async_stop(force=True)
        path = Path(self.directory.name, ".storage", f"{DOMAIN}.alerting")
        envelope = json.loads(path.read_text(encoding="utf-8"))
        for legacy_rule in envelope["data"]["rules"]:
            legacy_rule.pop("notify_on_recovery")
        for legacy_alert in envelope["data"]["alerts"]:
            legacy_alert.pop("recovery_action_status", None)
        path.write_text(json.dumps(envelope), encoding="utf-8")
        self.hass = HomeAssistant(self.directory.name)
        device_registry.async_setup(self.hass)
        await device_registry.async_get(self.hass).async_load()
        await entity_registry.async_get(self.hass).async_load()
        self.hass.services.async_register("persistent_notification", "create", self.notification)
        self.runtime = AlertRuntime(self.hass)
        await self.runtime.async_start()
        snapshot = self.runtime.engine.snapshot()
        self.assertTrue(snapshot["available"])
        self.assertIs(False, snapshot["rules"][0]["notify_on_recovery"])
        self.assertEqual("none", snapshot["alerts"][0]["recovery_action_status"])
        self.assertEqual(1, len(self.calls), "Restart must not replay actions")
