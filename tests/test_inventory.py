"""Contract tests for the pure registry inventory builder."""

from __future__ import annotations

import json
import time
import unittest
from datetime import UTC, datetime, timedelta, tzinfo
from unittest import mock

from tests.pure_module_loader import load_pure_module

_INVENTORY = load_pure_module("inventory")
_HEALTH = load_pure_module("health")
build_inventory = _INVENTORY.build_inventory


class InventoryIdentityTests(unittest.TestCase):
    def test_device_projects_sorted_deduplicated_integration_domains(self) -> None:
        snapshot = build_inventory(
            devices=[
                {
                    "id": "device-1",
                    "integration_domains": ["zha", "mqtt", "zha", None],
                }
            ]
        )

        self.assertEqual(["mqtt", "zha"], snapshot["devices"][0]["integration_domains"])

    def test_device_identity_survives_entity_id_rename(self) -> None:
        devices = [
            {
                "id": "device-1",
                "name": "Pump",
                "manufacturer": "UNiNUS",
                "model": "USS-5400 (adv)",
                "sw_version": "3.65.2",
                "hw_version": "2.2",
            }
        ]
        entities = [
            {"id": "registry-2", "entity_id": "sensor.pump_power", "device_id": "device-1"},
            {"id": "registry-1", "entity_id": "switch.renamed_pump", "device_id": "device-1"},
        ]

        snapshot = build_inventory(devices=devices, entities=entities)

        self.assertEqual(2, snapshot["schema_version"])
        self.assertEqual("device-1", snapshot["devices"][0]["device_id"])
        self.assertEqual("3.65.2", snapshot["devices"][0]["sw_version"])
        self.assertEqual("2.2", snapshot["devices"][0]["hw_version"])
        self.assertEqual(
            ["sensor.pump_power", "switch.renamed_pump"],
            [entity["entity_id"] for entity in snapshot["devices"][0]["entities"]],
        )
        self.assertEqual(2, snapshot["counts"]["entities"])


class InventoryOrphanTests(unittest.TestCase):
    def test_no_device_and_deleted_device_entities_are_explicit_orphans(self) -> None:
        snapshot = build_inventory(
            devices=[],
            entities=[
                {"entity_id": "sensor.no_device", "device_id": None},
                {"entity_id": "sensor.deleted_device", "device_id": "deleted-1"},
            ],
        )

        self.assertEqual(
            ["missing_device", "no_device"],
            [entity["orphan_reason"] for entity in snapshot["orphan_entities"]],
        )
        self.assertEqual(2, snapshot["counts"]["orphan_entities"])
        self.assertEqual(2, snapshot["counts"]["entities"])


