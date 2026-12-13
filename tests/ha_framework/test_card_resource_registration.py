"""Card resource auto-registration: idempotent, best-effort (v0.8.2)."""

import types
import unittest

from custom_components.uninus_device_monitor import _ensure_lovelace_card_resource
from custom_components.uninus_device_monitor.const import DOMAIN
from homeassistant.components.lovelace.const import LOVELACE_DATA

PATH = f"/{DOMAIN}/uninus-device-monitor-card.js"


class FakeCollection:
    def __init__(self, items=None, raise_on_create=False):
        self._items = items if items is not None else []
        self.created = []
        self._raise = raise_on_create

    def async_items(self):
        return list(self._items)

    async def async_create_item(self, data):
        if self._raise:
            raise RuntimeError("storage down")
        self.created.append(data)
        return {"id": "1", **data}


def _hass(collection):
    data = {}
    if collection is not None:
        data[LOVELACE_DATA] = types.SimpleNamespace(resources=collection)
    return types.SimpleNamespace(data=data)


class CardResourceRegistrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_creates_module_resource_when_missing(self):
        coll = FakeCollection()
        await _ensure_lovelace_card_resource(_hass(coll))
        self.assertEqual(coll.created, [{"url": PATH, "res_type": "module"}])

    async def test_idempotent_ignoring_version_query(self):
        coll = FakeCollection([{"url": PATH + "?v=0.7.4"}])
        await _ensure_lovelace_card_resource(_hass(coll))
        self.assertEqual(coll.created, [])

    async def test_no_lovelace_data_is_noop(self):
        await _ensure_lovelace_card_resource(_hass(None))

    async def test_create_failure_does_not_raise(self):
        coll = FakeCollection(raise_on_create=True)
        await _ensure_lovelace_card_resource(_hass(coll))
        self.assertEqual(coll.created, [])

    async def test_items_failure_does_not_raise(self):
        class Broken(FakeCollection):
            def async_items(self):
                raise RuntimeError("boom")

        await _ensure_lovelace_card_resource(_hass(Broken()))


if __name__ == "__main__":
    unittest.main()