"""Uninstall must not leave the registered service behind (M6 acceptance)."""

import unittest

import test_operations_runtime as helpers

from custom_components.uninus_device_monitor.const import (
    DOMAIN,
    SERVICE_EVALUATE_HEALTH,
)
from custom_components.uninus_device_monitor import async_unload_entry


class ServiceUninstallCoreTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = helpers.OperationsCoreTests.asyncSetUp
    asyncTearDown = helpers.OperationsCoreTests.asyncTearDown
    setup_boundary = helpers.OperationsCoreTests.setup_boundary
    setup_runtime = helpers.OperationsCoreTests.setup_runtime

    async def test_service_removed_when_last_entry_unloaded(self):
        await self.setup_boundary()
        await self.setup_runtime()
        self.assertTrue(self.hass.services.has_service(DOMAIN, SERVICE_EVALUATE_HEALTH))
        self.assertTrue(await async_unload_entry(self.hass, self.entry))
        self.assertFalse(
            self.hass.services.has_service(DOMAIN, SERVICE_EVALUATE_HEALTH),
            "evaluate_health service must not survive the last config entry unload",
        )

    async def test_service_kept_while_other_entries_remain(self):
        await self.setup_boundary()
        await self.setup_runtime()
        other = type(self.entry)()
        other.entry_id = "other-entry"
        other.async_on_unload = lambda callback: None
        original = self.hass.config_entries.async_entries
        self.hass.config_entries.async_entries = lambda domain: [
            e for e in original(domain) if e is not self.entry
        ] + [other]
        try:
            self.assertTrue(await async_unload_entry(self.hass, self.entry))
            self.assertTrue(
                self.hass.services.has_service(DOMAIN, SERVICE_EVALUATE_HEALTH),
                "service must survive while another config entry remains",
            )
        finally:
            self.hass.config_entries.async_entries = original


if __name__ == "__main__":
    unittest.main()