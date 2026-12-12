"""Deterministic numeric alerting tests; no Home Assistant framework involved."""

import unittest

from pure_module_loader import load_pure_module


def rule(**changes):
    data = dict(
        id="hot",
        name="Hot",
        entity_id="sensor.temp",
        enabled=True,
        operator="above",
        threshold=10,
        minimum=None,
        maximum=None,
        duration_seconds=0,
        cooldown_seconds=60,
        severity="warning",
        action=None,
        notify_on_recovery=False,
    )
    result = dict(data, **changes)
    result.setdefault("monitored_key", "registry:" + result["entity_id"])
    if (
        type(result["action"]) is dict
        and "service" in result["action"]
        and "data" in result["action"]
    ):
        result["action"] = dict(result["action"])
        result["action"].setdefault("target", {})
    return result


def selected_document(entity_ids=("sensor.temp", "sensor.other", "sensor.always")):
    return dict(
        schema_version=2,
        revision=0,
        rules=[],
        alerts=[],
        cooldowns={},
        monitoring={
            "confirmed": True,
            "entities": [
                dict(
                    key="registry:" + entity_id,
                    registry_id=entity_id,
                    entity_id=entity_id,
                    tombstoned=False,
                )
                for entity_id in entity_ids
            ],
        },
        action_owners={},
    )


class MemoryStore:
    def __init__(self, data=None, *, selected=False):
        from copy import deepcopy

        if selected and data is None:
            data = selected_document()
        self.data = deepcopy(data)
        self.saves = []
        self.fail = False

    async def async_load(self):
        from copy import deepcopy

        return deepcopy(self.data)

    async def async_save(self, data):
        from copy import deepcopy

        if self.fail:
            raise OSError("credential-secret")
        self.data = deepcopy(data)
        self.saves.append(deepcopy(data))