class InventoryAvailabilityTests(unittest.TestCase):
    def test_inventory_delegates_entity_and_device_health_to_public_helpers(self) -> None:
        with (
            mock.patch.object(
                _HEALTH,
                "evaluate_entity_health",
                wraps=_HEALTH.evaluate_entity_health,
            ) as evaluate_entity_health,
            mock.patch.object(
                _HEALTH,
                "aggregate_device_health",
                wraps=_HEALTH.aggregate_device_health,
            ) as aggregate_device_health,
        ):
            snapshot = build_inventory(
                devices=[{"id": "device-1"}],
                entities=[{"entity_id": "sensor.one", "device_id": "device-1"}],
                states={"sensor.one": "unknown"},
            )

        entity = snapshot["devices"][0]["entities"][0]
        evaluate_entity_health.assert_called_once_with(
            disabled=False,
            availability="unavailable",
            state="unknown",
        )
        aggregate_device_health.assert_called_once_with([entity])

    def test_empty_and_false_states_are_preserved_without_truthiness_loss(self) -> None:
        snapshot = build_inventory(
            devices=[{"id": "device-1"}],
            entities=[
                {"entity_id": "binary_sensor.false", "device_id": "device-1"},
                {"entity_id": "sensor.empty", "device_id": "device-1"},
            ],
            states={"binary_sensor.false": False, "sensor.empty": ""},
        )

        entities = {item["entity_id"]: item for item in snapshot["devices"][0]["entities"]}
        self.assertEqual("false", entities["binary_sensor.false"]["state"])
        self.assertEqual("", entities["sensor.empty"]["state"])
        self.assertEqual("unknown", entities["sensor.empty"]["health"]["level"])
        self.assertEqual("state_unknown", entities["sensor.empty"]["health"]["reasons"][0]["code"])

    def test_snapshot_contains_entity_and_aggregate_explainable_health(self) -> None:
        snapshot = build_inventory(
            devices=[{"id": "device-empty"}, {"id": "device-signals"}],
            entities=[
                {"entity_id": "sensor.missing", "device_id": "device-signals"},
                {"entity_id": "sensor.offline", "device_id": "device-signals"},
            ],
            states={"sensor.offline": "unavailable"},
        )

        devices = {device["device_id"]: device for device in snapshot["devices"]}
        signals = devices["device-signals"]
        self.assertEqual("unavailable", signals["health"]["level"])
        self.assertEqual(
            [
                {
                    "entity_id": "sensor.missing",
                    "code": "state_missing",
                    "rule_id": "entity.state_missing",
                },
                {
                    "entity_id": "sensor.offline",
                    "code": "state_unavailable",
                    "rule_id": "entity.state_unavailable",
                },
            ],
            signals["health"]["reasons"],
        )
        self.assertEqual("unknown", devices["device-empty"]["health"]["level"])
        self.assertEqual(
            "unknown",
            {entity["entity_id"]: entity for entity in signals["entities"]}["sensor.missing"][
                "health"
            ]["level"],
        )

    def test_entity_detail_projection_preserves_safe_state_metadata(self) -> None:
        changed = datetime(2026, 9, 7, 1, 2, 3, tzinfo=UTC)
        updated = changed + timedelta(seconds=4)
        snapshot = build_inventory(
            devices=[{"id": "device-1"}],
            entities=[
                {
                    "entity_id": "sensor.power",
                    "device_id": "device-1",
                    "platform": "modbus",
                }
            ],
            states={
                "sensor.power": {
                    "state": 0,
                    "last_changed": changed,
                    "last_updated": updated,
                    "attributes": {
                        "friendly_name": "Power",
                        "device_class": "power",
                        "state_class": "measurement",
                        "unit_of_measurement": "W",
                        "icon": "mdi:flash",
                    },
                }
            },
        )

        entity = snapshot["devices"][0]["entities"][0]
        self.assertEqual("sensor", entity["domain"])
        self.assertEqual("modbus", entity["platform"])
        self.assertEqual("0", entity["state"])
        self.assertEqual("W", entity["unit_of_measurement"])
        self.assertEqual("2026-09-07T01:02:03Z", entity["last_changed"])
        self.assertEqual("2026-09-07T01:02:07Z", entity["last_updated"])
        self.assertEqual(
            {
                "device_class": "power",
                "friendly_name": "Power",
                "icon": "mdi:flash",
                "state_class": "measurement",
                "unit_of_measurement": "W",
            },
            entity["safe_attributes"],
        )
        self.assertEqual(
            {"safe_attribute_count": 5, "attributes_omitted": False},
            entity["projection"],
        )

    def test_disabled_unavailable_and_missing_states_are_distinct(self) -> None:
        snapshot = build_inventory(
            devices=[{"id": "device-1"}],
            entities=[
                {"entity_id": "sensor.disabled", "device_id": "device-1", "disabled_by": "user"},
                {"entity_id": "sensor.missing", "device_id": "device-1"},
                {"entity_id": "sensor.offline", "device_id": "device-1"},
                {"entity_id": "sensor.online", "device_id": "device-1"},
            ],
            states={
                "sensor.disabled": "on",
                "sensor.offline": {"state": " unavailable "},
                "sensor.online": {"state": "23.5"},
            },
        )

        entities = {item["entity_id"]: item for item in snapshot["devices"][0]["entities"]}
        self.assertEqual("disabled", entities["sensor.disabled"]["availability"])
        self.assertEqual("missing", entities["sensor.missing"]["availability"])
        self.assertEqual("unavailable", entities["sensor.offline"]["availability"])
        self.assertEqual("available", entities["sensor.online"]["availability"])
        self.assertEqual(1, snapshot["counts"]["disabled_entities"])
        self.assertEqual(1, snapshot["counts"]["unavailable_entities"])
        self.assertEqual(1, snapshot["counts"]["missing_state_entities"])


