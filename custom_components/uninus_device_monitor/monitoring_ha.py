"""Explicit entity selection; discovery is never part of normal monitoring."""

import time
from copy import deepcopy
from uuid import uuid4

from .alerting import ConflictError, StorageError, _require
from .const import DOMAIN


async def trusted_user(hass, user_id):
    """Reload connection principals before any selected runtime lookup."""
    from homeassistant.exceptions import Unauthorized

    user = None if not user_id else await hass.auth.async_get_user(user_id)
    if user is None or not user.is_active or user.system_generated:
        raise Unauthorized()
    return user


async def trusted_admin(hass, user_id):
    """Always reload the human identity; a stale connection role is not authority."""
    from homeassistant.exceptions import Unauthorized

    user = await trusted_user(hass, user_id)
    if not user.is_admin:
        raise Unauthorized()
    return user


def registry_entry(hass, row):
    from homeassistant.helpers import entity_registry as er

    if row["registry_id"] is None:
        return None
    return er.async_get(hass).entities.get_entry(row["registry_id"])


def source_domains(hass, entry):
    if entry is None:
        return []
    domains = {entry.platform} if entry.platform else set()
    entry_id = getattr(entry, "config_entry_id", None)
    config = hass.config_entries.async_get_entry(entry_id) if entry_id else None
    if config is not None and isinstance(config.domain, str):
        domains.add(config.domain)
    return sorted(value[:128] for value in domains if isinstance(value, str) and value)


def project_row(hass, row):
    entry = registry_entry(hass, row)
    entity_id = entry.entity_id if entry is not None else row["entity_id"]
    missing = row["tombstoned"] or (row["registry_id"] is not None and entry is None)
    if row["registry_id"] is None and hass.states.get(entity_id) is None:
        missing = True
    return {
        "key": row["key"],
        "registry_id": row["registry_id"],
        "entity_id": entity_id,
        "name": str(
            (entry.name or entry.original_name or entity_id) if entry is not None else entity_id
        )[:256],
        "device_id": entry.device_id if entry is not None else None,
        "source_domains": source_domains(hass, entry),
        "missing": bool(missing),
        "disabled": bool(entry is not None and entry.disabled_by is not None),
        "tombstoned": row["tombstoned"],
    }


def monitoring_snapshot(hass, user, runtime):
    from homeassistant.auth.permissions.const import POLICY_READ

    if runtime is None:
        return dict(
            schema_version=2,
            revision=0,
            available=False,
            error="not_loaded",
            confirmed=False,
            entities=[],
        )
    engine = runtime.engine
    rows = []
    if engine.available and not engine.stopped and not engine.paused:
        for row in engine.document["monitoring"]["entities"]:
            entry = registry_entry(hass, row)
            entity_id = entry.entity_id if entry is not None else row["entity_id"]
            if not user.permissions.check_entity(entity_id, POLICY_READ):
                continue
            if not user.is_admin and (
                row["tombstoned"]
                or (row["registry_id"] is not None and entry is None)
            ):
                continue
            projected = project_row(hass, row)
            if user.is_admin or not projected["missing"]:
                rows.append(projected)
    return dict(
        schema_version=2,
        revision=engine.document["revision"],
        available=engine.available and not engine.stopped and not engine.paused,
        error=engine.error,
        confirmed=engine.document["monitoring"]["confirmed"],
        entities=rows,
    )


class CatalogExpired(ValueError):
    """A principal-bound discovery draft is no longer usable."""


