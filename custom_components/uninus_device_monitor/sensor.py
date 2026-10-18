"""Count-only durable alert feed; administrative rule details stay in WebSocket API."""

from homeassistant.components.sensor import SensorEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([AlertSummarySensor(entry)])


class AlertSummarySensor(SensorEntity):
    """Cached counts, not a second evaluator or a source of inventory health."""

    _attr_should_poll = False
    _attr_name = "UNiNUS active numeric alerts"
    _attr_icon = "mdi:bell-alert"

    def __init__(self, entry):
        self.runtime = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_numeric_alerts"

    @property
    def available(self):
        return self.runtime.engine.available and not self.runtime.engine.stopped

    @property
    def native_value(self):
        return sum(a["status"] == "active" for a in self.runtime.engine.document["alerts"])

    @property
    def extra_state_attributes(self):
        engine = self.runtime.engine
        return {
            "schema_version": 1,
            "revision": engine.document["revision"],
            "rule_count": len(engine.document["rules"]),
            "resolved_count": sum(a["status"] == "resolved" for a in engine.document["alerts"]),
            "pending_count": len(engine.pending),
            "interrupted_rule_count": len(engine.interrupted),
            "error": engine.error,
        }

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.runtime.subscribe(self.async_write_ha_state))
