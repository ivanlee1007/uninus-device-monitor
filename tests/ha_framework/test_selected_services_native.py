"""Existing native HA services, durable delegation and reentrant handoff."""

import asyncio
import json
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import test_selected_scope_native as scope
import voluptuous as vol
from homeassistant.core import SupportsResponse
from test_runtime import rule

from custom_components.uninus_device_monitor.const import DOMAIN


class SelectedServiceNativeTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = scope.SelectedScopeNativeTests.asyncSetUp
    asyncTearDown = scope.SelectedScopeNativeTests.asyncTearDown
    setup_boundary = scope.SelectedScopeNativeTests.setup_boundary
    setup_runtime = scope.SelectedScopeNativeTests.setup_runtime
    connect = scope.SelectedScopeNativeTests.connect
    request = scope.SelectedScopeNativeTests.request

    async def prepare(self, selected=False):
        from homeassistant.auth.const import GROUP_ID_ADMIN

        await scope.SelectedScopeNativeTests.prepare(self, selected=selected)
        self.admin = await self.hass.auth.async_create_user(
            "Revocable administrator", group_ids=[GROUP_ID_ADMIN]
        )
        self.connection, self.output = self.connect(self.admin)
        self.serial = 0

    call = scope.SelectedScopeNativeTests.call

    async def test_deleted_owner_during_policy_await_cannot_dispatch(self):
        await self.prepare(selected=True)
        calls = []

        async def handler(call):
            calls.append(call)

        self.hass.services.async_register("script", "deleted_owner", handler)
        action = {"service": "script.deleted_owner", "data": {}}
        saved = await self.call(
            "save_rule",
            expected_revision=0,
            rule=rule(
                entity_id=self.first.entity_id,
                monitored_key="registry:" + self.first.id,
                action=action,
            ),
        )
        self.assertTrue(saved["success"], saved)
        entered, release = asyncio.Event(), asyncio.Event()
        checks = 0

        async def gate(context):
            nonlocal checks
            checks += 1
            if checks == 2:
                entered.set()
                await release.wait()
            return True

        self.engine.notification_gate = gate
        task = asyncio.create_task(self.engine.async_evaluate({self.first.entity_id: "99"}, 100, 0))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            await self.hass.auth.async_remove_user(self.admin)
        finally:
            release.set()
            await task
        self.assertEqual(
            [],
            calls,
            "A removed principal fetched before an awaited policy gate "
            "must not reach ServiceRegistry",
        )
        self.assertNotEqual("succeeded", self.engine.document["alerts"][0]["action_status"])

    async def test_policy_commit_during_final_auth_await_denies_old_handoff(self):
        from homeassistant.core import Context

        await self.prepare(selected=True)
        calls = []

        async def handler(call):
            calls.append(call)

        self.hass.services.async_register("script", "policy_race", handler)
        action = {"service": "script.policy_race", "data": {}}
        saved = await self.call(
            "save_rule",
            expected_revision=0,
            rule=rule(
                entity_id=self.first.entity_id,
                monitored_key="registry:" + self.first.id,
                action=action,
            ),
        )
        self.assertTrue(saved["success"], saved)
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.hass.auth.async_get_user
        lookups = 0

        async def blocked(user_id):
            nonlocal lookups
            lookups += 1
            result = await original(user_id)
            if lookups == 2:
                entered.set()
                await release.wait()
            return result

        with patch.object(self.hass.auth, "async_get_user", blocked):
            task = asyncio.create_task(
                self.engine.async_evaluate({self.first.entity_id: "99"}, 100, 0)
            )
            try:
                await asyncio.wait_for(entered.wait(), 2)
                response = await self.hass.services.async_call(
                    DOMAIN,
                    "pause_rule_notifications",
                    {
                        "rule_id": rule()["id"],
                        "expected_revision": 0,
                        "expected_source_revision": 1,
                        "request_id": "e" * 32,
                    },
                    blocking=True,
                    return_response=True,
                    context=Context(user_id=self.admin.id),
                )
                self.assertEqual(1, len(response["snapshot"]["policies"]))
            finally:
                release.set()
                await task
        self.assertEqual(
            [],
            calls,
            "A newer committed policy cannot be bypassed by the old gate result "
            "after AuthManager yields",
        )

    async def test_target_uses_native_static_ha_schema_even_without_handler_schema(self):
        await self.prepare(selected=True)
        calls = []

        async def handler(call):
            calls.append(call)

        self.hass.services.async_register("script", "target_schema", handler)
        before = deepcopy(self.engine.document)
        for target in (
            {"unexpected": "not-a-HA-target"},
            {"entity_id": {"nested": "sensor.x"}},
            {"label_id": [True]},
        ):
            with self.subTest(target=target):
                rejected = await self.call(
                    "validate_action",
                    action={"service": "script.target_schema", "target": target, "data": {}},
                )
                self.assertFalse(
                    rejected["success"],
                    "Target structure must be validated even when the registered handler "
                    "has no schema",
                )
                self.assertEqual("validation_error", rejected["error"]["code"])
        for target in (
            {"label_id": ["a"]},
            {"area_id": "area-a"},
            {"floor_id": ["floor-a"]},
            {"device_id": ["device-a"]},
            {"entity_id": ["sensor.example"]},
        ):
            accepted = await self.call(
                "validate_action",
                action={
                    "service": "script.target_schema",
                    "target": target,
                    "data": {"url": "https://example.invalid"},
                },
            )
            self.assertTrue(accepted["success"], accepted)
        self.assertEqual(before, self.engine.document)
        self.assertEqual([], calls)

    async def _scope_change_during_auth(self, lookup_number):
        await self.prepare(selected=True)
        calls = []

        async def handler(call):
            calls.append(call)

        self.hass.services.async_register("script", "scope_race", handler)
        saved = await self.call(
            "save_rule",
            expected_revision=0,
            rule=rule(
                entity_id=self.first.entity_id,
                monitored_key="registry:" + self.first.id,
                action={"service": "script.scope_race", "data": {}},
            ),
        )
        self.assertTrue(saved["success"], saved)
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.hass.auth.async_get_user
        lookups = 0

        async def blocked(user_id):
            nonlocal lookups
            lookups += 1
            user = await original(user_id)
            if lookups == lookup_number:
                entered.set()
                await release.wait()
            return user

        with patch.object(self.hass.auth, "async_get_user", blocked):
            task = asyncio.create_task(
                self.engine.async_evaluate({self.first.entity_id: "99"}, 100, 0)
            )
            try:
                await asyncio.wait_for(entered.wait(), 2)
                await self.engine.async_save_monitoring([], 1)
            finally:
                release.set()
                await task
        self.assertEqual([], calls)
        self.assertEqual([], self.engine.document["monitoring"]["entities"])
        self.assertEqual(
            "active",
            self.engine.document["alerts"][0]["status"],
            "Scope removal suspends but never invents condition recovery",
        )
        self.assertNotEqual("succeeded", self.engine.document["alerts"][0]["action_status"])

    async def test_scope_change_during_initial_auth_denies_handoff(self):
        await self._scope_change_during_auth(1)

    async def test_scope_change_during_final_auth_denies_handoff(self):
        await self._scope_change_during_auth(2)

    async def test_rule_save_binds_selected_identity_and_trusted_owner_same_commit(self):
        await self.prepare(selected=True)
        action = {"service": "persistent_notification.create", "data": {"message": "scope alert"}}

        async def handler(call):
            raise AssertionError("Saving or discovering must not execute handlers")

        self.hass.services.async_register(
            "persistent_notification",
            "create",
            handler,
            schema=vol.Schema({vol.Required("message"): str}),
        )
        payload = rule(
            entity_id=self.second.entity_id,
            monitored_key="registry:" + self.first.id,
            action=action,
        )
        result = await self.call("save_rule", expected_revision=0, rule=payload)
        self.assertEqual(
            self.admin.id,
            self.engine.document["action_owners"].get(payload["id"]),
            "Delegation must be persisted with the rule, not a separate Store",
        )
        self.assertTrue(result["success"], result)
        self.assertEqual(self.first.entity_id, self.engine.document["rules"][0]["entity_id"])
        self.assertEqual([payload["id"]], result["result"]["authorized_rule_ids"])
        self.assertNotIn("allowed_actions", result["result"])
        self.assertNotIn(self.admin.id, json.dumps(result))
        disk = json.loads(Path(self.engine.store.store.path).read_text())["data"]
        self.assertEqual(self.engine.document, disk)
        rejected = await self.call(
            "save_rule",
            expected_revision=1,
            rule=rule(entity_id=self.second.entity_id, action=None),
        )
        self.assertEqual("validation_error", rejected["error"]["code"])
        await self.hass.auth.async_deactivate_user(self.admin)

        class NoLookup(dict):
            def get(self, *args):
                raise AssertionError("Revoked admin reached runtime lookup")

        with patch.dict(self.hass.data, {DOMAIN: NoLookup()}):
            denied = await self.call("delete_rule", expected_revision=1, rule_id=payload["id"])
        self.assertEqual("unauthorized", denied["error"]["code"])
        self.assertEqual(1, self.engine.document["revision"])

    async def test_reentrant_registered_handler_can_save_rule_and_selection(self):
        await self.prepare(selected=True)
        finished = asyncio.Event()

        async def handler(call):
            current = self.engine.document["revision"]
            edited = rule(
                name="Reentrant edited",
                entity_id=self.first.entity_id,
                monitored_key="registry:" + self.first.id,
                action=None,
            )
            await self.entry.runtime_data.async_save_rule(edited, current, owner_id=self.admin.id)
            await self.engine.async_save_monitoring([], self.engine.document["revision"])
            finished.set()

        self.hass.services.async_register("script", "reentrant_scope", handler)
        action = {"service": "script.reentrant_scope", "target": {}, "data": {}}
        saved = await self.call(
            "save_rule",
            expected_revision=0,
            rule=rule(
                entity_id=self.first.entity_id,
                monitored_key="registry:" + self.first.id,
                action=action,
            ),
        )
        self.assertTrue(saved["success"], saved)
        task = asyncio.create_task(self.engine.async_evaluate({self.first.entity_id: "99"}, 100, 0))
        try:
            done, _ = await asyncio.wait([task], timeout=1)
            completed = bool(done) and finished.is_set()
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self.assertTrue(
            completed,
            "Source lock held while awaiting reentrant registered service; "
            "this must finish, not time out",
        )
        self.assertEqual([], self.engine.document["monitoring"]["entities"])
        self.assertEqual("Reentrant edited", self.engine.document["rules"][0]["name"])
        self.assertEqual("resolved", self.engine.document["alerts"][0]["status"])
        self.assertEqual("rule_changed", self.engine.document["alerts"][0]["reason"])
        self.assertEqual("succeeded", self.engine.document["alerts"][0]["action_status"])

    async def test_service_catalog_and_native_schema_validation_boundaries(self):
        from homeassistant.helpers import service as service_helper

        await self.prepare(selected=True)
        calls = []

        async def handler(call):
            calls.append(call)

        self.hass.services.async_register(
            "notify",
            "selected_receiver",
            handler,
            schema=vol.Schema({vol.Required("message"): str, vol.Optional("label_id"): [str]}),
        )
        self.hass.services.async_register("script", "schema_free", handler)
        for domain, services in self.hass.services.async_services().items():
            for name in services:
                service_helper.async_set_service_schema(
                    self.hass,
                    domain,
                    name,
                    {
                        "name": name,
                        "description": "Native literal description",
                        "fields": {"message": {"required": True}},
                        "target": {"entity": {}},
                    },
                )
        catalog = await self.call("action_services")
        self.assertTrue(catalog["success"], catalog)
        self.assertEqual({"services"}, set(catalog["result"]))
        rows = catalog["result"]["services"]
        self.assertTrue(
            all(
                set(r)
                == {
                    "service",
                    "name",
                    "description",
                    "fields",
                    "target",
                    "schema_checked",
                    "supports_response",
                }
                for r in rows
            )
        )
        selected = next(r for r in rows if r["service"] == "notify.selected_receiver")
        self.assertEqual("none", selected["supports_response"])
        self.assertTrue(selected["schema_checked"])
        self.assertEqual([], calls)
        accepted = await self.call(
            "validate_action",
            action={
                "service": "notify.selected_receiver",
                "target": {"label_id": ["a"]},
                "data": {"message": "literal"},
            },
        )
        self.assertTrue(accepted["success"], accepted)
        free = await self.call(
            "validate_action",
            action={"service": "script.schema_free", "data": {"anything": [True, None, 3]}},
        )
        self.assertEqual({"valid": True, "schema_checked": False}, free["result"])
        before = deepcopy(self.engine.document)
        invalids = [
            {"service": "notify.selected_receiver", "target": {}, "data": {}},
            {
                "service": "notify.selected_receiver",
                "target": {"message": "collision"},
                "data": {"message": "x"},
            },
            {
                "service": "notify.selected_receiver",
                "target": {},
                "data": {"message": "{{ forbidden }}"},
            },
            {"service": "notify.absent", "target": {}, "data": {"message": "x"}},
            {"service": "script.schema_free", "data": {"bad": float("inf")}},
            {"service": "script.schema_free", "data": {"oversized": "x" * 16385}},
            {"service": "script.schema_free", "data": {"nodes": list(range(512))}},
        ]
        for action in invalids:
            with self.subTest(action=str(action)[:100]):
                rejected = await self.call("validate_action", action=action)
                self.assertFalse(rejected["success"], rejected)
                self.assertNotIn("valid", rejected)
        self.assertEqual(before, self.engine.document)
        self.assertEqual([], calls)

    async def test_registered_script_validated_without_handler_then_native_dispatch(self):
        await self.prepare(selected=True)
        calls = []

        async def handler(call):
            calls.append(call)
            return {"accepted": True}

        schema = vol.Schema({vol.Required("message"): str, vol.Optional("area_id"): str})
        self.hass.services.async_register(
            "script",
            "selected_notify",
            handler,
            schema=schema,
            supports_response=SupportsResponse.ONLY,
        )
        action = {
            "service": "script.selected_notify",
            "target": {"area_id": "chosen-area"},
            "data": {"message": "https://example.invalid/allowed-literal"},
        }
        before = deepcopy(self.engine.document)
        validated = await self.call("validate_action", action=action)
        self.assertTrue(validated["success"], validated)
        self.assertEqual({"valid": True, "schema_checked": True}, validated["result"])
        self.assertEqual([], calls)
        self.assertEqual(before, self.engine.document)
        saved = await self.call(
            "save_rule",
            expected_revision=0,
            rule=rule(
                entity_id=self.first.entity_id,
                monitored_key="registry:" + self.first.id,
                action=action,
            ),
        )
        self.assertTrue(saved["success"], saved)
        self.assertEqual([], calls, "Save is opt-in configuration, not service execution")
        await self.engine.async_evaluate({self.first.entity_id: "99"}, 100, 0)
        self.assertEqual(
            1, len(calls), "Registered script must dispatch once through real ServiceRegistry"
        )
        self.assertEqual(self.admin.id, calls[0].context.user_id)
        self.assertTrue(calls[0].return_response)
        self.assertEqual("chosen-area", calls[0].data["area_id"])
        self.assertEqual("succeeded", self.engine.document["alerts"][0]["action_status"])
        await self.engine.async_evaluate({self.first.entity_id: "0"}, 101, 1)
        await self.hass.auth.async_deactivate_user(self.admin)
        await self.engine.async_evaluate({self.first.entity_id: "99"}, 1000, 1000)
        self.assertEqual(1, len(calls), "Revoked stored owner cannot execute later attempts")
        self.assertNotEqual("succeeded", self.engine.document["alerts"][-1]["action_status"])
