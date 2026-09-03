"""Contract tests for the pure registry inventory builder."""

from __future__ import annotations

import importlib.util
import json
import sys
import time
import unittest
from pathlib import Path

_INVENTORY_PATH = (
    Path(__file__).parents[1] / "custom_components" / "uninus_device_monitor" / "inventory.py"
)
_SPEC = importlib.util.spec_from_file_location(
    "uninus_device_monitor_pure_inventory", _INVENTORY_PATH
)
if _SPEC is None or _SPEC.loader is None:  # pragma: no cover
    raise RuntimeError(f"Cannot load inventory builder from {_INVENTORY_PATH}")
_INVENTORY = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _INVENTORY
_SPEC.loader.exec_module(_INVENTORY)

build_inventory = _INVENTORY.build_inventory


class InventoryIdentityTests(unittest.TestCase):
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

        self.assertEqual(1, snapshot["schema_version"])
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
