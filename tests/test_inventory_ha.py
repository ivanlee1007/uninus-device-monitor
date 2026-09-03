"""Pure contract checks for the Home Assistant inventory adapter boundary."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

_ADAPTER_PATH = (
    Path(__file__).parents[1] / "custom_components" / "uninus_device_monitor" / "inventory_ha.py"
)
_SPEC = importlib.util.spec_from_file_location("uninus_device_monitor_inventory_ha", _ADAPTER_PATH)
if _SPEC is None or _SPEC.loader is None:  # pragma: no cover
    raise RuntimeError(f"Cannot load inventory adapter from {_ADAPTER_PATH}")
_ADAPTER = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _ADAPTER
_SPEC.loader.exec_module(_ADAPTER)

entry_to_dict = _ADAPTER.entry_to_dict
select_visible_registry_data = _ADAPTER.select_visible_registry_data


class InventoryAdapterTests(unittest.TestCase):
    def test_official_registry_fields_include_labels(self) -> None:
        entry = SimpleNamespace(id="device-1", name="Pump", labels={"critical"})

        self.assertEqual(
            {"id": "device-1", "name": "Pump", "labels": {"critical"}},
            entry_to_dict(entry, ("id", "name", "labels")),
        )

    def test_non_admin_only_receives_registry_data_for_readable_entities(self) -> None:
        devices = [
            {"id": "visible-device", "area_id": "visible-area", "labels": ["visible-label"]},
            {"id": "secret-device", "area_id": "secret-area", "labels": ["secret-label"]},
        ]
        entities = [
            {"entity_id": "sensor.visible", "device_id": "visible-device", "labels": []},
            {"entity_id": "sensor.secret", "device_id": "secret-device", "labels": []},
        ]
        areas = [
            {"id": "visible-area", "labels": ["area-label"]},
            {"id": "secret-area", "labels": ["secret-label"]},
        ]
        labels = [
            {"label_id": "visible-label"},
            {"label_id": "area-label"},
            {"label_id": "secret-label"},
        ]

        selected = select_visible_registry_data(
            devices=devices,
            entities=entities,
            areas=areas,
            labels=labels,
            can_read_entity=lambda entity_id: entity_id == "sensor.visible",
            include_all=False,
        )

        self.assertEqual(["visible-device"], [item["id"] for item in selected["devices"]])
        self.assertEqual(["sensor.visible"], [item["entity_id"] for item in selected["entities"]])
        self.assertEqual(["visible-area"], [item["id"] for item in selected["areas"]])
        self.assertEqual(
            ["area-label", "visible-label"],
            sorted(item["label_id"] for item in selected["labels"]),
        )


if __name__ == "__main__":
    unittest.main()
