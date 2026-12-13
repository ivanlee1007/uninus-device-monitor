"""B4 device/incident independent scope pure contract; no HA runtime or adapters.

Pins M5-B4 acceptance at the pure layer:
- resolve_suppression_target maps the pause/resume wire dict to one exact
  (scope, target_id, include_siblings) triple or rejects with ValidationError.
- The engine records the optional sibling linkage in the set_suppression audit
  parameters (sparse: present only when true) and keeps the policy-row shape
  byte-identical to the pre-B4 seven-key contract.
- validate_document accepts legacy {duration_seconds} and B4
  {duration_seconds, include_siblings: true} parameter shapes; anything else
  quarantines.
- project_workflow keeps device/incident/rule matches strictly isolated: a
  device policy never snoozes another device, an incident policy never snoozes
  another incident.
"""

import unittest
from copy import deepcopy

from pure_module_loader import load_pure_module
from test_alerting import MemoryStore, rule

policy = load_pure_module("operation_policy")
model = load_pure_module("alerting")
engine_module = load_pure_module("operation_policy_engine")

ValidationError = model.ValidationError

DEVICE_ID = "d" * 32
INCIDENT_ID = "e" * 32
ACTOR_ID = "f" * 32
RULE_ID = "hot"  # matches the test_alerting.rule() fixture saved in asyncSetUp


def wire(**changes):
    return (
        dict(scope=None, rule_id=None, device_id=None, incident_id=None, include_siblings=None, pausing=True)
        | changes
    )


