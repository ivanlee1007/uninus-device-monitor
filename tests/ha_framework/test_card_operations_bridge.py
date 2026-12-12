"""Shipped Card -> registered call_service/AuthManager/Store -> Card proof.

JSON-lines Node DOM/transport is synthetic and isolated, never a live HA test.
The operator payload is transported unchanged except for HA's message id.
"""

import asyncio
import json
import os
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

import test_operations_runtime as _core_fixture

from custom_components.uninus_device_monitor.const import DOMAIN


class CardOperationsBridgeTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = _core_fixture.OperationsCoreTests.asyncSetUp
    setup_boundary = _core_fixture.OperationsCoreTests.setup_boundary
    setup_runtime = _core_fixture.OperationsCoreTests.setup_runtime
    active_alert = _core_fixture.OperationsCoreTests.active_alert
    connect = _core_fixture.OperationsCoreTests.connect
    request = _core_fixture.OperationsCoreTests.request

    async def asyncTearDown(self):
        process = getattr(self, "node", None)
        if process is not None:
            process.stdin.close()
            await asyncio.wait_for(process.wait(), 15)
            stderr = (await process.stderr.read()).decode()
            self.assertEqual(0, process.returncode, stderr)
            self.assertEqual("", stderr)
        capture = os.environ.get("CARD_BRIDGE_CAPTURE")
        if capture and hasattr(self, "native_wires"):
            from importlib.metadata import version

            directory = Path(capture)
            directory.mkdir(parents=True, exist_ok=True)
            ledger = Path(self.operations.store.store.path)
            evidence = {
                "label": "synthetic local DOM/transport; isolated registered Core, not live HA",
                "core_version": version("homeassistant"),
                "case": self._testMethodName,
                "emitted_card_payloads": self.emitted,
                "native_wires": self.native_wires,
                "card_states": self.card_states,
                "durable_envelope": json.loads(ledger.read_text()) if ledger.exists() else None,
            }
            (directory / f"{self._testMethodName}.json").write_text(
                json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        await _core_fixture.OperationsCoreTests.asyncTearDown(self)

    async def start_bridge(self):
        await self.setup_boundary()
        from homeassistant.auth.const import GROUP_ID_ADMIN
        from homeassistant.components import websocket_api
        from homeassistant.components.websocket_api.commands import handle_call_service

        websocket_api.async_register_command(self.hass, handle_call_service)
        self.admin = await self.hass.auth.async_create_user(
            "Isolated Card administrator", group_ids=[GROUP_ID_ADMIN]
        )
        self.operations = await self.setup_runtime()
        self.incident = await self.active_alert()
        # Register fixture descriptions through Core's public metadata API, so the
        # Card's new service-discovery read does not depend on an unbootstrapped loader.
        from homeassistant.helpers import service as service_helper

        for domain, services in self.hass.services.async_services().items():
            for name in services:
                service_helper.async_set_service_schema(
                    self.hass,
                    domain,
                    name,
                    {"name": name, "description": "Isolated bridge fixture", "fields": {}},
                )
        self.connection, self.output = self.connect(self.admin)
        node = os.environ.get("NODE") or shutil.which("node")
        self.assertIsNotNone(node, "Node 20+ required for shipped Card boundary proof")
        self.node = await asyncio.create_subprocess_exec(
            node,
            str(Path(__file__).resolve().parents[1] / "card-core-bridge.cjs"),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self.command_id = 0
        self.transport_id = 0
        self.emitted = []
        self.native_wires = []
        self.card_states = []
        self.interceptor = None

    async def send(self, message):
        self.node.stdin.write((json.dumps(message) + "\n").encode())
        await self.node.stdin.drain()

    async def dispatch(self, payload):
        self.transport_id += 1
        # The ONLY addition to the exact shipped Card callWS object.
        wire = await self.request(
            self.connection, self.output, {**payload, "id": self.transport_id}
        )
        self.native_wires.append(wire)
        return wire

    async def command(self, action, card="one", **fields):
        self.command_id += 1
        command_id = self.command_id
        await self.send({"id": command_id, "action": action, "card": card, **fields})
        while True:
            line = await asyncio.wait_for(self.node.stdout.readline(), 30)
            self.assertTrue(line, "Node bridge exited without a reply")
            message = json.loads(line)
            if "rpc" in message:
                payload = message["payload"]
                self.emitted.append(payload)
                wire = await self.dispatch(payload)
                if self.interceptor and payload["type"] == "call_service":
                    wire = await self.interceptor(payload, wire)
                await self.send({"rpc": message["rpc"], "wire": wire})
                continue
            self.assertEqual(command_id, message["reply"])
            self.assertNotIn("error", message, message)
            self.card_states.append({"action": action, "card": card, "result": message["result"]})
            return message["result"]

    async def init_card(self, name="one"):
        state = await self.command("init", name, user=self.admin.id)
        self.assertIsNotNone(state["snapshot"], state)
        self.assertEqual("active", state["snapshot"]["alerts"][0]["status"])
        return state

    async def test_actual_button_native_wrapper_auth_actor_and_verified_store_roundtrip(self):
        await self.start_bridge()
        await self.init_card()
        before = self.entry.runtime_data.engine.snapshot()
        result = await self.command("click", incident=self.incident)
        writes = [p for p in self.emitted if p["type"] == "call_service"]
        self.assertEqual(1, len(writes))
        self.assertEqual(
            {"type", "domain", "service", "service_data", "return_response"}, set(writes[0])
        )
        self.assertEqual(DOMAIN, writes[0]["domain"])
        self.assertEqual("acknowledge_alert", writes[0]["service"])
        self.assertIs(writes[0]["return_response"], True)
        data = writes[0]["service_data"]
        self.assertEqual({"alert_id", "expected_revision", "request_id"}, set(data))
        self.assertEqual(self.incident, data["alert_id"])
        self.assertEqual(0, data["expected_revision"])
        self.assertRegex(data["request_id"], r"^[a-f0-9]{32}$")
        wire = [w for w in self.native_wires if w.get("result", {}).get("response")][-1]
        self.assertEqual({"context", "response"}, set(wire["result"]))
        self.assertEqual({"operation", "snapshot", "replayed"}, set(wire["result"]["response"]))
        self.assertEqual(self.admin.id, wire["result"]["context"]["user_id"])
        self.assertEqual(self.admin.id, result["snapshot"]["audit"][0]["actor_user_id"])
        self.assertTrue(result["acknowledged"], result)
        self.assertIsNone(result["error"])
        self.assertFalse(result["pending"])
        self.assertFalse(result["gate"])
        path = Path(self.operations.store.store.path)
        persisted = json.loads(path.read_text(encoding="utf-8"))["data"]
        self.assertEqual(result["snapshot"]["audit"], persisted["audit"])
        self.assertEqual(before, self.entry.runtime_data.engine.snapshot())
        await self.command("disconnect")

    async def test_two_actual_cards_cas_conflict_reconciles_without_write_retry_or_draft_loss(self):
        await self.start_bridge()
        await self.init_card("one")
        await self.init_card("two")
        await self.command("draft", "two")
        first = await self.command("click", "one", incident=self.incident)
        self.assertTrue(first["acknowledged"])
        second = await self.command("click", "two", incident=self.incident)
        self.assertTrue(second["acknowledged"], second)
        self.assertIn("版本衝突", second["error"])
        self.assertEqual("unsaved bridge draft", second["draft"]["name"])
        self.assertEqual(1, self.operations.document["revision"])
        writes = [p for p in self.emitted if p["type"] == "call_service"]
        self.assertEqual(2, len(writes))
        self.assertEqual([0, 0], [p["service_data"]["expected_revision"] for p in writes])
        errors = [w["error"] for w in self.native_wires if not w["success"]]
        self.assertEqual("service_validation_error", errors[0]["code"])
        self.assertEqual("operation_conflict", errors[0]["translation_key"])

    async def test_native_permission_loss_is_purged_by_actual_card_handler(self):
        await self.start_bridge()
        await self.init_card()
        await self.hass.auth.async_deactivate_user(self.admin)
        result = await self.command("click", incident=self.incident)
        self.assertIsNone(result["snapshot"])
        self.assertFalse(result["privileged"])
        self.assertIn("權限", result["error"])
        self.assertEqual(0, self.operations.document["revision"])
        wire = [
            wire
            for payload, wire in zip(self.emitted, self.native_wires, strict=True)
            if payload["type"] == "call_service" and not wire["success"]
        ][-1]
        self.assertEqual("home_assistant_error", wire["error"]["code"])
        self.assertEqual("Unauthorized", wire["error"]["message"])

    async def test_native_replay_can_return_original_operation_with_newer_current_snapshot(self):
        await self.start_bridge()
        await self.init_card()

        async def replay(payload, wire):
            self.assertTrue(wire["success"], wire)
            newer = {
                **payload,
                "service_data": {
                    "alert_id": self.incident,
                    "expected_revision": 1,
                    "request_id": "f" * 32,
                },
            }
            self.assertTrue((await self.dispatch(newer))["success"])
            return await self.dispatch(payload)

        self.interceptor = replay
        result = await self.command("click", incident=self.incident)
        self.assertTrue(result["acknowledged"], result)
        self.assertIsNone(result["error"])
        self.assertEqual(2, result["snapshot"]["revision"])
        replayed = self.native_wires[-1]["result"]["response"]
        self.assertTrue(replayed["replayed"])
        self.assertEqual(1, replayed["operation"]["revision"])
        self.assertEqual(2, replayed["snapshot"]["revision"])
        self.assertEqual(1, len([p for p in self.emitted if p["type"] == "call_service"]))

    async def test_native_unavailable_does_not_destroy_actual_card_rule_draft(self):
        from homeassistant.util.file import WriteError

        await self.start_bridge()
        await self.init_card()
        await self.command("draft")
        with (
            patch.object(
                self.operations.store.store,
                "_async_write_data",
                side_effect=WriteError("isolated real Store failure"),
            ),
            self.assertLogs("homeassistant.helpers.storage", level="ERROR") as diagnostic,
        ):
            result = await self.command("click", incident=self.incident)
        self.assertTrue(diagnostic.output)
        self.assertFalse(Path(self.operations.store.store.path).exists())
        self.assertIsNone(result["snapshot"])
        self.assertTrue(result["privileged"])
        self.assertEqual("unsaved bridge draft", result["draft"]["name"])
        self.assertIn("無法使用", result["error"])
        self.assertNotIn("private", result["markup"])
        self.assertEqual(0, self.operations.document["revision"])
