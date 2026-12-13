"""Rule notification controls, incident manual close, and device/incident pause scope."""

from .alerting import ConflictError, StorageError, ValidationError
from .const import (
    CONF_PAUSE_DURATION_SECONDS,
    DEFAULT_PAUSE_DURATION_SECONDS,
    DOMAIN,
    MAX_PAUSE_DURATION_SECONDS,
    MIN_PAUSE_DURATION_SECONDS,
)
from .operation_policy import resolve_suppression_target
from .operation_policy_engine import OperationPolicyEngine
from .operations import _revision


def resolve_default_pause_duration(entry):
    """Valid entry-level default TTL; None when unset or invalid (fail-safe)."""
    options = getattr(entry, "options", None)
    if not isinstance(options, dict):
        return None
    value = options.get(CONF_PAUSE_DURATION_SECONDS)
    if type(value) is int and MIN_PAUSE_DURATION_SECONDS <= value <= MAX_PAUSE_DURATION_SECONDS:
        return value
    return None


def default_pause_duration_seconds(engine):
    """Effective default used when a pause call omits duration_seconds."""
    default = resolve_default_pause_duration(getattr(engine, "pause_options_entry", None))
    return DEFAULT_PAUSE_DURATION_SECONDS if default is None else default


async def deny_notification(_context):
    """Fail closed while the entry prepares its durable owners."""
    return False


async def async_create_rule_notifications(hass, runtime, entry=None):
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    from .operation_policy_store_ha import create_policy_store

    data = hass.data[DOMAIN]

    def current():
        return (
            data.get("alerting_runtime") is runtime
            and data.get("rule_notifications_engine") is engine
            and not runtime.engine.stopped
            and not runtime.engine.paused
        )

    def device_exists(device_id):
        """Registry membership at admission time; registry failure denies."""
        try:
            return dr.async_get(hass).async_get(device_id) is not None
        except Exception:
            return False

    def entity_device(entity_id):
        """Current registry device of an entity; None means unresolved.

        An unresolved entity never matches a device scope; a registry failure
        must not silently pause unrelated notifications (pre-B4 behaviour).
        """
        try:
            entry = er.async_get(hass).async_get(entity_id)
            return None if entry is None else entry.device_id
        except Exception:
            return None

    store = create_policy_store(hass, owner_is_current=current)
    engine = OperationPolicyEngine(
        store, runtime.engine, clock=lambda: runtime.wall_time(), device_exists=device_exists
    )
    # B1: the entry is retained for live option reads; options-flow saves apply
    # without an entry reload (plain OptionsFlow persists options only).
    engine.pause_options_entry = entry
    data["rule_notifications_engine"] = engine
    runtime.policy_engine = engine

    def sibling_suppressed(policies, audit, rules, device_id, rule_id):
        """True when a flagged rule pause covers another rule of this device.

        The linkage flag lives only in the set_suppression audit parameters;
        a pruned audit row degrades to no sibling suppression (the policy
        still pauses its own rule).
        """
        flags = {
            row["request_id"]: row["parameters"].get("include_siblings")
            for row in audit
            if row["action"] == "set_suppression"
        }
        for key, policy in policies.items():
            if not key.startswith("rule:") or policy["target_id"] == rule_id:
                continue
            if flags.get(policy["policy_id"]) is not True:
                continue
            entity_id = rules.get(policy["target_id"])
            if entity_id is not None and entity_device(entity_id) == device_id:
                return True
        return False

    async def gate(context):
        # AlertEngine holds source.lock across pending intent, this await and handoff.
        async with engine.lock:
            try:
                if not current():
                    return False
                await engine._settle()
                if not (
                    current()
                    and context["generation"]
                    == runtime.engine.observation_generation().get(context["rule_id"])
                ):
                    return False
                # B4 independent scope: a rule, incident or device policy all
                # suppress this notification, plus the optional same-device
                # sibling linkage recorded on a rule pause.
                policies = engine.document["policies"]
                if "rule:" + context["rule_id"] in policies:
                    return False
                if "incident:" + context["incident_id"] in policies:
                    return False
                device_id = entity_device(context["entity_id"])
                if device_id is not None:
                    if "device:" + device_id in policies:
                        return False
                    if sibling_suppressed(
                        policies,
                        engine.document["audit"],
                        {r["id"]: r["entity_id"] for r in engine.source.document["rules"]},
                        device_id,
                        context["rule_id"],
                    ):
                        return False
                return True
            except (StorageError, ValidationError):
                return False

    async def retire(rule_id):
        if not current():
            raise StorageError("Policy owner unavailable")
        await engine._async_retire_rule_under_source_lock(rule_id)

    runtime.engine.retire_rule_pause = retire
    runtime.engine.notification_gate = gate
    await engine.async_load()
    await engine.async_snapshot()  # Settle UTC expiry before the earliest observation.
    return engine


