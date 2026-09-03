"""Pure, deterministic Device/Entity/Area registry inventory builder."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

SCHEMA_VERSION = 1
_UNAVAILABLE_STATES = {"unavailable", "unknown"}


def build_inventory(
    *,
    devices: Iterable[Mapping[str, Any]] = (),
    entities: Iterable[Mapping[str, Any]] = (),
    areas: Iterable[Mapping[str, Any]] = (),
    labels: Iterable[Mapping[str, Any]] = (),
    states: Mapping[str, Any] | Iterable[Mapping[str, Any]] = (),
    device_ids: Iterable[str] | str | None = None,
    area_ids: Iterable[str] | str | None = None,
    label_ids: Iterable[str] | str | None = None,
) -> dict[str, Any]:
    """Build a versioned JSON-compatible inventory snapshot.

    Filter categories are combined with AND, values within a category with OR.
    A device's label set is the union of device, entity, device-area, and
    effective entity-area labels. Entity area overrides its device area.
    """
    filters = {
        "device_ids": _normalize_filter(device_ids),
        "area_ids": _normalize_filter(area_ids),
        "label_ids": _normalize_filter(label_ids),
    }
    normalized_areas = sorted(
        (_normalize_area(area) for area in areas), key=lambda item: item["area_id"]
    )
    areas_by_id = {area["area_id"]: area for area in normalized_areas}
    normalized_labels = sorted(
        (_normalize_label(label) for label in labels), key=lambda item: item["label_id"]
    )
    states_by_entity = _normalize_states(states)
    normalized_devices = sorted(
        (_normalize_device(device, areas_by_id) for device in devices),
        key=lambda item: item["device_id"],
    )
    _reject_duplicates(normalized_devices, "device_id", "device")
    devices_by_id = {device["device_id"]: device for device in normalized_devices}
    orphan_entities: list[dict[str, Any]] = []

    for source in entities:
        entity = _normalize_entity(source, areas_by_id)
        _apply_state(entity, states_by_entity)
        device = devices_by_id.get(entity["device_id"])
        if device is None:
            entity["orphan_reason"] = (
                "no_device" if entity["device_id"] is None else "missing_device"
            )
            orphan_entities.append(entity)
            continue
        if entity["area"] is None:
            entity["area"] = device["area"]
        device["entities"].append(entity)

    for device in normalized_devices:
        device["entities"].sort(key=lambda item: item["entity_id"])
        area_labels = _labels_for_area(device["area"])
        entity_labels = {
            label_id
            for entity in device["entities"]
            for label_id in set(entity["labels"]) | _labels_for_area(entity["area"])
        }
        device["matched_label_ids"] = sorted(set(device["labels"]) | area_labels | entity_labels)
        device["matched_area_ids"] = sorted(
            {
                area["area_id"]
                for area in [device["area"], *(entity["area"] for entity in device["entities"])]
                if area is not None
            }
        )

    normalized_devices = [
        device for device in normalized_devices if _device_matches(device, filters)
    ]
    orphan_entities = sorted(
        (entity for entity in orphan_entities if _orphan_matches(entity, filters)),
        key=lambda item: item["entity_id"],
    )
    all_entities = [
        entity for device in normalized_devices for entity in device["entities"]
    ] + orphan_entities

    return {
        "schema_version": SCHEMA_VERSION,
        "filters": filters,
        "areas": normalized_areas,
        "labels": normalized_labels,
        "devices": normalized_devices,
        "orphan_entities": orphan_entities,
        "counts": {
            "devices": len(normalized_devices),
            "entities": len(all_entities),
            "orphan_entities": len(orphan_entities),
            "disabled_entities": sum(entity["disabled"] for entity in all_entities),
            "unavailable_entities": sum(
                entity["availability"] == "unavailable" for entity in all_entities
            ),
            "missing_state_entities": sum(
                entity["availability"] == "missing" for entity in all_entities
            ),
        },
    }


def _normalize_area(source: Mapping[str, Any]) -> dict[str, Any]:
    area_id = _text(source.get("id"))
    if area_id is None:
        raise ValueError("area id must be a non-empty string")
    return {
        "area_id": area_id,
        "name": _text(source.get("name")) or area_id,
        "labels": _normalize_ids(source.get("labels")),
    }


def _normalize_label(source: Mapping[str, Any]) -> dict[str, Any]:
    label_id = _text(source.get("label_id")) or _text(source.get("id"))
    if label_id is None:
        raise ValueError("label id must be a non-empty string")
    return {"label_id": label_id, "name": _text(source.get("name")) or label_id}


def _normalize_device(
    source: Mapping[str, Any], areas: Mapping[str, dict[str, Any]]
) -> dict[str, Any]:
    device_id = _text(source.get("id"))
    if device_id is None:
        raise ValueError("device id must be a non-empty string")
    area_id = _text(source.get("area_id"))
    return {
        "device_id": device_id,
        "name": _text(source.get("name_by_user")) or _text(source.get("name")) or device_id,
        "manufacturer": _text(source.get("manufacturer")),
        "model": _text(source.get("model")),
        "sw_version": _text(source.get("sw_version")),
        "hw_version": _text(source.get("hw_version")),
        "area": _area_reference(area_id, areas),
        "labels": _normalize_ids(source.get("labels")),
        "disabled": source.get("disabled_by") is not None,
        "entities": [],
    }


def _normalize_entity(
    source: Mapping[str, Any], areas: Mapping[str, dict[str, Any]]
) -> dict[str, Any]:
    entity_id = _text(source.get("entity_id"))
    if entity_id is None:
        raise ValueError("entity_id must be a non-empty string")
    area_id = _text(source.get("area_id"))
    return {
        "registry_id": _text(source.get("id")),
        "entity_id": entity_id,
        "device_id": _text(source.get("device_id")),
        "name": _text(source.get("name")) or _text(source.get("original_name")) or entity_id,
        "platform": _text(source.get("platform")),
        "domain": entity_id.partition(".")[0],
        "area": _area_reference(area_id, areas),
        "labels": _normalize_ids(source.get("labels")),
        "disabled": source.get("disabled_by") is not None,
        "availability": "missing",
        "state": None,
    }


def _area_reference(
    area_id: str | None, areas: Mapping[str, dict[str, Any]]
) -> dict[str, Any] | None:
    if area_id is None:
        return None
    area = areas.get(area_id)
    if area is None:
        return {"area_id": area_id, "name": area_id, "labels": []}
    return dict(area)


def _labels_for_area(area: dict[str, Any] | None) -> set[str]:
    return set() if area is None else set(area["labels"])


def _normalize_filter(value: Iterable[str] | str | None) -> list[str]:
    if value is None:
        return []
    return _normalize_ids([value] if isinstance(value, str) else value)


def _normalize_ids(value: Any) -> list[str]:
    if value is None or isinstance(value, (str, bytes)):
        values = [value]
    else:
        try:
            values = list(value)
        except TypeError:
            values = [value]
    return sorted({_text(item) for item in values} - {None})


def _device_matches(device: dict[str, Any], filters: dict[str, list[str]]) -> bool:
    return (
        (not filters["device_ids"] or device["device_id"] in filters["device_ids"])
        and (
            not filters["area_ids"]
            or bool(set(device["matched_area_ids"]) & set(filters["area_ids"]))
        )
        and (
            not filters["label_ids"]
            or bool(set(device["matched_label_ids"]) & set(filters["label_ids"]))
        )
    )


def _orphan_matches(entity: dict[str, Any], filters: dict[str, list[str]]) -> bool:
    area_ids = [] if entity["area"] is None else [entity["area"]["area_id"]]
    label_ids = set(entity["labels"]) | _labels_for_area(entity["area"])
    return (
        not filters["device_ids"]
        and (not filters["area_ids"] or bool(set(area_ids) & set(filters["area_ids"])))
        and (not filters["label_ids"] or bool(label_ids & set(filters["label_ids"])))
    )


def _normalize_states(
    states: Mapping[str, Any] | Iterable[Mapping[str, Any]],
) -> dict[str, str]:
    normalized: dict[str, str] = {}
    if isinstance(states, Mapping):
        items = states.items()
    else:
        items = ((_text(item.get("entity_id")), item) for item in states)
    for entity_id, raw_state in items:
        clean_entity_id = _text(entity_id)
        if clean_entity_id is None:
            continue
        if isinstance(raw_state, Mapping):
            raw_state = raw_state.get("state")
        clean_state = _text(raw_state)
        if clean_state is not None:
            normalized[clean_entity_id] = clean_state
    return normalized


def _apply_state(entity: dict[str, Any], states: Mapping[str, str]) -> None:
    if entity["disabled"]:
        entity["availability"] = "disabled"
        return
    state = states.get(entity["entity_id"])
    if state is None:
        return
    entity["state"] = state
    entity["availability"] = "unavailable" if state.lower() in _UNAVAILABLE_STATES else "available"


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def _reject_duplicates(items: Iterable[dict[str, Any]], key: str, kind: str) -> None:
    seen: set[str] = set()
    for item in items:
        value = item[key]
        if value in seen:
            raise ValueError(f"duplicate {kind} id: {value}")
        seen.add(value)