class EngineTests(unittest.IsolatedAsyncioTestCase):
    async def test_action_service_with_leading_digit_object_id_roundtrips(self):
        model = load_pure_module("alerting")
        store = MemoryStore(selected=True)

        async def dispatch(action):
            return None

        engine = model.AlertEngine(store, dispatch)
        await engine.async_load()
        action = {"service": "script.1627266428150", "data": {"message": "Numeric"}}
        await engine.async_save_rule(rule(action=action), 0)
        self.assertEqual(
            "script.1627266428150", store.data["rules"][0]["action"]["service"]
        )
        model.validate_document(store.data)
        with self.assertRaises(model.ValidationError):
            model.validate_action({"service": "script.-bad", "data": {}})
        with self.assertRaises(model.ValidationError):
            model.validate_action({"service": "Script.turn_on", "data": {}})

    async def test_delayed_intent_uses_dispatch_clock_not_queued_duration_clock(self):
        import asyncio

        model = load_pure_module("alerting")
        store = MemoryStore(selected=True)
        clock = [1000, 0]
        attempts = []

        async def dispatch(action):
            attempts.append(clock[1])
            self.assertGreaterEqual(store.data["cooldowns"]["hot"], clock[0])

        engine = model.AlertEngine(store, dispatch, execution_clock=lambda: tuple(clock))
        await engine.async_load()
        action = {"service": "persistent_notification.create", "data": {"message": "Hot"}}
        await engine.async_save_rule(rule(action=action), 0)
        entered, release = asyncio.Event(), asyncio.Event()
        save = store.async_save

        async def blocked(data):
            if data["alerts"] and data["alerts"][-1]["action_status"] == "pending":
                entered.set()
                await release.wait()
            await save(data)

        store.async_save = blocked
        first = asyncio.create_task(engine.async_evaluate({"sensor.temp": "11"}, 1000, 0))
        await entered.wait()
        recovery = asyncio.create_task(engine.async_evaluate({"sensor.temp": "10"}, 1061, 61))
        breach = asyncio.create_task(engine.async_evaluate({"sensor.temp": "11"}, 1062, 62))
        clock[:] = [1100, 100]
        release.set()
        await asyncio.gather(first, recovery, breach)
        self.assertEqual([100], attempts)
        self.assertEqual("succeeded", engine.snapshot()["alerts"][0]["action_status"])
        self.assertEqual("suppressed", engine.snapshot()["alerts"][-1]["action_status"])
        self.assertEqual(1100, store.data["cooldowns"]["hot"])
        self.assertEqual(model.timestamp(1061), engine.snapshot()["alerts"][0]["resolved_at"])
        clock[:] = [1, 160]  # Wall jumps do not bypass/prolong the live cooldown.
        await engine.async_evaluate({"sensor.temp": "10"}, 1063, 63)
        await engine.async_evaluate({"sensor.temp": "11"}, 1064, 64)
        self.assertEqual([100, 160], attempts)
        self.assertEqual("succeeded", engine.snapshot()["alerts"][-1]["action_status"])

    async def test_active_alert_identity_must_match_enabled_rule_but_history_is_immutable(self):
        from copy import deepcopy

        model = load_pure_module("alerting")
        store = MemoryStore(selected=True)
        engine = model.AlertEngine(store)
        await engine.async_load()
        await engine.async_save_rule(rule(), 0)
        await engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
        valid = deepcopy(store.data)
        for key, value in (
            ("entity_id", "sensor.other"),
            ("name", "Other"),
            ("severity", "critical"),
        ):
            with self.subTest(key=key):
                corrupt = deepcopy(valid)
                corrupt["alerts"][0][key] = value
                broken_store = MemoryStore(corrupt)
                restored = model.AlertEngine(broken_store)
                await restored.async_load()
                self.assertFalse(restored.snapshot()["available"])
                self.assertEqual("storage_invalid", restored.snapshot()["error"])
                await restored.async_evaluate({"sensor.temp": "12"}, 101, 1)
                self.assertEqual([], broken_store.saves)
        await engine.async_save_rule(
            rule(entity_id="sensor.other", name="Other", severity="critical"), 1
        )
        self.assertEqual(
            "sensor.temp", model.validate_document(store.data)["alerts"][0]["entity_id"]
        )
        self.assertEqual("Hot", store.data["alerts"][0]["name"])
        self.assertEqual("warning", store.data["alerts"][0]["severity"])
        await engine.async_delete_rule("hot", 2)
        model.validate_document(store.data)

    async def test_restart_future_utc_anchor_is_bounded_to_one_cooldown_without_replay(self):
        model = load_pure_module("alerting")
        store = MemoryStore(selected=True)
        calls = []

        async def dispatch(action):
            calls.append(action)

        engine = model.AlertEngine(store, dispatch)
        await engine.async_load()
        action = {"service": "persistent_notification.create", "data": {"message": "Hot"}}
        await engine.async_save_rule(rule(action=action), 0)
        await engine.async_evaluate({"sensor.temp": "11"}, 1000000, 0)
        store.data["alerts"][0]["action_status"] = "pending"
        restored = model.AlertEngine(store, dispatch)
        await restored.async_load()
        self.assertEqual(1, restored.snapshot()["revision"])
        self.assertEqual("interrupted", restored.snapshot()["alerts"][0]["action_status"])
        await restored.async_evaluate({"sensor.temp": "11"}, 100, 1000)
        self.assertEqual(1, len(calls), "Restart must not replay active intent")
        await restored.async_evaluate({"sensor.temp": "10"}, 101, 1001)
        await restored.async_evaluate({"sensor.temp": "11"}, 102, 1002)
        self.assertEqual("suppressed", restored.snapshot()["alerts"][-1]["action_status"])
        await restored.async_evaluate({"sensor.temp": "10"}, 1, 1059)
        await restored.async_evaluate({"sensor.temp": "11"}, 2, 1060)
        self.assertEqual(2, len(calls), "Future persisted anchor cannot suppress indefinitely")
        self.assertEqual(1, restored.snapshot()["revision"])

    async def test_unrelated_edits_never_starve_pending_duration(self):
        model = load_pure_module("alerting")
        for operation in ("save", "delete", "repeated"):
            with self.subTest(operation=operation):
                engine = model.AlertEngine(MemoryStore(selected=True))
                await engine.async_load()
                await engine.async_save_rule(rule(duration_seconds=10), 0)
                await engine.async_save_rule(rule(id="other", enabled=False), 1)
                await engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
                if operation == "delete":
                    await engine.async_delete_rule("other", 2)
                else:
                    for instant in range(1, 10) if operation == "repeated" else (1,):
                        await engine.async_save_rule(
                            rule(id="other", enabled=False, threshold=10 + instant),
                            engine.snapshot()["revision"],
                        )
                        await engine.async_evaluate({"sensor.temp": "11"}, 100 + instant, instant)
                await engine.async_evaluate({"sensor.temp": "11"}, 110, 10)
                self.assertEqual(1, len(engine.snapshot()["alerts"]))
                self.assertEqual(model.timestamp(110), engine.snapshot()["alerts"][0]["opened_at"])

    async def test_unrelated_rule_mutation_keeps_current_unavailable_status(self):
        model = load_pure_module("alerting")
        engine = model.AlertEngine(MemoryStore(selected=True))
        await engine.async_load()
        await engine.async_save_rule(rule(), 0)
        await engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
        await engine.async_evaluate({"sensor.temp": None}, 101, 1)
        await engine.async_save_rule(rule(id="other", enabled=False), 1)
        self.assertEqual({"hot"}, engine.interrupted)
        self.assertEqual("source_unavailable", engine.snapshot()["alerts"][0]["reason"])
        await engine.async_evaluate({"sensor.temp": "10"}, 102, 2)
        self.assertEqual(set(), engine.interrupted)
        self.assertEqual("recovered", engine.snapshot()["alerts"][0]["reason"])

    async def test_cooldown_uses_monotonic_elapsed_across_forward_and_backward_wall_jumps(self):
        model = load_pure_module("alerting")
        for jumped_wall in (1000000, 1):
            with self.subTest(jumped_wall=jumped_wall):
                calls = []

                async def dispatch(action, calls=calls):
                    calls.append(action)

                engine = model.AlertEngine(MemoryStore(selected=True), dispatch)
                await engine.async_load()
                action = {"service": "persistent_notification.create", "data": {"message": "Hot"}}
                await engine.async_save_rule(rule(action=action), 0)
                await engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
                await engine.async_evaluate({"sensor.temp": "10"}, jumped_wall, 1)
                await engine.async_evaluate({"sensor.temp": "11"}, jumped_wall + 1, 2)
                self.assertEqual(1, len(calls), "Forward wall jump bypassed cooldown")
                await engine.async_evaluate({"sensor.temp": "10"}, jumped_wall + 2, 59)
                await engine.async_evaluate({"sensor.temp": "11"}, jumped_wall + 3, 60)
                self.assertEqual(2, len(calls), "Backward wall jump prolonged cooldown")

    async def test_queued_old_and_inflight_mutation_observations_cannot_start_new_duration(self):
        import asyncio

        model = load_pure_module("alerting")
        for during_io in (False, True):
            with self.subTest(during_io=during_io):
                store = MemoryStore(selected=True)
                engine = model.AlertEngine(store)
                await engine.async_load()
                await engine.async_save_rule(rule(duration_seconds=10), 0)
                entered, release = asyncio.Event(), asyncio.Event()
                save = store.async_save

                async def paused(data, entered=entered, release=release, save=save):
                    entered.set()
                    await release.wait()
                    await save(data)

                store.async_save = paused
                await engine.lock.acquire()
                mutation = asyncio.create_task(engine.async_save_rule(rule(duration_seconds=5), 1))
                await asyncio.sleep(0)
                if during_io:
                    engine.lock.release()
                    await entered.wait()
                stale = asyncio.create_task(engine.async_evaluate({"sensor.temp": "11"}, 100, 0))
                await asyncio.sleep(0)
                if not during_io:
                    engine.lock.release()
                    await entered.wait()
                release.set()
                await asyncio.gather(mutation, stale)
                await engine.async_evaluate({"sensor.temp": "11"}, 110, 10)
                self.assertEqual(
                    [], engine.snapshot()["alerts"], "Old observation started duration"
                )
                await engine.async_evaluate({"sensor.temp": "11"}, 115, 15)
                self.assertEqual(1, len(engine.snapshot()["alerts"]))
                await engine.async_evaluate({"sensor.temp": None}, 116, 16)
                self.assertEqual("source_unavailable", engine.snapshot()["alerts"][0]["reason"])
                await engine.async_evaluate({"sensor.temp": "10"}, 117, 17)
                self.assertEqual("recovered", engine.snapshot()["alerts"][0]["reason"])

    async def test_telemetry_and_action_completion_keep_configuration_revision(self):
        model = load_pure_module("alerting")
        store = MemoryStore(selected=True)

        async def dispatch(action):
            self.assertEqual(1, store.data["revision"])
            self.assertEqual("pending", store.data["alerts"][-1]["action_status"])

        engine = model.AlertEngine(store, dispatch)
        await engine.async_load()
        configured = rule(
            action={"service": "persistent_notification.create", "data": {"message": "Hot"}}
        )
        await engine.async_save_rule(configured, 0)
        await engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
        await engine.async_evaluate({"sensor.temp": "12"}, 101, 1)
        await engine.async_evaluate({"sensor.temp": None}, 102, 2)
        await engine.async_evaluate({"sensor.temp": "10"}, 103, 3)
        self.assertEqual(1, engine.snapshot()["revision"])
        self.assertEqual("succeeded", store.data["alerts"][-1]["action_status"])
        self.assertEqual("recovered", store.data["alerts"][-1]["reason"])
        saves = len(store.saves)
        self.assertEqual(1, (await engine.async_save_rule(configured, 1))["revision"])
        self.assertEqual(saves, len(store.saves))
        self.assertEqual(2, (await engine.async_save_rule(rule(), 1))["revision"])
        self.assertEqual(3, (await engine.async_delete_rule("hot", 2))["revision"])

    async def test_cancelled_save_fails_closed_and_never_dispatches(self):
        import asyncio

        model = load_pure_module("alerting")
        store = MemoryStore(selected=True)
        calls = []

        async def dispatch(action):
            calls.append(action)

        engine = model.AlertEngine(store, dispatch)
        await engine.async_load()
        action = {"service": "persistent_notification.create", "data": {"message": "Hot"}}
        await engine.async_save_rule(rule(action=action), 0)
        entered = asyncio.Event()

        async def blocked(data):
            entered.set()
            await asyncio.Future()

        store.async_save = blocked
        task = asyncio.create_task(engine.async_evaluate({"sensor.temp": "11"}, 100, 0))
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(engine.snapshot()["available"])
        self.assertEqual([], calls)

    async def test_history_bounds_preserve_active_and_rules_are_capped(self):
        model = load_pure_module("alerting")
        from unittest.mock import patch

        with patch.object(model, "MAX_RULES", 2), patch.object(model, "MAX_ALERTS", 3):
            engine = model.AlertEngine(MemoryStore(selected=True))
            await engine.async_load()
            await engine.async_save_rule(rule(id="always", entity_id="sensor.always"), 0)
            await engine.async_save_rule(rule(), 1)
            with self.assertRaises(model.ValidationError):
                await engine.async_save_rule(rule(id="third"), 2)
            for i in range(10):
                await engine.async_evaluate(
                    {"sensor.always": "11", "sensor.temp": "11"}, 100 + i * 2, i * 2
                )
                await engine.async_evaluate(
                    {"sensor.always": "11", "sensor.temp": "10"}, 101 + i * 2, i * 2 + 1
                )
            self.assertEqual(3, len(engine.snapshot()["alerts"]))
            self.assertEqual("always", engine.snapshot()["alerts"][0]["rule_id"])
            model.validate_document(engine.store.data)

    async def test_stop_during_intent_save_prevents_dispatch_and_contains_failures(self):
        import asyncio

        model = load_pure_module("alerting")
        calls = []

        async def failing(action):
            calls.append(action)
            raise RuntimeError("credential-secret")

        store = MemoryStore(selected=True)
        engine = model.AlertEngine(store, failing)
        await engine.async_load()
        action = {"service": "persistent_notification.create", "data": {"message": "Hot"}}
        await engine.async_save_rule(rule(action=action), 0)
        await engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
        self.assertEqual("failed", engine.snapshot()["alerts"][0]["action_status"])
        self.assertNotIn("credential-secret", repr(engine.snapshot()))
        await engine.async_evaluate({"sensor.temp": "10"}, 101, 1)
        entered, release = asyncio.Event(), asyncio.Event()
        original = store.async_save

        async def paused(data):
            if data["alerts"][-1]["action_status"] == "pending":
                entered.set()
                await release.wait()
            await original(data)

        store.async_save = paused
        task = asyncio.create_task(engine.async_evaluate({"sensor.temp": "11"}, 160, 60))
        await entered.wait()
        engine.stop()
        release.set()
        await task
        self.assertEqual(1, len(calls))
        self.assertEqual("interrupted", engine.snapshot()["alerts"][-1]["action_status"])
        with self.assertRaises(model.StorageError):
            await engine.async_save_rule(rule(), engine.snapshot()["revision"])

    async def test_restart_validation_pending_reset_and_no_replay(self):
        from copy import deepcopy

        model = load_pure_module("alerting")
        store = MemoryStore(selected=True)
        calls = []

        async def dispatch(action):
            calls.append(action)

        engine = model.AlertEngine(store, dispatch)
        await engine.async_load()
        action = {"service": "persistent_notification.create", "data": {"message": "Hot"}}
        await engine.async_save_rule(rule(action=action), 0)
        await engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
        store.data["alerts"][0]["action_status"] = "pending"
        restored = model.AlertEngine(store, dispatch)
        await restored.async_load()
        self.assertEqual("interrupted", restored.snapshot()["alerts"][0]["action_status"])
        await restored.async_evaluate({"sensor.temp": "11"}, 105, 5)
        self.assertEqual(1, len(calls))
        await restored.async_evaluate({"sensor.temp": "10"}, 106, 6)
        await restored.async_evaluate({"sensor.temp": "11"}, 107, 7)
        self.assertEqual("suppressed", restored.snapshot()["alerts"][-1]["action_status"])
        await restored.async_save_rule(rule(duration_seconds=10), restored.snapshot()["revision"])
        await restored.async_evaluate({"sensor.temp": "11"}, 110, 10)
        restarted = model.AlertEngine(store, dispatch)
        await restarted.async_load()
        await restarted.async_evaluate({"sensor.temp": "11"}, 200, 100)
        self.assertEqual(2, len(restarted.snapshot()["alerts"]))
        await restarted.async_evaluate({"sensor.temp": "11"}, 210, 110)
        self.assertEqual(3, len(restarted.snapshot()["alerts"]))
        valid = deepcopy(store.data)
        mutations = [
            dict(schema_version=3),
            dict(schema_version=True),
            dict(revision=True),
            dict(extra="secret"),
            dict(rules=[rule(threshold="10")]),
            dict(rules=[rule(), rule()]),
            dict(cooldowns={"unknown": 0}),
            dict(alerts=[{}]),
            dict(alerts=valid["alerts"] * 501),
        ]
        for change in mutations:
            broken_store = MemoryStore(dict(valid, **change))
            broken = model.AlertEngine(broken_store, dispatch)
            await broken.async_load()
            self.assertFalse(broken.snapshot()["available"], change.keys())
            self.assertEqual("storage_invalid", broken.snapshot()["error"])
            self.assertEqual([], broken_store.saves)
            with self.assertRaises(model.StorageError):
                await broken.async_save_rule(rule(), 0)

    async def test_notification_intent_saved_before_dispatch_and_cooldown(self):
        model = load_pure_module("alerting")
        store = MemoryStore(selected=True)
        calls = []

        async def dispatch(action):
            self.assertEqual("pending", store.data["alerts"][-1]["action_status"])
            self.assertIn("hot", store.data["cooldowns"])
            calls.append(action)

        engine = model.AlertEngine(store, dispatch)
        await engine.async_load()
        action = {"service": "persistent_notification.create", "data": {"message": "Hot"}}
        await engine.async_save_rule(rule(action=action), 0)
        await engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
        self.assertEqual(1, len(calls))
        self.assertEqual("succeeded", engine.snapshot()["alerts"][-1]["action_status"])
        await engine.async_evaluate({"sensor.temp": "10"}, 101, 1)
        await engine.async_evaluate({"sensor.temp": "11"}, 102, 2)
        self.assertEqual("suppressed", engine.snapshot()["alerts"][-1]["action_status"])
        self.assertEqual(1, len(calls))
        await engine.async_evaluate({"sensor.temp": "10"}, 159, 59)
        await engine.async_evaluate({"sensor.temp": "11"}, 160, 60)
        self.assertEqual(2, len(calls))
        await engine.async_evaluate({"sensor.temp": "10"}, 161, 61)
        store.fail = True
        with self.assertRaises(model.StorageError):
            await engine.async_evaluate({"sensor.temp": "11"}, 220, 120)
        self.assertEqual(2, len(calls))
        self.assertEqual("resolved", engine.snapshot()["alerts"][-1]["status"])

    async def test_revision_conflict_and_atomic_rule_changes_resolve_alerts(self):
        import asyncio

        model = load_pure_module("alerting")
        store = MemoryStore(selected=True)
        engine = model.AlertEngine(store)
        await engine.async_load()
        results = await asyncio.gather(
            engine.async_save_rule(rule(), 0),
            engine.async_save_rule(rule(id="other"), 0),
            return_exceptions=True,
        )
        self.assertEqual(1, sum(isinstance(r, model.ConflictError) for r in results))
        self.assertEqual(1, engine.snapshot()["revision"])
        await engine.async_evaluate({"sensor.temp": "11"}, 100, 10)
        await engine.async_save_rule(rule(enabled=False), engine.snapshot()["revision"])
        self.assertEqual("rule_changed", engine.snapshot()["alerts"][0]["reason"])
        self.assertEqual("resolved", engine.snapshot()["alerts"][0]["status"])
        await engine.async_save_rule(rule(), engine.snapshot()["revision"])
        await engine.async_evaluate({"sensor.temp": "11"}, 101, 11)
        await engine.async_delete_rule("hot", engine.snapshot()["revision"])
        self.assertEqual("rule_deleted", engine.snapshot()["alerts"][-1]["reason"])
        self.assertEqual([], engine.snapshot()["rules"])
        for revision in (-1, True, 1.0):
            with self.assertRaises(model.ValidationError):
                await engine.async_save_rule(rule(), revision)
        store.fail = True
        before = engine.snapshot()
        with self.assertRaises(model.StorageError):
            await engine.async_save_rule(rule(), before["revision"])
        self.assertEqual(before["rules"], engine.snapshot()["rules"])
        self.assertEqual(before["revision"], engine.snapshot()["revision"])
        self.assertFalse(engine.snapshot()["available"])
        self.assertNotIn("credential-secret", repr(engine.snapshot()))

    async def test_duration_dedupe_recovery_and_runtime_pending(self):
        model = load_pure_module("alerting")
        store = MemoryStore(selected=True)
        engine = model.AlertEngine(store)
        await engine.async_load()
        await engine.async_save_rule(rule(duration_seconds=5), 0)
        await engine.async_evaluate({"sensor.temp": "11"}, 100, 10)
        self.assertEqual([], engine.snapshot()["alerts"])
        await engine.async_evaluate({"sensor.temp": "11"}, 104, 14)
        self.assertEqual([], engine.snapshot()["alerts"])
        await engine.async_evaluate({"sensor.temp": "11"}, 105, 15)
        first = engine.snapshot()["alerts"][0]
        await engine.async_evaluate({"sensor.temp": "12"}, 106, 16)
        self.assertEqual(first["id"], engine.snapshot()["alerts"][0]["id"])
        self.assertEqual(1, len(engine.snapshot()["alerts"]))
        await engine.async_evaluate({"sensor.temp": "unavailable"}, 107, 17)
        self.assertEqual({"hot"}, engine.interrupted)
        self.assertEqual("active", engine.snapshot()["alerts"][0]["status"])
        self.assertEqual("source_unavailable", engine.snapshot()["alerts"][0]["reason"])
        await engine.async_evaluate({"sensor.temp": "10"}, 108, 18)
        self.assertEqual("recovered", engine.snapshot()["alerts"][0]["reason"])
        self.assertEqual("resolved", engine.snapshot()["alerts"][0]["status"])
        await engine.async_evaluate({"sensor.temp": "11"}, 109, 19)
        await engine.async_evaluate({"sensor.temp": None}, 110, 20)
        await engine.async_evaluate({"sensor.temp": "11"}, 115, 25)
        self.assertEqual(1, len(engine.snapshot()["alerts"]))
        await engine.async_evaluate({"sensor.temp": "11"}, 120, 30)
        self.assertEqual(2, len(engine.snapshot()["alerts"]))
        self.assertEqual(store.data["revision"], engine.snapshot()["revision"])


