"""Administrator-only history query and reproducible export boundary.

Reads the three durable ledgers (alerting, acknowledgements, policy) under
their locks in the house order source -> operations -> policy, so one query
sees one atomic ledger state. No mutation, no I/O beyond the engines' own
synchronous snapshots; every response is a strict key set.
"""

from .alerting import ValidationError
from .const import DOMAIN
from .history import (
    EXPORT_FORMATS,
    HISTORY_SCHEMA_VERSION,
    export_sha256,
    matched_history,
    query_history,
    render_export,
    validate_query,
)

EXPORT_FILENAMES = {"json": "uninus-history-export.json", "csv": "uninus-history-export.csv"}
_HISTORY_KEYS = frozenset({"start", "end", "rule_id", "scope", "limit", "cursor"})
_EXPORT_KEYS = frozenset({"start", "end", "rule_id", "scope", "format"})


def async_register_history_websocket(hass):
    """Register the two administrator-only read commands (M5-B5)."""
    import voluptuous as vol
    from homeassistant.components import websocket_api
    from homeassistant.exceptions import Unauthorized

    async def admit(connection):
        user = await hass.auth.async_get_user(connection.user.id)
        if user is None or user.system_generated or not user.is_active or not user.is_admin:
            raise Unauthorized()

    def engines():
        data = hass.data.get(DOMAIN, {})
        runtime = data.get("alerting_runtime")
        if runtime is None:
            return None
        return (runtime.engine, data.get("operations_engine"), data.get("rule_notifications_engine"))

    async def collect(connection, msg, *, export):
        # Authorization precedes every protected runtime/target lookup.
        await admit(connection)
        payload = {key: value for key, value in msg.items() if key not in ("id", "type")}
        _require_keys(payload, _EXPORT_KEYS if export else _HISTORY_KEYS)
        fmt = None
        if export:
            fmt = payload.get("format")
            if fmt not in EXPORT_FORMATS:
                raise ValidationError("Invalid history data")
            payload = {key: value for key, value in payload.items() if key != "format"}
        query = validate_query(payload)
        owners = engines()
        if owners is None or any(owner is None for owner in owners):
            return unavailable("not_loaded", query["filters"], export, fmt)
        alert, operations, policy = owners
        # House lock order: source first, then operations, then policy. The
        # engines' snapshot helpers are synchronous and never re-acquire.
        async with alert.lock, operations.lock, policy.lock:
            source = alert.snapshot()
            acknowledgements = operations._snapshot()
            policies = policy._snapshot()
            available = (
                source["available"] and acknowledgements["available"] and policies["available"]
            )
            if not available:
                error = next(
                    (
                        item
                        for item in (
                            source["error"],
                            acknowledgements["error"],
                            policies["error"],
                        )
                        if item
                    ),
                    "source_unavailable",
                )
                return unavailable(error, query["filters"], export, fmt)
            if export:
                records = matched_history(
                    alert.document, operations.document, policy.document, query
                )
                data = render_export(records, query["filters"], fmt)
                return {
                    "schema_version": HISTORY_SCHEMA_VERSION,
                    "available": True,
                    "error": None,
                    "format": fmt,
                    "filename": EXPORT_FILENAMES[fmt],
                    "content": data.decode("utf-8"),
                    "encoding": "utf-8",
                    "sha256": export_sha256(data),
                    "byte_length": len(data),
                    "record_count": len(records),
                    "filters": query["filters"],
                }
            page = query_history(alert.document, operations.document, policy.document, query)
            return {
                "schema_version": HISTORY_SCHEMA_VERSION,
                "available": True,
                "error": None,
                "filters": query["filters"],
                "records": page["records"],
                "next_cursor": page["next_cursor"],
                "total_matched": page["total_matched"],
            }

    def unavailable(error, filters, export, fmt):
        if export:
            return {
                "schema_version": HISTORY_SCHEMA_VERSION,
                "available": False,
                "error": error,
                "format": fmt,
                "filename": None,
                "content": "",
                "encoding": "utf-8",
                "sha256": None,
                "byte_length": 0,
                "record_count": 0,
                "filters": filters,
            }
        return {
            "schema_version": HISTORY_SCHEMA_VERSION,
            "available": False,
            "error": error,
            "filters": filters,
            "records": [],
            "next_cursor": None,
            "total_matched": 0,
        }

    # Official HA contract: parameterized commands declare every key in the
    # websocket_command schema (a type-only schema makes the framework reject
    # any message beyond id/type). Loose `object` validators keep strict
    # type/range/domain checks in the pure engine, so domain violations
    # surface as validation_error and unknown keys as the framework's
    # invalid_format — never an unvalidated passthrough.
    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/history",
            vol.Optional("start"): object,
            vol.Optional("end"): object,
            vol.Optional("rule_id"): object,
            vol.Optional("scope"): object,
            vol.Optional("limit"): object,
            vol.Optional("cursor"): object,
        }
    )
    @websocket_api.async_response
    async def history(hass, connection, msg):
        try:
            connection.send_result(msg["id"], await collect(connection, msg, export=False))
        except Unauthorized:
            connection.send_error(msg["id"], "unauthorized", "Administrator required")
        except ValidationError:
            connection.send_error(msg["id"], "validation_error", "Invalid history query")
        except Exception:
            connection.send_error(msg["id"], "internal_error", "History request failed")

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/export",
            vol.Required("format"): object,
            vol.Optional("start"): object,
            vol.Optional("end"): object,
            vol.Optional("rule_id"): object,
            vol.Optional("scope"): object,
        }
    )
    @websocket_api.async_response
    async def export(hass, connection, msg):
        try:
            connection.send_result(msg["id"], await collect(connection, msg, export=True))
        except Unauthorized:
            connection.send_error(msg["id"], "unauthorized", "Administrator required")
        except ValidationError:
            connection.send_error(msg["id"], "validation_error", "Invalid export request")
        except Exception:
            connection.send_error(msg["id"], "internal_error", "Export request failed")

    websocket_api.async_register_command(hass, history)
    websocket_api.async_register_command(hass, export)


def _require_keys(payload, allowed):
    if type(payload) is not dict or not set(payload) <= allowed:
        raise ValidationError("Invalid history data")