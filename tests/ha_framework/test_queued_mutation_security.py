"""Fresh review probes; native SDK unchanged, owned source-lock contention only."""

import asyncio
import json
import os
import threading
import unittest
from pathlib import Path

import test_selected_scope_card_wire as wire

from custom_components.uninus_device_monitor.const import DOMAIN

ROOT = Path(os.environ["TMPDIR"])
ROOT.mkdir(parents=True, exist_ok=True)


class QueuedMutationSecurityTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = wire.SelectedScopeCardWireTests.asyncSetUp
    asyncTearDown = wire.SelectedScopeCardWireTests.asyncTearDown
    static_paths = wire.SelectedScopeCardWireTests.static_paths
    source_path = wire.SelectedScopeCardWireTests.source_path
    request = wire.SelectedScopeCardWireTests.request
    send = wire.SelectedScopeCardWireTests.send
    command = wire.SelectedScopeCardWireTests.command
    init_card = wire.SelectedScopeCardWireTests.init_card
    click = wire.SelectedScopeCardWireTests.click
    select_first = wire.SelectedScopeCardWireTests.select_first
    rule_fields = wire.SelectedScopeCardWireTests.rule_fields

    async def wait_for_source_waiter(self):
        async with asyncio.timeout(3):
            while not self.engine.lock._waiters:
                await asyncio.sleep(0.001)

    async def test_native_revocation_while_scope_save_waits_for_source(self):
        await self.select_first()
        before = self.source_path.read_bytes()
        await self.engine.lock.acquire()
        task = asyncio.create_task(
            self.request(
                self.admin.id,
                {"type": f"{DOMAIN}/save_monitoring", "expected_revision": 1, "entity_keys": []},
            )
        )
        try:
            await self.wait_for_source_waiter()
            await self.hass.auth.async_deactivate_user(self.admin)
            self.assertFalse((await self.hass.auth.async_get_user(self.admin.id)).is_active)
        finally:
            self.engine.lock.release()
        result = await asyncio.wait_for(task, 5)
        observed = dict(
            wire=result,
            disk_changed=before != self.source_path.read_bytes(),
            revision=self.engine.document["revision"],
            selected_count=len(self.engine.document["monitoring"]["entities"]),
        )
        (ROOT / "native_revocation.json").write_text(json.dumps(observed, indent=2))
        self.assertFalse(result["success"], "Revoked administrator committed queued scope removal")
        self.assertEqual(before, self.source_path.read_bytes())

    async def test_shipped_catalog_identity_replaced_while_scope_save_waits(self):
        await self.init_card()
        opened = await self.click("manage-monitoring")
        row = next(
            r
            for r in opened["scopeDraft"]["rows"]
            if r["entity_id"] == "sensor.unregistered_orphan"
        )
        await self.command("source", source="unknown")
        await self.command("toggle", key=row["key"], selected=True)
        before = dict(self.engine.document)
        before_stores = wire.SelectedScopeCardWireTests.integration_store_bytes(self)
        await self.engine.lock.acquire()
        task = asyncio.create_task(self.click("save-monitoring"))
        try:
            await self.wait_for_source_waiter()
            self.hass.states.async_remove(row["entity_id"])
            self.hass.states.async_set(row["entity_id"], "999")
            catalogs = self.hass.data[DOMAIN]["monitoring_catalogs"]
            async with asyncio.timeout(3):
                while not any(
                    row["key"] in item["invalid_keys"] for item in catalogs.items.values()
                ):
                    await asyncio.sleep(0.001)
        finally:
            self.engine.lock.release()
        result = await asyncio.wait_for(task, 8)
        observed = dict(
            old_row=row,
            before=before,
            after=self.engine.document,
            native_wires=self.wires,
            card=result,
            catalog_key_invalidated=any(
                row["key"] in item["invalid_keys"] for item in catalogs.items.values()
            ),
        )
        (ROOT / "shipped_catalog_toctou.json").write_text(json.dumps(observed, indent=2))
        self.assertEqual(
            [],
            self.engine.document["monitoring"]["entities"],
            "Queued Save selected a removed/recreated identity from invalidated catalog",
        )
        self.assertEqual(
            before_stores, wire.SelectedScopeCardWireTests.integration_store_bytes(self)
        )
        self.assertEqual(before, self.engine.document)
        self.assertIsNotNone(result["scopeDraft"])
        self.assertIn(row["key"], json.dumps(result["scopeDraft"]))
        self.assertEqual(0, result["scopeDraft"]["revision"])
        self.assertEqual(
            "validation_error", [w["error"]["code"] for w in self.wires if not w["success"]][-1]
        )
        await self.click("cancel-monitoring")
        fresh = await self.click("manage-monitoring")
        replacement = next(
            r for r in fresh["scopeDraft"]["rows"] if r["entity_id"] == row["entity_id"]
        )
        self.assertNotEqual(row["key"], replacement["key"])
        await self.command("source", source="unknown")
        await self.command("toggle", key=replacement["key"], selected=True)
        saved = await self.click("save-monitoring")
        self.assertIsNone(saved["scopeDraft"])
        self.assertEqual(
            replacement["key"], self.engine.document["monitoring"]["entities"][0]["key"]
        )

    async def test_shipped_rule_save_revocation_while_identity_refresh_waits(self):
        await self.select_first()
        await self.click("new-rule")
        await self.rule_fields("script.wire_selected")
        before = self.source_path.read_bytes()
        await self.engine.lock.acquire()
        task = asyncio.create_task(self.command("submit-rule"))
        try:
            await self.wait_for_source_waiter()
            await self.hass.auth.async_deactivate_user(self.admin)
            self.assertFalse((await self.hass.auth.async_get_user(self.admin.id)).is_active)
        finally:
            self.engine.lock.release()
        result = await asyncio.wait_for(task, 8)
        observed = dict(
            emitted=self.emitted,
            native_wires=self.wires,
            card=result,
            disk_changed=before != self.source_path.read_bytes(),
            revision=self.engine.document["revision"],
            rules=self.engine.document["rules"],
            action_owners=self.engine.document["action_owners"],
            handler_calls=self.calls,
        )
        (ROOT / "shipped_rule_revocation.json").write_text(json.dumps(observed, indent=2))
        self.assertEqual(
            before,
            self.source_path.read_bytes(),
            "Shipped Card saved registered action delegation after native user revocation",
        )
        self.assertEqual([], self.engine.document["rules"])

    async def test_active_user_queued_scope_save_succeeds(self):
        await self.select_first()
        await self.engine.lock.acquire()
        task = asyncio.create_task(
            self.request(
                self.admin.id,
                {"type": f"{DOMAIN}/save_monitoring", "expected_revision": 1, "entity_keys": []},
            )
        )
        try:
            await self.wait_for_source_waiter()
        finally:
            self.engine.lock.release()
        result = await asyncio.wait_for(task, 5)
        self.assertTrue(result["success"])
        self.assertEqual([], self.engine.document["monitoring"]["entities"])
        self.assertEqual(2, self.engine.document["revision"])

    async def test_queued_delete_revocation_preserves_all_stores(self):
        await self.select_first()
        await self.click("new-rule")
        await self.rule_fields("script.wire_selected")
        await self.command("submit-rule")
        before = wire.SelectedScopeCardWireTests.integration_store_bytes(self)
        await self.engine.lock.acquire()
        task = asyncio.create_task(
            self.request(
                self.admin.id,
                {"type": f"{DOMAIN}/delete_rule", "expected_revision": 2, "rule_id": "wire-rule"},
            )
        )
        try:
            await self.wait_for_source_waiter()
            await self.hass.auth.async_deactivate_user(self.admin)
        finally:
            self.engine.lock.release()
        result = await asyncio.wait_for(task, 5)
        self.assertFalse(result["success"])
        self.assertEqual("unauthorized", result["error"]["code"])
        self.assertEqual(before, wire.SelectedScopeCardWireTests.integration_store_bytes(self))
        self.assertEqual(self.admin.id, self.engine.document["action_owners"]["wire-rule"])

    async def test_shipped_queued_catalog_value_update_succeeds(self):
        await self.init_card()
        opened = await self.click("manage-monitoring")
        row = next(
            r
            for r in opened["scopeDraft"]["rows"]
            if r["entity_id"] == "sensor.unregistered_orphan"
        )
        await self.command("source", source="unknown")
        await self.command("toggle", key=row["key"], selected=True)
        await self.engine.lock.acquire()
        task = asyncio.create_task(self.click("save-monitoring"))
        try:
            await self.wait_for_source_waiter()
            self.hass.states.async_set(row["entity_id"], "999")
            await asyncio.sleep(0.02)
        finally:
            self.engine.lock.release()
        result = await asyncio.wait_for(task, 8)
        self.assertIsNone(result["scopeDraft"])
        self.assertEqual(row["key"], self.engine.document["monitoring"]["entities"][0]["key"])
        self.assertFalse(self.engine.document["monitoring"]["entities"][0]["tombstoned"])

    async def test_queued_policy_lock_revocation_preserves_all_stores(self):
        await self.select_first()
        await self.click("new-rule")
        await self.rule_fields("script.wire_selected")
        await self.command("submit-rule")
        policy = self.entry.runtime_data.policy_engine
        paused = await self.request(
            self.admin.id,
            {
                "type": "call_service",
                "domain": DOMAIN,
                "service": "pause_rule_notifications",
                "return_response": True,
                "service_data": {
                    "rule_id": "wire-rule",
                    "expected_source_revision": 2,
                    "expected_revision": 0,
                    "request_id": "a" * 32,
                },
            },
        )
        self.assertTrue(paused["success"])
        self.assertIn("rule:wire-rule", policy.document["policies"])
        before = wire.SelectedScopeCardWireTests.integration_store_bytes(self)
        await policy.lock.acquire()
        task = asyncio.create_task(
            self.request(
                self.admin.id,
                {"type": f"{DOMAIN}/delete_rule", "expected_revision": 2, "rule_id": "wire-rule"},
            )
        )
        try:
            async with asyncio.timeout(3):
                while not policy.lock._waiters:
                    await asyncio.sleep(0.001)
            await self.hass.auth.async_deactivate_user(self.admin)
        finally:
            policy.lock.release()
        result = await asyncio.wait_for(task, 5)
        self.assertFalse(result["success"])
        self.assertEqual("unauthorized", result["error"]["code"])
        self.assertEqual(before, wire.SelectedScopeCardWireTests.integration_store_bytes(self))

    async def test_shipped_removal_during_admitted_writer_does_not_adopt_replacement(self):
        await self.init_card()
        opened = await self.click("manage-monitoring")
        row = next(
            r
            for r in opened["scopeDraft"]["rows"]
            if r["entity_id"] == "sensor.unregistered_orphan"
        )
        await self.command("source", source="unknown")
        await self.command("toggle", key=row["key"], selected=True)
        entered, release = asyncio.Event(), threading.Event()
        loop = asyncio.get_running_loop()
        guarded = self.engine.store
        verify_saved = guarded._verify_saved

        def barrier(document):
            # Real native atomic write has returned; pause its executor readback,
            # not the SDK or the writer coroutine before any actual I/O.
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(10):
                raise AssertionError("Admitted writer readback barrier timed out")
            return verify_saved(document)

        guarded._verify_saved = barrier
        task = asyncio.create_task(self.click("save-monitoring"))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            self.assertTrue(self.engine.lock.locked())
            physical = json.loads(self.source_path.read_bytes())["data"]
            self.assertEqual(row["key"], physical["monitoring"]["entities"][0]["key"])
            self.assertFalse(physical["monitoring"]["entities"][0]["tombstoned"])
            self.hass.states.async_remove(row["entity_id"])
            self.hass.states.async_set(row["entity_id"], "999")
            catalogs = self.hass.data[DOMAIN]["monitoring_catalogs"]
            async with asyncio.timeout(3):
                while not any(
                    row["key"] in item["invalid_keys"] for item in catalogs.items.values()
                ):
                    await asyncio.sleep(0.001)
        finally:
            release.set()
        await asyncio.wait_for(task, 8)
        guarded._verify_saved = verify_saved
        self.assertTrue(self.engine.document["monitoring"]["entities"][0]["tombstoned"])
        self.assertEqual(self.engine.document, json.loads(self.source_path.read_bytes())["data"])
        inventory = await self.request(self.admin.id, {"type": f"{DOMAIN}/inventory"})
        self.assertTrue(inventory["success"])
        self.assertNotIn(row["entity_id"], json.dumps(inventory.get("result", {})))

    async def test_rule_save_revoked_on_second_source_wait(self):
        await self.select_first()
        await self.click("new-rule")
        await self.rule_fields("script.wire_selected")
        runtime = self.entry.runtime_data
        refresh = runtime.async_refresh_identities

        async def refresh_then_queue_again():
            await refresh()
            await self.engine.lock.acquire()

        runtime.async_refresh_identities = refresh_then_queue_again
        before = wire.SelectedScopeCardWireTests.integration_store_bytes(self)
        task = asyncio.create_task(self.command("submit-rule"))
        try:
            await self.wait_for_source_waiter()
            await self.hass.auth.async_deactivate_user(self.admin)
        finally:
            self.engine.lock.release()
            runtime.async_refresh_identities = refresh
        await asyncio.wait_for(task, 8)
        self.assertEqual(
            "unauthorized", [w["error"]["code"] for w in self.wires if not w["success"]][-1]
        )
        self.assertEqual(before, wire.SelectedScopeCardWireTests.integration_store_bytes(self))
        self.assertEqual([], self.engine.document["rules"])
        self.assertEqual({}, self.engine.document["action_owners"])

    async def test_shipped_rule_save_revoked_while_queued_on_policy(self):
        await self.select_first()
        await self.click("new-rule")
        await self.rule_fields("script.wire_selected")
        policy = self.entry.runtime_data.policy_engine
        before = wire.SelectedScopeCardWireTests.integration_store_bytes(self)
        await policy.lock.acquire()
        task = asyncio.create_task(self.command("submit-rule"))
        try:
            async with asyncio.timeout(3):
                while not policy.lock._waiters:
                    await asyncio.sleep(0.001)
            await self.hass.auth.async_deactivate_user(self.admin)
        finally:
            policy.lock.release()
        await asyncio.wait_for(task, 8)
        self.assertEqual(
            "unauthorized", [w["error"]["code"] for w in self.wires if not w["success"]][-1]
        )
        self.assertEqual(before, wire.SelectedScopeCardWireTests.integration_store_bytes(self))
        self.assertEqual([], self.engine.document["rules"])
        self.assertEqual({}, self.engine.document["action_owners"])

    async def test_active_shipped_rule_save_queued_on_policy_succeeds(self):
        await self.select_first()
        await self.click("new-rule")
        await self.rule_fields("script.wire_selected")
        policy = self.entry.runtime_data.policy_engine
        await policy.lock.acquire()
        task = asyncio.create_task(self.command("submit-rule"))
        try:
            async with asyncio.timeout(3):
                while not policy.lock._waiters:
                    await asyncio.sleep(0.001)
        finally:
            policy.lock.release()
        result = await asyncio.wait_for(task, 8)
        self.assertIsNone(result["ruleDraft"])
        self.assertEqual(self.admin.id, self.engine.document["action_owners"]["wire-rule"])
        self.assertEqual([], self.calls)
