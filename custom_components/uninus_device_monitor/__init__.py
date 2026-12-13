"""UNiNUS Device Monitoring Center integration."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import ATTR_ENTITY_ID, Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

from .alerting_ha import AlertRuntime, async_register_alerting_websocket
from .const import (
    CONF_STALE_AFTER_SECONDS,
    CONF_WARNING,
    DEFAULT_STALE_AFTER_SECONDS,
    DOMAIN,
    SERVICE_EVALUATE_HEALTH,
)
from .health import evaluate_health
from .inventory_ha import async_register_inventory_websocket
from .operations_ha import (
    async_create_operations_engine,
    async_register_operations_service,
    async_register_operations_websocket,
)
from .rule_notifications_ha import (
    async_create_rule_notifications,
    async_register_rule_notifications,
    deny_notification,
)

PLATFORMS = [Platform.SENSOR]

_SERVICE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_id,
        vol.Optional(CONF_STALE_AFTER_SECONDS, default=DEFAULT_STALE_AFTER_SECONDS): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=86400)
        ),
        vol.Optional(CONF_WARNING, default=False): cv.boolean,
    }
)


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Serve the bundled card and register the vertical-slice service."""
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                f"/{DOMAIN}",
                str(Path(__file__).parent / "www"),
                cache_headers=False,
            )
        ]
    )
    from .action_services_ha import async_register_action_services_websocket
    from .history_ha import async_register_history_websocket
    from .monitoring_ha import async_register_monitoring_websocket

    async_register_action_services_websocket(hass)
    async_register_monitoring_websocket(hass)
    async_register_inventory_websocket(hass)
    async_register_alerting_websocket(hass)
    async_register_operations_service(hass)
    async_register_operations_websocket(hass)
    async_register_rule_notifications(hass)
    async_register_history_websocket(hass)
    return True


async def _ensure_lovelace_card_resource(hass: HomeAssistant) -> None:
    """Register the card's Lovelace resource once (idempotent, best-effort).

    Marketplace and HACS installs do not register card resources, so without
    this the installed card stays invisible to dashboards. Matching is by
    path ignoring any ``?v=`` query, so version bumps and re-registrations
    never create duplicates. Failures never break entry setup.
    """
    try:
        from homeassistant.components.lovelace.const import LOVELACE_DATA
    except Exception:  # noqa: BLE001 - mock/stub environments without lovelace
        return

    data = hass.data.get(LOVELACE_DATA)
    collection = getattr(data, "resources", None)
    if collection is None:
        return
    path = f"/{DOMAIN}/uninus-device-monitor-card.js"
    try:
        items = collection.async_items()
    except Exception:  # noqa: BLE001 - best-effort registration
        return
    for item in items:
        url = item.get("url", "") if isinstance(item, dict) else ""
        if url.split("?", 1)[0] == path:
            return
    try:
        await collection.async_create_item({"url": path, "res_type": "module"})
    except Exception as err:  # noqa: BLE001 - best-effort registration
        _LOGGER.warning("could not register Lovelace card resource: %s", err)


