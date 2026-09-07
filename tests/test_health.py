"""Boundary tests for the pure device-health evaluator."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta

from tests.pure_module_loader import load_pure_module

_HEALTH = load_pure_module("health")
HealthLevel = _HEALTH.HealthLevel
aggregate_device_health = _HEALTH.aggregate_device_health
evaluate_health = _HEALTH.evaluate_health
evaluate_entity_health = _HEALTH.evaluate_entity_health


NOW = datetime(2026, 9, 2, 8, 0, tzinfo=UTC)
STALE_AFTER = timedelta(minutes=5)


class EvaluateHealthTests(unittest.TestCase):
    def test_zero_entity_device_is_explicitly_unknown(self) -> None:
        self.assertEqual(
            {
                "level": "unknown",
                "reasons": [
                    {"entity_id": None, "code": "no_entities", "rule_id": "device.no_entities"}
                ],
            },
            aggregate_device_health([]),
        )

    def test_device_health_deduplicates_and_sorts_entity_reasons(self) -> None:
        entities = [
            {
                "entity_id": "sensor.z",
                "health": {
                    "level": "unknown",
                    "reasons": [
                        {"code": "state_unknown", "rule_id": "entity.state_unknown"},
                        {"code": "state_unknown", "rule_id": "entity.state_unknown"},
                    ],
                },
            },
            {
                "entity_id": "sensor.a",
                "health": {
                    "level": "unavailable",
                    "reasons": [
                        {"code": "state_unavailable", "rule_id": "entity.state_unavailable"}
                    ],
                },
            },
        ]

        result = aggregate_device_health(reversed(entities))

        self.assertEqual("unavailable", result["level"])
        self.assertEqual(
            [
                {
                    "entity_id": "sensor.a",
                    "code": "state_unavailable",
                    "rule_id": "entity.state_unavailable",
                },
                {
                    "entity_id": "sensor.z",
                    "code": "state_unknown",
                    "rule_id": "entity.state_unknown",
                },
            ],
            result["reasons"],
        )

    def test_entity_health_distinguishes_disabled_missing_unavailable_and_unknown(self) -> None:
        cases = (
            (True, "missing", None, "disabled", "entity_disabled", "entity.disabled"),
            (False, "missing", None, "unknown", "state_missing", "entity.state_missing"),
            (
                False,
                "unavailable",
                "unavailable",
                "unavailable",
                "state_unavailable",
                "entity.state_unavailable",
            ),
            (False, "unavailable", "unknown", "unknown", "state_unknown", "entity.state_unknown"),
        )
        for disabled, availability, state, level, code, rule_id in cases:
            with self.subTest(code=code):
                result = evaluate_entity_health(
                    disabled=disabled, availability=availability, state=state
                )
                self.assertEqual(level, result["level"])
                self.assertEqual([{"code": code, "rule_id": rule_id}], result["reasons"])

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
