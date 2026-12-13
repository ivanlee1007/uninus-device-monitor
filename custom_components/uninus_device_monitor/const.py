"""Constants for UNiNUS Device Monitoring Center."""

DOMAIN = "uninus_device_monitor"
POLICY_STORAGE_KEY = f"{DOMAIN}.operation_policies"
POLICY_MAX_STORAGE_BYTES = 8 * 1024 * 1024
NAME = "UNiNUS Device Monitoring Center"
VERSION = "0.9.1"
CARD_URL = f"/{DOMAIN}/uninus-device-monitor-card.js?v={VERSION}"
SERVICE_EVALUATE_HEALTH = "evaluate_health"
WS_TYPE_INVENTORY = f"{DOMAIN}/inventory"
CONF_DEVICE_IDS = "device_ids"
CONF_AREA_IDS = "area_ids"
CONF_LABEL_IDS = "label_ids"
CONF_STALE_AFTER_SECONDS = "stale_after_seconds"
CONF_WARNING = "warning"
DEFAULT_STALE_AFTER_SECONDS = 300
CONF_PAUSE_DURATION_SECONDS = "pause_duration_seconds"
DEFAULT_PAUSE_DURATION_SECONDS = 3600
MIN_PAUSE_DURATION_SECONDS = 60
MAX_PAUSE_DURATION_SECONDS = 604800