class Catalogs:
    def __init__(self, hass):
        self.hass = hass
        self.items = {}
        self.clock = time.monotonic

    def get(self, principal, catalog_id):
        item = self.items.get(catalog_id)
        if item is None or item["principal"] != principal or self.clock() - item["created"] >= 300:
            raise CatalogExpired()
        return item

    def invalidate_state(self, entity_id):
        """Invalidate only identities in bounded, still-active discovery drafts."""
        self.items = {
            key: item for key, item in self.items.items()
            if self.clock() - item["created"] < 300
        }
        for item in self.items.values():
            item["invalid_keys"].update(
                row["key"] for row in item["rows"]
                if row["registry_id"] is None and row["entity_id"] == entity_id
            )

    def page(self, principal, catalog_id=None, cursor=None):
        from homeassistant.helpers import entity_registry as er

        if catalog_id is None:
            _require(cursor is None)
            self.items = {
                key: value
                for key, value in self.items.items()
                if self.clock() - value["created"] < 300
            }
            owned = [key for key, value in self.items.items() if value["principal"] == principal]
            if len(owned) >= 2:
                del self.items[owned[0]]
            rows = []
            registered = set()
            for entry in er.async_get(self.hass).entities.values():
                registered.add(entry.entity_id)
                rows.append(
                    project_row(
                        self.hass,
                        dict(
                            key="registry:" + entry.id,
                            registry_id=entry.id,
                            entity_id=entry.entity_id,
                            tombstoned=False,
                        ),
                    )
                )
                _require(len(rows) <= 5000)
            runtime = self.hass.data.get(DOMAIN, {}).get("alerting_runtime")
            selected = {
                row["entity_id"]: row["key"]
                for row in (runtime.engine.document["monitoring"]["entities"] if runtime else ())
                if row["registry_id"] is None
                and not row["tombstoned"]
                and row["key"] not in runtime.invalid_identity_keys
            }
            for state in self.hass.states.async_all():
                if state.entity_id not in registered:
                    rows.append(
                        project_row(
                            self.hass,
                            dict(
                                key=selected.get(state.entity_id) or "state:" + uuid4().hex,
                                registry_id=None,
                                entity_id=state.entity_id,
                                tombstoned=False,
                            ),
                        )
                    )
                    _require(len(rows) <= 5000)
            rows.sort(key=lambda row: (row["entity_id"], row["key"]))
            catalog_id = uuid4().hex
            item = {"principal": principal, "created": self.clock(), "rows": rows,
                    "cursors": {}, "invalid_keys": set()}
            self.items[catalog_id] = item
            offset = 0
        else:
            item = self.get(principal, catalog_id)
            _require(type(cursor) is str and cursor in item["cursors"])
            offset = item["cursors"][cursor]
        rows = item["rows"]
        end = offset + 200
        next_cursor = None
        if end < len(rows):
            next_cursor = uuid4().hex
            item["cursors"][next_cursor] = end
        return dict(
            catalog_id=catalog_id,
            rows=deepcopy(rows[offset:end]),
            total=len(rows),
            next_cursor=next_cursor,
            complete=end >= len(rows),
        )

    def resolve(self, principal, catalog_id, key):
        item = self.get(principal, catalog_id)
        row = next((row for row in item["rows"] if row["key"] == key), None)
        _require(row is not None and key not in item["invalid_keys"])
        entry = registry_entry(self.hass, row)
        from homeassistant.helpers import entity_registry as er

        if row["registry_id"] is not None:
            _require(entry is not None)
            entity_id = entry.entity_id
        else:
            _require(
                er.async_get(self.hass).async_get(row["entity_id"]) is None
                and self.hass.states.get(row["entity_id"]) is not None
            )
            entity_id = row["entity_id"]
        return dict(key=key, registry_id=row["registry_id"], entity_id=entity_id, tombstoned=False)


