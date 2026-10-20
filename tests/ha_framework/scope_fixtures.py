"""Explicit native scope fixtures; never used by production setup."""

from copy import deepcopy

from homeassistant.auth import auth_manager_from_config
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.helpers import entity_registry as er

KEYS = {}


async def seed_scope(hass, engine, entity_ids=("sensor.framework_temperature",), *, persist=True):
    """Seed confirmed revision-zero rows so old CAS assertions remain meaningful."""
    from homeassistant.helpers import device_registry as dr

    if "device_registry" not in hass.data:
        dr.async_setup(hass)
    if not hasattr(dr.async_get(hass), "devices"):
        await dr.async_get(hass).async_load()
    if not hasattr(hass, "auth"):
        hass.auth = await auth_manager_from_config(hass, [], [])
    users = await hass.auth.async_get_users()
    user = next((u for u in users if u.is_active and u.is_admin and not u.system_generated), None)
    if user is None:
        user = await hass.auth.async_create_user(
            "Explicit fixture owner", group_ids=[GROUP_ID_ADMIN]
        )
    registry = er.async_get(hass)
    if not hasattr(registry, "entities"):
        await registry.async_load()
    rows = []
    for entity_id in entity_ids:
        domain, name = entity_id.split(".")
        entry = registry.async_get(entity_id)
        if entry is None:
            entry = registry.async_get_or_create(
                domain, "scope_fixture", entity_id, suggested_object_id=name
            )
        assert entry.entity_id == entity_id
        KEYS[entity_id] = "registry:" + entry.id
        rows.append(
            dict(key=KEYS[entity_id], registry_id=entry.id, entity_id=entity_id, tombstoned=False)
        )
    document = deepcopy(engine.document)
    document["monitoring"] = dict(confirmed=True, entities=rows)
    if persist:
        await engine._publish(document)
    else:
        # Initial configured runtime fixture, while preserving absent-disk probes.
        engine.document = document
    return user