class InventoryFilterTests(unittest.TestCase):
    def test_area_and_label_filters_use_device_entity_area_label_union(self) -> None:
        snapshot = build_inventory(
            devices=[
                {"id": "device-1", "area_id": "area-1", "labels": {"label-device"}},
                {"id": "device-2", "area_id": "area-3"},
            ],
            entities=[
                {
                    "entity_id": "sensor.one",
                    "device_id": "device-1",
                    "area_id": "area-2",
                    "labels": {"label-entity"},
                },
                {"entity_id": "sensor.two", "device_id": "device-2"},
            ],
            areas=[
                {"id": "area-2", "name": "Plant", "labels": {"label-area"}},
                {"id": "area-1", "name": "Office"},
                {"id": "area-3", "name": "Yard"},
            ],
            labels=[
                {"label_id": "label-entity", "name": "Critical"},
                {"label_id": "label-area", "name": "Production"},
                {"label_id": "label-device", "name": "Managed"},
            ],
            area_ids=" area-2 ",
            label_ids=["label-area"],
        )

        self.assertEqual(["device-1"], [item["device_id"] for item in snapshot["devices"]])
        device = snapshot["devices"][0]
        self.assertEqual("area-1", device["area"]["area_id"])
        self.assertEqual("area-2", device["entities"][0]["area"]["area_id"])
        self.assertEqual(
            ["label-area", "label-device", "label-entity"], device["matched_label_ids"]
        )
        self.assertEqual(["area-2"], snapshot["filters"]["area_ids"])
        self.assertEqual(["label-area"], snapshot["filters"]["label_ids"])


