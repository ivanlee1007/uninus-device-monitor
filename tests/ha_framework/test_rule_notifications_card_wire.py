"""Shipped rule Card <-> native registered Core/Auth/Store, synthetic DOM only."""

import asyncio
import json
import os
import unittest
from pathlib import Path

import test_card_operations_bridge as bridge
import test_operations_runtime as core
import test_rule_notifications_prototype as prototype
from test_runtime import rule

from custom_components.uninus_device_monitor.const import DOMAIN


class RuleNotificationsCardWireTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = core.OperationsCoreTests.asyncSetUp
    asyncTearDown = bridge.CardOperationsBridgeTests.asyncTearDown
    setup_boundary = core.OperationsCoreTests.setup_boundary
    setup_runtime = core.OperationsCoreTests.setup_runtime
    connect = core.OperationsCoreTests.connect
    request = core.OperationsCoreTests.request
    prepare = prototype.RuleNotificationsCoreTests.prepare
    sample = prototype.RuleNotificationsCoreTests.sample
    control = prototype.RuleNotificationsCoreTests.control
    send = bridge.CardOperationsBridgeTests.send
    dispatch = bridge.CardOperationsBridgeTests.dispatch
    command = bridge.CardOperationsBridgeTests.command

    async def start_bridge(self):
        await self.prepare()
        from homeassistant.auth.const import GROUP_ID_ADMIN
        from homeassistant.components import websocket_api
        from homeassistant.components.websocket_api.commands import handle_call_service

        websocket_api.async_register_command(self.hass, handle_call_service)
        self.admin = await self.hass.auth.async_create_user(
            "Card operator", group_ids=[GROUP_ID_ADMIN]
        )
        self.operations = self.hass.data[DOMAIN]["rule_notifications_engine"]
        self.connection, self.output = self.connect(self.admin)
        self.node = await asyncio.create_subprocess_exec(
            os.environ["NODE"],
            str(Path(__file__).resolve().parents[1] / "card-rule-notifications-bridge.cjs"),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self.command_id = self.transport_id = 0
        self.emitted, self.native_wires, self.card_states = [], [], []
        self.interceptor = None

    async def init_card(self, name="one"):
        return await self.command("init", name, user=self.admin.id)

    async def test_shipped_pause_clear_verified_policy_and_new_incident_notification(self):
        await self.start_bridge()
        await self.sample("36")
        self.assertEqual(1, len(self.calls))
        await self.init_card()
        paused = await self.command("click", rule=rule()["id"])
        self.assertIsNone(paused["error"], paused)
        self.assertEqual(1, self.operations.document["revision"])
        payload = next(p for p in self.emitted if p["type"] == "call_service")
        self.assertEqual("pause_rule_notifications", payload["service"])
        self.assertIs(payload["return_response"], True)
        self.assertEqual(
            {"rule_id", "expected_source_revision", "expected_revision", "request_id"},
            set(payload["service_data"]),
        )
        self.assertEqual(1, payload["service_data"]["expected_source_revision"])
        self.assertEqual(0, payload["service_data"]["expected_revision"])
        self.assertRegex(payload["service_data"]["request_id"], r"^[a-f0-9]{32}$")
        policy = paused["snapshot"]["policies"][0]
        from datetime import datetime

        self.assertEqual("rule", policy["scope"])
        self.assertEqual(rule()["id"], policy["target_id"])
        self.assertEqual(self.admin.id, policy["actor_user_id"])
        self.assertEqual(
            3600,
            (
                datetime.fromisoformat(policy["expires_at"])
                - datetime.fromisoformat(policy["created_at"])
            ).total_seconds(),
        )
        durable = json.loads(Path(self.operations.store.store.path).read_text())["data"]
        self.assertEqual(policy, durable["policies"]["rule:" + rule()["id"]])
        self.assertIn("取消暫停", paused["markup"])
        self.assertIn("剩餘", paused["markup"], "paused display must show remaining time")
        self.assertIn(policy["expires_at"], paused["markup"])
        self.assertIn(self.admin.id, paused["markup"])
        await self.sample("30")
        await self.sample("37")
        self.assertEqual(1, len(self.calls))
        self.assertEqual(
            "suppressed", self.entry.runtime_data.engine.document["alerts"][-1]["action_status"]
        )
        cleared = await self.command("click", rule=rule()["id"])
        self.assertEqual([], cleared["snapshot"]["policies"])
        self.assertIn("暫停此規則通知（預設 1 小時）", cleared["markup"])
        self.assertIsNone(cleared["error"])
        await self.sample("30")
        await self.sample("38")
        self.assertEqual(2, len(self.calls))

    async def test_two_shipped_cards_conflict_refresh_without_automatic_write_retry(self):
        await self.start_bridge()
        await self.init_card("one")
        await self.init_card("two")
        await self.command("click", "one", rule=rule()["id"])
        with self.assertLogs("test_operations_runtime", level="WARNING") as diagnostic:
            second = await self.command("click", "two", rule=rule()["id"])
        self.assertTrue(any("conflict" in line for line in diagnostic.output))
        self.assertIn("版本衝突", second["error"])
        self.assertEqual(1, second["snapshot"]["revision"])
        self.assertIn("取消暫停", second["markup"])
        writes = [p for p in self.emitted if p["type"] == "call_service"]
        self.assertEqual([0, 0], [p["service_data"]["expected_revision"] for p in writes])
        self.assertEqual(1, self.operations.document["revision"])
        cleared = await self.command("click", "two", rule=rule()["id"])
        self.assertEqual([], cleared["snapshot"]["policies"])
        self.assertEqual(2, self.operations.document["revision"])

    async def test_native_expiry_replaces_display_only_after_authoritative_read(self):
        await self.start_bridge()
        runtime = self.entry.runtime_data
        now = [runtime.wall_time() + 10]
        runtime.wall_time = lambda: now[0]
        await self.init_card()
        paused = await self.command("click", rule=rule()["id"])
        expiry = paused["snapshot"]["policies"][0]["expires_at"]
        self.assertIn(expiry, paused["markup"])
        now[0] += 3600
        still_cached = await self.command("state")
        self.assertEqual(1, len(still_cached["snapshot"]["policies"]))
        expired = await self.command("read")
        self.assertEqual([], expired["snapshot"]["policies"])
        self.assertIn("此規則通知未暫停", expired["markup"])
        self.assertIn("暫停到期", expired["markup"])
        self.assertIn("系統", expired["markup"])
        self.assertEqual("expire_suppression", expired["snapshot"]["audit"][-1]["action"])
        await self.sample("36")
        self.assertEqual(1, len(self.calls))

    async def test_native_replayed_pause_uses_newer_current_cleared_snapshot(self):
        await self.start_bridge()
        await self.init_card()

        async def replay(payload, wire):
            self.assertTrue(wire["success"], wire)
            await self.control("resume_rule_notifications", revision=1, request_id="f" * 32)
            return await self.dispatch(payload)

        self.interceptor = replay
        result = await self.command("click", rule=rule()["id"])
        self.assertIsNone(result["error"], result)
        self.assertEqual([], result["snapshot"]["policies"])
        self.assertEqual(2, result["snapshot"]["revision"])
        self.assertIn("此規則通知未暫停", result["markup"])
        response = self.native_wires[-1]["result"]["response"]
        self.assertIs(response["replayed"], True)
        self.assertEqual(1, response["operation"]["revision"])
        self.assertEqual(2, response["snapshot"]["revision"])
        self.assertEqual(1, len([p for p in self.emitted if p["type"] == "call_service"]))

    async def test_native_read_denial_revokes_all_shipped_privileged_controls(self):
        await self.start_bridge()
        await self.sample("36")
        await self.init_card()
        await self.hass.auth.async_deactivate_user(self.admin)
        result = await self.command("read")
        self.assertIsNone(result["snapshot"])
        self.assertFalse(result["privileged"])
        self.assertIn("權限", result["error"])
        self.assertNotIn("確認告警", result["markup"])
        self.assertNotIn("暫停此規則通知", result["markup"])
        self.assertEqual(0, self.operations.document["revision"])

    async def test_last_rule_deletion_refreshes_authoritative_retirement_history(self):
        await self.start_bridge()
        await self.init_card()
        await self.command("click", rule=rule()["id"])
        await self.entry.runtime_data.async_delete_rule(rule()["id"], 1, owner_id=self.admin.id)
        result = await self.command("reload")
        self.assertEqual([], result["snapshot"]["policies"])
        self.assertEqual(2, result["snapshot"]["source_revision"])
        self.assertEqual("retire_rule", result["snapshot"]["audit"][-1]["action"])
        self.assertIn("規則變更取消暫停", result["markup"])
        self.assertNotIn("rule-notifications-framework-temperature", result["markup"])

    async def test_fresh_card_reopens_history_after_last_rule_deletion(self):
        await self.start_bridge()
        await self.init_card("original")
        await self.command("click", "original", rule=rule()["id"])
        await self.entry.runtime_data.async_delete_rule(rule()["id"], 1, owner_id=self.admin.id)
        existing = await self.command("reload", "original")
        actions = ["set_suppression", "retire_rule"]
        self.assertEqual(actions, [row["action"] for row in existing["snapshot"]["audit"]])
        await self.command("disconnect", "original")
        before = len([p for p in self.emitted if p["type"].endswith("/rule_notifications")])
        reopened = await self.init_card("fresh")
        self.assertIsNotNone(
            reopened["snapshot"], "Fresh Card must read retained last-rule history"
        )
        self.assertGreater(
            len([p for p in self.emitted if p["type"].endswith("/rule_notifications")]), before
        )
        self.assertEqual([], reopened["snapshot"]["policies"])
        self.assertEqual(2, reopened["snapshot"]["revision"])
        self.assertEqual(2, reopened["snapshot"]["source_revision"])
        self.assertEqual(actions, [row["action"] for row in reopened["snapshot"]["audit"]])
        self.assertIn("規則變更取消暫停", reopened["markup"])
        self.assertIn(self.admin.id, reopened["markup"])
        durable = json.loads(Path(self.operations.store.store.path).read_text())["data"]
        self.assertEqual(reopened["snapshot"]["audit"], durable["audit"])
        reread = await self.command("read", "fresh")
        self.assertEqual(reopened["snapshot"], reread["snapshot"])
        self.assertEqual(1, len([p for p in self.emitted if p["type"] == "call_service"]))

    async def test_native_service_denial_is_returned_to_actual_shipped_handler(self):
        await self.start_bridge()
        await self.init_card()
        await self.hass.auth.async_deactivate_user(self.admin)
        with self.assertLogs("test_operations_runtime", level="ERROR") as diagnostic:
            result = await self.command("click", rule=rule()["id"])
        self.assertTrue(any("Unauthorized" in line for line in diagnostic.output))
        self.assertIsNone(result["snapshot"])
        self.assertFalse(result["privileged"])
        self.assertIn("權限", result["error"])
        self.assertEqual(0, self.operations.document["revision"])
        self.assertFalse(result["gate"])
