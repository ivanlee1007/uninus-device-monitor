"""Constants for UNiNUS Device Monitoring Center."""

DOMAIN = "uninus_device_monitor"
NAME = "UNiNUS Device Monitoring Center"
VERSION = "0.1.0"
CARD_URL = f"/{DOMAIN}/uninus-device-monitor-card.js?v={VERSION}"
SERVICE_EVALUATE_HEALTH = "evaluate_health"
CONF_STALE_AFTER_SECONDS = "stale_after_seconds"
CONF_WARNING = "warning"
DEFAULT_STALE_AFTER_SECONDS = 300
