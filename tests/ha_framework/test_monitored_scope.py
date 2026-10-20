"""Opt-in monitoring scope: real registered Core inventory, not a live installation."""

import asyncio
import json
import unittest

import test_operations_runtime as helpers
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr

from custom_components.uninus_device_monitor.const import DOMAIN


class MonitoredScopeCoreTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = helpers.OperationsCoreTests.asyncSetUp
    asyncTearDown = helpers.OperationsCoreTests.asyncTearDown
    setup_boundary = helpers.OperationsCoreTests.setup_boundary
    setup_runtime = helpers.OperationsCoreTests.setup_runtime
    connect = helpers.OperationsCoreTests.connect

    async def request(self, connection, output, msg):
        before = len(output)
        connection.async_handle(msg)
        async with asyncio.timeout(8):
            while len(output) == before:
                await asyncio.sleep(0.001)
        self.assertEqual(before + 1, len(output))
        result = output[-1]
        return json.loads(result) if isinstance(result, (bytes, str)) else result

    async def test_unconfigured_monitoring_returns_no_global_entities(self):
        from homeassistant.helpers import frame

        frame.async_setup(self.hass)
        await self.setup_boundary()
        self.hass.config_entries.async_get_entry = lambda _entry_id: None
        self.entry.options = {}
        from homeassistant.helpers import device_registry as dr

        await dr.async_get(self.hass).async_load()
        await er.async_get(self.hass).async_load()
        await ar.async_get(self.hass).async_load()
        await lr.async_get(self.hass).async_load()
        registry = er.async_get(self.hass)
        first = registry.async_get_or_create("sensor", "mqtt", "scope-mqtt-fixture")
        second = registry.async_get_or_create("sensor", "template", "scope-other-fixture")
        self.hass.states.async_set(first.entity_id, "25")
        self.hass.states.async_set(second.entity_id, "26")
        await self.setup_runtime()
        connection, output = self.connect(self.admin)
        result = await self.request(connection, output, {"id": 1, "type": f"{DOMAIN}/inventory"})
        self.assertTrue(result["success"], result)
        snapshot = result["result"]
        self.assertEqual([], snapshot["devices"], "No monitored set must never imply all devices")
        self.assertEqual(
            [],
            snapshot["orphan_entities"],
            "Unselected MQTT and other entities must not enter ordinary monitoring",
        )