class ResolveSuppressionTargetTests(unittest.TestCase):
    """The wire-to-target mapping is one exact triple or nothing."""

    def test_missing_scope_defaults_to_rule_and_requires_exactly_one_target(self):
        self.assertEqual(("rule", RULE_ID, False), policy.resolve_suppression_target(**wire(rule_id=RULE_ID)))
        self.assertEqual(("device", DEVICE_ID, False), policy.resolve_suppression_target(**wire(scope="device", device_id=DEVICE_ID)))
        self.assertEqual(("incident", INCIDENT_ID, False), policy.resolve_suppression_target(**wire(scope="incident", incident_id=INCIDENT_ID)))
        for bad in (wire(), wire(rule_id=RULE_ID, device_id=DEVICE_ID), wire(rule_id=RULE_ID, incident_id=INCIDENT_ID), wire(device_id=DEVICE_ID, incident_id=INCIDENT_ID), wire(rule_id=RULE_ID, device_id=DEVICE_ID, incident_id=INCIDENT_ID)):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                policy.resolve_suppression_target(**bad)

    def test_scope_must_be_a_known_literal(self):
        for value in ("global", "RULE", "", "rule ", 0, True, [], {}, "device\n"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                policy.resolve_suppression_target(**wire(scope=value, rule_id=RULE_ID))

    def test_scope_and_target_must_agree(self):
        for bad in (
            wire(scope="device", rule_id=RULE_ID),
            wire(scope="incident", rule_id=RULE_ID),
            wire(scope="rule", device_id=DEVICE_ID),
            wire(scope="rule", incident_id=INCIDENT_ID),
            wire(scope="device", incident_id=INCIDENT_ID),
            wire(scope="incident", device_id=DEVICE_ID),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                policy.resolve_suppression_target(**bad)

    def test_target_identifiers_are_strictly_typed(self):
        for bad in (
            wire(rule_id="Rule!"),
            wire(rule_id="a" * 65),
            wire(rule_id=1),
            wire(rule_id=True),
            wire(scope="device", device_id="dev_a"),
            wire(scope="device", device_id="D" * 32),
            wire(scope="device", device_id=DEVICE_ID[:31]),
            wire(scope="device", device_id=1),
            wire(scope="incident", incident_id=INCIDENT_ID[:31]),
            wire(scope="incident", incident_id="e" * 33),
            wire(scope="incident", incident_id=None),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                policy.resolve_suppression_target(**bad)

    def test_include_siblings_is_exactly_true_and_rule_pause_only(self):
        self.assertEqual(
            ("rule", RULE_ID, True),
            policy.resolve_suppression_target(**wire(rule_id=RULE_ID, include_siblings=True)),
        )
        for bad in (
            # Only the pause operation carries the linkage option.
            wire(rule_id=RULE_ID, include_siblings=True, pausing=False),
            wire(scope="device", device_id=DEVICE_ID, include_siblings=True),
            wire(scope="incident", incident_id=INCIDENT_ID, include_siblings=True),
            # Present means exactly true; false and non-booleans are invalid.
            wire(rule_id=RULE_ID, include_siblings=False),
            wire(rule_id=RULE_ID, include_siblings="yes"),
            wire(rule_id=RULE_ID, include_siblings=1),
            wire(rule_id=RULE_ID, include_siblings=[]),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                policy.resolve_suppression_target(**bad)


class LatestStore:
    def __init__(self, data=None):
        self.data = deepcopy(data)
        self.writes = 0

    async def async_load(self):
        return deepcopy(self.data)

    async def async_save(self, data):
        self.data = deepcopy(data)
        self.writes += 1


class EngineScopeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.source = model.AlertEngine(MemoryStore(selected=True))
        await self.source.async_load()
        await self.source.async_save_rule(rule(), 0)
        await self.source.async_evaluate({"sensor.temp": "11"}, 1000, 0)
        self.alert_id = self.source.snapshot()["alerts"][0]["id"]
        self.store = LatestStore()
        self.now = 1001.0

    async def engine(self, *, device_exists=None):
        engine = engine_module.OperationPolicyEngine(
            self.store,
            self.source,
            clock=lambda: self.now,
            device_exists=device_exists or (lambda value: True),
        )
        await engine.async_load()
        return engine

    async def test_device_and_incident_scopes_commit_one_fixed_expiry_policy(self):
        engine = await self.engine()
        for index, (scope, target) in enumerate(
            (("device", DEVICE_ID), ("incident", self.alert_id))
        ):
            with self.subTest(scope=scope):
                result = await engine.async_set_suppression(
                    scope, target, 3600, index, "a" * 32 if index == 0 else "b" * 32,
                    actor_user_id=ACTOR_ID,
                )
                self.assertEqual("set", result["operation"]["outcome"])
                self.assertEqual(
                    result["operation"]["target"], dict(scope=scope, target_id=target)
                )
                self.assertEqual({"duration_seconds": 3600}, result["operation"]["parameters"])
        self.assertEqual(
            ["device:" + DEVICE_ID, "incident:" + self.alert_id],
            sorted(self.store.data["policies"]),
        )
        for policy_row in self.store.data["policies"].values():
            self.assertEqual(
                {"policy_id", "scope", "target_id", "actor_user_id", "created_at", "expires_at", "request_id"},
                set(policy_row),
                "policy rows keep the pre-B4 seven-key shape",
            )

    async def test_device_admission_requires_a_registered_device(self):
        engine = await self.engine(device_exists=lambda value: value == DEVICE_ID)
        with self.assertRaises(ValidationError):
            await engine.async_set_suppression("device", "x" * 32, 3600, 0, "a" * 32, actor_user_id=ACTOR_ID)
        await engine.async_set_suppression("device", DEVICE_ID, 3600, 0, "a" * 32, actor_user_id=ACTOR_ID)

    async def test_sibling_flag_lives_only_in_the_audit_parameters(self):
        engine = await self.engine()
        result = await engine.async_set_suppression(
            "rule", RULE_ID, 3600, 0, "a" * 32, actor_user_id=ACTOR_ID, include_siblings=True
        )
        operation = result["operation"]
        self.assertEqual(dict(scope="rule", target_id=RULE_ID), operation["target"])
        self.assertEqual({"duration_seconds": 3600, "include_siblings": True}, operation["parameters"])
        self.assertEqual(
            {"policy_id", "scope", "target_id", "actor_user_id", "created_at", "expires_at", "request_id"},
            set(self.store.data["policies"]["rule:" + RULE_ID]),
        )
        # Replay is exact: same request id and same parameters replay, anything
        # else is a client error rather than a silent widening.
        replay = await engine.async_set_suppression(
            "rule", RULE_ID, 3600, 0, "a" * 32, actor_user_id=ACTOR_ID, include_siblings=True
        )
        self.assertTrue(replay["replayed"])
        self.assertEqual(operation, replay["operation"])
        with self.assertRaises(ValidationError):
            await engine.async_set_suppression(
                "rule", RULE_ID, 3600, 0, "a" * 32, actor_user_id=ACTOR_ID
            )

    async def test_sibling_flag_is_rejected_for_device_and_incident_scopes(self):
        engine = await self.engine()
        for scope, target in (("device", DEVICE_ID), ("incident", self.alert_id)):
            with self.subTest(scope=scope), self.assertRaises(ValidationError):
                await engine.async_set_suppression(
                    scope, target, 3600, 0, "a" * 32, actor_user_id=ACTOR_ID, include_siblings=True
                )
        with self.assertRaises(ValidationError):
            await engine.async_set_suppression(
                "rule", RULE_ID, 3600, 0, "a" * 32, actor_user_id=ACTOR_ID, include_siblings="yes"
            )

    def test_validate_document_parameter_shapes(self):
        base = dict(
            request_id="a" * 32,
            actor_kind="human",
            actor_user_id=ACTOR_ID,
            action="set_suppression",
            target=dict(scope="rule", target_id=RULE_ID),
            expected_revision=0,
            revision=1,
            occurred_at=model.timestamp(1001),
            outcome="set",
        )

        def document(parameters, scope="rule", target_id=RULE_ID):
            # The audit row implies the policy row; rebuild both consistently
            # so only the parameter shape is under test.
            target = dict(scope=scope, target_id=target_id)
            created = policy.create_policy(
                scope=scope,
                target_id=target_id,
                actor_user_id=ACTOR_ID,
                created_at=model.timestamp(1001),
                duration_seconds=3600,
                request_id="a" * 32,
            )
            return engine_module.validate_document(
                dict(
                    schema_version=1,
                    revision=1,
                    clock_floor=model.timestamp(1001),
                    policies={scope + ":" + target_id: created},
                    closures={},
                    audit=[base | dict(parameters=parameters, target=target)],
                )
            )

        # Legacy duration-only rows, the sparse B4 row, and the merged B1+B4
        # union row (ttl_source + include_siblings) all load.
        self.assertEqual(1, document({"duration_seconds": 3600})["revision"])
        self.assertEqual(1, document({"duration_seconds": 3600, "ttl_source": "service"})["revision"])
        self.assertEqual(1, document({"duration_seconds": 3600, "include_siblings": True})["revision"])
        self.assertEqual(
            1,
            document({"duration_seconds": 3600, "include_siblings": True, "ttl_source": "service"})["revision"],
        )
        for bad in (
            {"duration_seconds": 3600, "include_siblings": False},
            {"duration_seconds": 3600, "include_siblings": "yes"},
            {"duration_seconds": 3600, "include_siblings": True, "ttl_source": "bogus"},
            {"duration_seconds": 3600, "extra": 1},
            {"duration_seconds": "3600"},
        ):
            with self.subTest(parameters=bad), self.assertRaises(ValidationError):
                document(bad)
        # The sibling linkage only exists for rule targets.
        with self.assertRaises(ValidationError):
            document({"duration_seconds": 3600, "include_siblings": True}, scope="device", target_id=DEVICE_ID)

    async def test_sibling_flag_survives_a_store_round_trip(self):
        engine = await self.engine()
        await engine.async_set_suppression(
            "rule", RULE_ID, 3600, 0, "a" * 32, actor_user_id=ACTOR_ID, include_siblings=True
        )
        reloaded = engine_module.OperationPolicyEngine(
            LatestStore(self.store.data), self.source, clock=lambda: self.now
        )
        await reloaded.async_load()
        self.assertTrue(reloaded.available)
        row = next(r for r in reloaded.document["audit"] if r["action"] == "set_suppression")
        self.assertEqual({"duration_seconds": 3600, "include_siblings": True}, row["parameters"])


class WorkflowIsolationTests(unittest.TestCase):
    """B4 acceptance: scope=device pauses that device only; scope=incident only that incident."""

    def context(self, **changes):
        return (
            dict(id=INCIDENT_ID, rule_id=RULE_ID, entity_id="sensor.temp", status="active", reason="condition_met")
            | changes
        )

    def record(self, scope, target_id, **changes):
        return (
            dict(
                policy_id="a" * 32,
                scope=scope,
                target_id=target_id,
                actor_user_id=ACTOR_ID,
                created_at="2026-10-19T00:00:00+00:00",
                expires_at="2026-10-19T01:00:00+00:00",
                request_id="a" * 32,
            )
            | changes
        )

    def project(self, policies, **changes):
        return policy.project_workflow(
            self.context(), policies, now="2026-10-19T00:30:00+00:00", **changes
        )

    def test_device_policy_snoozes_only_that_device(self):
        policies = [self.record("device", DEVICE_ID)]
        snoozed = self.project(policies, device_id=DEVICE_ID)
        self.assertEqual("snoozed", snoozed["workflow_status"])
        self.assertTrue(snoozed["notification_suppressed"])
        for other in ("c" * 32, None):
            with self.subTest(device_id=other):
                active = self.project(policies, device_id=other)
                self.assertEqual("active", active["workflow_status"])
                self.assertFalse(active["notification_suppressed"])
                self.assertEqual([], active["matching_policies"])

    def test_incident_policy_snoozes_only_that_incident(self):
        policies = [self.record("incident", INCIDENT_ID)]
        self.assertEqual("snoozed", self.project(policies)["workflow_status"])
        other = self.project(policies)
        # A different incident id in the same context is a different incident.
        moved = policy.project_workflow(
            self.context(id="b" * 32), policies, now="2026-10-19T00:30:00+00:00"
        )
        self.assertEqual("active", moved["workflow_status"])
        self.assertFalse(moved["notification_suppressed"])

    def test_rule_policy_does_not_leak_into_device_or_incident_scope(self):
        policies = [self.record("rule", RULE_ID)]
        # The rule policy matches through the rule target regardless of the
        # device context; it never gains a match through scope alone.
        result = self.project(policies, device_id=DEVICE_ID)
        self.assertEqual([policies[0]], result["matching_policies"])
        # A device-scoped policy whose id coincides with a rule id does not
        # match when no device is bound to the context.
        coincident = [self.record("device", "a" * 32)]
        self.assertEqual("active", self.project(coincident, device_id=None)["workflow_status"])
        # An incident-scoped policy never matches through rule identity.
        incident_policy = [self.record("incident", "a" * 32)]
        self.assertEqual("active", self.project(incident_policy)["workflow_status"])
        # An unrelated rule target matches nothing at any scope.
        unrelated = self.project([self.record("rule", "another-rule")])
        self.assertEqual("active", unrelated["workflow_status"])


if __name__ == "__main__":
    unittest.main()