async def async_setup_entry(hass: HomeAssistant, entry: Any) -> bool:
    """Own one durable engine and its subscriptions through the config entry."""
    data = hass.data.setdefault(DOMAIN, {})
    lock = data.setdefault("alerting_setup_lock", asyncio.Lock())
    async with lock:
        if data.get("alerting_runtime") is not None:
            return False  # The config flow is singleton; never create duplicate evaluators.
        runtime = AlertRuntime(hass)
        runtime.engine.notification_gate = deny_notification
        entry.runtime_data = runtime
        data["alerting_runtime"] = runtime
        operations = None
        try:
            await runtime.async_prepare()
            operations = await async_create_operations_engine(hass, runtime.engine)
            data["operations_engine"] = operations
            runtime.operations_engine = operations
            await async_create_rule_notifications(hass, runtime, entry)
            await runtime.async_start(prepared=True)
            await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        except BaseException:
            runtime.stop()
            await runtime.async_shutdown()
            if data.get("alerting_runtime") is runtime:
                data.pop("alerting_runtime", None)
            if operations is not None and data.get("operations_engine") is operations:
                data.pop("operations_engine", None)
            policy = runtime.policy_engine
            if policy is not None and data.get("rule_notifications_engine") is policy:
                data.pop("rule_notifications_engine", None)
            if entry.runtime_data is runtime:
                entry.runtime_data = None
            raise
        entry.async_on_unload(runtime.stop)

        # Idempotent re-registration: async_unload_entry removes these on the
        # last-entry unload, so a re-add must restore them (has_service guards
        # make the async_setup process-level fallback a no-op here).
        async_register_operations_service(hass)
        async_register_rule_notifications(hass)
        await _ensure_lovelace_card_resource(hass)

        async def async_evaluate_health(call: ServiceCall) -> dict[str, Any]:
            from homeassistant.auth.permissions.const import POLICY_READ
            from homeassistant.exceptions import ServiceValidationError

            from .monitoring_ha import registry_entry

            entity_id = call.data[ATTR_ENTITY_ID]
            runtime = hass.data.get(DOMAIN, {}).get("alerting_runtime")
            user = (
                None
                if not call.context.user_id
                else await hass.auth.async_get_user(call.context.user_id)
            )
            permitted = (
                user is not None
                and user.is_active
                and user.permissions.check_entity(entity_id, POLICY_READ)
            )
            selected = False
            if (
                permitted
                and runtime is not None
                and runtime.engine.available
                and not runtime.engine.stopped
                and not runtime.engine.paused
                and runtime.engine.document["monitoring"]["confirmed"]
            ):
                for row in runtime.engine.document["monitoring"]["entities"]:
                    if row["tombstoned"] or row["key"] in runtime.invalid_identity_keys:
                        continue
                    reg_entry = registry_entry(hass, row)
                    if row["registry_id"] is not None and reg_entry is None:
                        continue
                    if (
                        reg_entry.entity_id
                        if reg_entry is not None
                        else row["entity_id"]
                    ) == entity_id:
                        selected = True
                        break
            if not selected:
                raise ServiceValidationError("Entity is not monitored or unavailable")
            state = hass.states.get(entity_id)
            assessment = evaluate_health(
                state=None if state is None else state.state,
                last_seen=None if state is None else state.last_updated,
                now=dt_util.utcnow(),
                stale_after=timedelta(seconds=call.data[CONF_STALE_AFTER_SECONDS]),
                warning=call.data[CONF_WARNING],
            )
            return {
                "entity_id": entity_id,
                "level": assessment.level.value,
                "reasons": list(assessment.reasons),
                "persistent_alert_created": False,
            }

        if not hass.services.has_service(DOMAIN, SERVICE_EVALUATE_HEALTH):
            hass.services.async_register(
                DOMAIN,
                SERVICE_EVALUATE_HEALTH,
                async_evaluate_health,
                schema=_SERVICE_SCHEMA,
                supports_response=SupportsResponse.ONLY,
            )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: Any) -> bool:
    """Serialize owner takedown with setup, keeping refused unload resumable."""
    data = hass.data.setdefault(DOMAIN, {})
    lock = data.setdefault("alerting_setup_lock", asyncio.Lock())
    async with lock:
        runtime = entry.runtime_data
        operations = data.get("operations_engine")
        policy = getattr(runtime, "policy_engine", None)
        runtime.pause()
        unload_ok = False
        try:
            try:
                await runtime.async_drain()
                unloaded = await hass.config_entries.async_unload_platforms(
                    entry, PLATFORMS
                )
            except BaseException:
                runtime.resume()
                raise
            if not unloaded:
                runtime.resume()
                return False
            await runtime.async_shutdown()
            unload_ok = True
        finally:
            # Official contract (core PR #138522 / contributors config-entries
            # blog): during async_unload_entry the entry state is
            # UNLOAD_IN_PROGRESS, so async_loaded_entries excludes the entry
            # being unloaded; an empty list means the last loaded entry is
            # going away -> release shared services. Only on a successful
            # unload: refused/raising unloads keep the entry resumable, so the
            # services must survive for a later reload.
            if unload_ok and not hass.config_entries.async_loaded_entries(DOMAIN):
                for service_name in (
                    SERVICE_EVALUATE_HEALTH,
                    "acknowledge_alert",
                    "pause_rule_notifications",
                    "resume_rule_notifications",
                    "close_alert",
                ):
                    if hass.services.has_service(DOMAIN, service_name):
                        hass.services.async_remove(DOMAIN, service_name)
        data = hass.data.get(DOMAIN, {})
        if data.get("alerting_runtime") is runtime:
            data.pop("alerting_runtime", None)
        if (
            operations is not None
            and operations.source is runtime.engine
            and data.get("operations_engine") is operations
        ):
            data.pop("operations_engine", None)
        if policy is not None and data.get("rule_notifications_engine") is policy:
            data.pop("rule_notifications_engine", None)
        if entry.runtime_data is runtime:
            entry.runtime_data = None
        return True
