"""Shipped Card <-> registered HA Core/Auth/WS/ServiceRegistry/real Store.

Only the DOM, local JSON-lines transport, platform forwarder and inert registered
notification/script handlers are fixtures. No backend result is synthesized.
"""

import asyncio
import json
import logging
import os
import tempfile
import unittest
from copy import deepcopy
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import homeassistant  # noqa: F401 -- HA must initialize schema compatibility first.
import voluptuous as vol
from homeassistant.auth import auth_manager_from_config
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components import websocket_api
from homeassistant.components.websocket_api.commands import handle_call_service
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import frame
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers import service as service_helper

from custom_components.uninus_device_monitor import (
    async_setup,
    async_setup_entry,
    async_unload_entry,
)
from custom_components.uninus_device_monitor.const import DOMAIN


class SelectedScopeCardWireTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory(
            prefix="selected-native-", dir=os.environ["TMPDIR"]
        )
        self.hass = HomeAssistant(self.directory.name)
        frame.async_setup(self.hass)
        self.callbacks = []

        async def forward(entry, platforms):
            # Deliberately no entity-platform SDK bootstrap in this isolated fixture.
            self.assertIs(entry, self.entry)
            self.assertTrue(platforms)

        async def unload(entry, platforms):
            return True

        mqtt_entry = ConfigEntry(
            domain="mqtt",
            title="Isolated MQTT registry fixture",
            data={},
            options={},
            version=1,
            minor_version=1,
            source="user",
            unique_id=None,
            discovery_keys={},
            subentries_data=[],
        )
        self.hass.config_entries = SimpleNamespace(
            async_forward_entry_setups=forward,
            async_unload_platforms=unload,
            async_entries=lambda domain: [self.entry],
            async_loaded_entries=lambda domain: [self.entry],
            async_get_entry=lambda entry_id: (
                mqtt_entry if entry_id == mqtt_entry.entry_id else None
            ),
        )
        self.entry = SimpleNamespace(options={}, async_on_unload=self.callbacks.append)
        self.hass.http = SimpleNamespace(async_register_static_paths=self.static_paths)
        dr.async_setup(self.hass)
        self.hass.auth = await auth_manager_from_config(self.hass, [], [])
        await self.hass.auth.async_create_user("Fixture owner", group_ids=[GROUP_ID_ADMIN])
        self.admin = await self.hass.auth.async_create_user(
            "Revocable human operator", group_ids=[GROUP_ID_ADMIN]
        )
        self.viewer = await self.hass.auth.async_create_user("Human viewer")
        self.assertFalse(self.admin.is_owner)
        self.assertFalse(self.admin.system_generated)
        self.assertTrue(self.admin.is_active and self.admin.is_admin)
        for registry in (dr, er, ar, lr):
            await registry.async_get(self.hass).async_load()
        self.registry = er.async_get(self.hass)
        device = dr.async_get(self.hass).async_get_or_create(
            config_entry_id=mqtt_entry.entry_id, identifiers={("mqtt", "wire-device")}
        )
        self.first = self.registry.async_get_or_create(
            "sensor", "mqtt", "wire-temperature", device_id=device.id
        )
        self.second = self.registry.async_get_or_create("binary_sensor", "mqtt", "wire-contact")
        self.switch = self.registry.async_get_or_create("switch", "mqtt", "wire-switch")
        self.other = self.registry.async_get_or_create(
            "sensor", "template", "mqtt-lookalike", device_id=device.id
        )
        self.sibling = self.registry.async_get_or_create(
            "sensor", "template", "unselected-sibling", device_id=device.id
        )
        self.hass.states.async_set("sensor.unregistered_orphan", "0")
        for row in (self.first, self.second, self.switch, self.other, self.sibling):
            self.hass.states.async_set(row.entity_id, "0")
        self.calls = []

        async def handler(call):
            envelope = json.loads(self.source_path.read_text(encoding="utf-8"))
            self.assertEqual("pending", envelope["data"]["alerts"][-1]["action_status"])
            self.calls.append(
                dict(
                    domain=call.domain,
                    service=call.service,
                    data=dict(call.data),
                    user_id=call.context.user_id,
                    return_response=call.return_response,
                )
            )
            return {"accepted": True}

        schema = vol.Schema(
            {vol.Required("message"): str, vol.Optional("title"): str, vol.Optional("area_id"): str}
        )
        for domain, name, response in (
            ("persistent_notification", "create", SupportsResponse.NONE),
            ("script", "wire_selected", SupportsResponse.ONLY),
            ("notify", "wire_selected", SupportsResponse.ONLY),
        ):
            self.hass.services.async_register(
                domain, name, handler, schema=schema, supports_response=response
            )
        await async_setup(self.hass, {})
        websocket_api.async_register_command(self.hass, handle_call_service)
        self.assertTrue(await async_setup_entry(self.hass, self.entry))
        self.engine = self.entry.runtime_data.engine
        # Materialize the valid empty policy baseline for byte-level denial
        # readbacks, including the unchanged independent whole-review probe.
        policy = self.entry.runtime_data.policy_engine
        await policy.store.async_save(deepcopy(policy.document))
        for domain, services in self.hass.services.async_services().items():
            for name in services:
                service_helper.async_set_service_schema(
                    self.hass,
                    domain,
                    name,
                    {
                        "name": name,
                        "description": "Isolated inert handler",
                        "fields": {},
                        "target": {},
                    },
                )
        self.connections = {}
        for user in (self.admin, self.viewer):
            output = []
            connection = ActiveConnection(
                logging.getLogger(__name__), self.hass, output.append, user, None, "127.0.0.1"
            )
            self.connections[user.id] = (connection, output)
        self.actors = {}
        self.node = await asyncio.create_subprocess_exec(
            os.environ["NODE"],
            str(Path(__file__).resolve().parents[1] / "card-selected-scope-bridge.cjs"),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=8 * 1024 * 1024,
        )
        self.command_id = self.transport_id = 0
        self.emitted, self.wires, self.states, self.snapshots, self.native_requests = (
            [],
            [],
            [],
            [],
            [],
        )
        self.hold_services = False
        self.held = []
        self.revoke_on_save = False

    async def static_paths(self, paths):
        self.assertTrue(paths)

    @property
    def source_path(self):
        return Path(self.engine.store.store.path)

    def durable(self, label):
        result = (
            json.loads(self.source_path.read_text(encoding="utf-8"))
            if self.source_path.exists()
            else None
        )
        self.snapshots.append({"label": label, "envelope": result})
        if result is not None:
            self.assertEqual(self.engine.document, result["data"])
        return result

    def integration_store_bytes(self):
        return {
            path.name: path.read_bytes()
            for path in Path(self.directory.name, ".storage").glob(f"{DOMAIN}*")
            if path.is_file()
        }

    async def request(self, actor, payload):
        self.transport_id += 1
        connection, output = self.connections[actor]
        before = len(output)
        connection.async_handle({**payload, "id": self.transport_id})
        async with asyncio.timeout(10):
            while len(output) == before:
                await asyncio.sleep(0.001)
        self.assertEqual(before + 1, len(output))
        response = output[-1]
        wire = json.loads(response) if isinstance(response, (str, bytes)) else response
        self.native_requests.append(
            dict(actor=actor, message={**payload, "id": self.transport_id}, wire=wire)
        )
        return wire

    async def send(self, value):
        self.node.stdin.write((json.dumps(value) + "\n").encode())
        await self.node.stdin.drain()

    async def command(self, action, card="one", **fields):
        self.command_id += 1
        command_id = self.command_id
        await self.send(dict(id=command_id, action=action, card=card, **fields))
        async with asyncio.timeout(20):
            while True:
                line = await self.node.stdout.readline()
                self.assertTrue(line, "Node exited before reply")
                message = json.loads(line)
                if "rpc" in message:
                    payload = message["payload"]
                    self.emitted.append({"card": message["card"], "payload": payload})
                    if self.revoke_on_save and payload["type"].endswith("/save_monitoring"):
                        self.revoke_on_save = False
                        await self.hass.auth.async_deactivate_user(self.admin)
                    wire = await self.request(self.actors[message["card"]], payload)
                    self.wires.append(wire)
                    reply = dict(rpc=message["rpc"], wire=wire)
                    if self.hold_services and payload["type"].endswith("/action_services"):
                        self.held.append(reply)
                    else:
                        await self.send(reply)
                    continue
                self.assertEqual(command_id, message["reply"])
                self.assertNotIn("error", message, message)
                self.states.append(dict(action=action, card=card, result=message["result"]))
                return message["result"]

    async def init_card(self, card="one", user=None):
        user = user or self.admin
        self.actors[card] = user.id
        return await self.command(
            "init",
            card,
            user=dict(id=user.id, is_admin=user.is_admin),
            states={"sensor.private_cached": {"state": "99", "attributes": {}}},
        )

    async def click(self, control, card="one"):
        return await self.command("click", card, control=control)

    async def select_first(self):
        await self.init_card()
        await self.click("manage-monitoring")
        await self.command("toggle", key="registry:" + self.first.id, selected=True)
        result = await self.click("save-monitoring")
        self.assertIsNone(result["scopeDraft"])
        self.assertEqual(1, result["monitoring"]["revision"])

    async def rule_fields(
        self, service="persistent_notification.create", rule_id="wire-rule", enabled=True
    ):
        return await self.command(
            "rule-fields",
            fields=dict(
                id=rule_id,
                name="Wire selected rule",
                monitored_key="registry:" + self.first.id,
                enabled=enabled,
                threshold="35",
                duration_seconds="0",
                cooldown_seconds="0",
                action_opt_in=True,
                service=service,
                target_json=json.dumps(
                    {}
                    if service == "persistent_notification.create"
                    else {"area_id": "isolated-area"}
                ),
                data_json=json.dumps({"message": "https://example.invalid/static-status"}),
            ),
        )

    async def sample(self, value):
        self.hass.states.async_set(self.first.entity_id, value)
        runtime = self.entry.runtime_data
        async with asyncio.timeout(10):
            await runtime._tick(None)
            while runtime.worker is not None or runtime.tick_running:
                await asyncio.sleep(0.001)

    async def asyncTearDown(self):
        if getattr(self, "_wire_cleaned", False):
            return
        self._wire_cleaned = True
        try:
            capture_path = os.environ.get("SELECTED_WIRE_CAPTURE")
            if capture_path and hasattr(self, "engine"):
                capture = Path(capture_path)
                capture.mkdir(parents=True, exist_ok=True)
                evidence = dict(
                    label="Synthetic DOM/local transport; isolated registered Core, not live HA",
                    core_version=version("homeassistant"),
                    node=os.environ["NODE"],
                    case=self._testMethodName,
                    emitted=getattr(self, "emitted", []),
                    native_wires=getattr(self, "wires", []),
                    native_requests=getattr(self, "native_requests", []),
                    card_states=getattr(self, "states", []),
                    service_calls=self.calls,
                    snapshots=getattr(self, "snapshots", []),
                    durable_envelope=json.loads(self.source_path.read_text(encoding="utf-8"))
                    if self.source_path.exists()
                    else None,
                )
                (capture / (self._testMethodName + ".json")).write_text(
                    json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
                )
        finally:
            try:
                node = getattr(self, "node", None)
                if node:
                    node.stdin.close()
                    try:
                        _, stderr = await asyncio.wait_for(node.communicate(), 5)
                    except TimeoutError:
                        node.kill()
                        await asyncio.wait_for(node.communicate(), 5)
                        self.fail("Node did not close within bounded cleanup")
                    self.assertEqual(0, node.returncode, stderr.decode())
                    self.assertEqual(b"", stderr)
            finally:
                try:
                    for connection, _ in getattr(self, "connections", {}).values():
                        connection.async_handle_close()
                    if getattr(self.entry, "runtime_data", None):
                        await asyncio.wait_for(async_unload_entry(self.hass, self.entry), 10)
                finally:
                    try:
                        await asyncio.wait_for(self.hass.async_stop(force=True), 10)
                    finally:
                        await asyncio.to_thread(self.directory.cleanup)

    async def test_real_unload_between_monitoring_and_inventory_fences_shipped_card(self):
        await self.select_first()
        entered, release = asyncio.Event(), asyncio.Event()
        original_unload = self.hass.config_entries.async_unload_platforms

        async def unload(entry, platforms):
            entered.set()
            await release.wait()
            return False

        self.hass.config_entries.async_unload_platforms = unload
        original_request = self.request
        task = None
        armed = True

        async def request(actor, payload):
            nonlocal task, armed
            result = await original_request(actor, payload)
            if armed and payload["type"].endswith("/monitoring"):
                self.assertTrue(result["result"]["available"])
                armed = False
                task = asyncio.create_task(async_unload_entry(self.hass, self.entry))
                await asyncio.wait_for(entered.wait(), 3)
            return result

        self.request = request
        try:
            card = await self.init_card("unloading")
            self.assertTrue(self.engine.paused)
            inventory = card["inventory"]
            self.assertTrue(inventory is None or
                            (not inventory["devices"] and not inventory["orphan_entities"]))
            response = await original_request(self.admin.id, {"type": f"{DOMAIN}/inventory"})
            self.assertEqual([], response["result"]["devices"])
            self.assertEqual([], response["result"]["orphan_entities"])
        finally:
            release.set()
            try:
                if task is not None:
                    self.assertFalse(await asyncio.wait_for(task, 3))
            finally:
                self.request = original_request
                self.hass.config_entries.async_unload_platforms = original_unload
        self.assertFalse(self.engine.paused)
        resumed = await self.init_card("resumed")
        self.assertEqual(1, resumed["inventory"]["counts"]["entities"])

    async def test_state_only_reopen_source_save_keeps_one_live_identity(self):
        await self.init_card()
        opened = await self.click("manage-monitoring")
        row = next(r for r in opened["scopeDraft"]["rows"]
                   if r["entity_id"] == "sensor.unregistered_orphan")
        await self.command("source", source="unknown")
        await self.command("toggle", key=row["key"], selected=True)
        initial = await self.click("save-monitoring")
        self.assertIsNone(initial["scopeDraft"])
        self.durable("initial-state-only-selection")
        reopened = await self.click("manage-monitoring")
        await self.command("source", source="unknown")
        await self.click("select-source")
        saved = await self.click("save-monitoring")
        self.assertIsNone(saved["scopeDraft"], saved["notice"])
        current = self.engine.document["monitoring"]["entities"]
        self.assertEqual([row["key"]], [r["key"] for r in current])
        offered = [r for r in reopened["scopeDraft"]["rows"]
                   if r["entity_id"] == row["entity_id"]]
        self.assertEqual([row["key"]], [r["key"] for r in offered])
        self.assertEqual(1, saved["inventory"]["counts"]["entities"])
        self.assertEqual(1, saved["inventory"]["counts"]["orphan_entities"])
        self.durable("reopened-state-only-selection-not-duplicated")

    async def test_teardown_without_optional_capture_env_releases_owned_resources(self):
        await self.select_first()
        with patch.dict(os.environ):
            os.environ.pop("SELECTED_WIRE_CAPTURE", None)
            await self.asyncTearDown()
        self.assertIsNotNone(self.node.returncode)
        self.assertFalse(Path(self.directory.name).exists())
        self.assertTrue(self.engine.stopped)

    async def test_capture_write_failure_still_releases_owned_resources(self):
        await self.select_first()
        with (patch.dict(os.environ, {"SELECTED_WIRE_CAPTURE": self.directory.name}),
              patch.object(Path, "write_text", side_effect=OSError("capture unavailable"))):
            with self.assertRaisesRegex(OSError, "capture unavailable"):
                await self.asyncTearDown()
        self.assertIsNotNone(self.node.returncode)
        self.assertFalse(Path(self.directory.name).exists())
        self.assertTrue(self.engine.stopped)

    async def test_catalog_state_replacement_requires_fresh_explicit_selection(self):
        await self.init_card()
        opened = await self.click("manage-monitoring")
        old = next(r for r in opened["scopeDraft"]["rows"]
                   if r["entity_id"] == "sensor.unregistered_orphan")
        await self.command("source", source="unknown")
        draft = await self.command("toggle", key=old["key"], selected=True)
        before = self.integration_store_bytes()
        self.hass.states.async_remove(old["entity_id"])
        self.hass.states.async_set(old["entity_id"], "99")
        await self.hass.async_block_till_done()
        rejected = await self.click("save-monitoring")
        self.assertEqual([], self.engine.document["monitoring"]["entities"])
        self.assertEqual(before, self.integration_store_bytes())
        self.assertEqual(draft["scopeDraft"], rejected["scopeDraft"])
        self.assertEqual("validation_error", self.wires[-1]["error"]["code"])
        await self.click("cancel-monitoring")
        fresh = await self.click("manage-monitoring")
        new = next(r for r in fresh["scopeDraft"]["rows"] if r["entity_id"] == old["entity_id"])
        self.assertNotEqual(old["key"], new["key"])
        await self.command("source", source="unknown")
        await self.command("toggle", key=new["key"], selected=True)
        saved = await self.click("save-monitoring")
        self.assertIsNone(saved["scopeDraft"])
        self.assertEqual(new["key"], self.engine.document["monitoring"]["entities"][0]["key"])
        self.durable("fresh-state-identity-selected")

    async def test_catalog_telemetry_update_does_not_invalidate_state_identity(self):
        await self.init_card()
        opened = await self.click("manage-monitoring")
        row = next(r for r in opened["scopeDraft"]["rows"]
                   if r["entity_id"] == "sensor.unregistered_orphan")
        await self.command("source", source="unknown")
        await self.command("toggle", key=row["key"], selected=True)
        self.hass.states.async_set(row["entity_id"], "42")
        await self.hass.async_block_till_done()
        saved = await self.click("save-monitoring")
        self.assertIsNone(saved["scopeDraft"])
        self.assertEqual(row["key"], self.engine.document["monitoring"]["entities"][0]["key"])
        self.durable("state-telemetry-not-replacement")

    async def test_catalog_cancel_save_reload_and_selected_only_inventory(self):
        for i in range(201):
            self.registry.async_get_or_create("sensor", "mqtt", f"wire-bulk-{i}")
        initial = await self.init_card()
        self.assertEqual([], initial["monitoring"]["entities"])
        self.assertIsNone(initial["inventory"])
        self.assertIn('id="empty-manage-monitoring"', initial["markup"])
        self.assertFalse(
            any(
                x["payload"]["type"].endswith(("/inventory", "/monitoring_catalog"))
                for x in self.emitted
            )
        )
        before = deepcopy(self.engine.document)
        disk_before = self.integration_store_bytes()
        options_before = deepcopy(self.entry.options)
        expected = None
        for cancel in (True, False):
            start = len(self.emitted)
            catalog = await self.click("manage-monitoring")
            pages = [
                x["payload"]
                for x in self.emitted[start:]
                if x["payload"]["type"].endswith("/monitoring_catalog")
            ]
            self.assertEqual(2, len(pages))
            self.assertIn("cursor", pages[1])
            self.assertTrue(catalog["scopeDraft"]["complete"])
            self.assertGreater(len(catalog["scopeDraft"]["rows"]), 200)
            await self.command("source", source="mqtt")
            bulk = await self.click("select-source")
            expected = {
                r["key"] for r in catalog["scopeDraft"]["rows"] if "mqtt" in r["source_domains"]
            }
            self.assertEqual(expected, set(bulk["scopeDraft"]["keys"]))
            await self.command("toggle", key="registry:" + self.second.id, selected=False)
            await self.command("source", source="all")
            edited = await self.command("toggle", key="registry:" + self.other.id, selected=True)
            expected.remove("registry:" + self.second.id)
            expected.add("registry:" + self.other.id)
            self.assertEqual(expected, set(edited["scopeDraft"]["keys"]))
            result = await self.click("cancel-monitoring" if cancel else "save-monitoring")
            self.assertIsNone(result["scopeDraft"])
            if cancel:
                self.assertEqual(before, self.engine.document)
                self.assertEqual(disk_before, self.integration_store_bytes())
                self.assertFalse(
                    any(x["payload"]["type"].endswith("/save_monitoring") for x in self.emitted)
                )
        self.assertEqual(options_before, self.entry.options)
        self.assertEqual([], self.calls)
        saved_payloads = [
            x["payload"] for x in self.emitted if x["payload"]["type"].endswith("/save_monitoring")
        ]
        self.assertEqual(1, len(saved_payloads))
        self.assertEqual(
            {"type", "expected_revision", "entity_keys", "catalog_id"}, set(saved_payloads[0])
        )
        self.assertEqual(0, saved_payloads[0]["expected_revision"])
        self.assertEqual(expected, set(saved_payloads[0]["entity_keys"]))
        persisted = self.durable("scope-save")
        self.assertEqual(2, persisted["data"]["schema_version"])
        self.assertEqual(expected, {r["key"] for r in persisted["data"]["monitoring"]["entities"]})
        await self.command("disconnect")
        self.assertTrue(await async_unload_entry(self.hass, self.entry))
        self.assertTrue(await async_setup_entry(self.hass, self.entry))
        self.engine = self.entry.runtime_data.engine
        new = self.registry.async_get_or_create("sensor", "mqtt", "new-after-save")
        reopened = await self.init_card("fresh")
        self.assertEqual(expected, {r["key"] for r in reopened["monitoring"]["entities"]})
        self.assertNotIn("registry:" + new.id, expected)
        inventory = reopened["inventory"]
        ids = {r["entity_id"] for r in inventory["orphan_entities"]}
        ids.update(r["entity_id"] for d in inventory["devices"] for r in d["entities"])
        selected_ids = {r["entity_id"] for r in reopened["monitoring"]["entities"]}
        self.assertEqual(selected_ids, ids)
        self.assertNotIn(self.sibling.entity_id, ids)
        self.assertNotIn("sensor.unregistered_orphan", ids)
        self.assertNotIn(new.entity_id, ids)
        reopened_catalog = await self.click("manage-monitoring", "fresh")
        self.assertEqual(expected, set(reopened_catalog["scopeDraft"]["keys"]))
        self.durable("after-runtime-reload")

    async def test_editor_real_validation_dispatch_reopen_and_scope_removal(self):
        await self.select_first()
        before = self.source_path.read_bytes()
        initial_rule = await self.click("new-rule")
        self.assertEqual("persistent_notification.create", initial_rule["ruleDraft"]["service"])
        self.assertFalse(initial_rule["ruleDraft"]["action_opt_in"])
        draft = await self.rule_fields()
        self.assertEqual("persistent_notification.create", draft["ruleDraft"]["service"])
        await self.click("cancel-rule")
        self.assertEqual(before, self.source_path.read_bytes())
        self.assertEqual([], self.calls)
        await self.click("new-rule")
        await self.rule_fields()
        saved = await self.command("submit-rule")
        self.assertIsNone(saved["ruleDraft"], saved["notice"])
        self.assertEqual([], self.calls)
        self.assertEqual(self.admin.id, self.engine.document["action_owners"]["wire-rule"])
        for service in ("script.wire_selected", "notify.wire_selected"):
            await self.command("edit-rule", index=0)
            await self.rule_fields(service)
            saved = await self.command("submit-rule")
            self.assertIsNone(saved["ruleDraft"], saved["notice"])
            self.assertEqual([], self.calls)
        self.assertTrue(
            any(x["payload"]["type"].endswith("/action_services") for x in self.emitted)
        )
        validations = [
            x["payload"] for x in self.emitted if x["payload"]["type"].endswith("/validate_action")
        ]
        self.assertEqual(3, len(validations))
        for item in self.emitted:
            if item["payload"]["type"].endswith("/save_rule"):
                self.assertEqual({"type", "expected_revision", "rule"}, set(item["payload"]))
                self.assertNotIn("action_owners", item["payload"]["rule"])
                self.assertNotIn(self.admin.id, json.dumps(item["payload"]))
        self.durable("custom-action-save")
        fresh = await self.init_card("fresh")
        reopened = await self.command("edit-rule", "fresh", index=0)
        action = self.engine.document["rules"][0]["action"]
        self.assertEqual(action["service"], reopened["ruleDraft"]["service"])
        self.assertEqual(action["target"], json.loads(reopened["ruleDraft"]["target_json"]))
        self.assertEqual(action["data"], json.loads(reopened["ruleDraft"]["data_json"]))
        self.assertNotIn("action_owners", fresh["alerting"])
        await self.sample("99")
        self.assertEqual(1, len(self.calls))
        self.assertEqual(
            dict(
                domain="notify",
                service="wire_selected",
                data={
                    "message": "https://example.invalid/static-status",
                    "area_id": "isolated-area",
                },
                user_id=self.admin.id,
                return_response=True,
            ),
            self.calls[0],
        )
        self.assertEqual("succeeded", self.engine.document["alerts"][-1]["action_status"])
        self.assertEqual(
            "registry:" + self.first.id, self.engine.document["rules"][0]["monitored_key"]
        )
        history = deepcopy(self.engine.document["alerts"])
        await self.click("manage-monitoring", "fresh")
        await self.command("toggle", "fresh", key="registry:" + self.first.id, selected=False)
        await self.click("save-monitoring", "fresh")
        await self.sample("0")
        await self.sample("99")
        self.assertEqual(1, len(self.calls))
        self.assertEqual(
            history,
            self.engine.document["alerts"],
            "Removal suspends old rules; no false recovery/history deletion",
        )
        self.durable("removed-scope-retains-history")

    async def test_two_shipped_scope_drafts_real_shared_cas(self):
        await self.init_card("a")
        await self.init_card("b")
        await self.click("manage-monitoring", "a")
        await self.click("manage-monitoring", "b")
        await self.command("toggle", "a", key="registry:" + self.first.id, selected=True)
        await self.command("source", "b", source="all")
        original = await self.command("toggle", "b", key="registry:" + self.other.id, selected=True)
        await self.click("save-monitoring", "a")
        disk = self.source_path.read_bytes()
        conflict = await self.click("save-monitoring", "b")
        self.assertEqual(original["scopeDraft"], conflict["scopeDraft"])
        self.assertEqual(0, conflict["scopeDraft"]["revision"])
        self.assertIn("衝突", conflict["markup"])
        self.assertEqual(disk, self.source_path.read_bytes())
        writes = [
            x["payload"] for x in self.emitted if x["payload"]["type"].endswith("/save_monitoring")
        ]
        self.assertEqual([0, 0], [p["expected_revision"] for p in writes])
        self.assertEqual(
            "conflict", [w["error"]["code"] for w in self.wires if not w["success"]][-1]
        )
        self.assertEqual([], self.calls)
        self.durable("cas-only-a-persisted")

    async def test_native_revocation_denial_purges_and_late_metadata_cannot_restore(self):
        await self.select_first()
        viewer = await self.init_card("viewer", self.viewer)
        self.assertFalse(viewer["privileged"])
        self.assertNotIn('id="manage-monitoring"', viewer["markup"])
        before_denial = self.integration_store_bytes()
        denied = await self.request(
            self.viewer.id,
            {"type": f"{DOMAIN}/save_monitoring", "expected_revision": 1, "entity_keys": []},
        )
        self.assertEqual("unauthorized", denied["error"]["code"])
        self.assertEqual(before_denial, self.integration_store_bytes())
        self.hold_services = True
        await self.command("start-new")
        # Opening catalog and saving uses stale frontend admin flags, but real AuthManager dispatch.
        # The service discovery read remains a genuine late native result.
        self.assertEqual(1, len(self.held))
        self.hold_services = False
        # A pending service read must not block the catalog command's settlement.
        for reply in self.held:
            # Release only after denial below, via independent command with no global settle.
            self.assertTrue(reply["wire"]["success"])
        before = self.source_path.read_bytes()
        # Start catalog while metadata is held; Node's bounded settle is intentionally bypassed
        # only by the explicit start-open action, not by manufacturing any backend response.
        await self.command("start-open")
        self.revoke_on_save = True
        result = await self.command("start-save")
        self.assertFalse(result["privileged"])
        self.assertIsNone(result["scopeDraft"])
        self.assertIsNone(result["ruleDraft"])
        self.assertEqual(before, self.source_path.read_bytes())
        self.assertEqual(before_denial, self.integration_store_bytes())
        self.assertEqual([], self.calls)
        for reply in self.held:
            await self.send(reply)
        self.held.clear()
        late = await self.command("state")
        self.assertIsNone(late["services"])
        self.assertIsNone(late["ruleDraft"])
        self.assertFalse(late["privileged"])
        self.assertEqual(
            "unauthorized", [w["error"]["code"] for w in self.wires if not w["success"]][-1]
        )
        self.durable("native-revocation-no-write")
