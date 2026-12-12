"""Native selected identity/catalog/CAS feed behavior."""

import asyncio
import json
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import test_monitored_scope as base
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr

from custom_components.uninus_device_monitor.const import DOMAIN

ROW_FIELDS = {
    "key",
    "registry_id",
    "entity_id",
    "name",
    "device_id",
    "source_domains",
    "missing",
    "disabled",
    "tombstoned",
}


class SelectedScopeNativeTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = base.MonitoredScopeCoreTests.asyncSetUp
    asyncTearDown = base.MonitoredScopeCoreTests.asyncTearDown
    setup_boundary = base.MonitoredScopeCoreTests.setup_boundary
    setup_runtime = base.MonitoredScopeCoreTests.setup_runtime
    connect = base.MonitoredScopeCoreTests.connect
    request = base.MonitoredScopeCoreTests.request

    async def prepare(self, selected=False):
        await self.setup_boundary()
        self.hass.config_entries.async_get_entry = lambda _: None
        self.entry.options = {}
        await dr.async_get(self.hass).async_load()
        await er.async_get(self.hass).async_load()
        await ar.async_get(self.hass).async_load()
        await lr.async_get(self.hass).async_load()
        self.registry = er.async_get(self.hass)
        self.first = self.registry.async_get_or_create("sensor", "mqtt", "scope-mqtt")
        self.second = self.registry.async_get_or_create("sensor", "template", "scope-other")
        self.hass.states.async_set(self.first.entity_id, "25")
        self.hass.states.async_set(self.second.entity_id, "26")
        await self.setup_runtime()
        self.engine = self.entry.runtime_data.engine
        if selected:
            document = deepcopy(self.engine.document)
            document["monitoring"] = {
                "confirmed": True,
                "entities": [
                    {
                        "key": "registry:" + self.first.id,
                        "registry_id": self.first.id,
                        "entity_id": self.first.entity_id,
                        "tombstoned": False,
                    }
                ],
            }
            await self.engine._publish(document)
        self.connection, self.output = self.connect(self.admin)
        self.serial = 0

    async def call(self, kind, **data):
        self.serial += 1
        return await self.request(
            self.connection, self.output, {"id": self.serial, "type": f"{DOMAIN}/{kind}", **data}
        )

    async def test_deleted_connection_cannot_read_scope_or_management_targets(self):
        from homeassistant.auth.const import GROUP_ID_ADMIN

        await self.prepare(selected=True)
        user = await self.hass.auth.async_create_user(
            "Deleted scope viewer", group_ids=[GROUP_ID_ADMIN]
        )
        connection, output = self.connect(user)
        await self.hass.auth.async_remove_user(user)

        class NoLookup(dict):
            def get(self, *args):
                raise AssertionError("Removed principal reached runtime lookup")

        with patch.dict(self.hass.data, {DOMAIN: NoLookup()}):
            for index, kind in enumerate(
                (
                    "monitoring",
                    "inventory",
                    "monitoring_catalog",
                    "action_services",
                    "alerting",
                    "validate_action",
                    "save_monitoring",
                    "save_rule",
                    "delete_rule",
                ),
                1,
            ):
                extra = {
                    "validate_action": {"action": None},
                    "save_monitoring": {"expected_revision": 0, "entity_keys": []},
                    "save_rule": {"expected_revision": 0, "rule": {}},
                    "delete_rule": {"expected_revision": 0, "rule_id": "example"},
                }.get(kind, {})
                result = await self.request(
                    connection, output, {"id": index, "type": f"{DOMAIN}/{kind}", **extra}
                )
                self.assertFalse(result["success"], (kind, result))
                self.assertEqual("unauthorized", result["error"]["code"], (kind, result))

    async def test_nonoperators_never_reach_new_management_target_lookup(self):
        from homeassistant.auth.const import GROUP_ID_ADMIN

        await self.prepare(selected=True)
        viewer = await self.hass.auth.async_create_user("Scope viewer")
        inactive = await self.hass.auth.async_create_user(
            "Inactive scope admin", group_ids=[GROUP_ID_ADMIN]
        )
        await self.hass.auth.async_deactivate_user(inactive)
        system = await self.hass.auth.async_create_system_user(
            "System scope admin", group_ids=[GROUP_ID_ADMIN]
        )

        class NoLookup(dict):
            def get(self, *args):
                raise AssertionError("Nonoperator reached runtime lookup")

        before = deepcopy(self.engine.document)
        for user in (viewer, inactive, system):
            connection, output = self.connect(user)
            with patch.dict(self.hass.data, {DOMAIN: NoLookup()}):
                for index, kind in enumerate(
                    (
                        "monitoring_catalog",
                        "action_services",
                        "alerting",
                        "validate_action",
                        "save_monitoring",
                        "save_rule",
                        "delete_rule",
                    ),
                    1,
                ):
                    extra = {
                        "validate_action": {"action": None},
                        "save_monitoring": {"expected_revision": 0, "entity_keys": []},
                        "save_rule": {"expected_revision": 0, "rule": {}},
                        "delete_rule": {"expected_revision": 0, "rule_id": "example"},
                    }.get(kind, {})
                    result = await self.request(
                        connection, output, {"id": index, "type": f"{DOMAIN}/{kind}", **extra}
                    )
                    self.assertEqual("unauthorized", result["error"]["code"], (kind, result))
        self.assertEqual(before, self.engine.document)

    async def test_readding_deselected_registry_identity_follows_intervening_rename(self):
        from test_runtime import rule

        await self.prepare(selected=True)
        key = "registry:" + self.first.id
        await self.engine.async_save_rule(
            rule(entity_id=self.first.entity_id, monitored_key=key, action=None), 0
        )
        await self.engine.async_evaluate({self.first.entity_id: "99"}, 100, 0)
        removed = await self.call("save_monitoring", expected_revision=1, entity_keys=[])
        self.assertTrue(removed["success"], removed)
        old = self.first.entity_id
        self.registry.async_update_entity(old, new_entity_id="sensor.readded_after_rename")
        self.hass.states.async_set("sensor.readded_after_rename", "99")
        catalog = (await self.call("monitoring_catalog"))["result"]
        restored = await self.call(
            "save_monitoring",
            expected_revision=2,
            entity_keys=[key],
            catalog_id=catalog["catalog_id"],
        )
        self.assertTrue(restored["success"], restored)
        self.assertEqual(3, self.engine.document["revision"])
        self.assertEqual(
            "sensor.readded_after_rename", self.engine.document["rules"][0]["entity_id"]
        )
        self.assertEqual("active", self.engine.document["alerts"][0]["status"])
        self.assertEqual(
            "sensor.readded_after_rename", self.engine.document["alerts"][0]["entity_id"]
        )

    async def test_save_existing_selection_is_durable_and_shared_cas(self):
        await self.prepare(selected=True)
        result = await self.call("save_monitoring", expected_revision=0, entity_keys=[])
        self.assertEqual(
            [],
            self.engine.document["monitoring"]["entities"],
            "Accepted admin Save must really commit an empty selection",
        )
        self.assertTrue(result["success"], result)
        self.assertEqual(1, self.engine.document["revision"])
        envelope = json.loads(Path(self.engine.store.store.path).read_text())
        self.assertEqual(1, envelope["version"])
        self.assertEqual(self.engine.document, envelope["data"])
        self.assertEqual(result["result"], (await self.call("monitoring"))["result"])
        stale = await self.call("save_monitoring", expected_revision=0, entity_keys=[])
        self.assertEqual("conflict", stale["error"]["code"])

    async def test_runtime_health_and_summary_never_expand_saved_scope(self):
        from homeassistant.core import Context
        from homeassistant.exceptions import ServiceValidationError
        from test_runtime import rule

        from custom_components.uninus_device_monitor.sensor import AlertSummarySensor

        await self.prepare(selected=True)
        await self.engine.async_save_rule(
            rule(
                entity_id=self.first.entity_id,
                monitored_key="registry:" + self.first.id,
                action=None,
            ),
            0,
        )
        from custom_components.uninus_device_monitor.alerting import validate_rule

        legacy = deepcopy(self.engine.document)
        legacy["rules"].append(
            validate_rule(rule(id="outside", entity_id=self.second.entity_id, action=None))
        )
        legacy["revision"] = 2
        await self.engine._publish(legacy)
        from types import SimpleNamespace
        from unittest.mock import Mock

        get = Mock(wraps=self.hass.states.get)
        with patch.object(self.hass, "states", SimpleNamespace(get=get)):
            observed = self.entry.runtime_data._states()
        self.assertEqual(
            {self.first.entity_id},
            set(observed),
            "Runtime must not even read unselected rule states",
        )
        self.assertEqual([self.first.entity_id], [c.args[0] for c in get.call_args_list])
        get.reset_mock()
        with patch.object(self.hass, "states", SimpleNamespace(get=get)):
            with self.assertRaises(ServiceValidationError):
                await self.hass.services.async_call(
                    DOMAIN,
                    "evaluate_health",
                    {"entity_id": self.second.entity_id},
                    blocking=True,
                    context=Context(user_id=self.admin.id),
                    return_response=True,
                )
            self.assertEqual(
                [], get.call_args_list, "Unmonitored health target must fail before state lookup"
            )
        await self.engine.async_evaluate({self.first.entity_id: "99"}, 100, 0)
        self.entry.entry_id = "scope-summary"
        summary = AlertSummarySensor(self.entry)
        self.assertEqual(1, summary.native_value)
        await self.call("save_monitoring", expected_revision=2, entity_keys=[])
        self.assertEqual(
            0,
            summary.native_value,
            "Historic active incidents are suspended, not current monitored totals",
        )
        self.assertEqual("active", self.engine.document["alerts"][0]["status"])

    async def test_registry_rename_follows_literal_id_and_replacement_never_retargets(self):
        from test_runtime import rule

        await self.prepare(selected=True)
        await self.engine.async_save_rule(
            rule(
                entity_id=self.first.entity_id,
                monitored_key="registry:" + self.first.id,
                action=None,
            ),
            0,
        )
        old = self.first.entity_id
        self.registry.async_update_entity(old, new_entity_id="sensor.renamed_selected")
        self.hass.states.async_set("sensor.renamed_selected", "27")
        await self.entry.runtime_data._tick(None)
        self.assertEqual(
            {"sensor.renamed_selected": "27"},
            self.entry.runtime_data._states(),
            "A literal registry identity must follow a rename, not read its stale cached entity_id",
        )
        self.registry.async_remove("sensor.renamed_selected")
        self.hass.states.async_remove("sensor.renamed_selected")
        replacement = self.registry.async_get_or_create(
            "sensor", "mqtt", "replacement", suggested_object_id="renamed_selected"
        )
        self.assertEqual("sensor.renamed_selected", replacement.entity_id)
        await self.entry.runtime_data._tick(None)
        self.assertEqual(
            {},
            self.entry.runtime_data._states(),
            "Same entity_id must not retarget a removed literal registry ID",
        )
        snapshot = (await self.call("monitoring"))["result"]
        self.assertEqual("registry:" + self.first.id, snapshot["entities"][0]["key"])
        self.assertTrue(snapshot["entities"][0]["missing"])
        self.assertTrue(snapshot["entities"][0]["tombstoned"])

    async def test_state_only_observed_remove_requires_explicit_remove_and_readd(self):
        await self.prepare()
        self.hass.states.async_set("sensor.only_state", "41")
        catalog = (await self.call("monitoring_catalog"))["result"]
        row = next(r for r in catalog["rows"] if r["entity_id"] == "sensor.only_state")
        self.assertIsNone(row["registry_id"])
        self.assertEqual(
            [], row["source_domains"], "Unknown state origins cannot be advertised as MQTT"
        )
        self.assertTrue(row["key"].startswith("state:"))
        await self.call(
            "save_monitoring",
            expected_revision=0,
            entity_keys=[row["key"]],
            catalog_id=catalog["catalog_id"],
        )
        self.hass.states.async_remove("sensor.only_state")
        self.hass.states.async_set("sensor.only_state", "99")
        await self.entry.runtime_data._tick(None)
        snapshot = (await self.call("monitoring"))["result"]
        self.assertTrue(
            snapshot["entities"][0]["tombstoned"],
            "Observed remove/recreate cannot silently reuse an opaque selection",
        )
        self.assertTrue(snapshot["entities"][0]["missing"])
        disk = json.loads(Path(self.engine.store.store.path).read_text())["data"]
        self.assertTrue(disk["monitoring"]["entities"][0]["tombstoned"])
        from custom_components.uninus_device_monitor.alerting_ha import AlertRuntime

        reloaded = AlertRuntime(self.hass)
        before = Path(self.engine.store.store.path).read_bytes()
        await reloaded.engine.async_load()
        self.assertTrue(reloaded.engine.document["monitoring"]["entities"][0]["tombstoned"])
        self.assertEqual(
            {},
            reloaded._states(),
            "A fresh runtime cannot resurrect the removed state-only identity",
        )
        self.assertEqual(before, Path(self.engine.store.store.path).read_bytes())

    async def test_scope_save_invalidates_pending_before_io_and_readd_restarts_duration(self):
        from test_runtime import rule

        await self.prepare(selected=True)
        await self.engine.async_save_rule(
            rule(
                entity_id=self.first.entity_id,
                monitored_key="registry:" + self.first.id,
                action=None,
                duration_seconds=30,
            ),
            0,
        )
        await self.engine.async_evaluate({self.first.entity_id: "99"}, 100, 0)
        self.assertTrue(self.engine.pending)
        row = deepcopy(self.engine.document["monitoring"]["entities"][0])
        save = self.engine.store.async_save
        entered, release = asyncio.Event(), asyncio.Event()

        async def blocked(document):
            entered.set()
            await release.wait()
            await save(document)

        self.engine.store.async_save = blocked
        task = asyncio.create_task(self.engine.async_save_monitoring([], 1))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            self.assertFalse(self.engine.pending)
            self.assertNotIn(
                "framework-temperature",
                self.engine.observation_generation(),
                "An observation during scope persistence must not inherit the new generation",
            )
        finally:
            release.set()
            await task
            self.engine.store.async_save = save
        await self.engine.async_save_monitoring([row], 2)
        await self.engine.async_evaluate({self.first.entity_id: "99"}, 1000, 1000)
        self.assertEqual([], self.engine.document["alerts"])
        await self.engine.async_evaluate({self.first.entity_id: "99"}, 1030, 1030)
        self.assertEqual(1, len(self.engine.document["alerts"]))

    async def test_normal_reads_never_enumerate_candidates_and_viewer_hides_unreadable(self):
        from types import SimpleNamespace

        await self.prepare(selected=True)
        items = self.registry.entities
        states = self.hass.states

        class LookupOnly:
            def get_entry(self, key):
                return items.get_entry(key)

            def get(self, key, default=None):
                return items.get(key, default)

        with (
            patch.object(self.registry, "entities", LookupOnly()),
            patch.object(self.hass, "states", SimpleNamespace(get=states.get)),
        ):
            for name in ("monitoring", "inventory"):
                result = await self.call(name)
                self.assertTrue(result["success"], result)
            await self.entry.runtime_data._tick(None)
        viewer = await self.hass.auth.async_create_user("No entity grants")
        connection, output = self.connect(viewer)
        hidden = await self.request(connection, output, {"id": 1, "type": f"{DOMAIN}/monitoring"})
        self.assertTrue(hidden["success"], hidden)
        self.assertEqual([], hidden["result"]["entities"])
        rejected = await self.request(
            connection, output, {"id": 2, "type": f"{DOMAIN}/monitoring_catalog"}
        )
        self.assertEqual("unauthorized", rejected["error"]["code"])

    async def test_catalog_pagination_is_principal_bound_immutable_expiring_and_not_autoadd(self):
        from homeassistant.auth.const import GROUP_ID_ADMIN

        await self.prepare()
        created = [
            self.registry.async_get_or_create("sensor", "mqtt", f"bulk-{i}") for i in range(203)
        ]
        first = (await self.call("monitoring_catalog"))["result"]
        expected = len(created) + 2
        self.assertEqual(expected, first["total"])
        self.assertEqual(200, len(first["rows"]))
        self.assertFalse(first["complete"])
        second = (
            await self.call(
                "monitoring_catalog", catalog_id=first["catalog_id"], cursor=first["next_cursor"]
            )
        )["result"]
        self.assertEqual(expected, len(first["rows"]) + len(second["rows"]))
        self.assertTrue(second["complete"])
        self.assertIsNone(second["next_cursor"])
        rows = first["rows"] + second["rows"]
        keys = [r["key"] for r in rows if "mqtt" in r["source_domains"]]
        saved = await self.call(
            "save_monitoring", expected_revision=0, entity_keys=keys, catalog_id=first["catalog_id"]
        )
        self.assertTrue(saved["success"], saved)
        self.registry.async_get_or_create("sensor", "mqtt", "future-mqtt")
        self.assertEqual(len(keys), len((await self.call("monitoring"))["result"]["entities"]))
        other = await self.hass.auth.async_create_user("Other admin", group_ids=[GROUP_ID_ADMIN])
        connection, output = self.connect(other)
        denied = await self.request(
            connection,
            output,
            {
                "id": 1,
                "type": f"{DOMAIN}/monitoring_catalog",
                "catalog_id": first["catalog_id"],
                "cursor": first["next_cursor"],
            },
        )
        self.assertEqual("catalog_expired", denied["error"]["code"])
        self.registry.async_update_entity(rows[0]["entity_id"], name="Later label")
        # Repeated cursor remains an immutable snapshot of the same second page.
        again = (
            await self.call(
                "monitoring_catalog", catalog_id=first["catalog_id"], cursor=first["next_cursor"]
            )
        )["result"]
        self.assertEqual(second["rows"], again["rows"])
        catalogs = self.hass.data[DOMAIN]["monitoring_catalogs"]
        catalogs.clock = lambda: catalogs.items[first["catalog_id"]]["created"] + 300
        expired = await self.call(
            "monitoring_catalog", catalog_id=first["catalog_id"], cursor=first["next_cursor"]
        )
        if "error" not in expired:
            # DIAG: flake capture (line-481 KeyError 'error').
            cat_obj = self.hass.data[DOMAIN]["monitoring_catalogs"]
            store_probe = "no-raise"
            try:
                cat_obj.get(self.connection.user.id, first["catalog_id"])
            except Exception as exc:  # noqa: BLE001
                store_probe = type(exc).__name__
            raise AssertionError(
                "expiry check returned result; diag: "
                f"same_obj={cat_obj is catalogs} clock={catalogs.clock} "
                f"items={[(k[:8], v['principal'][:8], v['created']) for k, v in catalogs.items.items()]} "
                f"data_keys={list(self.hass.data[DOMAIN].keys())} "
                f"result_keys={sorted(expired.keys())} "
                f"result_catalog={str(expired.get('result', {}).get('catalog_id'))[:8]} "
                f"store_probe={store_probe} conn_user={getattr(self.connection.user, 'id', None)}"
            )
        self.assertEqual("catalog_expired", expired["error"]["code"])

    async def test_catalog_bulk_mqtt_and_selected_only_inventory(self):
        await self.prepare()
        before = deepcopy(self.engine.document)
        result = await self.call("monitoring_catalog")
        self.assertTrue(result["success"], result)
        catalog = result["result"]
        self.assertEqual({"catalog_id", "rows", "total", "next_cursor", "complete"}, set(catalog))
        self.assertEqual(2, catalog["total"])
        self.assertTrue(catalog["complete"])
        self.assertTrue(all(set(r) == ROW_FIELDS for r in catalog["rows"]))
        mqtt = [r for r in catalog["rows"] if "mqtt" in r["source_domains"]]
        self.assertEqual([self.first.entity_id], [r["entity_id"] for r in mqtt])
        self.assertEqual(before, self.engine.document, "Discovery/Cancel must never save source")
        saved = await self.call(
            "save_monitoring",
            expected_revision=0,
            entity_keys=[r["key"] for r in mqtt],
            catalog_id=catalog["catalog_id"],
        )
        self.assertTrue(saved["success"], saved)
        self.assertEqual(
            {"schema_version", "revision", "available", "error", "confirmed", "entities"},
            set(saved["result"]),
        )
        inventory = await self.call("inventory")
        self.assertTrue(inventory["success"], inventory)
        self.assertEqual(
            [self.first.entity_id], [r["entity_id"] for r in inventory["result"]["orphan_entities"]]
        )
        narrowed = await self.call("inventory", entity_ids=[self.second.entity_id])
        self.assertTrue(narrowed["success"], narrowed)
        self.assertEqual([], narrowed["result"]["orphan_entities"])
