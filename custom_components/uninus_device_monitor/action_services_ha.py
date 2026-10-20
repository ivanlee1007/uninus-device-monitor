"""Native registered-service validation without invoking a service handler."""

from copy import deepcopy

from .alerting import ValidationError, _require, validate_action
from .const import DOMAIN
from .monitoring_ha import trusted_admin


def registered_action(hass, source):
    action = validate_action(source)
    if action is None:
        return None, False, None
    import voluptuous as vol
    from homeassistant.helpers import config_validation as cv

    try:
        # Static HA target fields, without the templated action variant.
        vol.Schema(cv.TARGET_SERVICE_FIELDS)(deepcopy(action["target"]))
    except Exception:
        raise ValidationError("Invalid service target") from None
    domain, service = action["service"].split(".")
    handler = hass.services.async_services().get(domain, {}).get(service)
    _require(handler is not None)
    checked = handler.schema is not None
    if checked:
        try:
            handler.schema(deepcopy(action["data"]) | deepcopy(action["target"]))
        except Exception:
            raise ValidationError("Invalid service data") from None
    return action, checked, handler.supports_response


def async_register_action_services_websocket(hass):
    import voluptuous as vol
    from homeassistant.components import websocket_api
    from homeassistant.exceptions import Unauthorized

    @websocket_api.websocket_command(
        {vol.Required("type"): f"{DOMAIN}/validate_action", vol.Required("action"): object}
    )
    @websocket_api.async_response
    async def validate(hass, connection, msg):
        try:
            await trusted_admin(hass, connection.user.id)
            _, checked, _ = registered_action(hass, msg["action"])
            connection.send_result(msg["id"], {"valid": True, "schema_checked": checked})
        except Unauthorized:
            connection.send_error(msg["id"], "unauthorized", "Administrator required")
        except (ValueError, TypeError, OverflowError, RecursionError):
            connection.send_error(msg["id"], "validation_error", "Invalid service action")
        except Exception:
            connection.send_error(msg["id"], "internal_error", "Action validation failed")

    @websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/action_services"})
    @websocket_api.async_response
    async def services(hass, connection, msg):
        try:
            await trusted_admin(hass, connection.user.id)
            from homeassistant.core import SupportsResponse
            from homeassistant.helpers.service import async_get_all_descriptions

            descriptions = await async_get_all_descriptions(hass)
            await trusted_admin(hass, connection.user.id)
            rows = []
            for domain, handlers in sorted(hass.services.async_services().items()):
                for name, handler in sorted(handlers.items()):
                    description = descriptions.get(domain, {}).get(name, {})
                    rows.append(
                        dict(
                            service=domain + "." + name,
                            name=str(description.get("name", name))[:256],
                            description=str(description.get("description", ""))[:2048],
                            fields=bounded_description(description.get("fields", {})),
                            target=bounded_description(description.get("target", {})),
                            schema_checked=handler.schema is not None,
                            supports_response="only"
                            if handler.supports_response is SupportsResponse.ONLY
                            else "optional"
                            if handler.supports_response is SupportsResponse.OPTIONAL
                            else "none",
                        )
                    )
            connection.send_result(msg["id"], {"services": rows})
        except Unauthorized:
            connection.send_error(msg["id"], "unauthorized", "Administrator required")
        except Exception:
            connection.send_error(msg["id"], "internal_error", "Service discovery failed")

    websocket_api.async_register_command(hass, validate)
    websocket_api.async_register_command(hass, services)


def bounded_description(source):
    """Project native description JSON, never a validator or arbitrary objects."""
    import math

    remaining = 512

    def visit(value, depth):
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > 6:
            return None
        if type(value) is dict:
            return {
                key[:128]: visit(item, depth + 1)
                for key, item in list(value.items())[:64]
                if type(key) is str
            }
        if type(value) is list:
            return [visit(item, depth + 1) for item in value[:64]]
        if type(value) is str:
            return value[:1024]
        if value is None or type(value) is bool:
            return value
        if type(value) in (int, float):
            try:
                return value if abs(value) <= 2**53 - 1 and math.isfinite(value) else None
            except OverflowError:
                return None
        return None

    result = visit(source, 0)
    import json

    return result if isinstance(result, dict) and len(json.dumps(result).encode()) <= 32768 else {}
