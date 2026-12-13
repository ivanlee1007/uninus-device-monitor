"""Unwired pure policy validation and workflow projection, never HA/runtime setup.

Internal API only: context is EXACTLY id/rule_id/entity_id/status/reason,
extracted explicitly by the caller from trusted M4 source records. It is not
an M4 storage or public schema. Active reasons are condition_met or
source_unavailable; resolved reasons are recovered/rule_changed/rule_deleted.

UTC strings use YYYY-MM-DDTHH:MM:SS[.1..6 digits](Z|+00:00), bounded by Unix
epoch and UTC second 253402300799. Validators preserve strings and literals;
create_policy computes one fixed expiry (never a sliding now+TTL).

project_workflow receives trusted server UTC and the CURRENT registry-derived
canonical device ID. None means confirmed unregistered/unmapped, NOT registry
failure. The adapter must gate registry/source/clock unavailability separately.
Syntax checks here do not authorize a device or prove registry membership.
closures is a bounded incident-ID-keyed map, so closure lookup cannot silently
apply another incident's metadata. The engine must enforce new-close eligibility
with can_manual_close before insertion; existing closures survive unavailable
telemetry. Reasons are literal text, not HTML; future renderers must escape them.

Decision fields: workflow_status active/acknowledged/snoozed/resolved;
condition_status preserves active/resolved; resolution_kind is None, manual,
recovered, rule_changed or rule_deleted. notification_suppressed is a decision
only (effective mute OR workflow resolution), not notification delivery proof.
matching_policies includes every unexpired match in incident/device/rule order,
even for resolved workflows; primary_policy is an independent display copy.
No implicit acknowledgement, physical-health inference, dispatch or rearming.

No durable expiry, rollback protection, persistence, concurrency or lifecycle
hook is provided. The future locked ledger must persist observed expiry before
publishing inactivity; evaluating this pure function alone cannot ensure that.
retire_rule_policy returns a candidate only: a future common writer must durably
retire on ANY accepted edit/delete, including identical definitions and ID reuse.
"""

import re
import unicodedata
from copy import deepcopy
from datetime import UTC, datetime, timedelta

from .alerting import ValidationError

# B1: closed audit literals recording where a pause TTL came from.
TTL_SOURCES = ("service", "entry_option", "default")


def _require(condition):
    if not condition:
        raise ValidationError("Invalid policy data")


def _identifier(value, *, rule=False):
    pattern = r"[a-z0-9_-]{1,64}" if rule else r"[a-f0-9]{32}"
    _require(type(value) is str and re.fullmatch(pattern, value))


def _utc(value):
    # Strict ISO calendar form prevents fromisoformat truncation/coercion.
    _require(
        type(value) is str
        and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
            r"(?:\.[0-9]{1,6})?(?:Z|\+00:00)",
            value,
        )
    )
    try:
        parsed = datetime.fromisoformat(value)
        _require(
            datetime(1970, 1, 1, tzinfo=UTC)
            <= parsed
            <= datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC)
        )
        return parsed
    except (ValueError, OverflowError):
        raise ValidationError("Invalid policy data") from None


def validate_policy(source: object) -> dict:
    """Validate and copy one policy."""
    _require(
        type(source) is dict
        and set(source)
        == {
            "policy_id",
            "scope",
            "target_id",
            "actor_user_id",
            "created_at",
            "expires_at",
            "request_id",
        }
    )
    for key in ("policy_id", "request_id", "actor_user_id"):
        _identifier(source[key])
    _require(source["policy_id"] == source["request_id"])
    _require(type(source["scope"]) is str and source["scope"] in ("incident", "device", "rule"))
    _identifier(source["target_id"], rule=source["scope"] == "rule")
    duration = _utc(source["expires_at"]) - _utc(source["created_at"])
    _require(
        timedelta(seconds=60) <= duration <= timedelta(seconds=604800)
        and duration.microseconds == 0
    )
    return deepcopy(source)


def resolve_suppression_target(
    *,
    scope: object,
    rule_id: object,
    device_id: object,
    incident_id: object,
    include_siblings: object,
    pausing: bool,
) -> tuple:
    """Map one pause/resume wire dict to the exact (scope, target_id, siblings).

    B4 independent scope: a missing scope means "rule" (the pre-B4 wire);
    exactly one target field may be present and it must match the scope;
    device and incident targets are canonical 32-hex registry/incident IDs.
    include_siblings is a pause-only, rule-only option that must be exactly
    True; its absence (or the legacy wire) means no sibling linkage.
    """
    _require(type(pausing) is bool)
    if scope is None:
        scope = "rule"
    _require(type(scope) is str and scope in ("incident", "device", "rule"))
    fields = {"rule": rule_id, "device": device_id, "incident": incident_id}
    present = [name for name, value in fields.items() if value is not None]
    _require(len(present) == 1 and present[0] == scope)
    if scope == "rule":
        target_id = fields["rule"]
    elif scope == "device":
        target_id = fields["device"]
    else:
        target_id = fields["incident"]
    _identifier(target_id, rule=scope == "rule")
    if include_siblings is not None:
        _require(pausing and scope == "rule" and include_siblings is True)
    return scope, target_id, include_siblings is True


