"""Behavior-first selected monitoring storage and runtime tests (no fake SDK)."""

import unittest

from pure_module_loader import load_pure_module
from test_alerting import MemoryStore, rule


class SelectedMonitoringTests(unittest.IsolatedAsyncioTestCase):
    async def test_legacy_rules_never_evaluate_without_explicit_selection(self):
        model = load_pure_module("alerting")
        legacy = {
            "schema_version": 1,
            "revision": 7,
            "rules": [rule()],
            "alerts": [],
            "cooldowns": {"hot": 100},
        }
        store = MemoryStore(legacy)
        engine = model.AlertEngine(store)
        await engine.async_load()
        await engine.async_evaluate({"sensor.temp": "99"}, 101, 1)
        self.assertEqual(
            [],
            engine.snapshot()["alerts"],
            "Legacy migration must suspend monitoring, not alert on all legacy sources",
        )
        self.assertEqual({"confirmed": False, "entities": []}, engine.document["monitoring"])
        self.assertEqual({}, engine.document["action_owners"])
        self.assertEqual(7, engine.document["revision"])
        self.assertEqual({"hot": 100}, engine.document["cooldowns"])
        self.assertIsNone(engine.document["rules"][0]["monitored_key"])
        self.assertEqual(2, engine.snapshot()["schema_version"])

    async def test_malformed_bound_identity_fails_closed_without_rewriting_source(self):
        from test_alerting import selected_document

        model = load_pure_module("alerting")
        document = selected_document()
        document["rules"] = [rule(monitored_key="not-a-server-identity")]
        store = MemoryStore(document)
        engine = model.AlertEngine(store)
        await engine.async_load()
        self.assertFalse(
            engine.available,
            "Malformed bound identity is corrupt storage, not a valid suspended rule",
        )
        self.assertEqual("storage_invalid", engine.error)
        self.assertEqual([], store.saves)
        self.assertEqual(document, store.data)

    async def test_legacy_unbound_rule_cannot_carry_an_authorized_owner(self):
        from test_alerting import selected_document

        model = load_pure_module("alerting")
        document = selected_document()
        document["rules"] = [rule(monitored_key=None)]
        document["action_owners"] = {"hot": "a" * 32}
        store = MemoryStore(document)
        engine = model.AlertEngine(store)
        await engine.async_load()
        self.assertFalse(
            engine.available, "Legacy unbound rules cannot claim saved human authorization"
        )
        self.assertEqual("storage_invalid", engine.error)
        self.assertEqual([], store.saves)
        # A previously bound, now deselected rule is valid dormant configuration.
        document["rules"][0]["monitored_key"] = "registry:removed-identity"
        model.validate_document(document)

    async def test_oversized_action_depth_is_rejected_before_copying(self):
        model = load_pure_module("alerting")
        nested = []
        for _ in range(2000):
            nested = [nested]
        failure = None
        try:
            model.validate_action({"service": "script.literal", "data": {"nested": nested}})
        except Exception as error:
            failure = error
        self.assertIsInstance(
            failure,
            model.ValidationError,
            "Bounded action validation must reject depth before recursive deepcopy",
        )

    async def test_bound_rule_cached_entity_must_match_present_selected_identity(self):
        from test_alerting import selected_document

        model = load_pure_module("alerting")
        document = selected_document()
        document["rules"] = [rule(monitored_key="registry:sensor.other")]
        store = MemoryStore(document)
        engine = model.AlertEngine(store)
        await engine.async_load()
        self.assertFalse(engine.available, "Bound rule cannot borrow another selection's identity")
        self.assertEqual("storage_invalid", engine.error)
        self.assertEqual([], store.saves)

    async def test_new_install_has_no_monitoring_fallback(self):
        engine = load_pure_module("alerting").AlertEngine(MemoryStore())
        await engine.async_load()
        self.assertEqual({"confirmed": False, "entities": []}, engine.document.get("monitoring"))
        self.assertEqual(
            set(engine.snapshot()),
            {
                "schema_version",
                "revision",
                "rules",
                "alerts",
                "available",
                "error",
                "action_mode",
                "authorized_rule_ids",
            },
        )
