"""Uninstall must not leave the registered service behind (M6 acceptance)."""

import unittest
from unittest.mock import AsyncMock

import test_operations_runtime as helpers

from custom_components.uninus_device_monitor.const import (
    DOMAIN,
    SERVICE_EVALUATE_HEALTH,
)
from custom_components.uninus_device_monitor import async_unload_entry


async def _noop():
    return None


class ServiceUninstallCoreTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = helpers.OperationsCoreTests.asyncSetUp
    asyncTearDown = helpers.OperationsCoreTests.asyncTearDown
    setup_boundary = helpers.OperationsCoreTests.setup_boundary
    setup_runtime = helpers.OperationsCoreTests.setup_runtime

    async def test_service_removed_when_last_entry_unloaded(self):
        await self.setup_boundary()
        await self.setup_runtime()
        self.assertTrue(self.hass.services.has_service(DOMAIN, SERVICE_EVALUATE_HEALTH))
        # Official contract (core PR #138522): during async_unload_entry the
        # entry state is UNLOAD_IN_PROGRESS, so async_loaded_entries excludes it.
        self.hass.config_entries.async_loaded_entries = lambda domain: []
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
        self.hass.config_entries.async_loaded_entries = lambda domain: [other]
        self.assertTrue(await async_unload_entry(self.hass, self.entry))
        self.assertTrue(
            self.hass.services.has_service(DOMAIN, SERVICE_EVALUATE_HEALTH),
            "service must survive while another config entry remains",
        )

    async def test_service_removed_when_drain_raises(self):
        await self.setup_boundary()
        await self.setup_runtime()
        runtime = self.entry.runtime_data

        async def boom():
            raise RuntimeError("drain exploded")

        runtime.async_drain = boom
        # Teardown calls runtime.async_shutdown; keep a no-op so the
        # paused-but-never-drained runtime cannot explode in asyncTearDown.
        runtime.async_shutdown = lambda: _noop()
        with self.assertRaises(RuntimeError):
            await async_unload_entry(self.hass, self.entry)
        self.assertFalse(
            self.hass.services.has_service(DOMAIN, SERVICE_EVALUATE_HEALTH),
            "last-entry service cleanup must run even when teardown raises",
        )

    async def test_service_removed_when_platforms_refuse(self):
        await self.setup_boundary()
        await self.setup_runtime()
        self.hass.config_entries.async_unload_platforms = AsyncMock(return_value=False)
        self.assertFalse(await async_unload_entry(self.hass, self.entry))
        self.assertFalse(
            self.hass.services.has_service(DOMAIN, SERVICE_EVALUATE_HEALTH),
            "last-entry service cleanup must run on refused unload",
        )

    async def test_service_removed_when_shutdown_raises(self):
        await self.setup_boundary()
        await self.setup_runtime()
        runtime = self.entry.runtime_data

        async def boom():
            raise RuntimeError("shutdown exploded")

        runtime.async_shutdown = boom
        try:
            with self.assertRaises(RuntimeError):
                await async_unload_entry(self.hass, self.entry)
        finally:
            runtime.async_shutdown = lambda: _noop()
        self.assertFalse(
            self.hass.services.has_service(DOMAIN, SERVICE_EVALUATE_HEALTH),
            "last-entry service cleanup must run when shutdown raises",
        )


if __name__ == "__main__":
    unittest.main()