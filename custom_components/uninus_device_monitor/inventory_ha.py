"""Home Assistant registry adapter for the versioned inventory snapshot."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

_DEVICE_FIELDS = (
    "id",
    "name_by_user",
    "name",
    "manufacturer",
    "model",
    "sw_version",
    "hw_version",
    "area_id",
    "labels",
    "disabled_by",
    "config_entries",
)
_ENTITY_FIELDS = (
    "id",
    "entity_id",
    "device_id",
    "name",
    "original_name",
    "platform",
    "area_id",
    "labels",
    "disabled_by",
)
_AREA_FIELDS = ("id", "name", "labels")
_LABEL_FIELDS = ("label_id", "name")


def entry_to_dict(entry: Any, fields: Iterable[str]) -> dict[str, Any]:
    """Copy only allowlisted public registry fields; never expose credentials."""
    return {field: getattr(entry, field, None) for field in fields}


def project_integration_domains(
    devices: Iterable[Mapping[str, Any]], get_entry: Callable[[str], Any]
) -> list[dict[str, Any]]:
    """Resolve public integration domains and discard config-entry identifiers."""
    projected: list[dict[str, Any]] = []
    for source in devices:
        device = dict(source)
        config_entries = device.pop("config_entries", ()) or ()
        domains = {
            domain
            for entry_id in config_entries
            if (entry := get_entry(entry_id)) is not None
            if isinstance((domain := getattr(entry, "domain", None)), str) and domain
        }
        device["integration_domains"] = sorted(domains)
        projected.append(device)
    return projected


def project_visible_states(
    states: Iterable[Any], visible_entity_ids: set[str]
) -> list[dict[str, Any]]:
    """Copy state detail only after the caller has applied entity permissions."""
    return [
        {
            "entity_id": state.entity_id,
            "state": state.state,
            "last_changed": state.last_changed,
            "last_updated": state.last_updated,
            "attributes": state.attributes,
        }
        for state in states
        if state.entity_id in visible_entity_ids
    ]


def select_visible_registry_data(
    *,
    devices: Iterable[Mapping[str, Any]],
    entities: Iterable[Mapping[str, Any]],
    areas: Iterable[Mapping[str, Any]],
    labels: Iterable[Mapping[str, Any]],
    can_read_entity: Callable[[str], bool],
    include_all: bool,
) -> dict[str, list[Mapping[str, Any]]]:
    """Apply HA entity read permissions before exposing registry metadata."""
    device_list = list(devices)
    entity_list = list(entities)
    area_list = list(areas)
    label_list = list(labels)
    if include_all:
        return {
            "devices": device_list,
            "entities": entity_list,
            "areas": area_list,
            "labels": label_list,
        }

    visible_entities = [
        entity
        for entity in entity_list
        if isinstance(entity.get("entity_id"), str) and can_read_entity(entity["entity_id"])
    ]
    visible_device_ids = {
        entity.get("device_id") for entity in visible_entities if entity.get("device_id")
    }
    visible_devices = [device for device in device_list if device.get("id") in visible_device_ids]
    visible_area_ids = {
        item.get("area_id") for item in [*visible_devices, *visible_entities] if item.get("area_id")
    }
    visible_areas = [area for area in area_list if area.get("id") in visible_area_ids]
    visible_label_ids = {
        label_id
        for item in [*visible_devices, *visible_entities, *visible_areas]
        for label_id in (item.get("labels") or ())
        if isinstance(label_id, str)
    }
    visible_labels = [label for label in label_list if label.get("label_id") in visible_label_ids]
    return {
        "devices": visible_devices,
        "entities": visible_entities,
        "areas": visible_areas,
        "labels": visible_labels,
    }


def async_register_inventory_websocket(hass: Any) -> None:
    """Register an authenticated, non-admin inventory WebSocket command."""
    import voluptuous as vol
    from homeassistant.auth.permissions.const import POLICY_READ
    from homeassistant.components import websocket_api
    from homeassistant.helpers import area_registry as ar
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers import label_registry as lr

    from .const import CONF_AREA_IDS, CONF_DEVICE_IDS, CONF_LABEL_IDS, WS_TYPE_INVENTORY
    from .inventory import build_inventory

    @websocket_api.websocket_command(
        {
            vol.Required("type"): WS_TYPE_INVENTORY,
            vol.Optional(CONF_DEVICE_IDS): [str],
            vol.Optional(CONF_AREA_IDS): [str],
            vol.Optional(CONF_LABEL_IDS): [str],
        }
    )
    @websocket_api.async_response
    async def websocket_inventory(
        hass: Any, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
    ) -> None:
        device_registry = dr.async_get(hass)
        entity_registry = er.async_get(hass)
        area_registry = ar.async_get(hass)
        label_registry = lr.async_get(hass)
        registry_data = select_visible_registry_data(
            devices=[
                entry_to_dict(entry, _DEVICE_FIELDS) for entry in device_registry.devices.values()
            ],
            entities=[
                entry_to_dict(entry, _ENTITY_FIELDS) for entry in entity_registry.entities.values()
            ],
            areas=[entry_to_dict(entry, _AREA_FIELDS) for entry in area_registry.areas.values()],
            labels=[
                entry_to_dict(entry, _LABEL_FIELDS) for entry in label_registry.labels.values()
            ],
            can_read_entity=lambda entity_id: connection.user.permissions.check_entity(
                entity_id, POLICY_READ
            ),
            include_all=connection.user.is_admin,
        )
        visible_entity_ids = {entry["entity_id"] for entry in registry_data["entities"]}
        snapshot = build_inventory(
            devices=project_integration_domains(
                registry_data["devices"], hass.config_entries.async_get_entry
            ),
            entities=registry_data["entities"],
            areas=registry_data["areas"],
            labels=registry_data["labels"],
            states=project_visible_states(hass.states.async_all(), visible_entity_ids),
            device_ids=msg.get(CONF_DEVICE_IDS),
            area_ids=msg.get(CONF_AREA_IDS),
            label_ids=msg.get(CONF_LABEL_IDS),
        )
        connection.send_result(msg["id"], snapshot)

    websocket_api.async_register_command(hass, websocket_inventory)