class RecoveryNotificationTests(unittest.IsolatedAsyncioTestCase):
    """M5-B2: opt-in active→normal recovery notifications reuse the alert channel."""

    ACTION = {"service": "persistent_notification.create", "data": {"message": "Hot"}}

    def engine(self, store, calls):
        model = load_pure_module("alerting")

        async def dispatch(action):
            last = store.data["alerts"][-1]
            self.assertTrue(
                last["action_status"] == "pending" or last["recovery_action_status"] == "pending",
                "Durable intent must precede every dispatch",
            )
            calls.append(action)

        engine = model.AlertEngine(store, dispatch)
        return engine

    async def test_recovery_fires_once_on_transition_and_never_repeats(self):
        model = load_pure_module("alerting")
        store = MemoryStore(selected=True)
        calls = []
        engine = self.engine(store, calls)
        await engine.async_load()
        await engine.async_save_rule(
            rule(action=self.ACTION, notify_on_recovery=True, cooldown_seconds=0), 0
        )
        await engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
        self.assertEqual(1, len(calls))
        self.assertEqual("succeeded", engine.snapshot()["alerts"][-1]["action_status"])
        await engine.async_evaluate({"sensor.temp": "10"}, 101, 1)
        alert = engine.snapshot()["alerts"][-1]
        self.assertEqual("resolved", alert["status"])
        self.assertEqual("recovered", alert["reason"])
        self.assertEqual("succeeded", alert["recovery_action_status"])
        self.assertEqual(2, len(calls), "Recovery fires exactly once on the transition")
        self.assertEqual(
            self.ACTION["data"]["message"], calls[-1]["data"]["message"], "Same service channel"
        )
        self.assertEqual("succeeded", store.data["alerts"][-1]["recovery_action_status"])
        for wall, mono in ((102, 2), (9, 3), (10, 4)):
            await engine.async_evaluate({"sensor.temp": "10"}, wall, mono)
        self.assertEqual(2, len(calls), "Steady normal must never repeat a recovery")
        # A new breach opens a new incident; its recovery fires independently.
        await engine.async_evaluate({"sensor.temp": "11"}, 200, 100)
        self.assertEqual(3, len(calls))
        self.assertNotEqual(alert["id"], engine.snapshot()["alerts"][-1]["id"])
        await engine.async_evaluate({"sensor.temp": "10"}, 201, 101)
        self.assertEqual(4, len(calls))
        self.assertEqual("succeeded", engine.snapshot()["alerts"][-1]["recovery_action_status"])

    async def test_zero_calls_when_not_opted_in_or_without_action(self):
        model = load_pure_module("alerting")
        store = MemoryStore(selected=True)
        calls = []
        engine = self.engine(store, calls)
        await engine.async_load()
        await engine.async_save_rule(rule(action=self.ACTION), 0)
        await engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
        self.assertEqual(1, len(calls))
        await engine.async_evaluate({"sensor.temp": "10"}, 101, 1)
        self.assertEqual(
            "none", engine.snapshot()["alerts"][-1]["recovery_action_status"]
        )
        self.assertEqual(1, len(calls), "Default rules must never fire recovery")
        other = MemoryStore(selected=True)
        other_calls = []
        other_engine = self.engine(other, other_calls)
        await other_engine.async_load()
        await other_engine.async_save_rule(
            rule(id="plain", notify_on_recovery=True, action=None), 0
        )
        await other_engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
        await other_engine.async_evaluate({"sensor.temp": "10"}, 101, 1)
        self.assertEqual([], other_calls, "Opt-in without a service channel stays silent")
        self.assertEqual("none", other_engine.snapshot()["alerts"][-1]["recovery_action_status"])

    async def test_recovery_reuses_the_shared_rule_cooldown_window(self):
        model = load_pure_module("alerting")
        store = MemoryStore(selected=True)
        calls = []
        engine = self.engine(store, calls)
        await engine.async_load()
        await engine.async_save_rule(
            rule(action=self.ACTION, notify_on_recovery=True, cooldown_seconds=60), 0
        )
        await engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
        self.assertEqual(1, len(calls))
        await engine.async_evaluate({"sensor.temp": "10"}, 101, 1)
        self.assertEqual(
            "suppressed", engine.snapshot()["alerts"][-1]["recovery_action_status"]
        )
        self.assertEqual(1, len(calls), "Recovery inside the cooldown window is suppressed")
        self.assertEqual("suppressed", store.data["alerts"][-1]["recovery_action_status"])
        await engine.async_evaluate({"sensor.temp": "11"}, 160, 60)
        self.assertEqual(2, len(calls), "Alert actions share the same window")
        await engine.async_evaluate({"sensor.temp": "10"}, 161, 61)
        self.assertEqual(
            "suppressed", engine.snapshot()["alerts"][-1]["recovery_action_status"]
        )
        self.assertEqual(2, len(calls))

    async def test_rule_change_resolution_never_fires_recovery(self):
        model = load_pure_module("alerting")
        store = MemoryStore(selected=True)
        calls = []
        engine = self.engine(store, calls)
        await engine.async_load()
        await engine.async_save_rule(
            rule(action=self.ACTION, notify_on_recovery=True, cooldown_seconds=0), 0
        )
        await engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
        self.assertEqual(1, len(calls))
        await engine.async_save_rule(
            rule(action=self.ACTION, notify_on_recovery=True, cooldown_seconds=0, enabled=False),
            engine.snapshot()["revision"],
        )
        alert = engine.snapshot()["alerts"][-1]
        self.assertEqual("rule_changed", alert["reason"])
        self.assertEqual("none", alert["recovery_action_status"])
        self.assertEqual(1, len(calls), "Only condition-based recovery notifies (B3 boundary)")
        await engine.async_delete_rule("hot", engine.snapshot()["revision"])
        self.assertEqual([], engine.snapshot()["rules"])
        # Resolved history is immutable: deletion never relabels it, and never notifies.
        self.assertEqual("rule_changed", engine.snapshot()["alerts"][-1]["reason"])
        self.assertEqual("none", engine.snapshot()["alerts"][-1]["recovery_action_status"])
        self.assertEqual(1, len(calls))

    async def test_pending_recovery_intent_is_interrupted_on_restart(self):
        model = load_pure_module("alerting")
        document = selected_document()
        document["rules"] = [rule(action=self.ACTION, notify_on_recovery=True)]
        document["alerts"] = [
            dict(
                id="a" * 32,
                rule_id="hot",
                entity_id="sensor.temp",
                name="Hot",
                severity="warning",
                status="resolved",
                opened_at="2026-12-13T00:00:00+00:00",
                updated_at="2026-12-13T00:01:00+00:00",
                resolved_at="2026-12-13T00:01:00+00:00",
                value=10,
                reason="recovered",
                action_status="succeeded",
                recovery_action_status="pending",
            )
        ]
        document["cooldowns"] = {"hot": 253402300799}
        store = MemoryStore(document)
        engine = model.AlertEngine(store)
        await engine.async_load()
        self.assertEqual(
            "interrupted", engine.snapshot()["alerts"][-1]["recovery_action_status"]
        )

    async def test_legacy_shapes_load_and_normalize_without_quarantine(self):
        model = load_pure_module("alerting")
        legacy_rule = rule(action=self.ACTION)
        del legacy_rule["notify_on_recovery"]
        normalized = model.validate_rule(legacy_rule)
        self.assertIs(False, normalized["notify_on_recovery"])
        document = selected_document()
        document["rules"] = [legacy_rule]
        document["alerts"] = [
            dict(
                id="b" * 32,
                rule_id="hot",
                entity_id="sensor.temp",
                name="Hot",
                severity="warning",
                status="resolved",
                opened_at="2026-12-13T00:00:00+00:00",
                updated_at="2026-12-13T00:01:00+00:00",
                resolved_at="2026-12-13T00:01:00+00:00",
                value=10,
                reason="recovered",
                action_status="succeeded",
            )
        ]
        validated = model.validate_document(document)
        self.assertIs(False, validated["rules"][0]["notify_on_recovery"])
        self.assertEqual("none", validated["alerts"][0]["recovery_action_status"])
        legacy_without_key = rule(action=None)
        del legacy_without_key["monitored_key"]
        del legacy_without_key["notify_on_recovery"]
        self.assertIsNone(model.validate_rule(legacy_without_key)["monitored_key"])
        # Strictness survives normalization: wrong types and unknown keys still fail.
        for broken in (
            rule(notify_on_recovery="yes"),
            rule(notify_on_recovery=1),
            dict(rule(), unexpected=True),
        ):
            with self.assertRaises(model.ValidationError):
                model.validate_rule(broken)
        active = dict(document["alerts"][0])
        active.update(status="active", resolved_at=None, recovery_action_status="succeeded")
        document["alerts"] = [active]
        with self.assertRaises(model.ValidationError):
            model.validate_document(document)
        document["alerts"] = [
            dict(document["alerts"][0], status="resolved", recovery_action_status="bogus")
        ]
        with self.assertRaises(model.ValidationError):
            model.validate_document(document)