class InventoryNormalizationTests(unittest.TestCase):
    def test_safe_attribute_string_length_boundary(self) -> None:
        snapshot = build_inventory(
            devices=[{"id": "device-1"}],
            entities=[{"entity_id": "sensor.boundary", "device_id": "device-1"}],
            states={
                "sensor.boundary": {
                    "state": "on",
                    "attributes": {
                        "friendly_name": "x" * 256,
                        "icon": "x" * 257,
                    },
                }
            },
        )

        entity = snapshot["devices"][0]["entities"][0]
        self.assertEqual({"friendly_name": "x" * 256}, entity["safe_attributes"])
        self.assertTrue(entity["projection"]["attributes_omitted"])

    def test_state_string_length_boundary(self) -> None:
        snapshot = build_inventory(
            devices=[{"id": "device-1"}],
            entities=[
                {"entity_id": "sensor.accepted", "device_id": "device-1"},
                {"entity_id": "sensor.rejected", "device_id": "device-1"},
            ],
            states={
                "sensor.accepted": "x" * 1024,
                "sensor.rejected": "x" * 1025,
            },
        )

        entities = {item["entity_id"]: item for item in snapshot["devices"][0]["entities"]}
        self.assertEqual("x" * 1024, entities["sensor.accepted"]["state"])
        self.assertEqual("available", entities["sensor.accepted"]["availability"])
        self.assertIsNone(entities["sensor.rejected"]["state"])
        self.assertEqual("missing", entities["sensor.rejected"]["availability"])

    def test_non_finite_float_states_and_attributes_are_omitted(self) -> None:
        snapshot = build_inventory(
            devices=[{"id": "device-1"}],
            entities=[
                {"entity_id": "sensor.nan", "device_id": "device-1"},
                {"entity_id": "sensor.infinity", "device_id": "device-1"},
                {"entity_id": "sensor.attributes", "device_id": "device-1"},
            ],
            states={
                "sensor.nan": float("nan"),
                "sensor.infinity": float("inf"),
                "sensor.attributes": {
                    "state": "on",
                    "attributes": {
                        "device_class": float("nan"),
                        "icon": float("inf"),
                        "state_class": float("-inf"),
                    },
                },
            },
        )

        entities = {item["entity_id"]: item for item in snapshot["devices"][0]["entities"]}
        self.assertIsNone(entities["sensor.nan"]["state"])
        self.assertIsNone(entities["sensor.infinity"]["state"])
        self.assertEqual({}, entities["sensor.attributes"]["safe_attributes"])
        self.assertTrue(entities["sensor.attributes"]["projection"]["attributes_omitted"])
        json.dumps(snapshot, allow_nan=False)

    def test_malformed_timestamp_types_are_omitted(self) -> None:
        for value in (None, "2026-09-07T01:02:03Z", 0, object()):
            with self.subTest(value=repr(value)):
                self.assertIsNone(_INVENTORY._utc_iso(value))

    def test_timestamp_with_indeterminate_utc_offset_is_omitted(self) -> None:
        class IndeterminateTimezone(tzinfo):
            def utcoffset(self, value: datetime | None) -> None:
                return None

        value = datetime(2026, 9, 7, 1, 2, 3, tzinfo=IndeterminateTimezone())

        self.assertIsNone(_INVENTORY._utc_iso(value))

    def test_timestamp_conversion_errors_are_omitted(self) -> None:
        class OverflowingDatetime(datetime):
            def astimezone(self, timezone: tzinfo | None = None) -> datetime:
                raise OverflowError("outside supported range")

        class InvalidDatetime(datetime):
            def astimezone(self, timezone: tzinfo | None = None) -> datetime:
                raise ValueError("invalid conversion")

        for value in (
            OverflowingDatetime(2026, 9, 7, tzinfo=UTC),
            InvalidDatetime(2026, 9, 7, tzinfo=UTC),
        ):
            with self.subTest(error=type(value).__name__):
                self.assertIsNone(_INVENTORY._utc_iso(value))

    def test_oversized_integer_state_is_rejected_before_string_conversion(self) -> None:
        snapshot = build_inventory(
            devices=[{"id": "device-1"}],
            entities=[{"entity_id": "sensor.huge", "device_id": "device-1"}],
            states={"sensor.huge": 10**5000},
        )

        entity = snapshot["devices"][0]["entities"][0]
        self.assertIsNone(entity["state"])
        self.assertEqual("missing", entity["availability"])
        json.dumps(snapshot, sort_keys=True, allow_nan=False)

    def test_oversized_integer_attribute_is_omitted_before_json_serialization(self) -> None:
        snapshot = build_inventory(
            devices=[{"id": "device-1"}],
            entities=[{"entity_id": "sensor.huge", "device_id": "device-1"}],
            states={
                "sensor.huge": {
                    "state": "on",
                    "attributes": {
                        "friendly_name": 10**5000,
                        "icon": 42,
                        "state_class": True,
                        "device_class": 1.5,
                    },
                }
            },
        )

        entity = snapshot["devices"][0]["entities"][0]
        self.assertEqual(
            {"device_class": 1.5, "icon": 42, "state_class": True},
            entity["safe_attributes"],
        )
        self.assertTrue(entity["projection"]["attributes_omitted"])
        json.dumps(snapshot, sort_keys=True, allow_nan=False)

    def test_snapshot_fails_closed_for_sensitive_nested_and_oversized_attributes(self) -> None:
        snapshot = build_inventory(
            devices=[
                {
                    "id": "device-1",
                    "token": "fixture-device-token",
                    "password": "fixture-password",
                }
            ],
            entities=[{"entity_id": "sensor.safe", "device_id": "device-1"}],
            states={
                "sensor.safe": {
                    "state": "on",
                    "attributes": {
                        "friendly_name": "x" * 257,
                        "icon": {"nested": "fixture-nested-secret"},
                        "token": "fixture-state-token",
                        "api_key": "fixture-api-key",
                        "credential": ["fixture-credential"],
                    },
                }
            },
        )

        entity = snapshot["devices"][0]["entities"][0]
        self.assertEqual({}, entity["safe_attributes"])
        self.assertTrue(entity["projection"]["attributes_omitted"])
        serialized = json.dumps(snapshot, sort_keys=True, allow_nan=False).lower()
        for forbidden in (
            "token",
            "password",
            "api_key",
            "credential",
            "fixture-device-token",
            "fixture-password",
            "fixture-state-token",
            "fixture-api-key",
            "fixture-credential",
            "fixture-nested-secret",
        ):
            self.assertNotIn(forbidden, serialized)

    def test_duplicate_registry_ids_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "duplicate device id: device-1"):
            build_inventory(devices=[{"id": "device-1"}, {"id": " device-1 "}])

    def test_snapshot_is_deterministic_and_json_serializable(self) -> None:
        devices = [{"id": "b", "labels": {"z", "a"}}, {"id": "a"}]
        entities = [
            {"entity_id": "sensor.b", "device_id": "b"},
            {"entity_id": "sensor.a", "device_id": "a"},
        ]
        first = build_inventory(devices=devices, entities=entities)
        second = build_inventory(devices=reversed(devices), entities=reversed(entities))

        self.assertEqual(first, second)
        json.dumps(first, allow_nan=False)


class InventoryPerformanceTests(unittest.TestCase):
    def test_reproducible_fifty_device_inventory_completes_under_one_second(self) -> None:
        devices = [
            {"id": f"device-{index:02d}", "area_id": f"area-{index % 5}"} for index in range(50)
        ]
        entities = [
            {
                "id": f"registry-{index:03d}",
                "entity_id": f"sensor.device_{index // 3:02d}_{index % 3}",
                "device_id": f"device-{index // 3:02d}",
            }
            for index in range(150)
        ]
        areas = [{"id": f"area-{index}", "name": f"Area {index}"} for index in range(5)]
        states = {entity["entity_id"]: "on" for entity in entities}

        started = time.perf_counter()
        snapshot = build_inventory(devices=devices, entities=entities, areas=areas, states=states)
        elapsed = time.perf_counter() - started

        self.assertEqual(50, snapshot["counts"]["devices"])
        self.assertEqual(150, snapshot["counts"]["entities"])
        self.assertLess(elapsed, 1.0, f"50-device build took {elapsed:.6f}s")


if __name__ == "__main__":
    unittest.main()
