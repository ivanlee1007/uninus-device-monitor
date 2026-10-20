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
    from homeassistant.helpers import label_registry as lr

    from .const import CONF_AREA_IDS, CONF_DEVICE_IDS, CONF_LABEL_IDS, WS_TYPE_INVENTORY
    from .inventory import build_inventory

    @websocket_api.websocket_command(
        {
            vol.Required("type"): WS_TYPE_INVENTORY,
            vol.Optional(CONF_DEVICE_IDS): [str],
            vol.Optional(CONF_AREA_IDS): [str],
            vol.Optional(CONF_LABEL_IDS): [str],
            vol.Optional("entity_ids"): [str],
        }
    )
    @websocket_api.async_response
    async def websocket_inventory(
        hass: Any, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
    ) -> None:
        from homeassistant.exceptions import Unauthorized

        from .const import DOMAIN
        from .monitoring_ha import trusted_user

        try:
            user = await trusted_user(hass, connection.user.id)
        except Unauthorized:
            connection.send_error(msg["id"], "unauthorized", "Active user required")
            return
        runtime = hass.data.get(DOMAIN, {}).get("alerting_runtime")
        if (
            runtime is None
            or not runtime.engine.available
            or runtime.engine.paused
            or runtime.engine.stopped
            or not runtime.engine.document["monitoring"]["confirmed"]
        ):
            connection.send_result(msg["id"], build_inventory())
            return
        from .monitoring_ha import registry_entry, source_domains

        device_registry = dr.async_get(hass)
        area_registry = ar.async_get(hass)
        label_registry = lr.async_get(hass)
        entities, states, devices, areas, labels = [], [], {}, {}, {}
        device_domains = {}
        for row in runtime.engine.document["monitoring"]["entities"]:
            if row["tombstoned"] or row["key"] in runtime.invalid_identity_keys:
                continue
            entry = registry_entry(hass, row)
            if row["registry_id"] is not None and entry is None:
                continue
            entity_id = entry.entity_id if entry is not None else row["entity_id"]
            if "entity_ids" in msg and entity_id not in msg["entity_ids"]:
                continue
            if not user.permissions.check_entity(entity_id, POLICY_READ):
                continue
            entity = (
                entry_to_dict(entry, _ENTITY_FIELDS)
                if entry is not None
                else {"entity_id": entity_id}
            )
            entities.append(entity)
            state = hass.states.get(entity_id)
            if state is not None:
                states.extend(project_visible_states([state], {entity_id}))
            device_id = entity.get("device_id")
            if (
                device_id is not None
                and (device := device_registry.async_get(device_id)) is not None
            ):
                devices[device_id] = entry_to_dict(
                    device, tuple(field for field in _DEVICE_FIELDS if field != "config_entries")
                )
                device_domains.setdefault(device_id, set()).update(source_domains(hass, entry))
            for item in (entity, devices.get(device_id, {})):
                area_id = item.get("area_id")
                if area_id and (area := area_registry.async_get_area(area_id)) is not None:
                    areas[area_id] = entry_to_dict(area, _AREA_FIELDS)
                for label_id in item.get("labels") or ():
                    if (label := label_registry.async_get_label(label_id)) is not None:
                        labels[label_id] = entry_to_dict(label, _LABEL_FIELDS)
        for device_id, device in devices.items():
            device["integration_domains"] = sorted(device_domains.get(device_id, ()))
        for area in areas.values():
            for label_id in area.get("labels") or ():
                if (label := label_registry.async_get_label(label_id)) is not None:
                    labels[label_id] = entry_to_dict(label, _LABEL_FIELDS)
        snapshot = build_inventory(
            devices=devices.values(),
            entities=entities,
            areas=areas.values(),
            labels=labels.values(),
            states=states,
            device_ids=msg.get(CONF_DEVICE_IDS),
            area_ids=msg.get(CONF_AREA_IDS),
            label_ids=msg.get(CONF_LABEL_IDS),
        )
        connection.send_result(msg["id"], snapshot)

    websocket_api.async_register_command(hass, websocket_inventory)
