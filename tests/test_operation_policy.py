"""Pure internal policy contract; no HA runtime or external adapters."""

import unittest
from copy import deepcopy

from pure_module_loader import load_pure_module

policy = load_pure_module("operation_policy")
ValidationError = load_pure_module("alerting").ValidationError


def record(**changes):
    return (
        dict(
            policy_id="a" * 32,
            scope="incident",
            target_id="b" * 32,
            actor_user_id="c" * 32,
            created_at="2026-10-19T00:00:00.123456+00:00",
            expires_at="2026-10-19T00:01:00.123456+00:00",
            request_id="a" * 32,
        )
        | changes
    )


def context(**changes):
    return (
        dict(
            id="b" * 32,
            rule_id="temp",
            entity_id="sensor.temp",
            status="active",
            reason="condition_met",
        )
        | changes
    )


def closure(**changes):
    return (
        dict(
            actor_user_id="c" * 32,
            closed_at="2026-10-19T00:00:00+00:00",
            request_id="d" * 32,
            reason=" 人工結案 <literal> ",
        )
        | changes
    )


class PolicyTests(unittest.TestCase):
    def test_policy_validated_copy(self):
        source = record()
        result = policy.validate_policy(source)
        self.assertEqual(source, result)
        self.assertIsNot(source, result)

    def test_policy_exact_shape_identifiers_scope(self):
        for value in (None, [], True, {}, record(extra="secret")):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                policy.validate_policy(value)
        for key in record():
            bad = record()
            del bad[key]
            with self.subTest(missing=key), self.assertRaises(ValidationError):
                policy.validate_policy(bad)
        for key in ("policy_id", "request_id", "actor_user_id", "target_id"):
            for value in (
                None,
                True,
                [],
                {},
                "A" * 32,
                "a" * 31,
                "a" * 33,
                "g" * 32,
                "a" * 31 + "\n",
            ):
                with (
                    self.subTest(key=key, value=value),
                    self.assertRaisesRegex(ValidationError, "^Invalid policy data$"),
                ):
                    policy.validate_policy(record(**{key: value}))
        for value in (None, [], {}, True, "RULE", "", "rule\x00"):
            with self.subTest(scope=value), self.assertRaises(ValidationError):
                policy.validate_policy(record(scope=value))
        with self.assertRaises(ValidationError):
            policy.validate_policy(record(request_id="f" * 32))
        for scope in ("rule", "device"):
            target = "a_rule-9" if scope == "rule" else "f" * 32
            self.assertEqual(
                target, policy.validate_policy(record(scope=scope, target_id=target))["target_id"]
            )
        for value in ("X", "a" * 65, "", "bad.id", "a\n", [], True):
            with self.subTest(rule=value), self.assertRaises(ValidationError):
                policy.validate_policy(record(scope="rule", target_id=value))

    def test_policy_fixed_positive_integer_expiry_and_utc(self):
        invalid = (
            None,
            True,
            0,
            [],
            "",
            "2026-02-30T00:00:00+00:00",
            "2026-10-19",
            "2026-10-19T00:00:00",
            "2026-10-19T00:00:00+01:00",
            "1969-12-31T23:59:59+00:00",
            "9999-12-31T23:59:59.000001+00:00",
            "2026-10-19T00:00:00.1234567Z",
            "2026-10-19\x0000:00:00Z",
        )
        for key in ("created_at", "expires_at"):
            for value in invalid:
                with self.subTest(key=key, value=value), self.assertRaises(ValidationError):
                    policy.validate_policy(record(**{key: value}))
        for expiry in (
            "2026-10-19T00:00:00.123456Z",
            "2026-10-19T00:00:59.123456Z",
            "2026-10-19T00:01:00.123457Z",
            "2026-10-26T00:00:01.123456Z",
        ):
            with self.subTest(expiry=expiry), self.assertRaises(ValidationError):
                policy.validate_policy(record(expires_at=expiry))
        for expiry in ("2026-10-19T00:01:00.123456Z", "2026-10-26T00:00:00.123456Z"):
            self.assertEqual(
                expiry, policy.validate_policy(record(expires_at=expiry))["expires_at"]
            )

    def test_creation_strict_duration_and_preserved_microseconds(self):
        args = dict(
            scope="incident",
            target_id="b" * 32,
            actor_user_id="c" * 32,
            created_at=record()["created_at"],
            duration_seconds=60,
            request_id="a" * 32,
        )
        self.assertEqual(record(), policy.create_policy(**args))
        for value in (True, False, 60.0, "60", None, [], float("nan"), float("inf"), 59, 604801):
            with self.subTest(duration=value), self.assertRaises(ValidationError):
                policy.create_policy(**(args | {"duration_seconds": value}))
        self.assertEqual(
            "2026-10-26T00:00:00.123456+00:00",
            policy.create_policy(**(args | {"duration_seconds": 604800}))["expires_at"],
        )
        with self.assertRaises(ValidationError):
            policy.create_policy(**(args | {"created_at": "9999-12-31T23:59:59Z"}))

    def test_collection_scope_caps_duplicates_and_copies(self):
        for scope, cap in (("incident", 500), ("device", 500), ("rule", 100)):
            rows = [
                record(
                    scope=scope,
                    target_id=f"{i:032x}",
                    policy_id=f"{i:032x}",
                    request_id=f"{i:032x}",
                )
                for i in range(cap + 1)
            ]
            valid = rows[:cap]
            result = policy.validate_policies(valid)
            self.assertEqual(valid, result)
            result[0]["target_id"] = "changed"
            self.assertEqual(rows[0], valid[0])
            with self.subTest(scope=scope), self.assertRaises(ValidationError):
                policy.validate_policies(rows)
        for rows in (
            None,
            {},
            (),
            True,
            [record(), record(policy_id="d" * 32, request_id="d" * 32)],
            [record(), record(scope="device", target_id="f" * 32)],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValidationError):
                policy.validate_policies(rows)
        self.assertEqual(
            2,
            len(
                policy.validate_policies(
                    [record(), record(scope="device", policy_id="d" * 32, request_id="d" * 32)]
                )
            ),
        )

    def test_closure_schema_literal_reason_and_time(self):
        source = closure()
        result = policy.validate_closure(source)
        self.assertEqual(source, result)
        self.assertIsNot(source, result)
        for value in (None, [], True, {}, closure(extra=1)):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                policy.validate_closure(value)
        for key in closure():
            bad = closure()
            del bad[key]
            with self.subTest(missing=key), self.assertRaises(ValidationError):
                policy.validate_closure(bad)
        for key in ("actor_user_id", "request_id"):
            for value in (True, None, [], {}, "A" * 32, "f" * 31, "f" * 33):
                with self.subTest(key=key, value=value), self.assertRaises(ValidationError):
                    policy.validate_closure(closure(**{key: value}))
        for value in (
            "",
            " ",
            "字" * 241,
            True,
            None,
            [],
            {},
            "x\x00",
            "x\n",
            "x\x7f",
            "x\x85",
            "x\ud800",
        ):
            with (
                self.subTest(reason=repr(value)),
                self.assertRaisesRegex(ValidationError, "^Invalid policy data$"),
            ):
                policy.validate_closure(closure(reason=value))
        self.assertEqual("字" * 240, policy.validate_closure(closure(reason="字" * 240))["reason"])
        for value in ("2026-02-29T00:00:00Z", "2026-10-19T00:00:00.1234567Z", float("inf")):
            with self.subTest(time=value), self.assertRaises(ValidationError):
                policy.validate_closure(closure(closed_at=value))

    def test_internal_context_schema_and_manual_close_eligibility(self):
        self.assertTrue(policy.can_manual_close(context()))
        self.assertFalse(policy.can_manual_close(context(reason="source_unavailable")))
        for reason in ("recovered", "rule_changed", "rule_deleted"):
            self.assertFalse(policy.can_manual_close(context(status="resolved", reason=reason)))
        self.assertEqual(context(), policy.validate_context(context()))
        for value in (None, [], {}, True, context(extra="ignored"), context(device_id="f" * 32)):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                policy.validate_context(value)
        for key in context():
            bad = context()
            del bad[key]
            with self.subTest(missing=key), self.assertRaises(ValidationError):
                policy.can_manual_close(bad)
        for key, values in (
            ("id", [[], True, "A" * 32, "a" * 31]),
            ("rule_id", [None, True, [], "X", "a" * 65, "a.b"]),
            ("entity_id", [True, [], "Sensor.temp", "sensor.a\n", "sensor." + "a" * 249]),
            ("status", [True, [], "acknowledged", "snoozed"]),
            ("reason", [True, [], "healthy", "<script>"]),
        ):
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValidationError):
                    policy.validate_context(context(**{key: value}))
        for status, reasons in (
            ("active", ("recovered", "rule_changed", "rule_deleted")),
            ("resolved", ("condition_met", "source_unavailable")),
        ):
            for reason in reasons:
                with self.subTest(status=status, reason=reason), self.assertRaises(ValidationError):
                    policy.validate_context(context(status=status, reason=reason))

    def test_matching_or_specificity_expiry_and_current_device(self):
        inc = record()
        dev = record(scope="device", target_id="e" * 32, policy_id="1" * 32, request_id="1" * 32)
        rule = record(scope="rule", target_id="temp", policy_id="2" * 32, request_id="2" * 32)
        rows = [rule, dev, inc]
        args = dict(now="2026-10-19T00:00:30.123456Z", device_id="e" * 32)
        result = policy.project_workflow(context(), rows, **args)
        self.assertEqual(
            dict(
                workflow_status="snoozed",
                condition_status="active",
                resolution_kind=None,
                notification_suppressed=True,
                matching_policies=[inc, dev, rule],
                primary_policy=inc,
            ),
            result,
        )
        for remaining, expected in (([dev, rule], dev), ([rule], rule), ([], None)):
            decision = policy.project_workflow(context(), remaining, **args)
            self.assertEqual(expected, decision["primary_policy"])
            self.assertEqual(bool(remaining), decision["notification_suppressed"])
        for device in (None, "f" * 32):
            self.assertEqual(
                [],
                policy.project_workflow(context(), [dev], now=args["now"], device_id=device)[
                    "matching_policies"
                ],
            )
        self.assertEqual(
            [dev], policy.project_workflow(context(), [dev], **args)["matching_policies"]
        )
        for now, active in (
            ("2026-10-19T00:01:00.123455Z", True),
            ("2026-10-19T00:01:00.123456Z", False),
            ("2026-10-19T00:01:00.123457Z", False),
            ("2026-10-20T00:00:00Z", False),
        ):
            self.assertEqual(
                active,
                policy.project_workflow(context(), rows, now=now, device_id="e" * 32)[
                    "notification_suppressed"
                ],
            )
        for changed in (context(id="f" * 32), context(rule_id="other")):
            relevant = [inc] if changed["id"] != context()["id"] else [rule]
            self.assertFalse(
                policy.project_workflow(changed, relevant, **args)["notification_suppressed"]
            )

    def test_workflow_precedence_closure_lookup_and_no_optimistic_recovery(self):
        now = "2026-10-19T00:00:30Z"
        close = {context()["id"]: closure()}
        self.assertEqual(
            "acknowledged",
            policy.project_workflow(context(), [], now=now, acknowledged=True)["workflow_status"],
        )
        self.assertEqual(
            "snoozed",
            policy.project_workflow(context(), [record()], now=now, acknowledged=True)[
                "workflow_status"
            ],
        )
        for rows in ([], [record()]):
            for reason in ("condition_met", "source_unavailable"):
                for ack in (False, True):
                    result = policy.project_workflow(
                        context(reason=reason), rows, now=now, acknowledged=ack, closures=close
                    )
                    self.assertEqual(
                        ("resolved", "active", "manual", True),
                        tuple(
                            result[k]
                            for k in (
                                "workflow_status",
                                "condition_status",
                                "resolution_kind",
                                "notification_suppressed",
                            )
                        ),
                    )
        for reason in ("recovered", "rule_changed", "rule_deleted"):
            result = policy.project_workflow(
                context(status="resolved", reason=reason),
                [record()],
                now=now,
                acknowledged=True,
                closures=close,
            )
            self.assertEqual(
                ("resolved", "resolved", reason, True),
                tuple(
                    result[k]
                    for k in (
                        "workflow_status",
                        "condition_status",
                        "resolution_kind",
                        "notification_suppressed",
                    )
                ),
            )
        other = {"f" * 32: closure()}
        self.assertEqual(
            "active",
            policy.project_workflow(context(), [], now=now, closures=other)["workflow_status"],
        )
        self.assertEqual(
            "active",
            policy.project_workflow(context(reason="source_unavailable"), [], now=now)[
                "workflow_status"
            ],
        )

    def test_projection_strict_flags_device_clock_and_closure_container(self):
        now = "2026-10-19T00:00:30Z"
        for key, values in (
            ("acknowledged", (None, 0, 1, "true", [], {})),
            ("device_id", (True, [], {}, "A" * 32, "abc", "")),
            (
                "now",
                (
                    True,
                    None,
                    float("nan"),
                    float("inf"),
                    -1,
                    253402300800,
                    "2026-02-30T00:00:00Z",
                    "2026-10-19T00:00:00.1234567Z",
                ),
            ),
            (
                "closures",
                (
                    [],
                    (),
                    True,
                    {"bad": closure()},
                    {"f" * 32: {}},
                    {f"{i:032x}": closure() for i in range(501)},
                ),
            ),
        ):
            for value in values:
                with (
                    self.subTest(key=key, value=repr(value)[:80]),
                    self.assertRaises(ValidationError),
                ):
                    policy.project_workflow(context(), [], **(dict(now=now) | {key: value}))
        for source in (context(extra=1), context(id=None)):
            with self.subTest(source=source), self.assertRaises(ValidationError):
                policy.project_workflow(source, [], now=now)
        with self.assertRaises(ValidationError):
            policy.project_workflow(context(), [record(extra=1)], now=now)

    def test_retire_rule_mute_even_same_definition_never_inherits(self):
        rid = "b" * 32
        source_context = context(rule_id=rid)
        rows = [
            record(),
            record(scope="device", policy_id="1" * 32, request_id="1" * 32),
            record(scope="rule", target_id=rid, policy_id="2" * 32, request_id="2" * 32),
            record(scope="rule", target_id="other", policy_id="3" * 32, request_id="3" * 32),
        ]
        original = deepcopy(rows)
        retired = policy.retire_rule_policy(rows, rid)
        self.assertEqual([rows[0], rows[1], rows[3]], retired)
        self.assertEqual(original, rows)
        self.assertEqual(retired, policy.retire_rule_policy(retired, rid))
        decision = policy.project_workflow(source_context, retired, now="2026-10-19T00:00:30Z")
        self.assertEqual([rows[0]], decision["matching_policies"])
        new_incident = source_context | {"id": "f" * 32}
        self.assertEqual(
            "active",
            policy.project_workflow(new_incident, retired, now="2026-10-19T00:00:30Z")[
                "workflow_status"
            ],
        )
        retired[0]["target_id"] = "changed"
        self.assertEqual(original, rows)
        for value in ([], True, None, "X", "a" * 65):
            with self.subTest(rule=value), self.assertRaises(ValidationError):
                policy.retire_rule_policy(rows, value)
        with self.assertRaises(ValidationError):
            policy.retire_rule_policy([record(extra=1)], rid)

    def test_supplemental_projection_copies_repeated_evaluation_no_mutation(self):
        source, rows = context(), [record()]
        closed = {"f" * 32: closure()}
        before = deepcopy((source, rows, closed))
        args = dict(now="2026-10-19T00:00:30Z", closures=closed)
        first = policy.project_workflow(source, rows, **args)
        second = policy.project_workflow(source, rows, **args)
        self.assertEqual(first, second)
        first["matching_policies"][0]["actor_user_id"] = "changed"
        first["primary_policy"]["scope"] = "changed"
        self.assertEqual(before, (source, rows, closed))
        self.assertEqual(record(), second["primary_policy"])
        self.assertEqual(record(), second["matching_policies"][0])
        rows[0]["actor_user_id"] = "changed"
        self.assertEqual(record(), second["primary_policy"])
        validated = policy.validate_context(source)
        validated["rule_id"] = "other"
        self.assertEqual(context(), source)

    def test_supplemental_all_precedence_combinations(self):
        from itertools import product

        for reason, ack, muted, closed in product(
            ("condition_met", "source_unavailable", "recovered", "rule_changed", "rule_deleted"),
            (False, True),
            (False, True),
            (False, True),
        ):
            status = "active" if reason in ("condition_met", "source_unavailable") else "resolved"
            source = context(status=status, reason=reason)
            result = policy.project_workflow(
                source,
                [record()] if muted else [],
                now="2026-10-19T00:00:30Z",
                acknowledged=ack,
                closures={source["id"]: closure()} if closed else {},
            )
            expected = (
                "resolved"
                if status == "resolved" or closed
                else "snoozed"
                if muted
                else "acknowledged"
                if ack
                else "active"
            )
            resolution = reason if status == "resolved" else "manual" if closed else None
            with self.subTest(reason=reason, ack=ack, muted=muted, closed=closed):
                self.assertEqual(expected, result["workflow_status"])
                self.assertEqual(status, result["condition_status"])
                self.assertEqual(resolution, result["resolution_kind"])
                self.assertEqual(muted or resolution is not None, result["notification_suppressed"])

    def test_supplemental_utc_calendar_boundaries_and_microseconds(self):
        for value in (
            "1970-01-01T00:00:00Z",
            "9999-12-31T23:59:59Z",
            "2024-02-29T00:00:00.1Z",
            "2026-10-19T00:00:00.123456+00:00",
        ):
            self.assertEqual(value, policy.validate_closure(closure(closed_at=value))["closed_at"])
        for value in (
            "0000-01-01T00:00:00Z",
            "10000-01-01T00:00:00Z",
            "2026-13-01T00:00:00Z",
            "2026-10-19T24:00:00Z",
            "2026-10-19T00:60:00Z",
            "2026-10-19T00:00:60Z",
            "2026-10-19T00:00:00Z\n",
            "2026-10-19T00:00:00+00:01",
            "20261019T000000Z",
        ):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                policy.validate_closure(closure(closed_at=value))
        for n in range(1, 7):
            fraction = "123456"[:n]
            created, expires = (
                f"2026-10-19T00:00:00.{fraction}Z",
                f"2026-10-19T00:01:00.{fraction}Z",
            )
            self.assertEqual(
                created,
                policy.validate_policy(record(created_at=created, expires_at=expires))[
                    "created_at"
                ],
            )

    def test_supplemental_combined_caps_and_500_closures(self):
        rows = []
        i = 0
        for scope, cap in (("incident", 500), ("device", 500), ("rule", 100)):
            for target in range(cap):
                rows.append(
                    record(
                        scope=scope,
                        target_id=f"{target:032x}",
                        policy_id=f"{i:032x}",
                        request_id=f"{i:032x}",
                    )
                )
                i += 1
        self.assertEqual(1100, len(policy.validate_policies(rows)))
        closures = {f"{i:032x}": closure() for i in range(500)}
        self.assertEqual(
            "active",
            policy.project_workflow(context(), [], now="2026-10-19T00:00:30Z", closures=closures)[
                "workflow_status"
            ],
        )

    def test_supplemental_escaped_controls_and_nested_values(self):
        import json

        for encoded in ('"x\\u0000"', '"x\\u007f"', '"x\\u0085"'):
            with self.subTest(encoded=encoded), self.assertRaises(ValidationError):
                policy.validate_closure(closure(reason=json.loads(encoded)))
        for key in record():
            with self.subTest(key=key), self.assertRaises(ValidationError):
                policy.validate_policy(record(**{key: {"nested": "x"}}))
        for key in closure():
            with self.subTest(key=key), self.assertRaises(ValidationError):
                policy.validate_closure(closure(**{key: {"nested": "x"}}))
        self.assertEqual("x", policy.validate_closure(closure(reason="x"))["reason"])

    def test_closure_rejects_unicode_format_controls(self):
        import json

        for value in ("x\u202e", "x\u200b", json.loads('"x\\u2066"')):
            with self.subTest(value=repr(value)), self.assertRaises(ValidationError):
                policy.validate_closure(closure(reason=value))
