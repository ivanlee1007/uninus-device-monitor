"""Rule-only prototype through real Core setup, AuthManager and service registry."""

import json
import unittest
from pathlib import Path

import test_operations_runtime as helpers
from homeassistant.core import Context, callback
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from test_runtime import rule

from custom_components.uninus_device_monitor.const import DOMAIN


class RuleNotificationsCoreTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = helpers.OperationsCoreTests.asyncSetUp
    asyncTearDown = helpers.OperationsCoreTests.asyncTearDown
    setup_boundary = helpers.OperationsCoreTests.setup_boundary
    setup_runtime = helpers.OperationsCoreTests.setup_runtime

    async def control(
        self,
        service,
        *,
        revision=0,
        source_revision=None,
        request_id="a" * 32,
        user_id=None,
        **extra,
    ):
        runtime = self.entry.runtime_data
        return await self.hass.services.async_call(
            DOMAIN,
            service,
            {
                "rule_id": rule()["id"],
                "expected_revision": revision,
                "expected_source_revision": runtime.engine.document["revision"]
                if source_revision is None
                else source_revision,
                "request_id": request_id,
                **extra,
            },
            blocking=True,
            return_response=True,
            context=Context(user_id=self.admin.id if user_id is None else user_id),
        )

    async def prepare(self):
        await self.setup_boundary()
        self.calls = []

        @callback
        def notification(call):
            path = Path(self.directory.name, ".storage", f"{DOMAIN}.alerting")
            self.assertEqual(
                "pending", json.loads(path.read_text())["data"]["alerts"][-1]["action_status"]
            )
            self.calls.append(dict(call.data))

        self.hass.services.async_register("persistent_notification", "create", notification)
        await self.setup_runtime()
        from scope_fixtures import seed_scope

        await seed_scope(self.hass, self.entry.runtime_data.engine)
        await self.entry.runtime_data.async_save_rule(
            rule(cooldown_seconds=0), 0, owner_id=self.admin.id
        )

    async def sample(self, state):
        self.hass.states.async_set(rule()["entity_id"], state)
        await self.hass.async_block_till_done()

    async def test_native_pause_keeps_new_incident_but_blocks_actual_notification(self):
        await self.prepare()
        await self.sample("36")
        self.assertEqual(1, len(self.calls))
        first = self.entry.runtime_data.engine.document["alerts"][-1]["id"]
        result = await self.control("pause_rule_notifications")
        self.assertEqual(1, len(result["snapshot"]["policies"]))
        self.assertEqual({"operation", "snapshot", "replayed"}, set(result))
        self.assertEqual(self.admin.id, result["operation"]["actor_user_id"])
        await self.sample("30")
        await self.sample("37")
        alert = self.entry.runtime_data.engine.document["alerts"][-1]
        self.assertNotEqual(first, alert["id"])
        self.assertEqual("active", alert["status"])
        self.assertEqual("suppressed", alert["action_status"])
        self.assertEqual(1, len(self.calls))

    async def test_clear_allows_future_incident_and_stale_source_cannot_pause(self):
        await self.prepare()
        await self.control("pause_rule_notifications")
        await self.sample("36")
        self.assertEqual([], self.calls)
        result = await self.control("resume_rule_notifications", revision=1, request_id="b" * 32)
        self.assertEqual([], result["snapshot"]["policies"])
        await self.sample("30")
        await self.sample("37")
        self.assertEqual(1, len(self.calls))
        source = self.entry.runtime_data.engine
        await self.entry.runtime_data.async_save_rule(
            rule(cooldown_seconds=0, threshold=34), 1, owner_id=self.admin.id
        )
        with self.assertRaises(ServiceValidationError) as caught:
            await self.control(
                "pause_rule_notifications", revision=2, source_revision=1, request_id="c" * 32
            )
        self.assertEqual("operation_conflict", caught.exception.translation_key)
        policy = self.hass.data[DOMAIN]["rule_notifications_engine"]
        self.assertEqual(2, policy.document["revision"])
        self.assertEqual({}, policy.document["policies"])
        self.assertEqual(2, source.document["revision"])

    async def test_native_strict_source_revision_and_no_spoofed_actor(self):
        await self.prepare()
        policy = self.hass.data[DOMAIN]["rule_notifications_engine"]
        for value in (None, True, "1", 1.0, -1):
            with self.subTest(value=value), self.assertRaises(ServiceValidationError):
                # Call exact registry wire rather than the helper's default substitution.
                await self.hass.services.async_call(
                    DOMAIN,
                    "pause_rule_notifications",
                    {
                        "rule_id": rule()["id"],
                        "expected_source_revision": value,
                        "expected_revision": 0,
                        "request_id": "b" * 32,
                    },
                    blocking=True,
                    return_response=True,
                    context=Context(user_id=self.admin.id),
                )
        import voluptuous as vol

        for extra in (
            {"actor_user_id": self.admin.id},
            {"duration_seconds": 60},
            {"scope": "device"},
        ):
            with self.subTest(extra=extra), self.assertRaises(vol.Invalid):
                await self.control("pause_rule_notifications", **extra)
        self.assertEqual(0, policy.document["revision"])
        self.assertFalse(Path(policy.store.store.path).exists())

    async def test_native_auth_before_runtime_lookup(self):
        from unittest.mock import patch

        from homeassistant.auth.const import GROUP_ID_ADMIN

        await self.prepare()
        viewer = await self.hass.auth.async_create_user("Viewer")
        system = await self.hass.auth.async_create_system_user("System", group_ids=[GROUP_ID_ADMIN])
        inactive = await self.hass.auth.async_create_user("Inactive", group_ids=[GROUP_ID_ADMIN])
        await self.hass.auth.async_deactivate_user(inactive)

        class NoLookup(dict):
            def get(self, *args):
                raise AssertionError("Unauthorized user reached runtime lookup")

        with patch.object(self.hass, "data", NoLookup()):
            for user_id in (None, "f" * 32, viewer.id, system.id, inactive.id):
                with self.subTest(user_id=user_id), self.assertRaises(Unauthorized):
                    await self.hass.services.async_call(
                        DOMAIN,
                        "pause_rule_notifications",
                        {
                            "rule_id": rule()["id"],
                            "expected_source_revision": 1,
                            "expected_revision": 0,
                            "request_id": "b" * 32,
                        },
                        blocking=True,
                        return_response=True,
                        context=Context(user_id=user_id),
                    )
        self.assertEqual([], self.calls)

    async def test_rule_snapshot_native_websocket_is_exact_and_trusted(self):
        import logging

        from homeassistant.components.websocket_api.connection import ActiveConnection

        await self.prepare()
        await self.control("pause_rule_notifications")
        from homeassistant.auth.const import GROUP_ID_ADMIN

        operator = await self.hass.auth.async_create_user("Operator", group_ids=[GROUP_ID_ADMIN])
        output = []
        connection = ActiveConnection(
            logging.getLogger(__name__), self.hass, output.append, operator, None, "127.0.0.1"
        )
        self.connections.append(connection)
        connection.async_handle({"id": 1, "type": f"{DOMAIN}/rule_notifications"})
        await self.hass.async_block_till_done()
        response = output[-1]
        response = json.loads(response) if isinstance(response, (str, bytes)) else response
        self.assertTrue(response["success"], response)
        self.assertEqual(
            {
                "schema_version",
                "revision",
                "source_revision",
                "available",
                "error",
                "clock_floor",
                "policies",
                "closures",
                "audit",
            },
            set(response["result"]),
        )
        self.assertEqual("rule", response["result"]["policies"][0]["scope"])
        self.assertEqual({}, response["result"]["closures"])
        await self.hass.auth.async_deactivate_user(operator)
        connection.async_handle({"id": 2, "type": f"{DOMAIN}/rule_notifications"})
        await self.hass.async_block_till_done()
        response = output[-1]
        response = json.loads(response) if isinstance(response, (str, bytes)) else response
        self.assertEqual("unauthorized", response["error"]["code"])

    async def test_unload_serializes_owner_replacement_and_removes_policy_pointer(self):
        import asyncio
        from types import SimpleNamespace

        from custom_components.uninus_device_monitor import async_setup_entry, async_unload_entry

        await self.prepare()
        await self.control("pause_rule_notifications")
        old = self.entry.runtime_data
        entered, release = asyncio.Event(), asyncio.Event()

        async def unload_platforms(entry, platforms):
            entered.set()
            await release.wait()
            return True

        self.hass.config_entries.async_unload_platforms.side_effect = unload_platforms
        unloading = asyncio.create_task(async_unload_entry(self.hass, self.entry))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            self.assertTrue(self.hass.data[DOMAIN]["alerting_setup_lock"].locked())
        finally:
            release.set()
            await unloading
        self.assertNotIn("rule_notifications_engine", self.hass.data[DOMAIN])
        self.assertTrue(old.engine.stopped)
        self.assertTrue(await async_setup_entry(self.hass, self.entry))
        self.assertIsNot(old, self.entry.runtime_data)
        self.assertEqual(
            1,
            len(
                (await self.hass.data[DOMAIN]["rule_notifications_engine"].async_snapshot())[
                    "policies"
                ]
            ),
        )
        await self.sample("36")
        self.assertEqual([], self.calls)
        self.assertFalse(await async_setup_entry(self.hass, SimpleNamespace()))

    async def test_failed_setup_removes_only_its_policy_owner_pointer(self):
        from custom_components.uninus_device_monitor import async_setup_entry

        await self.setup_boundary()
        self.hass.config_entries.async_forward_entry_setups.side_effect = RuntimeError("forward")
        with self.assertRaises(RuntimeError):
            await async_setup_entry(self.hass, self.entry)
        self.assertNotIn("rule_notifications_engine", self.hass.data[DOMAIN])
        self.assertNotIn("alerting_runtime", self.hass.data[DOMAIN])
        self.assertIsNone(self.entry.runtime_data)

    async def test_restart_preserves_remaining_utc_expiry_and_gate_expires_it(self):
        from unittest.mock import patch

        from custom_components.uninus_device_monitor import (
            AlertRuntime,
            async_setup_entry,
            async_unload_entry,
        )

        await self.prepare()
        runtime = self.entry.runtime_data
        base = runtime.wall_time() + 10
        runtime.wall_time = lambda: base
        paused = await self.control("pause_rule_notifications")
        expiry = paused["snapshot"]["policies"][0]["expires_at"]
        await async_unload_entry(self.hass, self.entry)
        self.hass.states.async_set(rule()["entity_id"], "36")
        restarted = AlertRuntime(self.hass)
        restarted.wall_time = lambda: base + 1800
        with patch("custom_components.uninus_device_monitor.AlertRuntime", return_value=restarted):
            await async_setup_entry(self.hass, self.entry)
        policy = restarted.policy_engine
        self.assertEqual(expiry, (await policy.async_snapshot())["policies"][0]["expires_at"])
        await self.sample("36")
        self.assertEqual("suppressed", restarted.engine.document["alerts"][-1]["action_status"])
        self.assertEqual([], self.calls)
        restarted.wall_time = lambda: base + 3600
        await self.sample("30")
        await self.sample("37")
        self.assertEqual(1, len(self.calls))
        self.assertEqual({}, policy.document["policies"])
        self.assertEqual("expire_suppression", policy.document["audit"][-1]["action"])

    async def test_corrupt_policy_load_keeps_observations_recovery_and_summary(self):
        from custom_components.uninus_device_monitor import async_setup_entry, async_unload_entry
        from custom_components.uninus_device_monitor.alerting import StorageError
        from custom_components.uninus_device_monitor.sensor import AlertSummarySensor

        await self.prepare()
        runtime = self.entry.runtime_data
        path = Path(runtime.policy_engine.store.store.path)
        await async_unload_entry(self.hass, self.entry)
        path.write_text("{invalid")
        await async_setup_entry(self.hass, self.entry)
        runtime = self.entry.runtime_data
        self.entry.entry_id = "prototype"
        sensor = AlertSummarySensor(self.entry)
        await self.sample("36")
        self.assertEqual(1, sensor.native_value)
        self.assertTrue(sensor.available)
        self.assertEqual("suppressed", runtime.engine.document["alerts"][-1]["action_status"])
        await self.sample("30")
        self.assertEqual(0, sensor.native_value)
        self.assertEqual(1, sensor.extra_state_attributes["resolved_count"])
        self.assertTrue(runtime.engine.snapshot()["available"])
        self.assertFalse((await runtime.policy_engine.async_snapshot())["available"])
        with self.assertRaises(ServiceValidationError) as caught:
            await self.control("pause_rule_notifications")
        self.assertEqual("operation_unavailable", caught.exception.translation_key)
        with self.assertRaises(StorageError):
            await runtime.async_save_rule(
                rule(cooldown_seconds=0, threshold=34), 1, owner_id=self.admin.id
            )
        self.assertEqual(1, runtime.engine.document["revision"])
        self.assertEqual([], self.calls)
        self.assertEqual("{invalid", path.read_text())

    async def test_unknown_policy_commit_denies_notification_until_explicit_reload(self):
        from unittest.mock import patch

        await self.prepare()
        runtime = self.entry.runtime_data
        policy = runtime.policy_engine
        read = policy.store._load
        calls = 0

        async def lose_readback():
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("isolated postcommit readback")
            return await read()

        with patch.object(policy.store, "_load", side_effect=lose_readback):
            with self.assertRaises(ServiceValidationError) as caught:
                await self.control("pause_rule_notifications")
        self.assertEqual("operation_unavailable", caught.exception.translation_key)
        self.assertFalse(policy.available)
        physical = json.loads(Path(policy.store.store.path).read_text())["data"]
        self.assertEqual(1, physical["revision"])
        self.assertEqual(0, policy.document["revision"])
        await self.sample("36")
        self.assertTrue(runtime.engine.available)
        self.assertEqual([], self.calls)
        self.assertEqual("suppressed", runtime.engine.document["alerts"][-1]["action_status"])
        await policy.async_load()
        retry = await self.control("pause_rule_notifications")
        self.assertTrue(retry["replayed"])
        self.assertEqual(physical["policies"], policy.document["policies"])

    async def test_retirement_and_source_failures_preserve_write_order(
        self,
    ):
        from unittest.mock import patch

        from custom_components.uninus_device_monitor.alerting import StorageError

        await self.prepare()
        runtime = self.entry.runtime_data
        policy = runtime.policy_engine
        await self.control("pause_rule_notifications")
        source_before = Path(runtime.engine.store.store.path).read_bytes()
        with patch.object(policy.store, "async_save", side_effect=OSError("isolated retirement")):
            with self.assertRaises(StorageError):
                await runtime.async_save_rule(
                    rule(cooldown_seconds=0, threshold=34), 1, owner_id=self.admin.id
                )
        self.assertEqual(source_before, Path(runtime.engine.store.store.path).read_bytes())
        self.assertEqual(1, runtime.engine.document["revision"])
        await policy.async_load()
        with patch.object(
            runtime.engine.store, "async_save", side_effect=OSError("isolated source")
        ):
            with self.assertRaises(StorageError):
                await runtime.async_save_rule(
                    rule(cooldown_seconds=0, threshold=34), 1, owner_id=self.admin.id
                )
        self.assertEqual({}, policy.document["policies"])
        self.assertEqual("retire_rule", policy.document["audit"][-1]["action"])
        self.assertEqual(
            {}, json.loads(Path(policy.store.store.path).read_text())["data"]["policies"]
        )
        self.assertEqual(source_before, Path(runtime.engine.store.store.path).read_bytes())

    async def test_unload_refusal_drains_inflight_policy_and_resumes_same_owner(self):
        import asyncio
        from unittest.mock import patch

        from custom_components.uninus_device_monitor import async_unload_entry

        await self.prepare()
        runtime = self.entry.runtime_data
        policy = runtime.policy_engine
        entered, release = asyncio.Event(), asyncio.Event()
        save = policy.store.async_save

        async def blocked(document):
            entered.set()
            await release.wait()
            await save(document)

        self.hass.config_entries.async_unload_platforms.return_value = False
        with patch.object(policy.store, "async_save", side_effect=blocked):
            command = asyncio.create_task(self.control("pause_rule_notifications"))
            await asyncio.wait_for(entered.wait(), 5)
            unloading = asyncio.create_task(async_unload_entry(self.hass, self.entry))
            try:
                await asyncio.sleep(0)
                self.assertTrue(runtime.engine.paused)
                self.assertFalse(unloading.done())
                self.assertTrue(runtime.engine.lock.locked())
                self.hass.config_entries.async_unload_platforms.assert_not_awaited()
            finally:
                release.set()
            # Owner loss before native write means no policy commit.
            with self.assertRaises(ServiceValidationError):
                await command
            self.assertFalse(await unloading)
        self.assertIs(runtime, self.entry.runtime_data)
        self.assertIs(policy, self.hass.data[DOMAIN]["rule_notifications_engine"])
        self.assertFalse(runtime.engine.paused)
        self.assertTrue(runtime.engine.available)
        self.assertFalse(policy.available)
        await policy.async_load()
        result = await self.control("pause_rule_notifications")
        self.assertFalse(result["replayed"])

    async def test_gate_wait_rechecks_generation_and_cancellation_is_not_suppression(self):
        import asyncio
        from unittest.mock import patch

        await self.prepare()
        runtime = self.entry.runtime_data
        policy = runtime.policy_engine
        settle = policy._settle
        entered, release = asyncio.Event(), asyncio.Event()

        async def blocked():
            entered.set()
            await release.wait()
            return await settle()

        with patch.object(policy, "_settle", side_effect=blocked):
            self.hass.states.async_set(rule()["entity_id"], "36")
            await asyncio.wait_for(entered.wait(), 5)
            self.assertEqual("pending", runtime.engine.document["alerts"][-1]["action_status"])
            runtime.pause()
            runtime.resume()
            release.set()
            await self.hass.async_block_till_done()
        self.assertEqual("interrupted", runtime.engine.document["alerts"][-1]["action_status"])
        self.assertEqual([], self.calls)
        await self.sample("30")
        entered.clear()
        release.clear()
        with patch.object(policy, "_settle", side_effect=blocked):
            self.hass.states.async_set(rule()["entity_id"], "37")
            await asyncio.wait_for(entered.wait(), 5)
            worker = runtime.worker
            worker.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await worker
        self.assertEqual("pending", runtime.engine.document["alerts"][-1]["action_status"])
        self.assertEqual([], self.calls)

    async def test_native_wire_and_rule_service_metadata(self):
        import yaml
        from homeassistant.components import websocket_api
        from homeassistant.components.websocket_api.commands import handle_call_service

        await self.prepare()
        websocket_api.async_register_command(self.hass, handle_call_service)
        connection, output = helpers.OperationsCoreTests.connect(self, self.admin)
        request = {
            "id": 1,
            "type": "call_service",
            "domain": DOMAIN,
            "service": "pause_rule_notifications",
            "return_response": True,
            "service_data": {
                "rule_id": rule()["id"],
                "expected_revision": 0,
                "expected_source_revision": 1,
                "request_id": "a" * 32,
            },
        }
        success = await helpers.OperationsCoreTests.request(self, connection, output, request)
        self.assertTrue(success["success"], success)
        self.assertEqual({"context", "response"}, set(success["result"]))
        self.assertEqual({"operation", "snapshot", "replayed"}, set(success["result"]["response"]))
        print("RULE_PROTOTYPE_NATIVE_REQUEST=" + json.dumps(request, sort_keys=True))
        print("RULE_PROTOTYPE_NATIVE_SUCCESS=" + json.dumps(success, sort_keys=True))
        request = {
            **request,
            "id": 2,
            "service": "resume_rule_notifications",
            "service_data": {
                **request["service_data"],
                "expected_revision": 1,
                "request_id": "b" * 32,
            },
        }
        cleared = await helpers.OperationsCoreTests.request(self, connection, output, request)
        self.assertEqual([], cleared["result"]["response"]["snapshot"]["policies"])
        print("RULE_PROTOTYPE_NATIVE_CLEAR=" + json.dumps(cleared, sort_keys=True))
        directory = Path(__file__).resolve().parents[2] / "custom_components" / DOMAIN
        metadata = yaml.safe_load((directory / "services.yaml").read_text(encoding="utf-8"))
        for service in ("pause_rule_notifications", "resume_rule_notifications"):
            self.assertEqual(
                {"rule_id", "expected_source_revision", "expected_revision", "request_id"},
                set(metadata[service]["fields"]),
            )
            for locale in ("strings.json", "translations/en.json", "translations/zh-Hant.json"):
                translated = json.loads((directory / locale).read_text(encoding="utf-8"))
                self.assertEqual(
                    set(metadata[service]["fields"]), set(translated["services"][service]["fields"])
                )

    async def test_policy_wait_anchors_existing_cooldown_at_actual_handoff(self):
        import asyncio
        from unittest.mock import patch

        await self.prepare()
        runtime = self.entry.runtime_data
        await runtime.async_save_rule(rule(cooldown_seconds=60), 1, owner_id=self.admin.id)
        clock = [runtime.wall_time() + 10, 0]
        runtime.wall_time = lambda: clock[0]
        runtime.monotonic = lambda: clock[1]
        settle = runtime.policy_engine._settle
        entered, release = asyncio.Event(), asyncio.Event()

        async def blocked():
            entered.set()
            await release.wait()
            return await settle()

        with patch.object(runtime.policy_engine, "_settle", side_effect=blocked):
            self.hass.states.async_set(rule()["entity_id"], "36")
            await asyncio.wait_for(entered.wait(), 5)
            clock[0] += 100
            clock[1] += 100
            release.set()
            await self.hass.async_block_till_done()
        self.assertEqual(clock[0], runtime.engine.document["cooldowns"][rule()["id"]])
        self.assertEqual(100, runtime.engine.cooldown_started[rule()["id"]])
        await self.sample("30")
        clock[1] += 1
        await self.sample("37")
        self.assertEqual(1, len(self.calls))
        self.assertEqual("suppressed", runtime.engine.document["alerts"][-1]["action_status"])

    async def test_identical_save_retires_pause_without_resetting_running_duration(self):
        await self.prepare()
        runtime = self.entry.runtime_data
        definition = rule(cooldown_seconds=0, duration_seconds=10)
        await runtime.async_save_rule(definition, 1, owner_id=self.admin.id)
        elapsed = [0]
        runtime.monotonic = lambda: elapsed[0]
        await self.sample("36")
        self.assertEqual({rule()["id"]: 0}, runtime.engine.pending)
        before = runtime.engine.observation_generation()
        await self.control("pause_rule_notifications")
        await runtime.async_save_rule(definition, 2, owner_id=self.admin.id)
        self.assertEqual(2, runtime.engine.document["revision"])
        self.assertEqual({rule()["id"]: 0}, runtime.engine.pending)
        self.assertEqual(before, runtime.engine.observation_generation())
        self.assertEqual({}, runtime.policy_engine.document["policies"])
        elapsed[0] = 10
        await runtime._tick(None)
        self.assertEqual(1, len(self.calls))

    async def test_accepted_identical_save_edit_and_delete_retire_rule_pause(self):
        await self.prepare()
        runtime = self.entry.runtime_data
        policy = self.hass.data[DOMAIN]["rule_notifications_engine"]
        await self.control("pause_rule_notifications")
        pending_before = dict(runtime.engine.pending)
        generation_before = runtime.engine.observation_generation()
        await runtime.async_save_rule(rule(cooldown_seconds=0), 1, owner_id=self.admin.id)
        self.assertEqual({}, policy.document["policies"])
        self.assertEqual(1, runtime.engine.document["revision"])
        self.assertEqual(pending_before, runtime.engine.pending)
        self.assertEqual(generation_before, runtime.engine.observation_generation())
        self.assertEqual("retire_rule", policy.document["audit"][-1]["action"])
        replay = await self.control("pause_rule_notifications")
        self.assertTrue(replay["replayed"])
        self.assertEqual([], replay["snapshot"]["policies"])
        await self.control("pause_rule_notifications", revision=2, request_id="b" * 32)
        await runtime.async_save_rule(
            rule(cooldown_seconds=0, threshold=34), 1, owner_id=self.admin.id
        )
        self.assertEqual({}, policy.document["policies"])
        await self.control("pause_rule_notifications", revision=4, request_id="c" * 32)
        await runtime.async_delete_rule(rule()["id"], 2, owner_id=self.admin.id)
        self.assertEqual({}, policy.document["policies"])
        await runtime.async_save_rule(rule(cooldown_seconds=0), 3, owner_id=self.admin.id)
        await self.sample("36")
        self.assertEqual(1, len(self.calls))
        replay = await self.control(
            "pause_rule_notifications", revision=4, source_revision=2, request_id="c" * 32
        )
        self.assertTrue(replay["replayed"])
        self.assertEqual([], replay["snapshot"]["policies"])
