"""Pure, Home Assistant-independent device-health evaluation."""

from __future__ import annotations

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