def async_register_rule_notifications(hass):
    import voluptuous as vol
    from homeassistant.core import SupportsResponse
    from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized

    async def control(call):
        try:
            user_id = call.context.user_id

            async def admission():
                user = None if user_id is None else await hass.auth.async_get_user(user_id)
                if user is None or user.system_generated or not user.is_active or not user.is_admin:
                    raise Unauthorized(context=call.context)

            await admission()  # Retain authorization before runtime/target lookup.
            _revision(call.data["expected_source_revision"])
            engine = hass.data.get(DOMAIN, {}).get("rule_notifications_engine")
            if engine is None:
                raise StorageError("Policy unavailable")
            pausing = call.service == "pause_rule_notifications"
            # B4 independent scope: one exact (scope, target, linkage) triple
            # or a pure-layer rejection; the legacy rule-only wire still works.
            scope, target_id, include_siblings = resolve_suppression_target(
                scope=call.data.get("scope"),
                rule_id=call.data.get("rule_id"),
                device_id=call.data.get("device_id"),
                incident_id=call.data.get("incident_id"),
                include_siblings=call.data.get("include_siblings"),
                pausing=pausing,
            )
            arguments = dict(
                scope=scope,
                target_id=target_id,
                expected_revision=call.data["expected_revision"],
                expected_source_revision=call.data["expected_source_revision"],
                request_id=call.data["request_id"],
                actor_user_id=user_id,
                admission=admission,
            )
            if pausing:
                # B1: explicit call parameter > entry option > built-in default.
                option = resolve_default_pause_duration(
                    getattr(engine, "pause_options_entry", None)
                )
                if "duration_seconds" in call.data:
                    duration, source = call.data["duration_seconds"], "service"
                elif option is not None:
                    duration, source = option, "entry_option"
                else:
                    duration, source = DEFAULT_PAUSE_DURATION_SECONDS, "default"
                result = await engine.async_set_suppression(
                    duration_seconds=duration,
                    ttl_source=source,
                    include_siblings=include_siblings,
                    **arguments,
                )
            else:
                result = await engine.async_clear_suppression(**arguments)
            if result["snapshot"]["available"] is not True:
                raise StorageError("Policy unavailable")
            return {
                **result,
                "snapshot": {
                    **result["snapshot"],
                    "default_duration_seconds": default_pause_duration_seconds(engine),
                },
            }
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
                "Operation failed", translation_domain=DOMAIN, translation_key="operation_failed"
            ) from None

    async def close(call):
        try:
            user_id = call.context.user_id

            async def admission():
                user = None if user_id is None else await hass.auth.async_get_user(user_id)
                if user is None or user.system_generated or not user.is_active or not user.is_admin:
                    raise Unauthorized(context=call.context)

            await admission()  # Retain authorization before runtime/target lookup.
            engine = hass.data.get(DOMAIN, {}).get("rule_notifications_engine")
            if engine is None:
                raise StorageError("Policy unavailable")
            result = await engine.async_close_alert(
                call.data["alert_id"],
                call.data["confirm_condition_active"],
                call.data["reason"],
                call.data["expected_revision"],
                call.data["request_id"],
                actor_user_id=user_id,
                admission=admission,
            )
            if result["snapshot"]["available"] is not True:
                raise StorageError("Policy unavailable")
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
                "Operation failed", translation_domain=DOMAIN, translation_key="operation_failed"
            ) from None

    from homeassistant.components import websocket_api

    @websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/rule_notifications"})
    @websocket_api.async_response
    async def snapshot(hass, connection, msg):
        async def admission():
            user = await hass.auth.async_get_user(connection.user.id)
            if user is None or user.system_generated or not user.is_active or not user.is_admin:
                raise Unauthorized()

        try:
            await admission()
            engine = hass.data.get(DOMAIN, {}).get("rule_notifications_engine")
            result = (
                dict(
                    schema_version=1,
                    revision=0,
                    source_revision=0,
                    available=False,
                    error="not_loaded",
                    clock_floor="1970-01-01T00:00:00+00:00",
                    default_duration_seconds=DEFAULT_PAUSE_DURATION_SECONDS,
                    policies=[],
                    closures={},
                    audit=[],
                )
                if engine is None
                else {
                    **(await engine.async_snapshot(admission=admission)),
                    "default_duration_seconds": default_pause_duration_seconds(engine),
                }
            )
            connection.send_result(msg["id"], result)
        except Unauthorized:
            connection.send_error(msg["id"], "unauthorized", "Administrator required")
        except Exception:
            connection.send_error(msg["id"], "internal_error", "Operations request failed")

    websocket_api.async_register_command(hass, snapshot)

    for service in ("pause_rule_notifications", "resume_rule_notifications"):
        if not hass.services.has_service(DOMAIN, service):
            optional = ("scope", "rule_id", "device_id", "incident_id")
            if service == "pause_rule_notifications":
                optional += ("include_siblings",)
                # B1: optional custom TTL; strict type/range validation stays
                # in the pure engine (house pattern for revision fields).
                optional += ("duration_seconds",)
            hass.services.async_register(
                DOMAIN,
                service,
                control,
                schema=vol.Schema(
                    {
                        **{vol.Optional(key): object for key in optional},
                        **{
                            vol.Required(key): object
                            for key in (
                                "expected_source_revision",
                                "expected_revision",
                                "request_id",
                            )
                        },
                    }
                ),
                supports_response=SupportsResponse.ONLY,
            )

    if not hass.services.has_service(DOMAIN, "close_alert"):
        hass.services.async_register(
            DOMAIN,
            "close_alert",
            close,
            schema=vol.Schema(
                {
                    vol.Required(key): object
                    for key in (
                        "alert_id",
                        "confirm_condition_active",
                        "reason",
                        "expected_revision",
                        "request_id",
                    )
                }
            ),
            supports_response=SupportsResponse.ONLY,
        )
