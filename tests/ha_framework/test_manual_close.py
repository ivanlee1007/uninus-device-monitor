"""M5-B3 manual close through real Core setup, AuthManager and service registry."""

import json
import unittest
from pathlib import Path

import test_operations_runtime as helpers
from homeassistant.core import Context, callback
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from test_runtime import rule

from custom_components.uninus_device_monitor.const import DOMAIN, POLICY_STORAGE_KEY


class ManualCloseCoreTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = helpers.OperationsCoreTests.asyncSetUp
    asyncTearDown = helpers.OperationsCoreTests.asyncTearDown
    setup_boundary = helpers.OperationsCoreTests.setup_boundary
    setup_runtime = helpers.OperationsCoreTests.setup_runtime

    async def prepare(self, *, with_action=True):
        await self.setup_boundary()
        self.calls = []

        @callback
        def notification(call):
            self.calls.append(dict(call.data))

        self.hass.services.async_register("persistent_notification", "create", notification)
        await self.setup_runtime()
        from scope_fixtures import seed_scope

        await seed_scope(self.hass, self.entry.runtime_data.engine)
        overrides = {"cooldown_seconds": 0}
        if not with_action:
            overrides["action"] = None
        await self.entry.runtime_data.async_save_rule(rule(**overrides), 0, owner_id=self.admin.id)

    async def sample(self, state):
        self.hass.states.async_set(rule()["entity_id"], state)
        await self.hass.async_block_till_done()

    async def close(self, alert_id, *, revision=0, request_id="a" * 32, reason="Investigated",
                    confirm=True, user_id=None):
        return await self.hass.services.async_call(
            DOMAIN,
            "close_alert",
            {
                "alert_id": alert_id,
                "confirm_condition_active": confirm,
                "reason": reason,
                "expected_revision": revision,
                "request_id": request_id,
            },
            blocking=True,
            return_response=True,
            context=Context(user_id=self.admin.id if user_id is None else user_id),
        )

    @property
    def policy(self):
        return self.hass.data[DOMAIN]["rule_notifications_engine"]

    def policy_store_path(self):
        return Path(self.directory.name, ".storage", POLICY_STORAGE_KEY)

    def active_incident(self):
        for alert in self.entry.runtime_data.engine.document["alerts"]:
            if alert["status"] == "active":
                return alert["id"]
        raise AssertionError("no active incident prepared")

    async def test_native_close_service_is_registered_and_admin_only(self):
        await self.prepare(with_action=False)
        self.assertTrue(
            self.hass.services.has_service(DOMAIN, "close_alert"),
            "Native response-only close_alert service is required",
        )
        from homeassistant.auth.const import GROUP_ID_ADMIN

        viewer = await self.hass.auth.async_create_user("Viewer")
        system = await self.hass.auth.async_create_system_user("System", group_ids=[GROUP_ID_ADMIN])
        inactive = await self.hass.auth.async_create_user("Inactive", group_ids=[GROUP_ID_ADMIN])
        await self.hass.auth.async_deactivate_user(inactive)

        class NoLookup(dict):
            def get(self, *args):
                raise AssertionError("Unauthorized user reached runtime lookup")

        from unittest.mock import patch

        with patch.object(self.hass, "data", NoLookup()):
            for user_id in (None, "f" * 32, viewer.id, system.id, inactive.id):
                with self.subTest(user_id=user_id), self.assertRaises(Unauthorized):
                    # Call the exact registry wire; the helper would substitute admin.
                    await self.hass.services.async_call(
                        DOMAIN,
                        "close_alert",
                        {
                            "alert_id": "b" * 32,
                            "confirm_condition_active": True,
                            "reason": "Investigated",
                            "expected_revision": 0,
                            "request_id": "a" * 32,
                        },
                        blocking=True,
                        return_response=True,
                        context=Context(user_id=user_id),
                    )
        # Authorization precedes any target lookup; nothing was persisted.
        self.assertEqual(0, self.policy.document["revision"])
        self.assertFalse(self.policy_store_path().exists())

    async def test_native_close_persists_trusted_actor_and_never_notifies(self):
        await self.prepare()
        await self.sample("36")
        incident = self.active_incident()
        self.assertEqual(1, len(self.calls), "prepared incident dispatched its alert action")
        source_before = self.entry.runtime_data.engine.snapshot()
        result = await self.close(incident)
        self.assertEqual({"operation", "snapshot", "replayed"}, set(result))
        self.assertFalse(result["replayed"])
        operation = result["operation"]
        self.assertEqual("close_alert", operation["action"])
        self.assertEqual("closed", operation["outcome"])
        self.assertEqual(self.admin.id, operation["actor_user_id"])
        self.assertEqual({"scope": "incident", "target_id": incident}, operation["target"])
        self.assertEqual(
            {"confirm_condition_active": True, "reason": "Investigated"}, operation["parameters"]
        )
        self.assertEqual(1, operation["revision"])
        self.assertEqual(0, operation["expected_revision"])
        closure = result["snapshot"]["closures"][incident]
        self.assertEqual(self.admin.id, closure["actor_user_id"])
        self.assertEqual("a" * 32, closure["request_id"])
        self.assertEqual("Investigated", closure["reason"])
        self.assertEqual(operation["occurred_at"], closure["closed_at"])
        # The condition record is untouched: close is a workflow decision, not a
        # condition transition, and it never fires a notification of any kind.
        self.assertEqual(source_before, self.entry.runtime_data.engine.snapshot())
        self.assertEqual(1, len(self.calls), "close must not dispatch any notification")
        envelope = json.loads(self.policy_store_path().read_text(encoding="utf-8"))
        row = envelope["data"]["audit"][0]
        self.assertEqual(self.admin.id, row["actor_user_id"])
        self.assertEqual("close_alert", row["action"])

    async def test_native_close_rejects_spoofed_actor_and_unknown_fields(self):
        import voluptuous as vol

        await self.prepare(with_action=False)
        await self.sample("36")
        incident = self.active_incident()
        for extra in (
            {"actor_user_id": self.admin.id},
            {"scope": "incident"},
            {"duration_seconds": 3600},
            {"closed_at": "2026-12-13T00:00:00+00:00"},
        ):
            with self.subTest(extra=extra), self.assertRaises(vol.Invalid):
                await self.hass.services.async_call(
                    DOMAIN,
                    "close_alert",
                    {
                        "alert_id": incident,
                        "confirm_condition_active": True,
                        "reason": "Investigated",
                        "expected_revision": 0,
                        "request_id": "a" * 32,
                        **extra,
                    },
                    blocking=True,
                    return_response=True,
                    context=Context(user_id=self.admin.id),
                )
        self.assertEqual(0, self.policy.document["revision"])
        self.assertFalse(self.policy_store_path().exists())

    async def test_native_close_wire_strictness_is_service_validation_error(self):
        await self.prepare(with_action=False)
        await self.sample("36")
        incident = self.active_incident()
        for confirm in (False, 1, "true", None, "false"):
            with self.subTest(confirm=confirm), self.assertRaises(ServiceValidationError) as caught:
                await self.close(incident, confirm=confirm)
            self.assertEqual("operation_invalid", caught.exception.translation_key)
        for reason in ("", "   ", "x" * 241, "bad\u200b", "bad\u0000", None, 5):
            with self.subTest(reason=reason), self.assertRaises(ServiceValidationError) as caught:
                await self.close(incident, reason=reason)
            self.assertEqual("operation_invalid", caught.exception.translation_key)
        for alert_id in ("F" * 32, "short", None, 5):
            with self.subTest(alert_id=alert_id), self.assertRaises(ServiceValidationError) as caught:
                await self.close(alert_id)
            self.assertEqual("operation_invalid", caught.exception.translation_key)
        for revision in ("0", True, 1.0, -1, None):
            with self.subTest(revision=revision), self.assertRaises(ServiceValidationError) as caught:
                await self.close(incident, revision=revision)
            self.assertEqual("operation_invalid", caught.exception.translation_key)
        # Unknown incident: structurally valid wire, no eligible target.
        with self.assertRaises(ServiceValidationError) as caught:
            await self.close("f" * 32)
        self.assertEqual("operation_invalid", caught.exception.translation_key)
        # Every rejection happened before any durable effect.
        self.assertEqual(0, self.policy.document["revision"])
        self.assertFalse(self.policy_store_path().exists())

    async def test_native_close_eligibility_is_active_condition_met_only(self):
        await self.prepare(with_action=False)
        await self.sample("36")
        incident = self.active_incident()
        # A source-unavailable incident is not manually closable.
        self.hass.states.async_set(rule()["entity_id"], None)
        await self.hass.async_block_till_done()
        alert = next(
            a for a in self.entry.runtime_data.engine.document["alerts"] if a["id"] == incident
        )
        self.assertEqual("source_unavailable", alert["reason"])
        with self.assertRaises(ServiceValidationError) as caught:
            await self.close(incident)
        self.assertEqual("operation_invalid", caught.exception.translation_key)
        self.assertEqual(0, self.policy.document["revision"])
        # A resolved incident is already terminal; closing it again is invalid.
        await self.sample("30")
        resolved = next(
            a for a in self.entry.runtime_data.engine.document["alerts"] if a["id"] == incident
        )
        self.assertEqual("resolved", resolved["status"])
        with self.assertRaises(ServiceValidationError) as caught:
            await self.close(incident)
        self.assertEqual("operation_invalid", caught.exception.translation_key)
        self.assertEqual(0, self.policy.document["revision"])
        self.assertFalse(self.policy_store_path().exists())

    async def test_native_close_replay_and_first_metadata_wins(self):
        await self.prepare(with_action=False)
        await self.sample("36")
        incident = self.active_incident()
        first = await self.close(incident)
        metadata = first["snapshot"]["closures"][incident]
        # Retry with the identical receipt fingerprint replays without a second
        # durable commit of new metadata.
        replay = await self.close(incident)
        self.assertTrue(replay["replayed"])
        self.assertEqual(first["operation"], replay["operation"])
        self.assertEqual(1, len(self.policy.document["audit"]))
        # A different request on the same incident records already_closed and
        # preserves the original closure metadata.
        second = await self.close(incident, revision=1, request_id="c" * 32, reason="Second")
        self.assertFalse(second["replayed"])
        self.assertEqual("already_closed", second["operation"]["outcome"])
        self.assertEqual(metadata, second["snapshot"]["closures"][incident])
        self.assertEqual(2, len(self.policy.document["audit"]))
        self.assertEqual("c" * 32, second["operation"]["request_id"])
        # Replay still resolves after the incident becomes ineligible; the
        # committed receipt is never discarded by later condition changes.
        self.hass.states.async_set(rule()["entity_id"], None)
        await self.hass.async_block_till_done()
        replay_again = await self.close(incident)
        self.assertTrue(replay_again["replayed"])
        self.assertEqual(first["operation"], replay_again["operation"])

    async def test_native_close_stale_revision_conflicts(self):
        await self.prepare(with_action=False)
        await self.sample("36")
        incident = self.active_incident()
        with self.assertRaises(ServiceValidationError) as caught:
            await self.close(incident, revision=5)
        self.assertEqual("operation_conflict", caught.exception.translation_key)
        self.assertEqual(0, self.policy.document["revision"])
        self.assertFalse(self.policy_store_path().exists())

    async def test_native_close_new_trigger_opens_new_incident_and_stops_escalating(self):
        await self.prepare()
        await self.sample("36")
        first = self.active_incident()
        self.assertEqual(1, len(self.calls))
        await self.close(first)
        # Continued breach of a closed incident neither re-notifies nor rewrites
        # the closed record: the condition alert keeps tracking silently.
        await self.sample("37")
        self.assertEqual(1, len(self.calls), "closed incident must not escalate")
        alert = next(
            a for a in self.entry.runtime_data.engine.document["alerts"] if a["id"] == first
        )
        self.assertEqual("active", alert["status"])
        self.assertEqual("condition_met", alert["reason"])
        self.assertEqual("succeeded", alert["action_status"])
        self.assertIn(first, self.policy.document["closures"])
        # Natural recovery resolves the condition record; the closure survives
        # because the alert record is retained.
        await self.sample("30")
        alert = next(
            a for a in self.entry.runtime_data.engine.document["alerts"] if a["id"] == first
        )
        self.assertEqual("resolved", alert["status"])
        self.assertEqual("recovered", alert["reason"])
        self.assertIn(first, self.policy.document["closures"])
        self.assertEqual(1, len(self.calls), "close/recovery path fires no recovery notification")
        # A new breach opens a NEW incident, distinct from the closed one.
        await self.sample("37")
        second = self.active_incident()
        self.assertNotEqual(first, second)
        self.assertEqual(2, len(self.calls), "a new incident notifies normally")
        self.assertIn(first, self.policy.document["closures"])
        self.assertNotIn(second, self.policy.document["closures"])
        # The new incident is closable in its own right.
        result = await self.close(second, revision=1, request_id="b" * 32)
        self.assertEqual("closed", result["operation"]["outcome"])
        self.assertIn(second, result["snapshot"]["closures"])

    async def test_native_close_survives_restart_with_audit_intact(self):
        from custom_components.uninus_device_monitor.operation_policy_engine import (
            OperationPolicyEngine,
        )
        from custom_components.uninus_device_monitor.operation_policy_store_ha import (
            create_policy_store,
        )

        await self.prepare(with_action=False)
        await self.sample("36")
        incident = self.active_incident()
        await self.close(incident)
        await self.sample("30")
        await self.sample("37")
        before = self.policy.document
        runtime = self.entry.runtime_data
        store = create_policy_store(self.hass, owner_is_current=lambda: True)
        reloaded = OperationPolicyEngine(store, runtime.engine, clock=lambda: runtime.wall_time())
        await reloaded.async_load()
        self.assertTrue(reloaded.available, reloaded.error)
        self.assertEqual(before["closures"], reloaded.document["closures"])
        self.assertEqual(before["audit"], reloaded.document["audit"])
        self.assertEqual(before["revision"], reloaded.document["revision"])
        # Restart cannot resurrect a closed incident as open, and the closure of
        # the retained (resolved) record is still projected.
        self.assertNotIn(
            runtime.engine.snapshot()["alerts"][-1]["id"], reloaded.document["closures"]
        )

    async def test_native_close_audit_chain_is_complete_and_never_deleted(self):
        await self.prepare(with_action=False)
        await self.sample("36")
        incident = self.active_incident()
        await self.close(incident)
        await self.close(incident, revision=1, request_id="c" * 32, reason="Second")
        document = self.policy.document
        self.assertEqual(2, document["revision"])
        self.assertEqual(2, len(document["audit"]))
        for index, row in enumerate(document["audit"], 1):
            self.assertEqual(index, row["revision"])
            self.assertEqual(index - 1, row["expected_revision"])
            self.assertEqual("human", row["actor_kind"])
            self.assertEqual(self.admin.id, row["actor_user_id"])
        self.assertEqual("closed", document["audit"][0]["outcome"])
        self.assertEqual("already_closed", document["audit"][1]["outcome"])
        self.assertEqual("a" * 32, document["audit"][0]["request_id"])
        self.assertEqual({"confirm_condition_active": True, "reason": "Investigated"},
                         document["audit"][0]["parameters"])
        self.assertEqual({"confirm_condition_active": True, "reason": "Second"},
                         document["audit"][1]["parameters"])
        # Both operations target the same incident; the ledger keeps both rows.
        self.assertEqual(
            [{"scope": "incident", "target_id": incident}] * 2,
            [row["target"] for row in document["audit"]],
        )

    async def test_native_close_wire_metadata_and_ws_call(self):
        import yaml
        from homeassistant.components import websocket_api
        from homeassistant.components.websocket_api.commands import handle_call_service

        await self.prepare(with_action=False)
        await self.sample("36")
        incident = self.active_incident()
        directory = Path(__file__).resolve().parents[2] / "custom_components" / DOMAIN
        metadata = yaml.safe_load((directory / "services.yaml").read_text(encoding="utf-8"))
        self.assertIn("close_alert", metadata, "services.yaml must describe close_alert")
        fields = {"alert_id", "confirm_condition_active", "reason", "expected_revision",
                  "request_id"}
        self.assertEqual(fields, set(metadata["close_alert"]["fields"]))
        for locale in ("strings.json", "translations/en.json", "translations/zh-Hant.json"):
            translated = json.loads((directory / locale).read_text(encoding="utf-8"))
            self.assertIn("close_alert", translated["services"], locale)
            self.assertEqual(
                fields, set(translated["services"]["close_alert"]["fields"]), locale
            )
        # The registered native wire accepts the exact five-key payload over WS.
        websocket_api.async_register_command(self.hass, handle_call_service)
        connection, output = helpers.OperationsCoreTests.connect(self, self.admin)
        request = {
            "id": 1,
            "type": "call_service",
            "domain": DOMAIN,
            "service": "close_alert",
            "return_response": True,
            "service_data": {
                "alert_id": incident,
                "confirm_condition_active": True,
                "reason": "Investigated via wire",
                "expected_revision": 0,
                "request_id": "a" * 32,
            },
        }
        success = await helpers.OperationsCoreTests.request(self, connection, output, request)
        self.assertTrue(success["success"], success)
        self.assertEqual({"context", "response"}, set(success["result"]))
        self.assertEqual(self.admin.id, success["result"]["context"]["user_id"])
        response = success["result"]["response"]
        self.assertEqual({"operation", "snapshot", "replayed"}, set(response))
        self.assertFalse(response["replayed"])
        self.assertEqual("closed", response["operation"]["outcome"])
        self.assertIn(incident, response["snapshot"]["closures"])
        print("CLOSE_NATIVE_WS_REQUEST=" + json.dumps(request, sort_keys=True))
        print("CLOSE_NATIVE_WS_SUCCESS=" + json.dumps(success, sort_keys=True))
        # A stale client revision conflicts over the same wire.
        stale = {
            **request,
            "id": 2,
            "service_data": {**request["service_data"], "expected_revision": 9},
        }
        failed = await helpers.OperationsCoreTests.request(self, connection, output, stale)
        self.assertFalse(failed["success"], failed)