"""Operational admission uses current native principals after serialization waits."""

import asyncio
import logging
import unittest

import test_selected_scope_card_wire as wire
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components.websocket_api.connection import ActiveConnection

from custom_components.uninus_device_monitor.const import DOMAIN


class OperationalAuthorizationTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = wire.SelectedScopeCardWireTests.asyncSetUp
    asyncTearDown = wire.SelectedScopeCardWireTests.asyncTearDown
    static_paths = wire.SelectedScopeCardWireTests.static_paths
    source_path = wire.SelectedScopeCardWireTests.source_path
    durable = wire.SelectedScopeCardWireTests.durable
    integration_store_bytes = wire.SelectedScopeCardWireTests.integration_store_bytes
    request = wire.SelectedScopeCardWireTests.request
    send = wire.SelectedScopeCardWireTests.send
    command = wire.SelectedScopeCardWireTests.command
    init_card = wire.SelectedScopeCardWireTests.init_card
    click = wire.SelectedScopeCardWireTests.click
    select_first = wire.SelectedScopeCardWireTests.select_first
    rule_fields = wire.SelectedScopeCardWireTests.rule_fields
    sample = wire.SelectedScopeCardWireTests.sample

    async def prepare(self):
        await self.select_first()
        await self.click("new-rule")
        await self.rule_fields("script.wire_selected")
        self.assertIsNone((await self.command("submit-rule"))["ruleDraft"])
        await self.sample("99")
        self.assertEqual(1, len(self.calls))
        self.requester = await self.hass.auth.async_create_user(
            "Independent revocable requester", group_ids=[GROUP_ID_ADMIN]
        )
        output = []
        connection = ActiveConnection(
            logging.getLogger(__name__), self.hass, output.append, self.requester, None,
            "127.0.0.1",
        )
        self.connections[self.requester.id] = (connection, output)
        self.assertNotEqual(self.admin.id, self.requester.id)
        self.assertEqual(self.admin.id, self.engine.document["action_owners"]["wire-rule"])

    async def revoke(self, how):
        if how == "delete":
            await self.hass.auth.async_remove_user(self.requester)
            self.assertIsNone(await self.hass.auth.async_get_user(self.requester.id))
        elif how == "deactivate":
            await self.hass.auth.async_deactivate_user(self.requester)
            self.assertFalse(self.requester.is_active)
        elif how == "demote":
            await self.hass.auth.async_update_user(self.requester, group_ids=[])
            self.assertFalse(self.requester.is_admin)
        elif how == "system":
            self.requester = await self.hass.auth.async_create_system_user(
                "System administrator", group_ids=[GROUP_ID_ADMIN]
            )
            output = []
            connection = ActiveConnection(
                logging.getLogger(__name__), self.hass, output.append, self.requester,
                None, "127.0.0.1",
            )
            self.connections[self.requester.id] = (connection, output)
            self.assertTrue(self.requester.system_generated)
            self.assertTrue(self.requester.is_active and self.requester.is_admin)
        else:
            self.assertEqual("active", how)

    async def queued(self, lock, payload, how):
        await lock.acquire()
        task = asyncio.create_task(self.request(self.requester.id, payload))
        try:
            async with asyncio.timeout(3):
                while not lock._waiters:
                    await asyncio.sleep(0.001)
            await self.revoke(how)
        finally:
            lock.release()
        if payload["type"] == "call_service" and how != "active":
            with self.assertLogs(__name__, level="ERROR") as diagnostic:
                result = await asyncio.wait_for(task, 5)
            self.assertTrue(any("Unauthorized" in row for row in diagnostic.output))
            return result
        return await asyncio.wait_for(task, 5)

    def mutation(self, service):
        if service == "acknowledge_alert":
            data = dict(alert_id=self.engine.document["alerts"][-1]["id"],
                        expected_revision=0, request_id="a" * 32)
        else:
            data = dict(rule_id="wire-rule", expected_source_revision=2,
                        expected_revision=self.entry.runtime_data.policy_engine.document["revision"],
                        request_id="b" * 32)
        return dict(type="call_service", domain=DOMAIN, service=service,
                    return_response=True, service_data=data)

    async def mutation_case(self, service, lock_name, how):
        await self.prepare()
        runtime = self.entry.runtime_data
        owner = (
            runtime.operations_engine if service == "acknowledge_alert" else runtime.policy_engine
        )
        if service == "resume_rule_notifications":
            # Resume must retain a real existing pause on denial, not just avoid
            # creating an already-clear audit row.
            initial = self.mutation("pause_rule_notifications")
            initial["service_data"]["request_id"] = "c" * 32
            self.assertTrue((await self.request(self.admin.id, initial))["success"])
            self.assertIn("rule:wire-rule", owner.document["policies"])
        revision = owner.document["revision"]
        lock = self.engine.lock if lock_name == "source" else owner.lock
        before = self.integration_store_bytes()
        response = await self.queued(lock, self.mutation(service), how)
        if how == "active":
            self.assertTrue(response["success"], response)
            self.assertEqual(revision + 1, owner.document["revision"])
            if service == "resume_rule_notifications":
                self.assertEqual({}, owner.document["policies"])
        else:
            self.assertFalse(response["success"], response)
            self.assertEqual(before, self.integration_store_bytes())
            self.assertEqual(revision, owner.document["revision"])
            # Native Core call_service serializes Unauthorized (a
            # HomeAssistantError) with this code, unlike custom WS reads.
            self.assertEqual("home_assistant_error", response["error"]["code"])
            self.assertEqual("Unauthorized", response["error"]["message"])
        self.assertTrue((await self.hass.auth.async_get_user(self.admin.id)).is_active)
        self.assertEqual(1, len(self.calls))

    async def test_pause_source_wait_revoked_different_active_rule_owner(self):
        await self.mutation_case("pause_rule_notifications", "source", "deactivate")
        await self.sample("0")
        await self.sample("99")
        self.assertEqual(2, len(self.calls), "Active independent owner still notifies")

    async def test_pause_policy_wait_deleted(self):
        await self.mutation_case("pause_rule_notifications", "ledger", "delete")

    async def test_resume_source_wait_demoted(self):
        await self.mutation_case("resume_rule_notifications", "source", "demote")

    async def test_resume_policy_wait_deactivated(self):
        await self.mutation_case("resume_rule_notifications", "ledger", "deactivate")

    async def test_ack_source_wait_deactivated(self):
        await self.mutation_case("acknowledge_alert", "source", "deactivate")

    async def test_ack_ledger_wait_deleted(self):
        await self.mutation_case("acknowledge_alert", "ledger", "delete")

    async def test_current_admin_queued_pause(self):
        await self.mutation_case("pause_rule_notifications", "ledger", "active")

    async def test_current_admin_queued_resume(self):
        await self.mutation_case("resume_rule_notifications", "ledger", "active")

    async def test_current_admin_queued_ack(self):
        await self.mutation_case("acknowledge_alert", "ledger", "active")

    async def read_case(self, endpoint, how, lock_name=None):
        await self.prepare()
        owner = (self.entry.runtime_data.operations_engine if endpoint == "operations"
                 else self.entry.runtime_data.policy_engine)
        before = self.integration_store_bytes()
        # Fixture-owned projection boundary: denial must precede protected reads,
        # not merely discard the projection after it has already been accessed.
        original = owner._snapshot
        reads = []

        def snapshot():
            reads.append(True)
            return original()

        owner._snapshot = snapshot
        payload = dict(type=f"{DOMAIN}/{endpoint}")
        if lock_name:
            lock = self.engine.lock if lock_name == "source" else owner.lock
            response = await self.queued(lock, payload, how)
        else:
            await self.revoke(how)
            # No runtime lookup at all is permitted for initially invalid users.
            data = self.hass.data[DOMAIN]
            key = "operations_engine" if endpoint == "operations" else "rule_notifications_engine"
            saved = data[key]

            class NoLookup(dict):
                def get(inner, name, default=None):
                    self.assertNotEqual(key, name, "Protected runtime lookup before auth")
                    return super().get(name, default)

            self.hass.data[DOMAIN] = NoLookup(data)
            try:
                response = await self.request(self.requester.id, payload)
            finally:
                self.hass.data[DOMAIN] = data
                self.assertIs(saved, data[key])
        if how == "active":
            self.assertTrue(response["success"], response)
            self.assertTrue(reads)
            self.assertTrue(response["result"]["available"])
            if endpoint == "operations":
                self.assertEqual(1, len(response["result"]["alerts"]))
        else:
            self.assertFalse(response["success"], response)
            self.assertEqual("unauthorized", response["error"]["code"])
            self.assertEqual([], reads)
        self.assertEqual(before, self.integration_store_bytes())

    async def test_deleted_admin_operations_no_runtime_lookup(self):
        await self.read_case("operations", "delete")

    async def test_deactivated_admin_operations_no_runtime_lookup(self):
        await self.read_case("operations", "deactivate")

    async def test_demoted_admin_operations_no_runtime_lookup(self):
        await self.read_case("operations", "demote")

    async def test_system_admin_operations_no_runtime_lookup(self):
        await self.read_case("operations", "system")

    async def test_operations_source_wait_deactivated_no_projection(self):
        await self.read_case("operations", "deactivate", "source")

    async def test_operations_ack_wait_deleted_no_projection(self):
        await self.read_case("operations", "delete", "ledger")

    async def test_policy_source_wait_demoted_no_projection(self):
        await self.read_case("rule_notifications", "demote", "source")

    async def test_policy_lock_wait_deleted_no_projection(self):
        await self.read_case("rule_notifications", "delete", "ledger")

    async def test_current_admin_queued_operations_read(self):
        await self.read_case("operations", "active", "ledger")

    async def test_current_admin_queued_policy_read(self):
        await self.read_case("rule_notifications", "active", "ledger")

    async def test_deleted_admin_policy_no_runtime_lookup(self):
        await self.read_case("rule_notifications", "delete")

    async def test_system_admin_policy_no_runtime_lookup(self):
        await self.read_case("rule_notifications", "system")

    async def test_shipped_pause_click_revoked_while_source_queued(self):
        await self.prepare()
        # Shipped DOM event -> Card callWS -> real registered call_service.
        await self.init_card("requester", self.requester)
        before = self.integration_store_bytes()
        await self.engine.lock.acquire()
        task = asyncio.create_task(self.click("rule-notifications-wire-rule", "requester"))
        try:
            async with asyncio.timeout(3):
                while not self.engine.lock._waiters:
                    await asyncio.sleep(0.001)
            await self.revoke("deactivate")
        finally:
            self.engine.lock.release()
        with self.assertLogs(__name__, level="ERROR") as diagnostic:
            await asyncio.wait_for(task, 10)
        self.assertTrue(any("Unauthorized" in row for row in diagnostic.output))
        mutation = next(row for row in reversed(self.native_requests)
                        if row["message"].get("service") == "pause_rule_notifications")
        self.assertFalse(mutation["wire"]["success"], mutation)
        self.assertEqual(before, self.integration_store_bytes())
        self.assertEqual(0, self.entry.runtime_data.policy_engine.document["revision"])
        self.assertEqual("home_assistant_error", mutation["wire"]["error"]["code"])
        self.assertEqual("Unauthorized", mutation["wire"]["error"]["message"])
        self.assertTrue(self.admin.is_active)
