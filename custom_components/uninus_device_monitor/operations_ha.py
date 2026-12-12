"""Home Assistant boundary for the independent operator acknowledgement ledger."""

from .alerting import ConflictError, StorageError, ValidationError
from .alerting_ha import GuardedStore
from .const import DOMAIN
from .operations import OperationEngine, validate_document


async def async_create_operations_engine(hass, source_engine):
    """Load only after the source runtime has started; own no listeners or actions."""
    from homeassistant.helpers.storage import Store

    key = f"{DOMAIN}.operations"
    store = GuardedStore(
        hass,
        Store(hass, 1, key, minor_version=1, atomic_writes=True),
        expected_key=key,
        validator=validate_document,
    )
    engine = OperationEngine(store, source_engine)
    await engine.async_load()
    return engine


def async_register_operations_service(hass):
    """Register the native response-only acknowledgement action."""
    import voluptuous as vol
    from homeassistant.core import SupportsResponse
    from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized

    async def acknowledge(call):
        try:
            user_id = call.context.user_id

            async def admission():
                user = None if user_id is None else await hass.auth.async_get_user(user_id)
                if user is None or user.system_generated or not user.is_active or not user.is_admin:
                    raise Unauthorized(context=call.context)

            await admission()  # Reject before protected runtime/target lookup.
            engine = hass.data.get(DOMAIN, {}).get("operations_engine")
            if engine is None:
                raise StorageError("Operations unavailable")
            result = await engine.async_acknowledge(
                **call.data, actor_user_id=user_id, admission=admission
            )
            # A pause/stop may occur while the confirmed write is in flight.
            # Keep the commit for idempotent retry, but never advertise it as usable.
            snapshot = result.get("snapshot")
            if type(snapshot) is not dict or snapshot.get("available") is not True:
                raise StorageError("Operations unavailable")
            return result
        except Unauthorized:
            raise
        except ConflictError:
            raise ServiceValidationError(
                "Operation revision conflict",
                translation_domain=DOMAIN,
                translation_key="operation_conflict",
            ) from None
        except ValidationError:
            raise ServiceValidationError(
                "Invalid operation data",
                translation_domain=DOMAIN,
                translation_key="operation_invalid",
            ) from None
        except StorageError:
            raise ServiceValidationError(
                "Operations unavailable",
                translation_domain=DOMAIN,
                translation_key="operation_unavailable",
            ) from None
        except Exception:
            raise HomeAssistantError(
                "Operation failed",
                translation_domain=DOMAIN,
                translation_key="operation_failed",
            ) from None

    if not hass.services.has_service(DOMAIN, "acknowledge_alert"):
        hass.services.async_register(
            DOMAIN,
            "acknowledge_alert",
            acknowledge,
            schema=vol.Schema(
                {
                    vol.Required(key): object
                    for key in ("alert_id", "expected_revision", "request_id")
                }
            ),
            supports_response=SupportsResponse.ONLY,
        )


def async_register_operations_websocket(hass):
    """Expose only the read projection, after the administrator check."""
    import voluptuous as vol
    from homeassistant.components import websocket_api
    from homeassistant.exceptions import Unauthorized

    @websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/operations"})
    @websocket_api.async_response
    async def operations(hass, connection, msg):
        async def admission():
            user = await hass.auth.async_get_user(connection.user.id)
            if user is None or user.system_generated or not user.is_active or not user.is_admin:
                raise Unauthorized()

        try:
            await admission()
            engine = hass.data.get(DOMAIN, {}).get("operations_engine")
            snapshot = (
                {
                    "schema_version": 1,
                    "revision": 0,
                    "source_revision": 0,
                    "available": False,
                    "error": "not_loaded",
                    "alerts": [],
                    "audit": [],
                }
                if engine is None
                else await engine.async_snapshot(admission=admission)
            )
            connection.send_result(msg["id"], snapshot)
        except Unauthorized:
            connection.send_error(msg["id"], "unauthorized", "Administrator required")
        except Exception:
            connection.send_error(msg["id"], "internal_error", "Operations request failed")

    websocket_api.async_register_command(hass, operations)
