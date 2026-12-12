"""Isolated pinned Core evidence, never a connection to a live installation."""

import asyncio
import json
import logging
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.auth import auth_manager_from_config
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.core import Context, HomeAssistant
from test_runtime import rule

from custom_components.uninus_device_monitor import async_setup_entry, async_unload_entry
from custom_components.uninus_device_monitor.const import DOMAIN


class OperationsCoreTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory(
            prefix="operations-core-",
            dir=os.environ.get("TMPDIR") or str(Path(__file__).resolve().parents[3]),
        )
        self.hass = HomeAssistant(self.directory.name)
        self.hass.config_entries = SimpleNamespace(
            async_forward_entry_setups=AsyncMock(),
            async_unload_platforms=AsyncMock(return_value=True),
            async_entries=lambda domain: [self.entry],
            # During async_unload_entry the unloading entry is UNLOAD_IN_PROGRESS,
            # so real core excludes it from loaded entries; default mock reflects
            # the sole-entry unload case. Tests override as needed.
            async_loaded_entries=lambda domain: [],
        )
        self.entry = SimpleNamespace(
            entry_id="test-entry", async_on_unload=lambda callback: None
        )
        self.connections = []

    async def asyncTearDown(self):
        for connection in self.connections:
            connection.async_handle_close()
        runtime = getattr(self.entry, "runtime_data", None)
        if runtime is not None:
            await runtime.async_shutdown()
        await self.hass.async_block_till_done()
        await self.hass.async_stop(force=True)
        await asyncio.to_thread(self.directory.cleanup)

    async def setup_runtime(self):
        self.assertTrue(await async_setup_entry(self.hass, self.entry))
        return self.hass.data[DOMAIN].get("operations_engine")

    async def setup_boundary(self):
        from homeassistant.helpers import device_registry

        from custom_components.uninus_device_monitor import async_setup

        device_registry.async_setup(self.hass)
        self.hass.auth = await auth_manager_from_config(self.hass, [], [])
        self.admin = await self.hass.auth.async_create_user(
            "Isolated owner", group_ids=[GROUP_ID_ADMIN]
        )
        self.hass.http = SimpleNamespace(async_register_static_paths=AsyncMock())
        await async_setup(self.hass, {})

    async def active_alert(self):
        runtime = self.entry.runtime_data
        from scope_fixtures import seed_scope

        owner = await seed_scope(self.hass, runtime.engine)
        if not hasattr(self, "admin"):
            self.admin = owner
        await runtime.async_save_rule(rule(action=None), 0, owner_id=self.admin.id)
        self.hass.states.async_set("sensor.framework_temperature", "36")
        await self.hass.async_block_till_done()
        return runtime.engine.snapshot()["alerts"][0]["id"]

    async def acknowledge(self, data, *, user_id=None, return_response=True):
        return await self.hass.services.async_call(
            DOMAIN,
            "acknowledge_alert",
            data,
            blocking=True,
            context=Context(user_id=user_id),
            return_response=return_response,
        )

    async def test_native_authorized_service_persists_trusted_actor_and_leaves_source_unchanged(
        self,
    ):
        await self.setup_boundary()
        self.assertTrue(
            self.hass.services.has_service(DOMAIN, "acknowledge_alert"),
            "Native response-only service is required",
        )
        operations = await self.setup_runtime()
        alert_id = await self.active_alert()
        before = self.entry.runtime_data.engine.snapshot()
        result = await self.acknowledge(
            {"alert_id": alert_id, "expected_revision": 0, "request_id": "a" * 32},
            user_id=self.admin.id,
        )
        self.assertEqual({"operation", "snapshot", "replayed"}, set(result))
        self.assertEqual(self.admin.id, result["operation"]["actor_user_id"])
        self.assertEqual("acknowledged", result["snapshot"]["alerts"][0]["status"])
        self.assertFalse(result["replayed"])
        self.assertEqual(before, self.entry.runtime_data.engine.snapshot())
        envelope = json.loads(Path(operations.store.store.path).read_text(encoding="utf-8"))
        self.assertEqual(self.admin.id, envelope["data"]["audit"][0]["actor_user_id"])
        from custom_components.uninus_device_monitor.operations_ha import (
            async_create_operations_engine,
        )

        reloaded = await async_create_operations_engine(self.hass, operations.source)
        self.assertEqual(result["snapshot"], await reloaded.async_snapshot())

    async def test_service_denies_nonoperators_before_any_target_lookup(self):
        from homeassistant.exceptions import Unauthorized

        await self.setup_boundary()
        operations = await self.setup_runtime()
        viewer = await self.hass.auth.async_create_user("Isolated viewer")
        inactive = await self.hass.auth.async_create_user(
            "Isolated disabled admin", group_ids=[GROUP_ID_ADMIN]
        )
        await self.hass.auth.async_deactivate_user(inactive)
        before = operations.document.copy()

        class NoLookup(dict):
            def get(self, *args):
                raise AssertionError("Unauthorized operator reached runtime lookup")

            def __getitem__(self, key):
                raise AssertionError("Unauthorized operator reached runtime lookup")

        data = {"alert_id": "a" * 32, "expected_revision": 0, "request_id": "b" * 32}
        with patch.object(self.hass, "data", NoLookup()):
            for user_id in (None, "f" * 32, viewer.id, inactive.id):
                with self.subTest(user_id=user_id), self.assertRaises(Unauthorized):
                    await self.acknowledge(data, user_id=user_id)
        self.assertEqual(before, operations.document)
        self.assertFalse(Path(operations.store.store.path).exists())

    async def test_real_system_users_are_denied_before_runtime_lookup_without_ledger_changes(self):
        from copy import deepcopy

        from homeassistant.exceptions import Unauthorized

        await self.setup_boundary()
        operations = await self.setup_runtime()
        alert_id = await self.active_alert()
        system_admin = await self.hass.auth.async_create_system_user(
            "Isolated system administrator", group_ids=[GROUP_ID_ADMIN]
        )
        system_viewer = await self.hass.auth.async_create_system_user("Isolated system viewer")
        self.assertFalse(self.admin.system_generated)
        self.assertTrue(self.admin.is_admin)
        self.assertTrue(system_admin.system_generated)
        self.assertTrue(system_admin.is_active)
        self.assertTrue(system_admin.is_admin)
        self.assertTrue(system_viewer.system_generated)
        self.assertTrue(system_viewer.is_active)
        self.assertFalse(system_viewer.is_admin)
        before = deepcopy(operations.document)
        self.assertEqual(0, before["revision"])
        self.assertEqual([], before["audit"])
        await operations.store.async_save(before)
        ledger_path = Path(operations.store.store.path)
        ledger_bytes = ledger_path.read_bytes()
        source = self.entry.runtime_data.engine
        source_before = deepcopy(source.document)
        source_snapshot = source.snapshot()
        source_path = Path(self.directory.name, ".storage", f"{DOMAIN}.alerting")
        source_bytes = source_path.read_bytes()
        lookups = []

        class NoLookup(dict):
            def get(self, *args):
                lookups.append(args)
                raise AssertionError("System identity reached runtime lookup")

            def __getitem__(self, key):
                lookups.append(key)
                raise AssertionError("System identity reached runtime lookup")

        data = {"alert_id": alert_id, "expected_revision": 0, "request_id": "9" * 32}
        for user in (system_admin, system_viewer):
            with self.subTest(user=user.name, boundary="actual ledger"):
                with self.assertRaises(Unauthorized) as caught:
                    await self.acknowledge(data, user_id=user.id)
                self.assertEqual("Unauthorized", str(caught.exception))
                self.assertEqual(user.id, caught.exception.context.user_id)
            with self.subTest(user=user.name, boundary="no runtime lookup"):
                with patch.object(self.hass, "data", NoLookup()):
                    with self.assertRaises(Unauthorized):
                        await self.acknowledge(data, user_id=user.id)
        self.assertEqual(source_before, source.document)
        self.assertEqual(source_snapshot, source.snapshot())
        self.assertEqual(source_bytes, source_path.read_bytes())
        with self.subTest(invariant="ledger document, revision and audit unchanged"):
            self.assertEqual(before, operations.document)
        with self.subTest(invariant="persisted ledger unchanged"):
            self.assertEqual(ledger_bytes, ledger_path.read_bytes())
        self.assertEqual([], lookups)

    async def test_native_errors_are_translated_sanitized_exceptions(self):
        from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

        from custom_components.uninus_device_monitor.alerting import (
            ConflictError,
            StorageError,
            ValidationError,
        )

        await self.setup_boundary()
        operations = await self.setup_runtime()
        data = {"alert_id": "a" * 32, "expected_revision": 0, "request_id": "b" * 32}
        for error, key, native in (
            (ConflictError("private conflict"), "operation_conflict", ServiceValidationError),
            (ValidationError("private invalid"), "operation_invalid", ServiceValidationError),
            (StorageError("private path"), "operation_unavailable", ServiceValidationError),
            (RuntimeError("private token"), "operation_failed", HomeAssistantError),
        ):
            with (
                self.subTest(key=key),
                patch.object(operations, "async_acknowledge", side_effect=error),
            ):
                with self.assertRaises(native) as caught:
                    await self.acknowledge(data, user_id=self.admin.id)
                self.assertEqual(DOMAIN, caught.exception.translation_domain)
                self.assertEqual(key, caught.exception.translation_key)
                self.assertNotIn("private", str(caught.exception))
        self.hass.data[DOMAIN].pop("operations_engine")
        with self.assertRaises(ServiceValidationError) as caught:
            await self.acknowledge(data, user_id=self.admin.id)
        self.assertEqual("operation_unavailable", caught.exception.translation_key)

    def connect(self, user):
        output = []
        connection = ActiveConnection(
            logging.getLogger(__name__), self.hass, output.append, user, None, "127.0.0.1"
        )
        self.connections.append(connection)
        return connection, output

    async def request(self, connection, output, msg):
        before = len(output)
        connection.async_handle(msg)
        await self.hass.async_block_till_done(wait_background_tasks=True)
        self.assertEqual(before + 1, len(output))
        response = output[-1]
        return json.loads(response) if isinstance(response, (bytes, str)) else response

    async def test_registered_read_feed_admin_permission_and_exact_absence(self):
        await self.setup_boundary()
        admin, output = self.connect(self.admin)
        absent = await self.request(admin, output, {"id": 1, "type": f"{DOMAIN}/operations"})
        self.assertTrue(absent["success"], absent)
        self.assertEqual(
            {
                "schema_version": 1,
                "revision": 0,
                "source_revision": 0,
                "available": False,
                "error": "not_loaded",
                "alerts": [],
                "audit": [],
            },
            absent["result"],
        )
        operations = await self.setup_runtime()
        loaded = await self.request(admin, output, {"id": 2, "type": f"{DOMAIN}/operations"})
        self.assertEqual(await operations.async_snapshot(), loaded["result"])
        no_bypass = await self.request(
            admin,
            output,
            {
                "id": 3,
                "type": f"{DOMAIN}/acknowledge_alert",
                "actor_user_id": self.admin.id,
            },
        )
        self.assertEqual("unknown_command", no_bypass["error"]["code"])
        self.assertEqual(0, operations.document["revision"])
        with patch.object(operations, "async_snapshot", side_effect=RuntimeError("private path")):
            failed = await self.request(admin, output, {"id": 4, "type": f"{DOMAIN}/operations"})
        self.assertEqual("internal_error", failed["error"]["code"])
        self.assertNotIn("private", str(failed))
        viewer = await self.hass.auth.async_create_user("Feed viewer")
        connection, output = self.connect(viewer)

        class NoLookup(dict):
            def get(self, *args):
                raise AssertionError("Denied feed reached runtime lookup")

        with patch.dict(self.hass.data, {DOMAIN: NoLookup()}):
            denied = await self.request(
                connection, output, {"id": 1, "type": f"{DOMAIN}/operations"}
            )
        self.assertEqual({"id", "type", "success", "error"}, set(denied))
        self.assertEqual("unauthorized", denied["error"]["code"])
        self.assertNotIn("result", denied)

    async def test_successful_unload_removes_matching_pointers_and_stops_old_engine(self):
        operations = await self.setup_runtime()
        runtime = self.entry.runtime_data
        self.assertTrue(await async_unload_entry(self.hass, self.entry))
        self.assertNotIn("operations_engine", self.hass.data[DOMAIN])
        self.assertNotIn("alerting_runtime", self.hass.data[DOMAIN])
        self.assertIsNone(self.entry.runtime_data)
        self.assertTrue(runtime.engine.stopped)
        self.assertFalse((await operations.async_snapshot())["available"])
        runtime.stop()
        await runtime.async_shutdown()
        self.assertFalse(runtime.unsubscribers)

    async def test_setup_forward_failure_cleans_owned_pointers_and_subscriptions(self):
        captured = []

        async def failed(entry, platforms):
            captured.append((entry.runtime_data, self.hass.data[DOMAIN]["operations_engine"]))
            raise RuntimeError("isolated platform failure")

        self.hass.config_entries.async_forward_entry_setups.side_effect = failed
        with self.assertRaisesRegex(RuntimeError, "isolated platform failure"):
            await async_setup_entry(self.hass, self.entry)
        runtime, operations = captured[0]
        self.assertNotIn("operations_engine", self.hass.data[DOMAIN])
        self.assertNotIn("alerting_runtime", self.hass.data[DOMAIN])
        self.assertIsNone(self.entry.runtime_data)
        self.assertTrue(runtime.engine.stopped)
        self.assertFalse(runtime.unsubscribers)
        self.assertFalse((await operations.async_snapshot())["available"])

    async def test_pause_during_save_is_unavailable_response_without_rollback_or_repeat(self):
        from homeassistant.exceptions import ServiceValidationError

        await self.setup_boundary()
        operations = await self.setup_runtime()
        alert_id = await self.active_alert()
        data = {"alert_id": alert_id, "expected_revision": 0, "request_id": "c" * 32}
        entered, release = asyncio.Event(), asyncio.Event()
        save = operations.store.async_save

        async def blocked(document):
            entered.set()
            await release.wait()
            await save(document)

        with patch.object(operations.store, "async_save", side_effect=blocked) as writes:
            task = asyncio.create_task(self.acknowledge(data, user_id=self.admin.id))
            await asyncio.wait_for(entered.wait(), 5)
            self.entry.runtime_data.pause()
            release.set()
            with self.assertRaises(ServiceValidationError) as caught:
                await task
            self.assertEqual("operation_unavailable", caught.exception.translation_key)
            self.assertEqual(1, operations.document["revision"])
            self.entry.runtime_data.resume()
            retry = await self.acknowledge(data, user_id=self.admin.id)
            self.assertTrue(retry["replayed"])
            self.assertTrue(retry["snapshot"]["available"])
            self.assertEqual(1, writes.call_count)

    async def test_native_call_service_wire_contract(self):
        from homeassistant.components import websocket_api
        from homeassistant.components.websocket_api.commands import handle_call_service

        from custom_components.uninus_device_monitor.alerting import StorageError

        await self.setup_boundary()
        operations = await self.setup_runtime()
        alert_id = await self.active_alert()
        websocket_api.async_register_command(self.hass, handle_call_service)
        connection, output = self.connect(self.admin)
        request_id = 0
        data = {"alert_id": alert_id, "expected_revision": 0, "request_id": "d" * 32}

        async def call(fields=None, **overrides):
            nonlocal request_id
            request_id += 1
            return await self.request(
                connection,
                output,
                {
                    "id": request_id,
                    "type": "call_service",
                    "domain": DOMAIN,
                    "service": "acknowledge_alert",
                    "service_data": data if fields is None else fields,
                    "return_response": True,
                    **overrides,
                },
            )

        wire = {}
        success = await call()
        self.assertTrue(success["success"], success)
        self.assertEqual({"context", "response"}, set(success["result"]))
        self.assertEqual({"operation", "snapshot", "replayed"}, set(success["result"]["response"]))
        wire["success"] = {
            "top_fields": sorted(success),
            "result_fields": sorted(success["result"]),
            "response_fields": sorted(success["result"]["response"]),
        }
        retry = await call()
        self.assertTrue(retry["result"]["response"]["replayed"])
        cases = (
            (
                "conflict",
                {**data, "request_id": "e" * 32},
                "service_validation_error",
                "operation_conflict",
            ),
            (
                "invalid",
                {**data, "expected_revision": True},
                "service_validation_error",
                "operation_invalid",
            ),
            ("spoof", {**data, "actor_user_id": self.admin.id}, "invalid_format", None),
            ("spoof_context", {**data, "context": {}}, "invalid_format", None),
        )
        for name, fields, code, translation_key in cases:
            response = await call(fields)
            self.assertFalse(response["success"], response)
            self.assertEqual(code, response["error"]["code"])
            self.assertEqual(translation_key, response["error"].get("translation_key"))
            self.assertNotIn("result", response)
            wire[name] = response["error"]
        required = await call(return_response=False)
        self.assertFalse(required["success"])
        wire["response_required"] = required["error"]
        with patch.object(
            operations, "async_acknowledge", side_effect=StorageError("private disk path")
        ):
            unavailable = await call()
        self.assertEqual("operation_unavailable", unavailable["error"]["translation_key"])
        self.assertNotIn("private", str(unavailable))
        wire["unavailable"] = unavailable["error"]
        with patch.object(
            operations, "async_acknowledge", side_effect=RuntimeError("private token")
        ):
            failed = await call()
        self.assertEqual("home_assistant_error", failed["error"]["code"])
        self.assertEqual("operation_failed", failed["error"]["translation_key"])
        wire["failed"] = failed["error"]
        viewer = await self.hass.auth.async_create_user("Native service viewer")
        connection, output = self.connect(viewer)
        request_id = 0
        denied = await call()
        self.assertFalse(denied["success"])
        self.assertEqual("home_assistant_error", denied["error"]["code"])
        self.assertEqual("Unauthorized", denied["error"]["message"])
        wire["unauthorized"] = denied["error"]
        print("NATIVE_WIRE_CONTRACT=" + json.dumps(wire, sort_keys=True))

    async def test_auth_lookup_failure_is_sanitized_without_target_lookup(self):
        from homeassistant.exceptions import HomeAssistantError

        await self.setup_boundary()
        with patch.object(
            self.hass.auth, "async_get_user", side_effect=RuntimeError("private auth token")
        ):
            try:
                await self.acknowledge(
                    {"alert_id": "a" * 32, "expected_revision": 0, "request_id": "b" * 32},
                    user_id=self.admin.id,
                )
            except Exception as error:
                self.assertIsInstance(error, HomeAssistantError)
                self.assertEqual("operation_failed", error.translation_key)
                self.assertNotIn("private", str(error))
            else:
                self.fail("Auth failure must fail closed")

    async def test_operations_metadata_structures_match_native_service_and_all_locales(self):
        import yaml

        root = Path(__file__).resolve().parents[2] / "custom_components" / DOMAIN
        metadata = yaml.safe_load((root / "services.yaml").read_text(encoding="utf-8"))
        self.assertIn("acknowledge_alert", metadata)
        service = metadata["acknowledge_alert"]
        fields = {"alert_id", "expected_revision", "request_id"}
        self.assertEqual(fields, set(service["fields"]))
        self.assertTrue(all(field["required"] is True for field in service["fields"].values()))
        self.assertEqual({"text"}, set(service["fields"]["alert_id"]["selector"]))
        self.assertEqual({"text"}, set(service["fields"]["request_id"]["selector"]))
        self.assertEqual({"number"}, set(service["fields"]["expected_revision"]["selector"]))
        expected = {
            "operation_conflict",
            "operation_invalid",
            "operation_unavailable",
            "operation_failed",
        }
        paths = [root / "strings.json", *sorted((root / "translations").glob("*.json"))]
        self.assertEqual(3, len(paths))
        for path in paths:
            with self.subTest(locale=path.name):
                locale = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(expected, set(locale["exceptions"]))
                for exception in locale["exceptions"].values():
                    self.assertEqual({"message"}, set(exception))
                    self.assertTrue(exception["message"])
                translated = locale["services"]["acknowledge_alert"]
                self.assertEqual({"name", "description", "fields"}, set(translated))
                self.assertEqual(fields, set(translated["fields"]))
                for field in translated["fields"].values():
                    self.assertEqual({"name", "description"}, set(field))
                    self.assertTrue(all(field.values()))
        self.assertEqual(
            json.loads((root / "strings.json").read_text(encoding="utf-8")),
            json.loads((root / "translations/en.json").read_text(encoding="utf-8")),
        )

    async def test_operations_corrupt_json_is_fail_closed_across_two_setups_without_m4_reset(self):
        await self.setup_runtime()
        await self.active_alert()
        source_path = Path(self.directory.name, ".storage", f"{DOMAIN}.alerting")
        source_bytes = source_path.read_bytes()
        source_document = json.loads(source_bytes)["data"]
        self.assertTrue(await async_unload_entry(self.hass, self.entry))
        path = Path(self.directory.name, ".storage", f"{DOMAIN}.operations")
        path.write_text("{bad json", encoding="utf-8")
        # Pin only Store's corruption-postfix clock: ISO ':' is illegal in Windows
        # filenames. Core still performs the real rename and creates its repair issue.
        safe_clock = SimpleNamespace(
            utcnow=lambda: SimpleNamespace(isoformat=lambda: "2026-10-18T00-00-00Z")
        )
        with patch("homeassistant.helpers.storage.dt_util", safe_clock):
            with self.assertLogs("homeassistant", level="ERROR"):
                for _ in range(2):
                    operations = await self.setup_runtime()
                    self.assertFalse((await operations.async_snapshot())["available"])
                    self.assertTrue(self.entry.runtime_data.engine.snapshot()["available"])
                    self.assertEqual(source_document, self.entry.runtime_data.engine.document)
                    self.assertEqual(source_bytes, source_path.read_bytes())
                    self.assertTrue(await async_unload_entry(self.hass, self.entry))
        self.assertTrue(list(path.parent.glob(path.name + ".corrupt.*")))
        self.assertFalse(path.exists())

    async def test_actual_store_rejects_unsupported_envelopes_none_and_invalid_ledger(self):
        from custom_components.uninus_device_monitor.operations_ha import (
            async_create_operations_engine,
        )

        operations = await self.setup_runtime()
        path = Path(operations.store.store.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        valid = {
            "version": 1,
            "minor_version": 1,
            "key": f"{DOMAIN}.operations",
            "data": operations.document,
        }
        for envelope in (
            {**valid, "version": 2},
            {**valid, "minor_version": 2},
            {**valid, "key": f"{DOMAIN}.alerting"},
            {**valid, "version": True},
            {**valid, "data": None},
            {**valid, "data": {}},
            {**valid, "data": {**operations.document, "revision": True}},
            {key: value for key, value in valid.items() if key != "data"},
        ):
            with self.subTest(envelope=envelope):
                path.write_text(json.dumps(envelope), encoding="utf-8")
                candidate = await async_create_operations_engine(self.hass, operations.source)
                self.assertFalse((await candidate.async_snapshot())["available"])
                self.assertTrue(operations.source.snapshot()["available"])
                self.assertEqual(envelope, json.loads(path.read_text(encoding="utf-8")))
        path.write_bytes(b" " * (2 * 1024 * 1024 + 1))
        candidate = await async_create_operations_engine(self.hass, operations.source)
        self.assertFalse((await candidate.async_snapshot())["available"])

    async def test_actual_filesystem_write_failure_is_not_a_successful_ack(self):
        from homeassistant.exceptions import ServiceValidationError

        await self.setup_boundary()
        operations = await self.setup_runtime()
        alert_id = await self.active_alert()
        before = operations.source.snapshot()
        path = Path(operations.store.store.path)
        # A directory at the atomic replacement destination forces a real OS error.
        path.mkdir(parents=True)
        with self.assertLogs("homeassistant.helpers.storage", level="ERROR") as logs:
            with self.assertRaises(ServiceValidationError) as caught:
                await self.acknowledge(
                    {"alert_id": alert_id, "expected_revision": 0, "request_id": "f" * 32},
                    user_id=self.admin.id,
                )
        self.assertEqual("operation_unavailable", caught.exception.translation_key)
        self.assertEqual(0, operations.document["revision"])
        self.assertFalse(operations.available)
        self.assertEqual(before, operations.source.snapshot())
        self.assertTrue(path.is_dir())
        self.assertTrue(any("Error writing config" in line for line in logs.output))
        print(
            "FILESYSTEM_WRITE_FAILURE_PROBE=real atomic destination directory; "
            "Core logged write failure; revision=0; source unchanged"
        )

    async def test_core_swallowed_write_error_is_detected_by_disk_readback(self):
        from homeassistant.exceptions import ServiceValidationError
        from homeassistant.util.file import WriteError

        await self.setup_boundary()
        operations = await self.setup_runtime()
        alert_id = await self.active_alert()
        with patch.object(
            operations.store.store, "_async_write_data", side_effect=WriteError("isolated failure")
        ):
            with self.assertLogs("homeassistant.helpers.storage", level="ERROR"):
                with self.assertRaises(ServiceValidationError) as caught:
                    await self.acknowledge(
                        {"alert_id": alert_id, "expected_revision": 0, "request_id": "a" * 32},
                        user_id=self.admin.id,
                    )
        self.assertEqual("operation_unavailable", caught.exception.translation_key)
        self.assertFalse(Path(operations.store.store.path).exists())
        self.assertEqual(0, operations.document["revision"])

    async def test_deferred_shutdown_store_return_does_not_authorize_ack(self):
        from homeassistant.core import CoreState
        from homeassistant.exceptions import ServiceValidationError

        await self.setup_boundary()
        operations = await self.setup_runtime()
        alert_id = await self.active_alert()
        self.hass.state = CoreState.stopping
        try:
            with self.assertRaises(ServiceValidationError) as caught:
                await self.acknowledge(
                    {"alert_id": alert_id, "expected_revision": 0, "request_id": "a" * 32},
                    user_id=self.admin.id,
                )
            self.assertEqual("operation_unavailable", caught.exception.translation_key)
            self.assertEqual(0, operations.document["revision"])
            self.assertFalse(Path(operations.store.store.path).exists())
        finally:
            self.hass.state = CoreState.not_running
            # Complete Core's pending write before normal test teardown.
            await operations.store.store._async_handle_write_data()

    async def test_native_cas_race_and_exact_retry_write_once(self):
        from homeassistant.exceptions import ServiceValidationError

        await self.setup_boundary()
        operations = await self.setup_runtime()
        alert_id = await self.active_alert()
        data = {"alert_id": alert_id, "expected_revision": 0, "request_id": "a" * 32}
        other = {**data, "request_id": "b" * 32}
        save = operations.store.async_save
        with patch.object(operations.store, "async_save", wraps=save) as writes:
            results = await asyncio.gather(
                self.acknowledge(data, user_id=self.admin.id),
                self.acknowledge(other, user_id=self.admin.id),
                return_exceptions=True,
            )
            success = next(result for result in results if isinstance(result, dict))
            error = next(result for result in results if isinstance(result, Exception))
            self.assertIsInstance(error, ServiceValidationError)
            self.assertEqual("operation_conflict", error.translation_key)
            retry_data = data if success["operation"]["request_id"] == data["request_id"] else other
            retry = await self.acknowledge(retry_data, user_id=self.admin.id)
            self.assertTrue(retry["replayed"])
            self.assertEqual(success["operation"], retry["operation"])
            self.assertEqual(1, writes.call_count)
            self.assertEqual(1, len(operations.document["audit"]))

    async def test_failed_platform_unload_resumes_same_operations_and_source(self):
        operations = await self.setup_runtime()
        runtime = self.entry.runtime_data
        for failure in (False, RuntimeError("isolated unload failure")):

            async def failed(entry, platforms, failure=failure):
                self.assertTrue(runtime.engine.paused)
                self.assertFalse((await operations.async_snapshot())["available"])
                if isinstance(failure, Exception):
                    raise failure
                return failure

            self.hass.config_entries.async_unload_platforms.side_effect = failed
            if isinstance(failure, Exception):
                with self.assertRaises(RuntimeError):
                    await async_unload_entry(self.hass, self.entry)
            else:
                self.assertFalse(await async_unload_entry(self.hass, self.entry))
            self.assertIs(operations, self.hass.data[DOMAIN]["operations_engine"])
            self.assertIs(runtime, self.entry.runtime_data)
            self.assertFalse(runtime.engine.paused)
            self.assertTrue((await operations.async_snapshot())["available"])
            self.assertEqual(3, len(runtime.unsubscribers))

    async def test_unload_refusal_drains_inflight_ack_then_resumes_same_engine(self):
        from homeassistant.exceptions import ServiceValidationError

        await self.setup_boundary()
        operations = await self.setup_runtime()
        runtime = self.entry.runtime_data
        alert_id = await self.active_alert()
        entered, release = asyncio.Event(), asyncio.Event()
        save = operations.store.async_save
        data = {"alert_id": alert_id, "expected_revision": 0, "request_id": "a" * 32}

        async def blocked(document):
            entered.set()
            await release.wait()
            await save(document)

        self.hass.config_entries.async_unload_platforms.return_value = False
        with patch.object(operations.store, "async_save", side_effect=blocked) as writes:
            task = asyncio.create_task(self.acknowledge(data, user_id=self.admin.id))
            await asyncio.wait_for(entered.wait(), 5)
            unloading = asyncio.create_task(async_unload_entry(self.hass, self.entry))
            await asyncio.sleep(0)
            self.assertTrue(runtime.engine.paused)
            self.assertFalse(unloading.done(), "Unload must drain the source-first operation lock")
            self.hass.config_entries.async_unload_platforms.assert_not_awaited()
            release.set()
            with self.assertRaises(ServiceValidationError):
                await task
            self.assertFalse(await unloading)
            self.assertIs(operations, self.hass.data[DOMAIN]["operations_engine"])
            retry = await self.acknowledge(data, user_id=self.admin.id)
            self.assertTrue(retry["replayed"])
            self.assertEqual(1, writes.call_count)

    async def test_stop_during_inflight_save_keeps_commit_but_never_returns_usable_success(self):
        from homeassistant.exceptions import ServiceValidationError

        await self.setup_boundary()
        operations = await self.setup_runtime()
        runtime = self.entry.runtime_data
        alert_id = await self.active_alert()
        entered, release = asyncio.Event(), asyncio.Event()
        save = operations.store.async_save
        data = {"alert_id": alert_id, "expected_revision": 0, "request_id": "a" * 32}

        async def blocked(document):
            entered.set()
            await release.wait()
            await save(document)

        with patch.object(operations.store, "async_save", side_effect=blocked) as writes:
            task = asyncio.create_task(self.acknowledge(data, user_id=self.admin.id))
            await asyncio.wait_for(entered.wait(), 5)
            shutdown = asyncio.create_task(runtime.async_shutdown())
            await asyncio.sleep(0)
            self.assertTrue(runtime.engine.stopped)
            self.assertFalse(shutdown.done())
            release.set()
            with self.assertRaises(ServiceValidationError) as caught:
                await task
            self.assertEqual("operation_unavailable", caught.exception.translation_key)
            await shutdown
            self.assertEqual(1, operations.document["revision"])
            with self.assertRaises(ServiceValidationError):
                await self.acknowledge(data, user_id=self.admin.id)
            self.assertEqual(1, writes.call_count)
        await runtime.async_shutdown()
        self.assertFalse(runtime.unsubscribers)

    async def test_cleanup_preserves_replacement_owner_pointers(self):
        operations = await self.setup_runtime()
        original = self.entry.runtime_data
        replacement = SimpleNamespace()
        replacement_ops = SimpleNamespace(source=object())

        async def replace(entry, platforms):
            self.hass.data[DOMAIN]["alerting_runtime"] = replacement
            self.hass.data[DOMAIN]["operations_engine"] = replacement_ops
            entry.runtime_data = replacement
            return True

        self.hass.config_entries.async_unload_platforms.side_effect = replace
        try:
            self.assertTrue(await async_unload_entry(self.hass, self.entry))
            self.assertTrue(original.engine.stopped)
            self.assertIs(replacement, self.entry.runtime_data)
            self.assertIs(replacement, self.hass.data[DOMAIN]["alerting_runtime"])
            self.assertIs(replacement_ops, self.hass.data[DOMAIN]["operations_engine"])
            self.assertFalse((await operations.async_snapshot())["available"])
        finally:
            self.entry.runtime_data = None

    async def test_strict_domain_types_and_extra_fields_do_not_write(self):
        from homeassistant.exceptions import ServiceValidationError

        await self.setup_boundary()
        operations = await self.setup_runtime()
        alert_id = await self.active_alert()
        data = {"alert_id": alert_id, "expected_revision": 0, "request_id": "a" * 32}
        for field, value in (
            ("expected_revision", True),
            ("expected_revision", "0"),
            ("expected_revision", 0.0),
            ("alert_id", 1),
            ("request_id", False),
        ):
            with self.subTest(field=field, value=value):
                with self.assertRaises(ServiceValidationError) as caught:
                    await self.acknowledge({**data, field: value}, user_id=self.admin.id)
                self.assertEqual("operation_invalid", caught.exception.translation_key)
        self.assertEqual(0, operations.document["revision"])
        self.assertFalse(Path(operations.store.store.path).exists())

    async def test_setup_factory_failure_cleans_source_after_start(self):
        from custom_components.uninus_device_monitor import AlertRuntime

        runtime = AlertRuntime(self.hass)
        with patch("custom_components.uninus_device_monitor.AlertRuntime", return_value=runtime):
            with patch(
                "custom_components.uninus_device_monitor.async_create_operations_engine",
                side_effect=RuntimeError("isolated factory failure"),
            ):
                with self.assertRaises(RuntimeError):
                    await async_setup_entry(self.hass, self.entry)
        self.assertTrue(runtime.engine.stopped)
        self.assertFalse(runtime.unsubscribers)
        self.assertIsNone(self.entry.runtime_data)
        self.assertNotIn("alerting_runtime", self.hass.data[DOMAIN])
        self.assertNotIn("operations_engine", self.hass.data[DOMAIN])

    async def test_unusable_service_snapshot_is_unavailable_not_success(self):
        from homeassistant.exceptions import ServiceValidationError

        await self.setup_boundary()
        operations = await self.setup_runtime()
        data = {"alert_id": "a" * 32, "expected_revision": 0, "request_id": "b" * 32}
        for snapshot in (None, {}, {"available": False}, {"available": "true"}):
            with self.subTest(snapshot=snapshot):
                with patch.object(
                    operations, "async_acknowledge", return_value={"snapshot": snapshot}
                ):
                    try:
                        await self.acknowledge(data, user_id=self.admin.id)
                    except Exception as error:
                        self.assertIsInstance(error, ServiceValidationError)
                        self.assertEqual("operation_unavailable", error.translation_key)
                    else:
                        self.fail("Unusable snapshot must not return successful service response")

    async def test_setup_has_one_independent_real_store_after_source_load(self):
        operations = await self.setup_runtime()
        self.assertIsNotNone(operations, "Setup must own the operations engine")
        self.assertIs(operations.source, self.entry.runtime_data.engine)
        self.assertTrue((await operations.async_snapshot())["available"])
        store = operations.store.store
        self.assertEqual(f"{DOMAIN}.operations", store.key)
        self.assertTrue(store._atomic_writes)
        self.assertEqual(1, store.version)
        self.assertEqual(1, store.minor_version)
        self.assertFalse(await async_setup_entry(self.hass, SimpleNamespace()))
        self.assertIs(operations, self.hass.data[DOMAIN]["operations_engine"])