def project_workflow(
    context: object,
    policies: object,
    *,
    now: object,
    device_id: object = None,
    acknowledged: object = False,
    closures: object = None,
) -> dict:
    """Project a decision; closures is an incident-ID-keyed internal mapping."""
    source = validate_context(context)
    rows = validate_policies(policies)
    clock = _utc(now)
    _require(type(acknowledged) is bool)
    if device_id is not None:
        _identifier(device_id)
    if closures is not None:
        _require(type(closures) is dict and len(closures) <= 500)
        for incident_id, metadata in closures.items():
            _identifier(incident_id)
            validate_closure(metadata)
    targets = {"incident": source["id"], "device": device_id, "rule": source["rule_id"]}
    priority = {"incident": 0, "device": 1, "rule": 2}
    matches = sorted(
        (
            row
            for row in rows
            if row["target_id"] == targets[row["scope"]] and clock < _utc(row["expires_at"])
        ),
        key=lambda row: priority[row["scope"]],
    )
    closed = closures is not None and source["id"] in closures
    resolution = (
        source["reason"] if source["status"] == "resolved" else "manual" if closed else None
    )
    workflow = (
        "resolved"
        if resolution
        else "snoozed"
        if matches
        else "acknowledged"
        if acknowledged
        else "active"
    )
    return {
        "workflow_status": workflow,
        "condition_status": source["status"],
        "resolution_kind": resolution,
        "notification_suppressed": bool(matches) or resolution is not None,
        "matching_policies": matches,
        "primary_policy": deepcopy(matches[0]) if matches else None,
    }


def retire_rule_policy(policies: object, rule_id: object) -> list[dict]:
    """Candidate only: caller must persist on ANY accepted edit/delete, even no-op edits."""
    _identifier(rule_id, rule=True)
    return [
        row
        for row in validate_policies(policies)
        if not (row["scope"] == "rule" and row["target_id"] == rule_id)
    ]


def validate_context(source: object) -> dict:
    """Validate internal five-field source context, not a full M4 alert."""
    _require(
        type(source) is dict and set(source) == {"id", "rule_id", "entity_id", "status", "reason"}
    )
    _identifier(source["id"])
    _identifier(source["rule_id"], rule=True)
    entity = source["entity_id"]
    _require(
        type(entity) is str
        and len(entity) <= 255
        and re.fullmatch(r"[a-z_][a-z0-9_]*\.[a-z0-9_]+", entity)
    )
    _require(type(source["status"]) is str and source["status"] in ("active", "resolved"))
    reasons = (
        ("condition_met", "source_unavailable")
        if source["status"] == "active"
        else ("recovered", "rule_changed", "rule_deleted")
    )
    _require(type(source["reason"]) is str and source["reason"] in reasons)
    return deepcopy(source)


def can_manual_close(context: object) -> bool:
    """Eligibility for NEW closure; does not invalidate existing closures."""
    source = validate_context(context)
    return source["status"] == "active" and source["reason"] == "condition_met"


def validate_closure(source: object) -> dict:
    """Validate literal manual-close metadata; incident association is external."""
    _require(
        type(source) is dict
        and set(source) == {"actor_user_id", "closed_at", "request_id", "reason"}
    )
    for key in ("actor_user_id", "request_id"):
        _identifier(source[key])
    _utc(source["closed_at"])
    reason = source["reason"]
    _require(
        type(reason) is str
        and 1 <= len(reason) <= 240
        and bool(reason.strip())
        and not any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in reason)
    )
    return deepcopy(source)


def validate_policies(source: object) -> list[dict]:
    """Validate a bounded list, without pruning or eviction."""
    caps = {"incident": 500, "device": 500, "rule": 100}
    _require(type(source) is list and len(source) <= sum(caps.values()))
    rows = [validate_policy(row) for row in source]
    _require(len({(r["scope"], r["target_id"]) for r in rows}) == len(rows))
    _require(len({r["policy_id"] for r in rows}) == len(rows))
    for scope, maximum in caps.items():
        _require(sum(r["scope"] == scope for r in rows) <= maximum)
    return rows


def create_policy(
    *,
    scope: object,
    target_id: object,
    actor_user_id: object,
    created_at: object,
    duration_seconds: object,
    request_id: object,
) -> dict:
    """Construct a fixed expiry from a strict integer duration."""
    _require(type(duration_seconds) is int and 60 <= duration_seconds <= 604800)
    try:
        expires_at = (_utc(created_at) + timedelta(seconds=duration_seconds)).isoformat()
    except OverflowError:
        raise ValidationError("Invalid policy data") from None
    return validate_policy(
        dict(
            policy_id=request_id,
            scope=scope,
            target_id=target_id,
            actor_user_id=actor_user_id,
            created_at=created_at,
            expires_at=expires_at,
            request_id=request_id,
        )
    )
