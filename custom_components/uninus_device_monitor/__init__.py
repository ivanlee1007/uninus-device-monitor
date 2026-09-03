"""UNiNUS Device Monitoring Center integration."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import (
    CONF_STALE_AFTER_SECONDS,
    CONF_WARNING,
    DEFAULT_STALE_AFTER_SECONDS,
    DOMAIN,
    SERVICE_EVALUATE_HEALTH,
)
from .health import evaluate_health
from .inventory_ha import async_register_inventory_websocket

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
    async_register_inventory_websocket(hass)

    async def async_evaluate_health(call: ServiceCall) -> dict[str, Any]:
        entity_id = call.data[ATTR_ENTITY_ID]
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


async def async_setup_entry(hass: HomeAssistant, entry: Any) -> bool:
    """Set up the local config entry; global resources are set up above."""
    return True


async def async_unload_entry(hass: HomeAssistant, entry: Any) -> bool:
    """Unload a config entry that owns no runtime resources yet."""
    return True
