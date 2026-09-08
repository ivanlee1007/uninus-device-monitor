"""Pure, Home Assistant-independent device-health evaluation."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

_UNAVAILABLE_STATES = {"", "unknown", "unavailable"}


class HealthLevel(StrEnum):
    """Normalized health levels exposed by the integration."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class HealthAssessment:
    """Deterministic result from a health evaluation."""

    level: HealthLevel
    reasons: tuple[str, ...]


def evaluate_entity_health(
    *, disabled: bool, availability: str, state: str | None
) -> dict[str, object]:
    """Return an explainable state-based health result without implicit staleness."""
    if disabled:
        level, code, rule_id = "disabled", "entity_disabled", "entity.disabled"
    elif availability == "missing":
        level, code, rule_id = "unknown", "state_missing", "entity.state_missing"
    elif isinstance(state, str) and state.strip().lower() in {"", "unknown"}:
        level, code, rule_id = "unknown", "state_unknown", "entity.state_unknown"
    elif availability == "unavailable":
        level, code, rule_id = (
            "unavailable",
            "state_unavailable",
            "entity.state_unavailable",
        )
    else:
        return {"level": "healthy", "reasons": []}
    return {"level": level, "reasons": [{"code": code, "rule_id": rule_id}]}


def aggregate_device_health(
    entities: Iterable[Mapping[str, object]],
) -> dict[str, object]:
    """Aggregate entity health with stable precedence and reason ordering."""
    precedence = {"healthy": 0, "disabled": 1, "unknown": 2, "degraded": 3, "unavailable": 4}
    level = "healthy"
    reasons: set[tuple[str, str, str]] = set()
    entity_count = 0
    for entity in entities:
        entity_id = entity.get("entity_id")
        health = entity.get("health")
        if not isinstance(entity_id, str) or not isinstance(health, Mapping):
            continue
        entity_count += 1
        entity_level = health.get("level")
        if isinstance(entity_level, str) and precedence.get(entity_level, 0) > precedence[level]:
            level = entity_level
        entity_reasons = health.get("reasons")
        if not isinstance(entity_reasons, Iterable):
            continue
        for reason in entity_reasons:
            if not isinstance(reason, Mapping):
                continue
            code = reason.get("code")
            rule_id = reason.get("rule_id")
            if isinstance(code, str) and isinstance(rule_id, str):
                reasons.add((entity_id, code, rule_id))
    if entity_count == 0:
        return {
            "level": "unknown",
            "reasons": [
                {"entity_id": None, "code": "no_entities", "rule_id": "device.no_entities"}
            ],
        }
    return {
        "level": level,
        "reasons": [
            {"entity_id": entity_id, "code": code, "rule_id": rule_id}
            for entity_id, code, rule_id in sorted(reasons)
        ],
    }


def evaluate_health(
    *,
    state: str | None,
    last_seen: datetime | None,
    now: datetime,
    stale_after: timedelta,
    warning: bool = False,
) -> HealthAssessment:
    """Evaluate one device signal using explicit precedence rules.

    Unavailable input and staleness are safety-significant and take precedence
    over warning/degraded signals. The exact age threshold is considered stale.
    """
    if stale_after <= timedelta(0):
        raise ValueError("stale_after must be positive")
    if now.tzinfo is None or (last_seen is not None and last_seen.tzinfo is None):
        raise ValueError("now and last_seen must be timezone-aware")

    normalized_state = state.strip().lower() if isinstance(state, str) else ""
    if normalized_state in _UNAVAILABLE_STATES:
        return HealthAssessment(HealthLevel.UNAVAILABLE, ("state_unavailable",))
    if last_seen is None:
        return HealthAssessment(HealthLevel.UNAVAILABLE, ("missing_last_seen",))

    age = now - last_seen
    if age < timedelta(0):
        return HealthAssessment(HealthLevel.DEGRADED, ("clock_skew",))
    if age >= stale_after:
        return HealthAssessment(HealthLevel.UNAVAILABLE, ("stale",))
    if warning:
        return HealthAssessment(HealthLevel.DEGRADED, ("warning",))
    return HealthAssessment(HealthLevel.HEALTHY, ())
