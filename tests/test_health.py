"""Boundary tests for the pure device-health evaluator."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Load the pure module by file path so Python does not execute the Home Assistant
# integration package's __init__.py (which correctly depends on HA at runtime).
_HEALTH_PATH = (
    Path(__file__).parents[1]
    / "custom_components"
    / "uninus_device_monitor"
    / "health.py"
)
_SPEC = importlib.util.spec_from_file_location("uninus_device_monitor_pure_health", _HEALTH_PATH)
if _SPEC is None or _SPEC.loader is None:  # pragma: no cover - defensive loader guard
    raise RuntimeError(f"Cannot load health evaluator from {_HEALTH_PATH}")
_HEALTH = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _HEALTH
_SPEC.loader.exec_module(_HEALTH)

HealthLevel = _HEALTH.HealthLevel
evaluate_health = _HEALTH.evaluate_health


NOW = datetime(2026, 9, 2, 8, 0, tzinfo=UTC)
STALE_AFTER = timedelta(minutes=5)


class EvaluateHealthTests(unittest.TestCase):
    def test_recent_normal_state_is_healthy(self) -> None:
        result = evaluate_health(
            state="on",
            last_seen=NOW - STALE_AFTER + timedelta(microseconds=1),
            now=NOW,
            stale_after=STALE_AFTER,
        )
        self.assertEqual(HealthLevel.HEALTHY, result.level)
        self.assertEqual((), result.reasons)

    def test_warning_signal_is_degraded(self) -> None:
        result = evaluate_health(
            state="on",
            last_seen=NOW,
            now=NOW,
            stale_after=STALE_AFTER,
            warning=True,
        )
        self.assertEqual(HealthLevel.DEGRADED, result.level)
        self.assertEqual(("warning",), result.reasons)

    def test_exact_stale_boundary_is_unavailable(self) -> None:
        result = evaluate_health(
            state="on",
            last_seen=NOW - STALE_AFTER,
            now=NOW,
            stale_after=STALE_AFTER,
        )
        self.assertEqual(HealthLevel.UNAVAILABLE, result.level)
        self.assertEqual(("stale",), result.reasons)

    def test_home_assistant_unavailable_state_takes_precedence(self) -> None:
        result = evaluate_health(
            state=" unavailable ",
            last_seen=NOW,
            now=NOW,
            stale_after=STALE_AFTER,
            warning=True,
        )
        self.assertEqual(HealthLevel.UNAVAILABLE, result.level)
        self.assertEqual(("state_unavailable",), result.reasons)

    def test_missing_state_is_unavailable(self) -> None:
        result = evaluate_health(
            state=None,
            last_seen=NOW,
            now=NOW,
            stale_after=STALE_AFTER,
        )
        self.assertEqual(HealthLevel.UNAVAILABLE, result.level)
        self.assertEqual(("state_unavailable",), result.reasons)

    def test_missing_last_seen_is_unavailable(self) -> None:
        result = evaluate_health(
            state="on",
            last_seen=None,
            now=NOW,
            stale_after=STALE_AFTER,
        )
        self.assertEqual(HealthLevel.UNAVAILABLE, result.level)
        self.assertEqual(("missing_last_seen",), result.reasons)

    def test_future_last_seen_is_degraded_as_clock_skew(self) -> None:
        result = evaluate_health(
            state="on",
            last_seen=NOW + timedelta(seconds=1),
            now=NOW,
            stale_after=STALE_AFTER,
        )
        self.assertEqual(HealthLevel.DEGRADED, result.level)
        self.assertEqual(("clock_skew",), result.reasons)

    def test_non_positive_stale_threshold_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "stale_after must be positive"):
            evaluate_health(
                state="on",
                last_seen=NOW,
                now=NOW,
                stale_after=timedelta(0),
            )

    def test_naive_datetimes_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            evaluate_health(
                state="on",
                last_seen=NOW.replace(tzinfo=None),
                now=NOW,
                stale_after=STALE_AFTER,
            )


if __name__ == "__main__":
    unittest.main()
