"""Real HA core reproduction of the .223 uninstall observation.

The .223 test machine kept ``evaluate_health`` registered after the config
entry was deleted (settled, loaded, platform entities present). The native
mock harness passes, so this reproduces the delete against real HA core to
separate a code defect from a deployment/loader anomaly.
"""

from homeassistant.core import HomeAssistant

DOMAIN = "uninus_device_monitor"
SERVICE = "evaluate_health"


async def test_delete_entry_removes_service(hass: HomeAssistant) -> None:
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert flow["type"] == "create_entry", flow
    entry = flow["result"]
    await hass.async_block_till_done()
    assert hass.services.has_service(DOMAIN, SERVICE)

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert not hass.services.has_service(DOMAIN, SERVICE), (
        "evaluate_health service must not survive entry deletion (real core)"
    )