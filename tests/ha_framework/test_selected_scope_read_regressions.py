"""Native read regressions recovered from independent selected-scope SPEC."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch

import test_selected_scope_native as scope
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError

from custom_components.uninus_device_monitor.const import DOMAIN


class SelectedScopeReadRegressions(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = scope.SelectedScopeNativeTests.asyncSetUp
    asyncTearDown = scope.SelectedScopeNativeTests.asyncTearDown
    setup_boundary = scope.SelectedScopeNativeTests.setup_boundary
    setup_runtime = scope.SelectedScopeNativeTests.setup_runtime
    connect = scope.SelectedScopeNativeTests.connect
    request = scope.SelectedScopeNativeTests.request
    prepare = scope.SelectedScopeNativeTests.prepare
    call = scope.SelectedScopeNativeTests.call

    async def test_real_unload_fences_inventory_and_refusal_resumes_selected_reads(self):
        import asyncio

        from custom_components.uninus_device_monitor import async_unload_entry

        await self.prepare(selected=True)
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.hass.config_entries.async_unload_platforms

        async def unload(entry, platforms):
            entered.set()
            await release.wait()
            return False

        self.hass.config_entries.async_unload_platforms = unload
        task = asyncio.create_task(async_unload_entry(self.hass, self.entry))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            self.assertTrue(self.engine.paused)
            get = Mock(wraps=self.hass.states.get)
            with patch.object(self.hass, "states", SimpleNamespace(get=get)):
                inventory = await self.call("inventory")
                self.assertEqual([], inventory["result"]["orphan_entities"])
                self.assertEqual([], inventory["result"]["devices"])
            self.assertEqual([], get.call_args_list)
            self.assertFalse((await self.call("monitoring"))["result"]["available"])
        finally:
            release.set()
            try:
                self.assertFalse(await asyncio.wait_for(task, 3))
            finally:
                self.hass.config_entries.async_unload_platforms = original
        self.assertFalse(self.engine.paused)
        resumed = await self.call("inventory")
        self.assertEqual(self.first.entity_id, resumed["result"]["orphan_entities"][0]["entity_id"])
        self.assertTrue((await self.call("monitoring"))["result"]["available"])

    async def test_inventory_stopped_owner_never_reads_selected_states(self):
        await self.prepare(selected=True)
        await self.entry.runtime_data.async_shutdown()
        get = Mock(wraps=self.hass.states.get)
        with patch.object(self.hass, "states", SimpleNamespace(get=get)):
            inventory = await self.call("inventory")
            self.assertEqual([], inventory["result"]["orphan_entities"])
            self.assertEqual([], inventory["result"]["devices"])
        self.assertEqual([], get.call_args_list)

    async def test_inventory_rechecks_owner_after_awaited_authentication(self):
        import asyncio

        from custom_components.uninus_device_monitor.monitoring_ha import trusted_user

        await self.prepare(selected=True)
        entered, release = asyncio.Event(), asyncio.Event()

        async def authenticate(hass, user_id):
            user = await trusted_user(hass, user_id)
            entered.set()
            await release.wait()
            return user

        with patch("custom_components.uninus_device_monitor.monitoring_ha.trusted_user",
                   side_effect=authenticate):
            task = asyncio.create_task(self.call("inventory"))
            try:
                await asyncio.wait_for(entered.wait(), 3)
                self.entry.runtime_data.pause()
                get = Mock(wraps=self.hass.states.get)
                with patch.object(self.hass, "states", SimpleNamespace(get=get)):
                    release.set()
                    inventory = await asyncio.wait_for(task, 3)
                    self.assertEqual([], inventory["result"]["orphan_entities"])
                self.assertEqual([], get.call_args_list)
            finally:
                release.set()
                await asyncio.wait_for(task, 3)
                self.entry.runtime_data.resume()

    async def select_state_only(self, entity_id="sensor.identity_regression_orphan"):
        self.hass.states.async_set(entity_id, "11")
        catalog = (await self.call("monitoring_catalog"))["result"]
        row = next(r for r in catalog["rows"] if r["entity_id"] == entity_id)
        saved = await self.call(
            "save_monitoring", expected_revision=self.engine.document["revision"],
            entity_keys=[row["key"]], catalog_id=catalog["catalog_id"])
        self.assertTrue(saved["success"], saved)
        return row

    async def test_selected_state_only_identity_survives_reopen_principal_and_telemetry(self):
        from homeassistant.auth.const import GROUP_ID_ADMIN

        await self.prepare()
        row = await self.select_state_only()
        other = await self.hass.auth.async_create_user("Other selecting admin",
                                                       group_ids=[GROUP_ID_ADMIN])
        self.hass.states.async_set(row["entity_id"], "42")
        await self.hass.async_block_till_done()
        for user in (self.admin, other, self.admin):
            self.connection, self.output = self.connect(user)
            catalog = (await self.call("monitoring_catalog"))["result"]
            offered = [r for r in catalog["rows"] if r["entity_id"] == row["entity_id"]]
            self.assertEqual([row["key"]], [r["key"] for r in offered])
            registered = next(r for r in catalog["rows"]
                              if r["entity_id"] == self.first.entity_id)
            self.assertEqual("registry:" + self.first.id, registered["key"])
            saved = await self.call("save_monitoring",
                                    expected_revision=self.engine.document["revision"],
                                    entity_keys=[row["key"]], catalog_id=catalog["catalog_id"])
            self.assertTrue(saved["success"], saved)
        self.assertEqual(1, (await self.call("inventory"))["result"]["counts"]["entities"])

    async def test_duplicate_live_alias_from_two_presave_catalogs_rejected_before_writer(self):
        from copy import deepcopy
        from pathlib import Path
        from unittest.mock import AsyncMock

        await self.prepare()
        entity_id = "sensor.concurrent_catalog_orphan"
        self.hass.states.async_set(entity_id, "11")
        catalogs = [(await self.call("monitoring_catalog"))["result"] for _ in range(2)]
        rows = [next(r for r in c["rows"] if r["entity_id"] == entity_id) for c in catalogs]
        self.assertNotEqual(rows[0]["key"], rows[1]["key"])
        first = await self.call("save_monitoring", expected_revision=0,
                                entity_keys=[rows[0]["key"]], catalog_id=catalogs[0]["catalog_id"])
        self.assertTrue(first["success"], first)
        before = deepcopy(self.engine.document)
        path = Path(self.engine.store.store.path)
        durable = path.read_bytes()
        with patch.object(self.engine.store, "async_save", new_callable=AsyncMock,
                          wraps=self.engine.store.async_save) as writer:
            rejected = await self.call("save_monitoring", expected_revision=1,
                                       entity_keys=[rows[0]["key"], rows[1]["key"]],
                                       catalog_id=catalogs[1]["catalog_id"])
            self.assertFalse(rejected["success"], rejected)
            self.assertEqual("validation_error", rejected["error"]["code"])
            writer.assert_not_called()
        self.assertEqual(before, self.engine.document)
        self.assertEqual(durable, path.read_bytes())
        self.assertEqual(1, (await self.call("inventory"))["result"]["counts"]["entities"])

    async def test_historical_missing_identities_coexist_with_explicit_live_replacement(self):
        await self.prepare()
        old = await self.select_state_only()
        keys = [old["key"]]
        for _ in range(2):
            self.hass.states.async_remove(old["entity_id"])
            self.hass.states.async_set(old["entity_id"], "99")
            await self.hass.async_block_till_done()
            catalog = (await self.call("monitoring_catalog"))["result"]
            fresh = next(r for r in catalog["rows"] if r["entity_id"] == old["entity_id"])
            self.assertNotIn(fresh["key"], keys)
            # A catalog read alone neither selects the replacement nor reuses the old identity.
            self.assertEqual([], (await self.call("inventory"))["result"]["orphan_entities"])
            keys.append(fresh["key"])
            result = await self.call("save_monitoring",
                                     expected_revision=self.engine.document["revision"],
                                     entity_keys=keys, catalog_id=catalog["catalog_id"])
            self.assertTrue(result["success"], result)
            selected = result["result"]["entities"]
            self.assertEqual(keys, [r["key"] for r in selected])
            self.assertTrue(all(r["tombstoned"] and r["missing"] for r in selected[:-1]))
            self.assertFalse(selected[-1]["missing"])
            reopened = (await self.call("monitoring_catalog"))["result"]
            offered = next(r for r in reopened["rows"] if r["entity_id"] == old["entity_id"])
            self.assertEqual(fresh["key"], offered["key"])
            self.assertEqual(1, (await self.call("inventory"))["result"]["counts"]["entities"])

    async def test_observed_replacement_hidden_before_refresh_and_health_never_reads_it(self):
        await self.prepare()
        entity_id = "sensor.read_regression_orphan"
        self.hass.states.async_set(entity_id, "11")
        catalog = (await self.call("monitoring_catalog"))["result"]
        row = next(r for r in catalog["rows"] if r["entity_id"] == entity_id)
        saved = await self.call("save_monitoring", expected_revision=0,
                                entity_keys=[row["key"]], catalog_id=catalog["catalog_id"])
        self.assertTrue(saved["success"], saved)
        self.hass.states.async_remove(entity_id)
        self.hass.states.async_set(entity_id, "99")
        await self.hass.async_block_till_done()
        self.assertIn(row["key"], self.entry.runtime_data.invalid_identity_keys)
        get = Mock(wraps=self.hass.states.get)
        with patch.object(self.hass, "states", SimpleNamespace(get=get)):
            inventory = await self.call("inventory")
            self.assertEqual([], inventory["result"]["orphan_entities"])
            with self.assertRaises(ServiceValidationError):
                await self.hass.services.async_call(
                    DOMAIN, "evaluate_health", {"entity_id": entity_id}, blocking=True,
                    return_response=True, context=Context(user_id=self.admin.id))
        self.assertEqual([], get.call_args_list)
        management = (await self.call("monitoring"))["result"]["entities"]
        self.assertEqual(row["key"], management[0]["key"])
        self.assertTrue(management[0]["missing"])

    async def test_admin_normal_projections_require_entity_read_permission(self):
        await self.prepare(selected=True)
        permissions = Mock()
        permissions.check_entity.return_value = False
        get = Mock(wraps=self.hass.states.get)
        with (patch.object(type(self.admin), "permissions", new_callable=PropertyMock,
                           return_value=permissions),
              patch.object(self.hass, "states", SimpleNamespace(get=get))):
            inventory = await self.call("inventory")
            self.assertEqual([], inventory["result"]["orphan_entities"])
            monitoring = await self.call("monitoring")
            self.assertEqual([], monitoring["result"]["entities"])
            with self.assertRaises(ServiceValidationError):
                await self.hass.services.async_call(
                    DOMAIN, "evaluate_health", {"entity_id": self.first.entity_id},
                    blocking=True, return_response=True, context=Context(user_id=self.admin.id))
        self.assertEqual([], get.call_args_list)
        self.assertGreaterEqual(permissions.check_entity.call_count, 3)
