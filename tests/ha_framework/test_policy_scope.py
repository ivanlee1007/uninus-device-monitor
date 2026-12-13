"""M5-B4 device/incident independent scope through real Core, Auth and registry.

Acceptance pinned natively (docs/plans/2026-12-13-m5-backlog.md §B4):
- scope=device pauses ALL rules of that device only; other devices keep
  dispatching, end to end through the real notification gate.
- scope=incident pauses only that incident; a later incident of the same rule
  still dispatches.
- Optional sibling linkage pauses same-device sibling rules only (registry
  device membership, current at gate time); deviceless rules never join.
- Audit records the scope; the sparse include_siblings parameter only exists
  for rule pauses and replays exactly.
- Non-admin principals are rejected for every new scope (permission
  assertions), before any target lookup.
- Device policies expire on their own fixed TTL (B1 compatibility default
  3600; the B1 rebase applies custom duration resolution to every scope).
"""

import json
import unittest
from pathlib import Path

import test_operations_runtime as helpers
from homeassistant.core import Context, callback
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from test_runtime import rule

from custom_components.uninus_device_monitor.const import DOMAIN

ENTITY_A1 = "sensor.scope_a1"
ENTITY_A2 = "sensor.scope_a2"
ENTITY_B1 = "sensor.scope_b1"
ENTITY_ORPHAN = "sensor.scope_orphan"
ENTITIES = (ENTITY_A1, ENTITY_A2, ENTITY_B1, ENTITY_ORPHAN)


class PolicyScopeCoreTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = helpers.OperationsCoreTests.asyncSetUp
    asyncTearDown = helpers.OperationsCoreTests.asyncTearDown
    setup_boundary = helpers.OperationsCoreTests.setup_boundary
    setup_runtime = helpers.OperationsCoreTests.setup_runtime

    async def control(
        self,
        service,
        *,
        target,
        revision=0,
        source_revision=None,
        request_id="a" * 32,
        user_id=None,
        **extra,
    ):
        runtime = self.entry.runtime_data
        return await self.hass.services.async_call(
            DOMAIN,
            service,
            {
                **target,
                "expected_revision": revision,
                "expected_source_revision": runtime.engine.document["revision"]
                if source_revision is None
                else source_revision,
                "request_id": request_id,
                **extra,
            },
            blocking=True,
            return_response=True,
            context=Context(user_id=self.admin.id if user_id is None else user_id),
        )

    async def prepare_scope(self):
        await self.setup_boundary()
        self.calls = []

        @callback
        def notification(call):
            path = Path(self.directory.name, ".storage", f"{DOMAIN}.alerting")
            self.assertEqual(
                "pending", json.loads(path.read_text())["data"]["alerts"][-1]["action_status"]
            )
            self.calls.append(dict(call.data))

        self.hass.services.async_register("persistent_notification", "create", notification)
        await self.setup_runtime()
        from homeassistant.config_entries import ConfigEntry
        from homeassistant.helpers import device_registry as dr, entity_registry as er

        from scope_fixtures import seed_scope

        # The device registry validates the linking config entry against the
        # real ConfigEntries component; provide one exact fixture entry.
        scope_entry = ConfigEntry(
            domain="scope_fixture",
            title="Isolated scope registry fixture",
            data={},
            options={},
            version=1,
            minor_version=1,
            source="user",
            unique_id=None,
            discovery_keys={},
            subentries_data=[],
        )
        self.hass.config_entries.async_get_entry = (
            lambda entry_id: scope_entry if entry_id == scope_entry.entry_id else None
        )
        device_registry = dr.async_get(self.hass)
        if not hasattr(device_registry, "devices"):
            await device_registry.async_load()
        registry = er.async_get(self.hass)
        if not hasattr(registry, "entities"):
            await registry.async_load()
        self.dev_a = device_registry.async_get_or_create(
            config_entry_id=scope_entry.entry_id, identifiers={("scope_fixture", "device-a")}
        )
        self.dev_b = device_registry.async_get_or_create(
            config_entry_id=scope_entry.entry_id, identifiers={("scope_fixture", "device-b")}
        )
        for entity_id, device in (
            (ENTITY_A1, self.dev_a),
            (ENTITY_A2, self.dev_a),
            (ENTITY_B1, self.dev_b),
            (ENTITY_ORPHAN, None),
        ):
            domain, name = entity_id.split(".")
            entry = registry.async_get(entity_id)
            if entry is None:
                entry = registry.async_get_or_create(
                    domain,
                    "scope_fixture",
                    entity_id,
                    suggested_object_id=name,
                    device_id=device.id if device is not None else None,
                )
            self.assertEqual(entity_id, entry.entity_id)
        await seed_scope(self.hass, self.entry.runtime_data.engine, entity_ids=ENTITIES)
        engine = self.entry.runtime_data.engine
        for index, (rule_id, entity_id) in enumerate(
            (
                ("scope-a1", ENTITY_A1),
                ("scope-a2", ENTITY_A2),
                ("scope-b1", ENTITY_B1),
                ("scope-orphan", ENTITY_ORPHAN),
            )
        ):
            await engine.async_save_rule(
                rule(id=rule_id, entity_id=entity_id, cooldown_seconds=0),
                index,
                owner_id=self.admin.id,
            )

    async def sample(self, entity_id, state):
        self.hass.states.async_set(entity_id, state)
        await self.hass.async_block_till_done()

    def alerts_by_rule(self):
        return {
            alert["rule_id"]: alert
            for alert in self.entry.runtime_data.engine.document["alerts"]
        }

    async def test_device_scope_pauses_only_that_device_end_to_end(self):
        await self.prepare_scope()
        await self.control(
            "pause_rule_notifications",
            target={"scope": "device", "device_id": self.dev_a.id},
        )
        await self.sample(ENTITY_A1, "36")
        await self.sample(ENTITY_A2, "36")
        await self.sample(ENTITY_B1, "36")
        await self.sample(ENTITY_ORPHAN, "36")
        alerts = self.alerts_by_rule()
        self.assertEqual("suppressed", alerts["scope-a1"]["action_status"])
        self.assertEqual("suppressed", alerts["scope-a2"]["action_status"])
        self.assertEqual("succeeded", alerts["scope-b1"]["action_status"])
        self.assertEqual("succeeded", alerts["scope-orphan"]["action_status"])
        self.assertEqual(2, len(self.calls), "only the other device and the orphan dispatch")

    async def test_device_scope_resume_lets_every_device_rule_notify_again(self):
        await self.prepare_scope()
        await self.control(
            "pause_rule_notifications",
            target={"scope": "device", "device_id": self.dev_a.id},
        )
        await self.sample(ENTITY_A1, "36")
        self.assertEqual([], self.calls)
        cleared = await self.control(
            "resume_rule_notifications",
            target={"scope": "device", "device_id": self.dev_a.id},
            revision=1,
            request_id="b" * 32,
        )
        self.assertEqual([], cleared["snapshot"]["policies"])
        self.assertEqual("cleared", cleared["operation"]["outcome"])
        await self.sample(ENTITY_A1, "30")
        await self.sample(ENTITY_A1, "36")
        self.assertEqual(1, len(self.calls))
        self.assertEqual("succeeded", self.alerts_by_rule()["scope-a1"]["action_status"])

    async def test_sibling_linkage_pauses_same_device_rules_only(self):
        await self.prepare_scope()
        await self.control(
            "pause_rule_notifications", target={"rule_id": "scope-a1"}, include_siblings=True
        )
        await self.sample(ENTITY_A1, "36")
        await self.sample(ENTITY_A2, "36")
        await self.sample(ENTITY_B1, "36")
        await self.sample(ENTITY_ORPHAN, "36")
        alerts = self.alerts_by_rule()
        self.assertEqual("suppressed", alerts["scope-a1"]["action_status"], "own rule pauses")
        self.assertEqual("suppressed", alerts["scope-a2"]["action_status"], "sibling pauses")
        self.assertEqual("succeeded", alerts["scope-b1"]["action_status"], "other device")
        self.assertEqual("succeeded", alerts["scope-orphan"]["action_status"], "deviceless")
        self.assertEqual(2, len(self.calls))
        audit = self.hass.data[DOMAIN]["rule_notifications_engine"].document["audit"]
        self.assertEqual(
            {"duration_seconds": 3600, "ttl_source": "default", "include_siblings": True},
            audit[-1]["parameters"],
        )

    async def test_without_the_flag_sibling_rules_keep_notifying(self):
        await self.prepare_scope()
        await self.control("pause_rule_notifications", target={"rule_id": "scope-a1"})
        await self.sample(ENTITY_A1, "36")
        await self.sample(ENTITY_A2, "36")
        alerts = self.alerts_by_rule()
        self.assertEqual("suppressed", alerts["scope-a1"]["action_status"])
        self.assertEqual("succeeded", alerts["scope-a2"]["action_status"])
        self.assertEqual(1, len(self.calls))

    async def test_incident_scope_denies_only_that_incident(self):
        await self.prepare_scope()
        await self.sample(ENTITY_A1, "36")
        first = self.entry.runtime_data.engine.document["alerts"][-1]
        self.assertEqual("succeeded", first["action_status"])
        await self.control(
            "pause_rule_notifications",
            target={"scope": "incident", "incident_id": first["id"]},
        )
        runtime = self.entry.runtime_data
        gate = runtime.engine.notification_gate
        generation = runtime.engine.observation_generation()
        denied = await gate(
            {
                "incident_id": first["id"],
                "rule_id": "scope-a1",
                "entity_id": ENTITY_A1,
                "generation": generation.get("scope-a1"),
            }
        )
        self.assertFalse(denied)
        allowed = await gate(
            {
                "incident_id": "b" * 32,
                "rule_id": "scope-a1",
                "entity_id": ENTITY_A1,
                "generation": generation.get("scope-a1"),
            }
        )
        self.assertTrue(allowed)
        # A later incident of the same rule is a different incident and fires.
        await self.sample(ENTITY_A1, "30")
        await self.sample(ENTITY_A1, "36")
        second = self.entry.runtime_data.engine.document["alerts"][-1]
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual("succeeded", second["action_status"])
        self.assertEqual(2, len(self.calls))

    async def test_device_scope_requires_a_registered_device(self):
        await self.prepare_scope()
        with self.assertRaises(ServiceValidationError) as caught:
            await self.control(
                "pause_rule_notifications", target={"scope": "device", "device_id": "f" * 32}
            )
        self.assertEqual("operation_invalid", caught.exception.translation_key)
        result = await self.control(
            "pause_rule_notifications",
            target={"scope": "device", "device_id": self.dev_a.id},
        )
        self.assertEqual(dict(scope="device", target_id=self.dev_a.id), result["operation"]["target"])

    async def test_incident_scope_requires_an_active_incident(self):
        await self.prepare_scope()
        # Failed admissions never commit, so the policy revision stays 0.
        with self.assertRaises(ServiceValidationError) as caught:
            await self.control(
                "pause_rule_notifications", target={"scope": "incident", "incident_id": "f" * 32}
            )
        self.assertEqual("operation_invalid", caught.exception.translation_key)
        await self.sample(ENTITY_A1, "36")
        active_id = self.entry.runtime_data.engine.document["alerts"][-1]["id"]
        await self.sample(ENTITY_A1, "30")  # resolved
        with self.assertRaises(ServiceValidationError) as caught:
            await self.control(
                "pause_rule_notifications",
                target={"scope": "incident", "incident_id": active_id},
            )
        self.assertEqual("operation_invalid", caught.exception.translation_key)
        await self.sample(ENTITY_A1, "36")
        live_id = self.entry.runtime_data.engine.document["alerts"][-1]["id"]
        result = await self.control(
            "pause_rule_notifications",
            target={"scope": "incident", "incident_id": live_id},
        )
        self.assertEqual(dict(scope="incident", target_id=live_id), result["operation"]["target"])
        self.assertEqual(1, self.hass.data[DOMAIN]["rule_notifications_engine"].document["revision"])

    async def test_scope_wire_validation_matrix(self):
        import voluptuous as vol

        await self.prepare_scope()
        base = {
            "expected_revision": 0,
            "expected_source_revision": self.entry.runtime_data.engine.document["revision"],
            "request_id": "a" * 32,
        }
        # Unknown keys are still rejected by the registered schema (B1:
        # duration_seconds is a known wire key now; the audit-only ttl_source
        # remains computed adapter-side and is not a wire key).
        for extra in (
            {"actor_user_id": self.admin.id},
            {"ttl_source": "service"},
            {"scope": "device", "device_id": self.dev_a.id, "unexpected": 1},
            {"scope": "rule", "rule_id": "scope-a1", "include_siblings": "yes", "junk": True},
        ):
            with self.subTest(extra=extra), self.assertRaises(vol.Invalid):
                await self.hass.services.async_call(
                    DOMAIN,
                    "pause_rule_notifications",
                    {**base, **extra},
                    blocking=True,
                    return_response=True,
                    context=Context(user_id=self.admin.id),
                )
        # Known keys with invalid combinations surface as operation_invalid.
        for target in (
            {},
            {"rule_id": "scope-a1", "device_id": self.dev_a.id},
            {"scope": "global", "rule_id": "scope-a1"},
            {"scope": "device", "rule_id": "scope-a1"},
            {"scope": "device", "device_id": "dev_a"},
            {"scope": "device", "device_id": "F" * 32},
            {"scope": "incident", "incident_id": "e" * 31},
            {"scope": "rule", "incident_id": "e" * 32},
            {"scope": 1, "rule_id": "scope-a1"},
        ):
            with self.subTest(target=target), self.assertRaises(ServiceValidationError) as caught:
                await self.hass.services.async_call(
                    DOMAIN,
                    "pause_rule_notifications",
                    {**base, **target},
                    blocking=True,
                    return_response=True,
                    context=Context(user_id=self.admin.id),
                )
            self.assertEqual("operation_invalid", caught.exception.translation_key)
        # The linkage flag is a pause-only wire option: resume rejects it at
        # the schema level (unknown key), pause rejects it for non-rule scopes
        # at the pure layer.
        for extra in (
            {"include_siblings": True},
            {"include_siblings": False},
            {"include_siblings": 1},
        ):
            with self.subTest(resume=extra), self.assertRaises(vol.Invalid):
                await self.control(
                    "resume_rule_notifications", target={"rule_id": "scope-a1"}, **extra
                )
        for target, extra in (
            ({"scope": "device", "device_id": self.dev_a.id}, {"include_siblings": True}),
            ({"scope": "incident", "incident_id": "e" * 32}, {"include_siblings": True}),
        ):
            with self.subTest(target=target), self.assertRaises(ServiceValidationError):
                await self.control("pause_rule_notifications", target=target, **extra)
        self.assertEqual(0, self.hass.data[DOMAIN]["rule_notifications_engine"].document["revision"])
        # Backward compatibility: the legacy rule-only wire still works.
        legacy = await self.hass.services.async_call(
            DOMAIN,
            "pause_rule_notifications",
            {**base, "rule_id": "scope-a1"},
            blocking=True,
            return_response=True,
            context=Context(user_id=self.admin.id),
        )
        self.assertEqual(dict(scope="rule", target_id="scope-a1"), legacy["operation"]["target"])
        self.assertEqual(
            {"duration_seconds": 3600, "ttl_source": "default"}, legacy["operation"]["parameters"]
        )

    async def test_non_admin_rejected_for_device_incident_and_sibling(self):
        await self.prepare_scope()
        viewer = await self.hass.auth.async_create_user("Scope viewer")
        self.assertFalse(viewer.is_admin)
        for target in (
            {"scope": "device", "device_id": self.dev_a.id},
            {"scope": "incident", "incident_id": "e" * 32},
            {"rule_id": "scope-a1"},
            {"rule_id": "scope-a1", "include_siblings": True},
        ):
            with self.subTest(target=target), self.assertRaises(Unauthorized):
                await self.control(
                    "pause_rule_notifications", target=target, user_id=viewer.id
                )
        with self.assertRaises(Unauthorized):
            await self.control(
                "resume_rule_notifications",
                target={"scope": "device", "device_id": self.dev_a.id},
                user_id=viewer.id,
            )
        self.assertEqual(0, self.hass.data[DOMAIN]["rule_notifications_engine"].document["revision"])

    async def test_audit_records_scope_and_sibling_parameters(self):
        await self.prepare_scope()
        first = await self.control(
            "pause_rule_notifications",
            target={"scope": "device", "device_id": self.dev_a.id},
        )
        self.assertEqual(
            {"duration_seconds": 3600, "ttl_source": "default"}, first["operation"]["parameters"]
        )
        second = await self.control(
            "pause_rule_notifications",
            target={"rule_id": "scope-a1"},
            revision=1,
            request_id="b" * 32,
            include_siblings=True,
        )
        self.assertEqual(
            {"duration_seconds": 3600, "ttl_source": "default", "include_siblings": True},
            second["operation"]["parameters"],
        )
        # Exact replay returns the original receipt; a widened replay is invalid.
        replay = await self.control(
            "pause_rule_notifications",
            target={"scope": "device", "device_id": self.dev_a.id},
        )
        self.assertTrue(replay["replayed"])
        self.assertEqual(first["operation"], replay["operation"])
        with self.assertRaises(ServiceValidationError):
            await self.control(
                "pause_rule_notifications",
                target={"scope": "device", "device_id": self.dev_a.id},
                request_id="b" * 32,
                revision=1,
            )
        snapshot = await self.hass.data[DOMAIN]["rule_notifications_engine"].async_snapshot()
        self.assertEqual(
            {"device", "rule"}, {policy["scope"] for policy in snapshot["policies"]}
        )
        print(
            "POLICY_SCOPE_NATIVE_AUDIT="
            + json.dumps(snapshot["audit"], sort_keys=True)
        )

    async def test_device_policy_expires_on_its_own_ttl_and_resumes(self):
        await self.prepare_scope()
        runtime = self.entry.runtime_data
        clock = [runtime.wall_time()]
        runtime.wall_time = lambda: clock[0]
        await self.control(
            "pause_rule_notifications",
            target={"scope": "device", "device_id": self.dev_a.id},
        )
        await self.sample(ENTITY_A1, "36")
        await self.sample(ENTITY_B1, "36")
        self.assertEqual(1, len(self.calls), "device A stays paused, device B fires")
        # B1 compatibility default: the fixed 3600s TTL expires per policy.
        # The B1 rebase applies custom duration resolution to every scope.
        clock[0] += 3601
        await self.sample(ENTITY_A1, "30")
        await self.sample(ENTITY_A1, "36")
        self.assertEqual(2, len(self.calls), "expired device policy resumes dispatch")
        policy = self.hass.data[DOMAIN]["rule_notifications_engine"]
        self.assertEqual({}, policy.document["policies"])
        expiry = next(row for row in policy.document["audit"] if row["action"] == "expire_suppression")
        self.assertEqual(dict(scope="device", target_id=self.dev_a.id), expiry["target"])
        print("POLICY_SCOPE_NATIVE_EXPIRY=" + json.dumps(expiry, sort_keys=True))


if __name__ == "__main__":
    unittest.main()