def async_register_monitoring_websocket(hass):
    import voluptuous as vol
    from homeassistant.components import websocket_api
    from homeassistant.exceptions import Unauthorized

    catalogs = Catalogs(hass)
    hass.data.setdefault(DOMAIN, {})["monitoring_catalogs"] = catalogs

    async def handle(hass, connection, msg, operation):
        try:
            user = await (
                trusted_user(hass, connection.user.id)
                if operation == "monitoring"
                else trusted_admin(hass, connection.user.id)
            )
            runtime = hass.data.get(DOMAIN, {}).get("alerting_runtime")
            if operation == "monitoring_catalog":
                connection.send_result(
                    msg["id"], catalogs.page(user.id, msg.get("catalog_id"), msg.get("cursor"))
                )
                return
            if operation == "save_monitoring":
                if runtime is None:
                    raise StorageError("Monitoring unavailable")
                keys = msg["entity_keys"]
                _require(
                    type(keys) is list
                    and len(keys) <= 5000
                    and all(type(key) is str and 1 <= len(key) <= 300 for key in keys)
                )
                _require(len(set(keys)) == len(keys))
                admitted_rows = None

                async def admission():
                    nonlocal admitted_rows
                    # Source lock is held. No yield separates fresh authority and
                    # candidate identity resolution from the engine's write admission.
                    await trusted_admin(hass, user.id)
                    runtime.engine._check_revision(msg["expected_revision"])
                    old = {
                        row["key"]: row
                        for row in runtime.engine.document["monitoring"]["entities"]
                    }
                    rows = [
                        old[key] if key in old
                        else catalogs.resolve(user.id, msg.get("catalog_id"), key)
                        for key in keys
                    ]
                    from homeassistant.helpers import entity_registry as er

                    live_targets = set()
                    for row in rows:
                        if row["tombstoned"] or row["key"] in runtime.invalid_identity_keys:
                            continue
                        entry = registry_entry(hass, row)
                        if row["registry_id"] is not None:
                            if entry is None:
                                continue
                            entity_id = entry.entity_id
                        else:
                            entity_id = row["entity_id"]
                            if (er.async_get(hass).async_get(entity_id) is not None
                                    or hass.states.get(entity_id) is None):
                                continue
                        _require(entity_id not in live_targets)
                        live_targets.add(entity_id)
                    # The existing removal listener must also see newly admitted
                    # rows during physical I/O, before they become the document.
                    runtime.admitting_identity_rows = rows
                    admitted_rows = rows
                    return rows

                try:
                    await runtime.engine.async_save_monitoring(
                        [], msg["expected_revision"], admission=admission
                    )
                finally:
                    if runtime.admitting_identity_rows is admitted_rows:
                        runtime.admitting_identity_rows = []
                runtime._notify()
            if runtime is not None:
                await runtime.async_refresh_identities()
            connection.send_result(msg["id"], monitoring_snapshot(hass, user, runtime))
        except CatalogExpired:
            connection.send_error(
                msg["id"], "catalog_expired", "Discovery expired; refresh candidates"
            )
        except Unauthorized:
            connection.send_error(msg["id"], "unauthorized", "Administrator required")
        except ConflictError:
            connection.send_error(msg["id"], "conflict", "Revision conflict; refresh before saving")
        except StorageError:
            connection.send_error(msg["id"], "storage_unavailable", "Monitoring unavailable")
        except (ValueError, TypeError, KeyError, OverflowError):
            connection.send_error(msg["id"], "validation_error", "Invalid monitoring data")
        except Exception:
            connection.send_error(msg["id"], "internal_error", "Monitoring request failed")

    @websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/monitoring"})
    @websocket_api.async_response
    async def monitoring(hass, connection, msg):
        await handle(hass, connection, msg, "monitoring")

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/save_monitoring",
            vol.Required("expected_revision"): object,
            vol.Required("entity_keys"): object,
            vol.Optional("catalog_id"): str,
        }
    )
    @websocket_api.async_response
    async def save_monitoring(hass, connection, msg):
        await handle(hass, connection, msg, "save_monitoring")

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/monitoring_catalog",
            vol.Optional("catalog_id"): str,
            vol.Optional("cursor"): str,
        }
    )
    @websocket_api.async_response
    async def monitoring_catalog(hass, connection, msg):
        await handle(hass, connection, msg, "monitoring_catalog")

    for command in (monitoring, save_monitoring, monitoring_catalog):
        websocket_api.async_register_command(hass, command)
