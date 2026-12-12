"""Config flow for UNiNUS Device Monitoring Center."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback

from .const import (
    CONF_PAUSE_DURATION_SECONDS,
    DEFAULT_PAUSE_DURATION_SECONDS,
    DOMAIN,
    MAX_PAUSE_DURATION_SECONDS,
    MIN_PAUSE_DURATION_SECONDS,
    NAME,
)

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_PAUSE_DURATION_SECONDS): vol.All(
            vol.Coerce(int),
            vol.Range(min=MIN_PAUSE_DURATION_SECONDS, max=MAX_PAUSE_DURATION_SECONDS),
        )
    }
)


class UNiNUSDeviceMonitorOptionsFlow(config_entries.OptionsFlow):
    """Entry-level default duration for rule notification pauses (M5-B1)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        """Show or save the default pause duration.

        A plain OptionsFlow persists options without reloading the entry; the
        policy engine reads ``entry.options`` live on every pause call, so a
        saved change applies immediately.
        """
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        suggested = dict(self.config_entry.options)
        suggested.setdefault(CONF_PAUSE_DURATION_SECONDS, DEFAULT_PAUSE_DURATION_SECONDS)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(OPTIONS_SCHEMA, suggested),
        )


class UNiNUSDeviceMonitorConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Create the integration's single local config entry."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Return the options flow for the default pause duration."""
        return UNiNUSDeviceMonitorOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        """Handle setup with no credentials or remote connection."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title=NAME, data={})
        return self.async_show_form(step_id="user")