class RuleTests(unittest.TestCase):
    def test_literal_service_structure_is_not_a_production_allowlist(self):
        model = load_pure_module("alerting")
        for service in ("switch.turn_on", "script.notify_owner", "notify.mobile"):
            action = {"service": service, "target": {}, "data": {"message": "literal"}}
            self.assertEqual(action, model.validate_rule(rule(action=action))["action"])
        # Registration, native schema and human Auth are verified by Core tests.
        for service in ("switch.*", "Switch.turn_on", "shell/command"):
            with self.assertRaises(model.ValidationError):
                model.validate_rule(rule(action={"service": service, "data": {}}))

    def test_rejects_deeply_nested_input_before_copying_it(self):
        model = load_pure_module("alerting")
        nested = []
        for _ in range(2000):
            nested = [nested]
        with self.assertRaises(model.ValidationError):
            model.validate_rule(rule(name=nested))
        valid = rule()
        copied = model.validate_rule(valid)
        copied["name"] = "Edited"
        self.assertEqual("Hot", valid["name"])

    def test_bounded_json_fields_and_huge_integers_fail_as_validation(self):
        model = load_pure_module("alerting")
        patches = [
            dict(threshold=10**400),
            dict(threshold="10"),
            dict(operator=[]),
            dict(duration_seconds=-1),
            dict(duration_seconds=86401),
            dict(cooldown_seconds=604801),
            dict(duration_seconds=1.0),
            dict(minimum=0),
            dict(name="x" * 121),
            dict(name="\n"),
            dict(entity_id="sensor." + "x" * 250),
            dict(severity="info"),
            dict(
                action={
                    "service": "persistent_notification.create",
                    "data": {"message": "x" * 16385},
                }
            ),
            dict(
                action={
                    "service": "persistent_notification.create",
                    "data": {"message": "{{ states.x }}"},
                }
            ),
            dict(
                action={
                    "service": "persistent_notification.create",
                    "data": {"message": "{{ forbidden_url_template }}"},
                }
            ),
            dict(operator="range", threshold=None, minimum=8, maximum=8),
        ]
        for index, changes in enumerate(patches):
            with self.subTest(index=index), self.assertRaises(model.ValidationError):
                model.validate_rule(rule(**changes))
        self.assertIsNone(model.numeric_state(10**400))
        for changes in (
            dict(duration_seconds=86400),
            dict(cooldown_seconds=604800),
            dict(threshold=-1e308),
            dict(threshold=10**308),
            dict(threshold=0),
        ):
            self.assertEqual(rule(**changes), model.validate_rule(rule(**changes)))

    def test_strict_numeric_rule_and_literal_action_validation(self):
        model = load_pure_module("alerting")
        self.assertEqual(rule(), model.validate_rule(rule()))
        for patch in [
            dict(threshold=True),
            dict(threshold=float("nan")),
            dict(threshold=float("inf")),
            dict(duration_seconds=True),
            dict(enabled=1),
            dict(id="../hot"),
            dict(entity_id="Sensor.X"),
            dict(extra="secret"),
            dict(action={"service": "switch.*", "data": {}}),
            dict(
                action={
                    "service": "persistent_notification.create",
                    "target": {"message": "collision"},
                    "data": {"message": "x"},
                }
            ),
            dict(name="{{ secret }}"),
        ]:
            with self.subTest(patch=patch), self.assertRaises(model.ValidationError):
                model.validate_rule(rule(**patch))
        allowed = {
            "service": "persistent_notification.create",
            "data": {"message": "Warning", "title": "Hot"},
            "target": {},
        }
        self.assertEqual(allowed, model.validate_rule(rule(action=allowed))["action"])
        above = model.validate_rule(rule())
        self.assertFalse(model.breached(above, 10))
        self.assertTrue(model.breached(above, 11))
        below = model.validate_rule(rule(operator="below"))
        self.assertFalse(model.breached(below, 10))
        self.assertTrue(model.breached(below, 9))
        outside = model.validate_rule(rule(operator="range", threshold=None, minimum=2, maximum=8))
        self.assertEqual(
            [True, False, False, True], [model.breached(outside, v) for v in (1, 2, 8, 9)]
        )
        for value in (None, True, "unknown", "unavailable", "NaN", "inf", "x" * 300):
            self.assertIsNone(model.numeric_state(value))
        self.assertEqual(12.5, model.numeric_state("12.5"))
