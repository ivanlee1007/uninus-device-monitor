"""Unwired policy ledger domain tests; isolated transport, not HA durability proof."""

import asyncio
import unittest
from copy import deepcopy
from pathlib import Path

from pure_module_loader import load_pure_module
from test_alerting import MemoryStore, rule

model = load_pure_module("alerting")


class LatestStore:
    def __init__(self, data=None):
        self.data = deepcopy(data)
        self.writes = 0

    async def async_load(self):
        return deepcopy(self.data)

    async def async_save(self, data):
        self.data = deepcopy(data)
        self.writes += 1
        await asyncio.sleep(0)


class PolicyEngineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.source = model.AlertEngine(MemoryStore(selected=True))
        await self.source.async_load()
        await self.source.async_save_rule(rule(), 0)
        await self.source.async_evaluate({"sensor.temp": "11"}, 1000, 0)
        self.alert_id = self.source.snapshot()["alerts"][0]["id"]
        self.store = LatestStore()
        self.now = 1001.0

    async def engine(self, store=None):
        path = (
            Path(__file__).parents[1]
            / "custom_components/uninus_device_monitor/operation_policy_engine.py"
        )
        self.assertTrue(path.exists(), "durable policy engine is missing")
        module = load_pure_module("operation_policy_engine")
        engine = module.OperationPolicyEngine(
            store or self.store, self.source, clock=lambda: self.now, device_exists=lambda _: True
        )
        await engine.async_load()
        return engine

    async def test_redo_set_persists_exact_policy_and_replays_without_extension(self):
        engine = await self.engine()
        source_before = deepcopy(self.source.document)
        result = await self.set_policy(engine)
        self.assertEqual(1, self.store.writes, "set must durably save one ledger")
        self.assertEqual(1, self.store.data["revision"])
        self.assertEqual(1, len(self.store.data["audit"]))
        self.assertEqual(
            dict(
                policy_id="a" * 32,
                scope="incident",
                target_id=self.alert_id,
                actor_user_id="b" * 32,
                created_at=model.timestamp(1001),
                expires_at=model.timestamp(1061),
                request_id="a" * 32,
            ),
            self.store.data["policies"]["incident:" + self.alert_id],
        )
        self.now = 1002
        replay = await self.set_policy(engine)
        self.assertEqual(1, self.store.writes)
        self.assertEqual(result["operation"], replay["operation"])
        self.assertTrue(replay["replayed"])
        self.assertEqual(model.timestamp(1061), replay["snapshot"]["policies"][0]["expires_at"])
        self.assertEqual(source_before, self.source.document)

    async def test_set_is_one_durable_fixed_expiry_commit(self):
        engine = await self.engine()
        self.assertTrue(callable(getattr(engine, "async_set_suppression", None)), "set is missing")
        before = deepcopy(self.source.document)
        result = await engine.async_set_suppression(
            "incident", self.alert_id, 60, 0, "a" * 32, actor_user_id="b" * 32
        )
        self.assertEqual(1, self.store.writes)
        self.assertEqual(1, result["snapshot"]["revision"])
        self.assertFalse(result["replayed"])
        policy = result["snapshot"]["policies"][0]
        self.assertEqual(model.timestamp(1001), policy["created_at"])
        self.assertEqual(model.timestamp(1061), policy["expires_at"])
        self.assertEqual("set", result["operation"]["outcome"])
        self.assertEqual(before, self.source.document)
        result["snapshot"]["policies"].clear()
        self.store.data["policies"].clear()
        self.assertEqual(1, len((await engine.async_snapshot())["policies"]))

    async def set_policy(
        self, engine, revision=0, request="a" * 32, scope="incident", target=None, duration=60
    ):
        return await engine.async_set_suppression(
            scope, target or self.alert_id, duration, revision, request, actor_user_id="b" * 32
        )

    async def test_redo_clear_orphan_commits_one_row_preserving_other_scopes(self):
        engine = await self.engine()
        await self.set_policy(engine)
        await self.set_policy(engine, 1, "c" * 32, "rule", "hot")
        await self.set_policy(engine, 2, "d" * 32, "device", "e" * 32)
        self.source.document["alerts"] = []
        before = deepcopy(self.store.data)
        result = await engine.async_clear_suppression(
            "incident", self.alert_id, 3, "f" * 32, actor_user_id="b" * 32
        )
        self.assertEqual(4, self.store.writes, "orphan clear must durably save once")
        self.assertEqual(4, self.store.data["revision"])
        self.assertEqual(4, len(self.store.data["audit"]))
        self.assertEqual(
            {k: v for k, v in before["policies"].items() if not k.startswith("incident:")},
            self.store.data["policies"],
        )
        self.assertEqual("cleared", self.store.data["audit"][-1]["outcome"])
        self.assertEqual(self.store.data["audit"][-1], result["operation"])

    async def test_clear_orphan_and_noop_each_commit_once(self):
        engine = await self.engine()
        await self.set_policy(engine)
        self.assertTrue(
            callable(getattr(engine, "async_clear_suppression", None)), "clear is missing"
        )
        self.source.document["alerts"] = []
        result = await engine.async_clear_suppression(
            "incident", self.alert_id, 1, "c" * 32, actor_user_id="b" * 32
        )
        self.assertEqual("cleared", result["operation"]["outcome"])
        self.assertEqual([], result["snapshot"]["policies"])
        with self.assertRaises(model.ValidationError):
            await engine.async_clear_suppression(
                "incident", self.alert_id, 2, "d" * 32, actor_user_id="b" * 32
            )
        result = await engine.async_clear_suppression(
            "rule", "hot", 2, "d" * 32, actor_user_id="b" * 32
        )
        self.assertEqual("already_clear", result["operation"]["outcome"])
        self.assertEqual(3, self.store.writes)
        reloaded = await self.engine()
        self.assertTrue((await reloaded.async_snapshot())["available"])

    async def test_exact_replay_current_snapshot_and_fingerprint_rejection(self):
        engine = await self.engine()
        original = await self.set_policy(engine)
        self.now = 1002
        try:
            replay = await self.set_policy(engine)
        except model.ConflictError:
            self.fail("exact retained request must replay before CAS")
        self.assertTrue(replay["replayed"])
        self.assertEqual(original["operation"], replay["operation"])
        self.assertEqual(1, self.store.writes)
        for changes in (
            {"actor_user_id": "c" * 32},
            {"duration_seconds": 61},
            {"scope": "device"},
            {"expected_revision": 1},
            {"target_id": "f" * 32},
        ):
            args = dict(
                scope="incident",
                target_id=self.alert_id,
                duration_seconds=60,
                expected_revision=0,
                request_id="a" * 32,
                actor_user_id="b" * 32,
            )
            args.update(changes)
            with self.assertRaises(model.ValidationError):
                await engine.async_set_suppression(**args)
        self.assertEqual(1, self.store.writes)
        restored = await self.engine()
        self.assertTrue((await self.set_policy(restored))["replayed"])
        replay["operation"]["target"].clear()
        self.assertEqual(original["operation"], (await self.set_policy(engine))["operation"])
        await self.source.async_evaluate({"sensor.temp": "10"}, 1002, 2)
        self.assertTrue((await self.set_policy(engine))["replayed"])

    async def test_cas_clients_race_and_source_recovery(self):
        engine = await self.engine()
        results = await asyncio.gather(
            self.set_policy(engine),
            self.set_policy(engine, request="c" * 32),
            return_exceptions=True,
        )
        self.assertEqual(1, sum(isinstance(r, model.ConflictError) for r in results))
        self.assertEqual(1, self.store.writes)
        self.source.paused = True
        with self.assertRaises(model.StorageError):
            await self.set_policy(engine)
        self.assertEqual([], (await engine.async_snapshot())["policies"])
        self.source.paused = False
        self.assertTrue((await engine.async_snapshot())["available"])

    async def test_redo_close_durable_first_metadata_survives_new_request(self):
        engine = await self.engine()
        result = await engine.async_close_alert(
            self.alert_id, True, "  Investigated literally  ", 0, "a" * 32, actor_user_id="b" * 32
        )
        self.assertEqual(1, self.store.writes, "close must durably save one ledger")
        self.assertEqual(1, self.store.data["revision"])
        self.assertEqual(1, len(self.store.data["audit"]))
        metadata = dict(
            actor_user_id="b" * 32,
            closed_at=model.timestamp(1001),
            request_id="a" * 32,
            reason="  Investigated literally  ",
        )
        self.assertEqual({self.alert_id: metadata}, self.store.data["closures"])
        self.assertEqual("closed", result["operation"]["outcome"])
        self.now = 1002
        repeated = await engine.async_close_alert(
            self.alert_id, True, "Second", 1, "c" * 32, actor_user_id="d" * 32
        )
        self.assertEqual(2, self.store.writes)
        self.assertEqual(metadata, self.store.data["closures"][self.alert_id])
        self.assertEqual("already_closed", repeated["operation"]["outcome"])

    async def test_close_eligibility_first_metadata_wins_and_replay(self):
        engine = await self.engine()
        self.assertTrue(callable(getattr(engine, "async_close_alert", None)), "close is missing")

        async def close(
            revision=0, request="c" * 32, confirm=True, reason="Investigated", actor="b" * 32
        ):
            return await engine.async_close_alert(
                self.alert_id, confirm, reason, revision, request, actor_user_id=actor
            )

        for confirm, reason in (
            (False, "yes"),
            (1, "yes"),
            (True, " "),
            (True, "bad\u200b"),
            (True, "x" * 241),
        ):
            with self.assertRaises(model.ValidationError):
                await close(confirm=confirm, reason=reason)
        original = await close()
        metadata = original["snapshot"]["closures"][self.alert_id]
        self.now = 1002
        repeated = await close(1, "d" * 32, reason="second", actor="e" * 32)
        self.assertEqual("already_closed", repeated["operation"]["outcome"])
        self.assertEqual(metadata, repeated["snapshot"]["closures"][self.alert_id])
        self.source.document["alerts"][0]["reason"] = "source_unavailable"
        with self.assertRaises(model.ValidationError):
            await close(2, "f" * 32)
        self.assertTrue((await close())["replayed"])
        await self.source.async_evaluate({"sensor.temp": "10"}, 1002, 2)
        with self.assertRaises(model.ValidationError):
            await close(2, "f" * 32)
        self.assertTrue((await close())["replayed"])
        self.assertTrue((await (await self.engine()).async_snapshot())["available"])
        self.assertEqual(2, self.store.writes)
        self.source.document["alerts"] = []
        await engine.async_clear_suppression("rule", "hot", 2, "1" * 32, actor_user_id="b" * 32)
        self.assertEqual({}, self.store.data["closures"])

    async def test_close_admission_runs_before_any_persistence(self):
        engine = await self.engine()
        seen = []

        async def admission():
            seen.append(len(self.store.data["audit"]) if self.store.data else 0)

        result = await engine.async_close_alert(
            self.alert_id, True, "Investigated", 0, "a" * 32,
            actor_user_id="b" * 32, admission=admission,
        )
        self.assertEqual([0], seen, "admission runs exactly once, before the close commits")
        self.assertEqual("closed", result["operation"]["outcome"])
        self.assertEqual(1, self.store.writes)

        fresh = await self.engine(LatestStore())

        async def deny():
            raise RuntimeError("revoked while queued")

        with self.assertRaises(RuntimeError):
            await fresh.async_close_alert(
                self.alert_id, True, "Investigated", 0, "a" * 32,
                actor_user_id="b" * 32, admission=deny,
            )
        # A revoked actor must not reach receipt lookup, maintenance or the write.
        self.assertEqual(0, fresh.store.writes)
        self.assertEqual(0, fresh.document["revision"])
        self.assertEqual({}, fresh.document["closures"])

    async def test_expiry_microsecond_boundary_batch_and_restart_no_resurrection(self):
        engine = await self.engine()
        self.now = 1001.123456
        first = await self.set_policy(engine)
        await self.set_policy(engine, 1, "c" * 32, "device", "d" * 32)
        self.now = 1061.123455
        self.assertEqual(2, len((await engine.async_snapshot())["policies"]))
        self.now = 1061.123456
        snapshot = await engine.async_snapshot()
        self.assertEqual([], snapshot["policies"], "expiry must commit before inactive publication")
        self.assertEqual(3, self.store.writes)
        self.assertEqual(4, snapshot["revision"])
        self.assertEqual(["expire_suppression"] * 2, [r["action"] for r in snapshot["audit"][-2:]])
        self.assertEqual([3, 4], [r["revision"] for r in snapshot["audit"][-2:]])
        for row in snapshot["audit"][-2:]:
            self.assertIsNone(row["request_id"])
            self.assertEqual({"policy_id", "expires_at"}, set(row["parameters"]))
        replay = await self.set_policy(engine)
        self.assertTrue(replay["replayed"])
        self.assertEqual(first["operation"], replay["operation"])
        self.assertEqual([], replay["snapshot"]["policies"])
        self.assertEqual(3, self.store.writes)
        restored = await self.engine()
        self.assertEqual([], (await restored.async_snapshot())["policies"])
        self.assertEqual(3, self.store.writes)

    async def test_due_replay_fingerprint_precedes_maintenance_and_cas_follows_it(self):
        engine = await self.engine()
        await self.set_policy(engine)
        self.now = 1061
        with self.assertRaises(model.ValidationError):
            await self.set_policy(engine, duration=61)
        self.assertEqual(1, self.store.writes)
        with self.assertRaises(model.ConflictError):
            await self.set_policy(engine, 1, "c" * 32)
        self.assertEqual(2, self.store.writes)
        self.assertEqual({}, self.store.data["policies"])

    async def test_clock_highwater_regression_quarantines_reads_and_restart(self):
        engine = await self.engine()
        await self.set_policy(engine)
        self.now = 1020
        self.assertTrue((await engine.async_snapshot())["available"])
        self.now = 1019.999999
        snapshot = await engine.async_snapshot()
        self.assertFalse(snapshot["available"], "observed clock rollback must quarantine")
        self.assertEqual("clock_invalid", snapshot["error"])
        self.assertEqual([], snapshot["policies"])
        with self.assertRaises(model.StorageError):
            await self.set_policy(engine, 1, "c" * 32)
        self.assertEqual(1, self.store.writes)
        self.now = 1061
        restored = await self.engine()
        self.assertEqual([], (await restored.async_expire_due())["policies"])
        self.now = 1060
        reboot = await self.engine()
        snapshot = await reboot.async_snapshot()
        self.assertFalse(snapshot["available"])
        self.assertEqual("clock_invalid", snapshot["error"])
        self.assertEqual({}, self.store.data["policies"])

    async def test_invalid_clock_types_do_not_write(self):
        for value in (True, float("nan"), float("inf"), -1, 253402300800, "1001"):
            self.now = value
            engine = await self.engine(LatestStore())
            with self.assertRaises((model.StorageError, model.ValidationError)):
                await self.set_policy(engine)
            self.assertFalse(engine.available)
            self.assertEqual("clock_invalid", engine.error)
            self.assertEqual(0, engine.store.writes)

    async def test_redo_retire_locked_rule_durable_attempt_cannot_replay_mute(self):
        engine = await self.engine()
        await self.set_policy(engine)
        original = await self.set_policy(engine, 1, "c" * 32, "rule", "hot")
        await self.set_policy(engine, 2, "d" * 32, "device", "e" * 32)
        before = deepcopy(self.source.document)
        async with self.source.lock:
            await asyncio.wait_for(engine._async_retire_rule_under_source_lock("hot"), 1)
        self.assertEqual(
            4, self.store.writes, "retirement must durably save once inside source lock"
        )
        self.assertEqual(4, self.store.data["revision"])
        self.assertEqual(4, len(self.store.data["audit"]))
        self.assertEqual(
            {"incident", "device"}, {p["scope"] for p in self.store.data["policies"].values()}
        )
        row = self.store.data["audit"][-1]
        self.assertEqual("retire_rule", row["action"])
        self.assertEqual("system", row["actor_kind"])
        self.assertEqual({"cause": "rule_write_attempt"}, row["parameters"])
        self.assertIsNone(row["request_id"])
        self.assertIsNone(row["actor_user_id"])
        self.assertEqual(before, self.source.document)
        replay = await self.set_policy(engine, 1, "c" * 32, "rule", "hot")
        self.assertEqual(original["operation"], replay["operation"])
        self.assertTrue(replay["replayed"])
        self.assertNotIn("rule:hot", self.store.data["policies"])
        async with self.source.lock:
            await asyncio.wait_for(engine._async_retire_rule_under_source_lock("hot"), 1)
        self.assertEqual(4, self.store.writes)
        await self.source.async_delete_rule("hot", 1)
        await self.source.async_save_rule(rule(), 2)
        restored = await self.engine()
        self.assertNotIn("rule:hot", restored.document["policies"])

    async def test_retirement_under_source_lock_preserves_other_scopes_and_no_inheritance(self):
        engine = await self.engine()
        await self.set_policy(engine)
        await self.set_policy(engine, 1, "c" * 32, "rule", "hot")
        await self.set_policy(engine, 2, "d" * 32, "device", "e" * 32)
        retire = getattr(engine, "_async_retire_rule_under_source_lock", None)
        self.assertTrue(callable(retire), "durable retirement is missing")
        before = deepcopy(self.source.document)
        async with self.source.lock:
            await asyncio.wait_for(retire("hot"), 1)
            await asyncio.wait_for(retire("hot"), 1)
        self.assertEqual(4, self.store.writes)
        snapshot = await engine.async_snapshot()
        self.assertEqual({"incident", "device"}, {p["scope"] for p in snapshot["policies"]})
        self.assertEqual("retire_rule", snapshot["audit"][-1]["action"])
        self.assertEqual({"cause": "rule_write_attempt"}, snapshot["audit"][-1]["parameters"])
        self.assertEqual(before, self.source.document)
        await self.source.async_delete_rule("hot", 1)
        await self.source.async_save_rule(rule(), 2)
        restored = await self.engine()
        self.assertNotIn(
            "rule", {p["scope"] for p in (await restored.async_snapshot())["policies"]}
        )

    async def test_strict_crosslinks_and_audit_state_corruption_fail_closed(self):
        engine = await self.engine()
        original = (await self.set_policy(engine))["snapshot"]["policies"][0]
        await engine.async_close_alert(
            self.alert_id, True, "done", 1, "c" * 32, actor_user_id="b" * 32
        )
        await engine.async_clear_suppression(
            "incident", self.alert_id, 2, "d" * 32, actor_user_id="b" * 32
        )
        valid = deepcopy(self.store.data)
        corruptions = []
        data = deepcopy(valid)
        # Restore the earlier set metadata, contradicting its retained clear.
        data["policies"] = {"incident:" + self.alert_id: original}
        corruptions.append(data)
        data = deepcopy(valid)
        data["closures"] = {}
        corruptions.append(data)
        data = deepcopy(valid)
        data["audit"][1]["outcome"] = "already_closed"
        corruptions.append(data)
        data = deepcopy(valid)
        data["clock_floor"] = "1970-01-01T00:16:41Z"
        corruptions.append(data)
        for data in corruptions:
            with self.subTest(data=data):
                invalid = await self.engine(LatestStore(data))
                self.assertFalse(
                    invalid.available, "inconsistent persisted history must fail closed"
                )
                self.assertEqual("storage_invalid", invalid.error)

    async def test_snapshot_policy_order_is_deterministic_not_insertion_order(self):
        engine = await self.engine()
        await self.set_policy(engine, scope="rule", target="hot")
        await self.set_policy(engine, 1, "c" * 32, "device", "e" * 32)
        await self.set_policy(engine, 2, "d" * 32)
        rows = (await engine.async_snapshot())["policies"]
        self.assertEqual(["device", "incident", "rule"], [p["scope"] for p in rows])
        self.store.data["policies"] = dict(reversed(list(self.store.data["policies"].items())))
        self.assertEqual(rows, (await (await self.engine()).async_snapshot())["policies"])

    async def test_fault_save_uncertain_commit_then_explicit_reload_receipt(self):
        engine = await self.engine()
        original_document = deepcopy(engine.document)
        save = self.store.async_save

        async def uncertain(data):
            await save(data)
            raise OSError("provider credential secret")

        self.store.async_save = uncertain
        with self.assertRaises(model.StorageError) as caught:
            await self.set_policy(engine)
        self.assertIsNone(caught.exception.__cause__)
        self.assertNotIn("secret", str(caught.exception))
        self.assertEqual(original_document, engine.document)
        result = await engine.async_snapshot()
        self.assertFalse(result["available"])
        self.assertEqual(([], {}, []), (result["policies"], result["closures"], result["audit"]))
        self.store.async_save = save
        await engine.async_load()
        self.assertTrue((await self.set_policy(engine))["replayed"])
        self.assertEqual(1, self.store.writes)

    async def test_cancel_inflight_save_and_load_quarantines_and_releases_locks(self):
        for operation in ("save", "load"):
            engine = await self.engine(LatestStore())
            entered = asyncio.Event()

            async def blocked(*args, entered=entered):
                entered.set()
                await asyncio.Event().wait()

            if operation == "save":
                engine.store.async_save = blocked
                task = asyncio.create_task(self.set_policy(engine))
            else:
                engine.store.async_load = blocked
                task = asyncio.create_task(engine.async_load())
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertFalse(engine.available)
            self.assertEqual("storage_unavailable", engine.error)
            self.assertFalse(engine.lock.locked())
            self.assertFalse(self.source.lock.locked())
            self.assertEqual(0, engine.document["revision"])
            engine.store = LatestStore()
            await engine.async_load()
            self.assertTrue((await engine.async_snapshot())["available"])

    async def test_source_stop_during_verified_save_preserves_commit_but_empty_projection(self):
        engine = await self.engine()
        save = self.store.async_save
        entered, release = asyncio.Event(), asyncio.Event()

        async def blocked(data):
            entered.set()
            await release.wait()
            await save(data)

        self.store.async_save = blocked
        task = asyncio.create_task(self.set_policy(engine))
        await asyncio.wait_for(entered.wait(), 2)
        snapshot_task = asyncio.create_task(engine.async_snapshot())
        await asyncio.sleep(0)
        self.assertFalse(snapshot_task.done())
        self.source.stop()
        release.set()
        result = await task
        self.assertFalse(result["snapshot"]["available"])
        self.assertEqual([], result["snapshot"]["policies"])
        self.assertEqual(1, engine.document["revision"])
        self.assertEqual(1, self.store.writes)
        self.assertFalse((await snapshot_task)["available"])
        self.assertTrue(self.source.stopped)

    async def test_source_recovery_serialized_after_policy_save_and_ack_unchanged(self):
        engine = await self.engine()
        ack_store = LatestStore()
        ack = load_pure_module("operations").OperationEngine(
            ack_store, self.source, clock=lambda: self.now
        )
        await ack.async_load()
        await ack.async_acknowledge(self.alert_id, 0, "9" * 32, actor_user_id="b" * 32)
        ack_before = deepcopy(ack.document)
        source_before = deepcopy(self.source.document)
        save = self.store.async_save
        entered, release = asyncio.Event(), asyncio.Event()

        async def blocked(data):
            entered.set()
            await release.wait()
            await save(data)

        self.store.async_save = blocked
        task = asyncio.create_task(self.set_policy(engine))
        await asyncio.wait_for(entered.wait(), 2)
        recovery = asyncio.create_task(self.source.async_evaluate({"sensor.temp": "10"}, 1002, 2))
        await asyncio.sleep(0)
        self.assertFalse(recovery.done())
        self.assertEqual(source_before, self.source.document)
        release.set()
        await task
        await recovery
        self.assertTrue((await self.set_policy(engine))["replayed"])
        self.assertEqual(ack_before, ack.document)
        self.assertEqual(ack_before, ack_store.data)
        self.assertEqual(1, self.store.writes)

    async def test_load_failure_codes_and_absence_reset_without_save(self):
        engine = await self.engine()
        await self.set_policy(engine)
        self.store.data = None
        await engine.async_load()
        self.assertEqual(0, engine.document["revision"])
        self.assertEqual([], (await engine.async_snapshot())["policies"])
        for error, code in (
            (OSError("secret"), "storage_unavailable"),
            (model.ValidationError("secret"), "storage_invalid"),
        ):

            async def fail(error=error):
                raise error

            engine.store.async_load = fail
            await engine.async_load()
            result = await engine.async_snapshot()
            self.assertFalse(result["available"])
            self.assertEqual(code, result["error"])
            self.assertNotIn("secret", repr(result))

    async def test_failed_expiry_never_publishes_inactive_and_reload_reconciles(self):
        engine = await self.engine()
        await self.set_policy(engine)
        old = deepcopy(engine.document)
        save = self.store.async_save

        async def fail(data):
            raise OSError("secret")

        self.store.async_save = fail
        self.now = 1061
        snapshot = await engine.async_snapshot()
        self.assertFalse(snapshot["available"])
        self.assertEqual(old, engine.document)
        self.store.async_save = save
        await engine.async_load()
        self.assertEqual([], (await engine.async_expire_due())["policies"])
        self.assertEqual(2, self.store.writes)

    async def test_input_and_probe_boundaries_zero_writes(self):
        engine = await self.engine()
        for kwargs in (
            {"scope": []},
            {"target_id": "A" * 32},
            {"duration_seconds": True},
            {"duration_seconds": 59},
            {"duration_seconds": 604801},
            {"expected_revision": True},
            {"request_id": "bad"},
            {"actor_user_id": None},
        ):
            args = dict(
                scope="incident",
                target_id=self.alert_id,
                duration_seconds=60,
                expected_revision=0,
                request_id="a" * 32,
                actor_user_id="b" * 32,
            )
            args.update(kwargs)
            with self.assertRaises(model.ValidationError):
                await engine.async_set_suppression(**args)
        for probe in (
            None,
            lambda _: 1,
            lambda _: False,
            lambda _: (_ for _ in ()).throw(OSError("secret")),
        ):
            engine.device_exists = probe
            with self.assertRaises(model.ValidationError):
                await self.set_policy(engine, scope="device", target="c" * 32)
        self.assertEqual(0, self.store.writes)

    async def test_audit_500_501_and_aged_metadata_request_reuse_rejected(self):
        engine = await self.engine()
        await self.set_policy(engine)
        await engine.async_close_alert(
            self.alert_id, True, "done", 1, "c" * 32, actor_user_id="b" * 32
        )
        for revision in range(2, 502):
            await engine.async_clear_suppression(
                "rule", "hot", revision, f"{revision:032x}", actor_user_id="b" * 32
            )
        self.assertEqual(500, len(engine.document["audit"]))
        self.assertEqual(502, engine.document["revision"])
        self.assertEqual(3, engine.document["audit"][0]["revision"])
        restored = await self.engine()
        self.assertTrue(restored.available)
        with self.assertRaises(model.ConflictError):
            await self.set_policy(restored)
        for request in ("a" * 32, "c" * 32):
            with self.assertRaises(model.ValidationError):
                await self.set_policy(restored, 502, request, "device", "d" * 32)
        self.assertEqual(502, self.store.writes)
        self.assertEqual(1, len(restored.document["policies"]))
        self.assertIn(self.alert_id, restored.document["closures"])

    async def test_revision_exhaustion_and_expiry_batch_headroom_no_io(self):
        engine = await self.engine()
        await self.set_policy(engine)
        await self.set_policy(engine, 1, "c" * 32, "device", "d" * 32)
        data = deepcopy(engine.document)
        maximum = load_pure_module("operations").MAX_REVISION
        data["revision"] = maximum - 1
        data["audit"] = [
            dict(
                request_id=f"{i:032x}",
                actor_kind="human",
                actor_user_id="b" * 32,
                action="clear_suppression",
                target={"scope": "rule", "target_id": "hot"},
                parameters={},
                expected_revision=maximum - 501 + i,
                revision=maximum - 500 + i,
                occurred_at=model.timestamp(1001),
                outcome="already_clear",
            )
            for i in range(500)
        ]
        store = LatestStore(data)
        restored = await self.engine(store)
        self.assertTrue(restored.available)
        self.now = 1061
        with self.assertRaises(model.ValidationError):
            await restored.async_expire_due()
        self.assertEqual(0, store.writes)
        self.assertEqual(data, store.data)
        self.now = 1001
        data["revision"] = maximum
        for row in data["audit"]:
            row["revision"] += 1
            row["expected_revision"] += 1
        restored = await self.engine(LatestStore(data))
        with self.assertRaises(model.ValidationError):
            await self.set_policy(restored, maximum, "f" * 32)
        self.assertEqual(0, restored.store.writes)

    async def test_actual_scope_capacities_and_dormant_load(self):
        template = deepcopy(self.source.document["alerts"][0])
        for scope, cap in (("incident", 500), ("device", 500), ("rule", 100)):
            engine = await self.engine(LatestStore())
            # Controlled retained-source capacity fixtures; no HA or runtime writes.
            if scope == "incident":
                self.source.document["alerts"] = [
                    dict(template, id=f"{i:032x}") for i in range(cap + 1)
                ]
            if scope == "rule":
                self.source.document["rules"] = [dict(rule(), id=f"r{i}") for i in range(cap + 1)]
            for i in range(cap):
                target = f"r{i}" if scope == "rule" else f"{i:032x}"
                await self.set_policy(engine, i, f"{i + 10000:032x}", scope, target)
            self.assertEqual(cap, len(engine.document["policies"]))
            with self.assertRaises(model.ValidationError):
                target = f"r{cap}" if scope == "rule" else f"{cap:032x}"
                await self.set_policy(engine, cap, "f" * 32, scope, target)
            self.assertEqual(cap, engine.store.writes)
            self.source.document["alerts"] = []
            self.source.document["rules"] = []
            restored = await self.engine(engine.store)
            self.assertTrue(restored.available)
            self.assertEqual(cap, len((await restored.async_snapshot())["policies"]))

    async def test_closure_actual_500_and_501_invalid_without_eviction(self):
        engine = await self.engine()
        template = deepcopy(self.source.document["alerts"][0])
        self.source.document["alerts"] = [dict(template, id=f"{i:032x}") for i in range(501)]
        for revision in range(500):
            await engine.async_close_alert(
                f"{revision:032x}",
                True,
                "done",
                revision,
                f"{revision + 10000:032x}",
                actor_user_id="b" * 32,
            )
        self.assertEqual(500, len(engine.document["closures"]))
        with self.assertRaises(model.ValidationError):
            await engine.async_close_alert(
                f"{500:032x}", True, "done", 500, "f" * 32, actor_user_id="b" * 32
            )
        self.assertEqual(500, self.store.writes)
        self.assertTrue((await self.engine()).available)
        self.source.document["alerts"].pop(0)
        await engine.async_close_alert(
            f"{500:032x}", True, "done", 500, "f" * 32, actor_user_id="b" * 32
        )
        self.assertEqual(500, len(engine.document["closures"]))
        self.assertNotIn(f"{0:032x}", engine.document["closures"])
        self.assertTrue((await self.engine()).available)

    async def test_expiry_prunes_receipt_during_replay_never_reexecutes(self):
        engine = await self.engine()
        for revision in range(500):
            await self.set_policy(
                engine, revision, f"{revision + 10000:032x}", "device", f"{revision:032x}"
            )
        self.assertEqual(500, len(engine.document["audit"]))
        self.now = 1061
        with self.assertRaises(model.ConflictError):
            await self.set_policy(engine, 0, f"{10000:032x}", "device", f"{0:032x}")
        self.assertEqual(501, self.store.writes)
        self.assertEqual(1000, engine.document["revision"])
        self.assertEqual({}, engine.document["policies"])
        self.assertEqual(500, len(engine.document["audit"]))
        self.assertTrue(all(r["actor_kind"] == "system" for r in engine.document["audit"]))
        self.assertTrue((await self.engine()).available)

    async def test_fully_typed_malformed_ledger_matrix_and_system_crosslinks(self):
        engine = await self.engine()
        await self.set_policy(engine)
        valid = deepcopy(self.store.data)
        cases = []
        for key, value in (
            ("schema_version", True),
            ("revision", -1),
            ("revision", 2**53),
            ("policies", []),
            ("closures", []),
            ("audit", {}),
            ("clock_floor", "1970-01-01T00:16:40+00:00"),
            ("extra", None),
        ):
            data = deepcopy(valid)
            data[key] = value
            cases.append(data)
        for key, value in (
            ("actor_kind", "system"),
            ("actor_kind", []),
            ("request_id", True),
            ("actor_user_id", "A" * 32),
            ("expected_revision", True),
            ("revision", 0),
            ("action", "retire_rule"),
            ("outcome", []),
            ("target", {"scope": "incident", "target_id": self.alert_id, "extra": 1}),
            ("parameters", {"duration_seconds": True}),
            ("occurred_at", "1970-01-01T00:16:41.1234567Z"),
        ):
            data = deepcopy(valid)
            data["audit"][0][key] = value
            cases.append(data)
        for key, value in (
            ("policy_id", "c" * 32),
            ("created_at", "1970-01-01T00:16:42Z"),
            ("expires_at", "1970-01-01T00:17:42Z"),
            ("actor_user_id", "e" * 32),
        ):
            data = deepcopy(valid)
            data["policies"]["incident:" + self.alert_id][key] = value
            cases.append(data)
        for index, data in enumerate(cases):
            with self.subTest(index=index):
                restored = await self.engine(LatestStore(data))
                self.assertFalse(restored.available)
                self.assertEqual("storage_invalid", restored.error)
                self.assertEqual([], (await restored.async_snapshot())["audit"])
        self.now = 1061
        await engine.async_expire_due()
        expired = deepcopy(self.store.data)
        for parameters in (
            {"policy_id": "f" * 32, "expires_at": model.timestamp(1061)},
            {"policy_id": "a" * 32, "expires_at": model.timestamp(1060)},
            {"policy_id": "a" * 32, "expires_at": model.timestamp(1061), "ids": []},
        ):
            data = deepcopy(expired)
            data["audit"][-1]["parameters"] = parameters
            restored = await self.engine(LatestStore(data))
            self.assertFalse(restored.available)
            self.assertEqual("storage_invalid", restored.error)

    async def test_pruned_history_cannot_reclose_after_retained_already_closed(self):
        engine = await self.engine()
        await engine.async_close_alert(
            self.alert_id, True, "done", 0, "a" * 32, actor_user_id="b" * 32
        )
        data = deepcopy(engine.document)
        data["revision"] = 501
        base = data["audit"][0]
        data["audit"] = [
            dict(
                deepcopy(base),
                request_id=f"{i:032x}",
                expected_revision=i,
                revision=i + 1,
                outcome="already_closed",
            )
            for i in range(1, 501)
        ]
        valid = await self.engine(LatestStore(data))
        self.assertTrue(valid.available)
        data["audit"][-1]["outcome"] = "closed"
        data["closures"][self.alert_id]["request_id"] = data["audit"][-1]["request_id"]
        invalid = await self.engine(LatestStore(data))
        self.assertFalse(
            invalid.available, "already_closed proves an earlier first closure even after pruning"
        )
        self.assertEqual("storage_invalid", invalid.error)

    async def test_pruned_system_receipt_cannot_expire_an_active_identity_elsewhere(self):
        engine = await self.engine()
        await self.set_policy(engine)
        data = deepcopy(engine.document)
        data["revision"] = 1000
        data["clock_floor"] = model.timestamp(1061)
        data["audit"] = [
            dict(
                request_id=f"{i:032x}",
                actor_kind="human",
                actor_user_id="b" * 32,
                action="clear_suppression",
                target={"scope": "rule", "target_id": "hot"},
                parameters={},
                expected_revision=500 + i,
                revision=501 + i,
                occurred_at=model.timestamp(1061),
                outcome="already_clear",
            )
            for i in range(500)
        ]
        data["audit"][0].update(
            request_id=None,
            actor_kind="system",
            actor_user_id=None,
            action="expire_suppression",
            target={"scope": "device", "target_id": "d" * 32},
            parameters={"policy_id": "a" * 32, "expires_at": model.timestamp(1061)},
            outcome="expired",
        )
        restored = await self.engine(LatestStore(data))
        self.assertFalse(
            restored.available, "expired identities cannot remain active under another target"
        )
        self.assertEqual("storage_invalid", restored.error)

    async def test_expiry_system_identity_requires_original_set_and_single_retirement(self):
        engine = await self.engine()
        await self.set_policy(engine)
        data = deepcopy(engine.document)
        data.update(revision=1000, policies={}, clock_floor=model.timestamp(1061))
        data["audit"] = [
            dict(
                request_id=f"{i:032x}",
                actor_kind="human",
                actor_user_id="b" * 32,
                action="clear_suppression",
                target={"scope": "rule", "target_id": "hot"},
                parameters={},
                expected_revision=500 + i,
                revision=501 + i,
                occurred_at=model.timestamp(1061),
                outcome="already_clear",
            )
            for i in range(500)
        ]
        expiry = dict(
            request_id=None,
            actor_kind="system",
            actor_user_id=None,
            action="expire_suppression",
            target={"scope": "device", "target_id": "d" * 32},
            parameters={"policy_id": "a" * 32, "expires_at": model.timestamp(1061)},
            expected_revision=501,
            revision=502,
            occurred_at=model.timestamp(1061),
            outcome="expired",
        )
        data["audit"][1] = expiry
        duplicate = deepcopy(data)
        duplicate["audit"][2] = dict(
            deepcopy(expiry),
            expected_revision=502,
            revision=503,
            target={"scope": "incident", "target_id": self.alert_id},
        )
        unrelated = deepcopy(data)
        unrelated["audit"][0]["request_id"] = "a" * 32
        closure_identity = deepcopy(data)
        closure_identity["closures"] = {
            self.alert_id: dict(
                actor_user_id="b" * 32,
                request_id="a" * 32,
                closed_at=model.timestamp(1001),
                reason="done",
            )
        }
        for index, bad in enumerate((duplicate, unrelated, closure_identity)):
            with self.subTest(index=index):
                restored = await self.engine(LatestStore(bad))
                self.assertFalse(
                    restored.available, "system expiry must reference a unique policy creation"
                )
                self.assertEqual("storage_invalid", restored.error)

    async def test_clear_replay_is_current_and_noop_fingerprint_is_exact(self):
        engine = await self.engine()
        first = await engine.async_clear_suppression(
            "rule", "hot", 0, "a" * 32, actor_user_id="b" * 32
        )
        await self.set_policy(engine, 1, "c" * 32, "rule", "hot")
        replay = await engine.async_clear_suppression(
            "rule", "hot", 0, "a" * 32, actor_user_id="b" * 32
        )
        self.assertTrue(replay["replayed"])
        self.assertEqual(first["operation"], replay["operation"])
        self.assertEqual(1, len(replay["snapshot"]["policies"]))
        with self.assertRaises(model.ValidationError):
            await engine.async_clear_suppression("rule", "hot", 0, "a" * 32, actor_user_id="d" * 32)
        self.assertEqual(2, self.store.writes)

    async def test_cancel_after_transport_commit_reloads_exact_receipt(self):
        engine = await self.engine()
        committed = asyncio.Event()
        save = self.store.async_save

        async def uncertain(data):
            await save(data)
            committed.set()
            await asyncio.Event().wait()

        self.store.async_save = uncertain
        task = asyncio.create_task(self.set_policy(engine))
        await asyncio.wait_for(committed.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(engine.available)
        self.assertEqual(0, engine.document["revision"])
        self.assertEqual(1, self.store.data["revision"])
        self.store.async_save = save
        await engine.async_load()
        self.assertTrue((await self.set_policy(engine))["replayed"])
        self.assertEqual(1, self.store.writes)

    async def test_policy_operations_preserve_source_and_ack_serialized_bytes(self):
        import json

        engine = await self.engine()
        ack_store = LatestStore()
        ack = load_pure_module("operations").OperationEngine(
            ack_store, self.source, clock=lambda: self.now
        )
        await ack.async_load()
        await ack.async_acknowledge(self.alert_id, 0, "9" * 32, actor_user_id="b" * 32)

        def encoded(value):
            return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

        source_bytes = encoded(self.source.document)
        source_store_bytes = encoded(self.source.store.data)
        source_writes = len(self.source.store.saves)
        ack_bytes = encoded(ack.document)
        ack_store_bytes = encoded(ack_store.data)
        await self.set_policy(engine)
        await self.set_policy(engine, 1, "c" * 32, "rule", "hot")
        async with self.source.lock:
            await engine._async_retire_rule_under_source_lock("hot")
        await engine.async_close_alert(
            self.alert_id, True, "done", 3, "d" * 32, actor_user_id="b" * 32
        )
        self.now = 1061
        await engine.async_expire_due()
        await engine.async_clear_suppression(
            "incident", self.alert_id, 5, "e" * 32, actor_user_id="b" * 32
        )
        self.assertEqual(source_bytes, encoded(self.source.document))
        self.assertEqual(source_store_bytes, encoded(self.source.store.data))
        self.assertEqual(source_writes, len(self.source.store.saves))
        self.assertEqual(ack_bytes, encoded(ack.document))
        self.assertEqual(ack_store_bytes, encoded(ack_store.data))
        self.assertEqual(1, ack_store.writes)

    async def test_standalone_import_never_imports_home_assistant(self):
        import subprocess
        import sys

        script = (
            "import sys;sys.path.insert(0,'tests');"
            "from pure_module_loader import load_pure_module;"
            "load_pure_module('operation_policy_engine');"
            "assert not any(n == 'homeassistant' or n.startswith('homeassistant.') "
            "for n in sys.modules)"
        )
        result = await asyncio.to_thread(
            subprocess.run, [sys.executable, "-c", script], capture_output=True, text=True
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    async def test_load_clock_regression_is_unavailable_before_any_projection(self):
        engine = await self.engine()
        await self.set_policy(engine)
        self.now = 1000
        restored = await self.engine()
        self.assertFalse(restored.available, "load itself must observe the persisted clock floor")
        self.assertEqual("clock_invalid", restored.error)
        self.assertEqual(0, restored.document["revision"])
        self.assertEqual(1, self.store.writes)

    async def test_redo_mutation_save_failures_quarantine_without_publishing(self):
        # Supplementary verification, not a claimed RED cycle.
        for action in ("clear", "close", "retire"):
            with self.subTest(action=action):
                engine = await self.engine(LatestStore())
                await self.set_policy(engine, scope="rule", target="hot")
                before = deepcopy(engine.document)

                async def fail(data):
                    raise OSError("provider secret")

                engine.store.async_save = fail
                with self.assertRaises(model.StorageError) as caught:
                    if action == "clear":
                        await engine.async_clear_suppression(
                            "rule", "hot", 1, "c" * 32, actor_user_id="b" * 32
                        )
                    elif action == "close":
                        await engine.async_close_alert(
                            self.alert_id, True, "done", 1, "c" * 32, actor_user_id="b" * 32
                        )
                    else:
                        async with self.source.lock:
                            await asyncio.wait_for(
                                engine._async_retire_rule_under_source_lock("hot"), 1
                            )
                self.assertIsNone(caught.exception.__cause__)
                self.assertNotIn("secret", str(caught.exception))
                self.assertEqual(before, engine.document)
                self.assertEqual(before, engine.store.data)
                self.assertEqual(1, engine.store.writes)
                snapshot = await engine.async_snapshot()
                self.assertFalse(snapshot["available"])
                self.assertEqual(
                    ([], {}, []), (snapshot["policies"], snapshot["closures"], snapshot["audit"])
                )
                self.assertFalse(self.source.lock.locked())
                self.assertFalse(engine.lock.locked())

    async def test_redo_ineligible_close_never_saves_even_when_already_closed(self):
        # Supplementary already-green eligibility coverage.
        engine = await self.engine()
        for confirm, reason in ((False, "done"), (1, "done"), (True, " "), (True, "x\u200b")):
            with self.assertRaises(model.ValidationError):
                await engine.async_close_alert(
                    self.alert_id, confirm, reason, 0, "a" * 32, actor_user_id="b" * 32
                )
            self.assertEqual(0, self.store.writes)
        self.source.document["alerts"][0]["reason"] = "source_unavailable"
        with self.assertRaises(model.ValidationError):
            await engine.async_close_alert(
                self.alert_id, True, "done", 0, "a" * 32, actor_user_id="b" * 32
            )
        self.assertEqual(0, self.store.writes)
        self.source.document["alerts"][0]["reason"] = "condition_met"
        await engine.async_close_alert(
            self.alert_id, True, "done", 0, "a" * 32, actor_user_id="b" * 32
        )
        self.source.document["alerts"][0]["reason"] = "source_unavailable"
        with self.assertRaises(model.ValidationError):
            await engine.async_close_alert(
                self.alert_id, True, "new", 1, "c" * 32, actor_user_id="b" * 32
            )
        self.assertEqual(1, self.store.writes)
        self.assertTrue(
            (
                await engine.async_close_alert(
                    self.alert_id, True, "done", 0, "a" * 32, actor_user_id="b" * 32
                )
            )["replayed"]
        )
        self.assertEqual(1, self.store.writes)

    async def test_q4b1_snapshot_drains_expiry_newly_due_during_save(self):
        engine = await self.engine()
        await self.set_policy(engine)
        await self.set_policy(engine, 1, "c" * 32, "device", "d" * 32, 61)
        before_source = deepcopy(self.source.document)
        save = self.store.async_save

        async def crossing(data):
            await save(data)
            self.now = 1063

        self.store.async_save = crossing
        self.now = 1061
        snapshot = await asyncio.wait_for(engine.async_snapshot(), 2)
        self.assertFalse(
            snapshot["available"] and snapshot["policies"],
            "expiry save crossed second deadline; available must not expose overdue policy",
        )
        self.assertTrue(snapshot["available"])
        self.assertEqual({}, self.store.data["policies"])
        self.assertEqual(4, snapshot["revision"])
        self.assertEqual(4, self.store.writes)
        self.assertEqual(model.timestamp(1063), snapshot["clock_floor"])
        self.assertEqual(before_source, self.source.document)
        self.assertEqual(
            ["a" * 32, "c" * 32],
            [r["parameters"]["policy_id"] for r in snapshot["audit"][-2:]],
        )

    async def test_q4b1_set_save_rollback_preserves_receipt_and_latches_clock(self):
        engine = await self.engine()
        save = self.store.async_save

        async def rollback(data):
            await save(data)
            self.now = 1000

        self.store.async_save = rollback
        result = await self.set_policy(engine)
        self.assertFalse(
            result["snapshot"]["available"], "post-save clock below committed floor must deny"
        )
        self.assertEqual("clock_invalid", result["snapshot"]["error"])
        self.assertEqual(
            ([], {}, []), tuple(result["snapshot"][k] for k in ("policies", "closures", "audit"))
        )
        self.assertEqual(self.store.data, engine.document)
        self.assertEqual(1, self.store.writes)
        self.assertEqual(result["operation"], engine.document["audit"][0])
        self.now = 1002
        self.assertFalse((await engine.async_snapshot())["available"])
        with self.assertRaises(model.StorageError):
            await self.set_policy(engine)
        self.store.async_save = save
        await engine.async_load()
        replay = await self.set_policy(engine)
        self.assertTrue(replay["replayed"])
        self.assertEqual(result["operation"], replay["operation"])
        self.assertEqual(1, self.store.writes)

    async def test_q4b1_explicit_expiry_resamples_after_every_save(self):
        engine = await self.engine()
        for i in range(4):
            await self.set_policy(engine, i, f"{i + 100:032x}", "device", f"{i:032x}", 60 + i)
        save = self.store.async_save
        samples = []

        async def advancing(data):
            await save(data)
            self.now += 1

        def clock():
            samples.append(self.now)
            return self.now

        engine.clock = clock
        self.store.async_save = advancing
        self.now = 1061
        snapshot = await asyncio.wait_for(engine.async_expire_due(), 2)
        self.assertFalse(
            snapshot["available"] and snapshot["policies"],
            "each expiry save can cross the next fixed deadline",
        )
        self.assertTrue(snapshot["available"])
        self.assertEqual({}, self.store.data["policies"])
        self.assertEqual(8, self.store.writes)
        self.assertEqual(8, snapshot["revision"])
        self.assertEqual([1061, 1062, 1063, 1064, 1065], samples)
        self.assertTrue(all(r["actor_kind"] == "system" for r in snapshot["audit"][-4:]))

    async def test_q4b1_new_cas_waits_for_all_post_await_expiry(self):
        engine = await self.engine()
        await self.set_policy(engine)
        await self.set_policy(engine, 1, "c" * 32, "device", "d" * 32, 61)
        save = self.store.async_save
        probes = []
        engine.device_exists = lambda target: probes.append(target) or True

        async def crossing(data):
            await save(data)
            self.now = 1063

        self.store.async_save = crossing
        self.now = 1061
        with self.assertRaises(model.ConflictError):
            await self.set_policy(engine, 3, "e" * 32, "device", "f" * 32)
        self.assertEqual([], probes)
        self.assertEqual(4, self.store.data["revision"])
        self.assertEqual({}, self.store.data["policies"])
        self.assertFalse(any(r["request_id"] == "e" * 32 for r in self.store.data["audit"]))

    async def test_q4b1_retirement_save_clock_rollback_quarantines_verified_commit(self):
        engine = await self.engine()
        await self.set_policy(engine, scope="rule", target="hot")
        save = self.store.async_save
        before = deepcopy(self.source.document)

        async def rollback(data):
            await save(data)
            self.now = 1000

        self.store.async_save = rollback
        async with self.source.lock:
            with self.assertRaises(model.ValidationError):
                await engine._async_retire_rule_under_source_lock("hot")
        self.assertFalse(engine.available)
        self.assertEqual("clock_invalid", engine.error)
        self.assertEqual(2, self.store.writes)
        self.assertEqual(engine.document, self.store.data)
        self.assertEqual({}, self.store.data["policies"])
        self.assertEqual("retire_rule", self.store.data["audit"][-1]["action"])
        self.assertEqual(before, self.source.document)

    async def test_q4b1_set_save_crosses_own_expiry_preserves_human_receipt(self):
        # Supplementary coverage: the shared post-save projection already handles this.
        engine = await self.engine()
        save = self.store.async_save

        async def crossing(data):
            await save(data)
            self.now = 1062

        self.store.async_save = crossing
        result = await self.set_policy(engine)
        self.assertTrue(result["snapshot"]["available"])
        self.assertEqual([], result["snapshot"]["policies"])
        self.assertEqual(2, self.store.writes)
        self.assertEqual(1, result["operation"]["revision"])
        self.assertEqual(model.timestamp(1001), result["operation"]["occurred_at"])
        self.assertEqual(2, result["snapshot"]["revision"])
        expiry = self.store.data["audit"][-1]
        self.assertEqual("system", expiry["actor_kind"])
        self.assertIsNone(expiry["actor_user_id"])
        self.assertEqual(model.timestamp(1061), expiry["parameters"]["expires_at"])
        replay = await self.set_policy(engine)
        self.assertEqual(result["operation"], replay["operation"])
        self.assertTrue(replay["replayed"])
        self.assertEqual(2, self.store.writes)

    async def test_q4b1_clear_close_and_replay_resample_after_persistence(self):
        # Already-green neighbours, not new RED claims.
        for action in ("clear", "close", "replay"):
            with self.subTest(action=action):
                self.now = 1001
                engine = await self.engine(LatestStore())
                first = await self.set_policy(engine)
                await self.set_policy(engine, 1, "c" * 32, "rule", "hot", 61)
                save = engine.store.async_save

                async def crossing(data, save=save):
                    await save(data)
                    self.now = 1063

                engine.store.async_save = crossing
                if action == "clear":
                    result = await engine.async_clear_suppression(
                        "incident", self.alert_id, 2, "d" * 32, actor_user_id="b" * 32
                    )
                    self.assertEqual("cleared", result["operation"]["outcome"])
                elif action == "close":
                    result = await engine.async_close_alert(
                        self.alert_id, True, "literal", 2, "d" * 32, actor_user_id="b" * 32
                    )
                    self.assertEqual(
                        "literal", result["snapshot"]["closures"][self.alert_id]["reason"]
                    )
                else:
                    self.now = 1061
                    result = await self.set_policy(engine)
                    self.assertTrue(result["replayed"])
                    self.assertEqual(first["operation"], result["operation"])
                self.assertTrue(result["snapshot"]["available"])
                self.assertEqual([], result["snapshot"]["policies"])
                self.assertEqual({}, engine.store.data["policies"])
                self.assertEqual(4, engine.store.writes)
                self.assertEqual(5 if action == "close" else 4, engine.store.data["revision"])

    async def test_q4b1_uncertain_late_expiry_preserves_verified_human_commit(self):
        engine = await self.engine()
        save = self.store.async_save

        async def uncertain_expiry(data):
            await save(data)
            self.now = 1062
            if data["audit"][-1]["action"] == "expire_suppression":
                raise OSError("provider secret")

        self.store.async_save = uncertain_expiry
        result = await self.set_policy(engine)
        snapshot = result["snapshot"]
        self.assertFalse(snapshot["available"])
        self.assertEqual("storage_unavailable", snapshot["error"])
        self.assertEqual(
            ([], {}, []), tuple(snapshot[k] for k in ("policies", "closures", "audit"))
        )
        self.assertNotIn("secret", repr(result))
        self.assertEqual(1, engine.document["revision"])
        self.assertEqual(result["operation"], engine.document["audit"][0])
        self.assertEqual(1, len(engine.document["policies"]))
        self.assertEqual(2, self.store.data["revision"])
        self.assertEqual({}, self.store.data["policies"])
        self.assertEqual(2, self.store.writes)
        with self.assertRaises(model.StorageError):
            await self.set_policy(engine)
        self.store.async_save = save
        await engine.async_load()
        replay = await self.set_policy(engine)
        self.assertTrue(replay["replayed"])
        self.assertEqual(result["operation"], replay["operation"])
        self.assertEqual([], replay["snapshot"]["policies"])
        self.assertEqual(2, self.store.writes)

    async def test_q4b1_clock_rollback_after_expiry_save_preserves_expiry_commit(self):
        for action in ("snapshot", "expire", "replay", "new"):
            with self.subTest(action=action):
                self.now = 1001
                engine = await self.engine(LatestStore())
                original = await self.set_policy(engine)
                save = engine.store.async_save

                async def rollback(data, save=save):
                    await save(data)
                    self.now = 1060

                engine.store.async_save = rollback
                self.now = 1061
                if action == "snapshot":
                    snapshot = await engine.async_snapshot()
                    self.assertFalse(snapshot["available"])
                else:
                    with self.assertRaises(model.ValidationError):
                        if action == "expire":
                            await engine.async_expire_due()
                        elif action == "replay":
                            await self.set_policy(engine)
                        else:
                            await self.set_policy(engine, 2, "c" * 32)
                self.assertFalse(engine.available)
                self.assertEqual("clock_invalid", engine.error)
                self.assertEqual(2, engine.store.writes)
                self.assertEqual(engine.store.data, engine.document)
                self.assertEqual({}, engine.document["policies"])
                self.assertEqual(original["operation"], engine.document["audit"][0])

    async def test_q4b1_source_pause_or_stop_during_await_hides_all_projection(self):
        import json

        for action in ("set", "clear", "close", "snapshot", "replay", "retire"):
            for lifecycle in ("pause", "stop"):
                with self.subTest(action=action, lifecycle=lifecycle):
                    await self.asyncSetUp()
                    engine = await self.engine()
                    ack_store = LatestStore()
                    ack = load_pure_module("operations").OperationEngine(
                        ack_store, self.source, clock=lambda: self.now
                    )
                    await ack.async_load()
                    await ack.async_acknowledge(self.alert_id, 0, "9" * 32, actor_user_id="b" * 32)
                    if action != "set":
                        await self.set_policy(engine, scope="rule", target="hot")
                    source_bytes = json.dumps(self.source.document, sort_keys=True)
                    ack_bytes = json.dumps(ack.document, sort_keys=True)
                    save = self.store.async_save
                    entered, release = asyncio.Event(), asyncio.Event()

                    async def blocked(data, entered=entered, release=release, save=save):
                        entered.set()
                        await asyncio.wait_for(release.wait(), 2)
                        await save(data)
                        self.now = 1062

                    self.store.async_save = blocked

                    async def command(action=action, engine=engine):
                        if action == "set":
                            return await self.set_policy(engine)
                        if action == "clear":
                            return await engine.async_clear_suppression(
                                "rule", "hot", 1, "c" * 32, actor_user_id="b" * 32
                            )
                        if action == "close":
                            return await engine.async_close_alert(
                                self.alert_id, True, "literal", 1, "c" * 32, actor_user_id="b" * 32
                            )
                        if action == "retire":
                            async with self.source.lock:
                                return await engine._async_retire_rule_under_source_lock("hot")
                        self.now = 1061
                        if action == "snapshot":
                            return await engine.async_snapshot()
                        return await self.set_policy(engine, scope="rule", target="hot")

                    task = asyncio.create_task(command())
                    waiting = asyncio.create_task(entered.wait())
                    try:
                        done, _ = await asyncio.wait(
                            {task, waiting}, timeout=2, return_when=asyncio.FIRST_COMPLETED
                        )
                        self.assertTrue(done, "command neither completed nor entered Store")
                        if task in done:
                            task.result()
                            self.fail("command completed without reaching persistence")
                        if lifecycle == "pause":
                            self.source.paused = True
                        else:
                            self.source.stop()
                        release.set()
                        if action in ("retire", "replay"):
                            with self.assertRaises(model.StorageError):
                                await asyncio.wait_for(task, 2)
                            snapshot = await engine.async_snapshot()
                            self.assertFalse(snapshot["available"])
                            self.assertEqual(
                                ([], {}, []),
                                tuple(snapshot[k] for k in ("policies", "closures", "audit")),
                            )
                        else:
                            result = await asyncio.wait_for(task, 2)
                            snapshot = result if action == "snapshot" else result["snapshot"]
                            self.assertFalse(snapshot["available"])
                            self.assertEqual(
                                ([], {}, []),
                                tuple(snapshot[k] for k in ("policies", "closures", "audit")),
                            )
                        self.assertEqual(self.store.data, engine.document)
                        self.assertEqual(1 if action == "set" else 2, self.store.writes)
                        self.assertEqual(
                            source_bytes, json.dumps(self.source.document, sort_keys=True)
                        )
                        self.assertEqual(ack_bytes, json.dumps(ack.document, sort_keys=True))
                        self.assertEqual(ack.document, ack_store.data)
                        self.assertFalse(engine.lock.locked())
                        self.assertFalse(self.source.lock.locked())
                    finally:
                        release.set()
                        for pending in (task, waiting):
                            if not pending.done():
                                pending.cancel()
                        await asyncio.gather(task, waiting, return_exceptions=True)

    async def test_q4b1_retirement_drains_other_policy_after_its_save(self):
        engine = await self.engine()
        await self.set_policy(engine, scope="rule", target="hot", duration=600)
        await self.set_policy(engine, 1, "c" * 32)
        save = self.store.async_save

        async def crossing(data):
            await save(data)
            self.now = 1062

        self.store.async_save = crossing
        async with self.source.lock:
            await engine._async_retire_rule_under_source_lock("hot")
        self.assertEqual({}, engine.document["policies"])
        self.assertEqual(engine.document, self.store.data)
        self.assertEqual(4, self.store.writes)
        self.assertEqual(
            ["retire_rule", "expire_suppression"],
            [r["action"] for r in engine.document["audit"][-2:]],
        )

    async def test_q4b1_late_expiry_overflow_preserves_last_verified_commit(self):
        module = load_pure_module("operation_policy_engine")
        maximum = module.MAX_REVISION
        data = module._empty()
        data.update(revision=maximum - 1, clock_floor=model.timestamp(1001))
        data["policies"] = {
            "device:" + f"{i:032x}": module.create_policy(
                scope="device",
                target_id=f"{i:032x}",
                actor_user_id="b" * 32,
                request_id=f"{i + 10000:032x}",
                created_at=model.timestamp(1001),
                duration_seconds=60 + i,
            )
            for i in range(2)
        }
        data["audit"] = [
            dict(
                request_id=f"{i + 20000:032x}",
                actor_kind="human",
                actor_user_id="b" * 32,
                action="clear_suppression",
                target=dict(scope="rule", target_id="hot"),
                parameters={},
                expected_revision=maximum - 501 + i,
                revision=maximum - 500 + i,
                occurred_at=model.timestamp(1001),
                outcome="already_clear",
            )
            for i in range(500)
        ]
        engine = await self.engine(LatestStore(data))
        self.assertTrue(engine.available)
        save = engine.store.async_save

        async def crossing(candidate):
            await save(candidate)
            self.now = 1063

        engine.store.async_save = crossing
        self.now = 1061
        snapshot = await engine.async_snapshot()
        self.assertFalse(snapshot["available"])
        self.assertEqual("maintenance_unavailable", snapshot["error"])
        self.assertEqual(maximum, engine.document["revision"])
        self.assertEqual(1, engine.store.writes)
        self.assertEqual(engine.store.data, engine.document)
        self.assertEqual(1, len(engine.document["policies"]))
        self.assertEqual("expire_suppression", engine.document["audit"][-1]["action"])

    async def test_q4b1_cancel_late_expiry_retains_human_commit_and_locks_until_settled(self):
        engine = await self.engine()
        entered = asyncio.Event()
        save = self.store.async_save

        async def uncertain(data):
            await save(data)
            self.now = 1062
            if data["audit"][-1]["action"] == "expire_suppression":
                entered.set()
                await asyncio.Event().wait()

        self.store.async_save = uncertain
        task = asyncio.create_task(self.set_policy(engine))
        waiting = asyncio.create_task(entered.wait())
        try:
            done, _ = await asyncio.wait(
                {task, waiting}, timeout=2, return_when=asyncio.FIRST_COMPLETED
            )
            self.assertTrue(done)
            if task in done:
                task.result()
                self.fail("set finished before entering late expiry persistence")
            self.assertTrue(self.source.lock.locked())
            self.assertTrue(engine.lock.locked())
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
            self.assertFalse(engine.available)
            self.assertEqual("storage_unavailable", engine.error)
            self.assertEqual(1, engine.document["revision"])
            self.assertEqual(2, self.store.data["revision"])
            self.assertFalse(engine.lock.locked())
            self.assertFalse(self.source.lock.locked())
            self.store.async_save = save
            await engine.async_load()
            self.assertTrue((await self.set_policy(engine))["replayed"])
            self.assertEqual(2, self.store.writes)
        finally:
            for pending in (task, waiting):
                if not pending.done():
                    pending.cancel()
            await asyncio.gather(task, waiting, return_exceptions=True)

    async def test_q4b1_late_expiry_prunes_new_human_receipt_without_reexecution(self):
        module = load_pure_module("operation_policy_engine")
        data = module._empty()
        data.update(revision=500, clock_floor=model.timestamp(1001))
        for i in range(500):
            target = dict(scope="device", target_id=f"{i:032x}")
            request = f"{i + 10000:032x}"
            data["policies"]["device:" + target["target_id"]] = module.create_policy(
                **target,
                actor_user_id="b" * 32,
                request_id=request,
                created_at=model.timestamp(1001),
                duration_seconds=60,
            )
            data["audit"].append(
                dict(
                    request_id=request,
                    actor_kind="human",
                    actor_user_id="b" * 32,
                    action="set_suppression",
                    target=target,
                    parameters=dict(duration_seconds=60),
                    expected_revision=i,
                    revision=i + 1,
                    occurred_at=model.timestamp(1001),
                    outcome="set",
                )
            )
        engine = await self.engine(LatestStore(data))
        self.assertTrue(engine.available)
        save = engine.store.async_save

        async def crossing(candidate):
            await save(candidate)
            self.now = 1062

        engine.store.async_save = crossing
        result = await self.set_policy(engine, 500)
        self.assertEqual(501, result["operation"]["revision"])
        self.assertEqual("a" * 32, result["operation"]["request_id"])
        self.assertTrue(result["snapshot"]["available"])
        self.assertEqual(1002, result["snapshot"]["revision"])
        self.assertEqual({}, engine.store.data["policies"])
        self.assertEqual(500, len(engine.store.data["audit"]))
        self.assertTrue(all(r["actor_kind"] == "system" for r in engine.store.data["audit"]))
        with self.assertRaises(model.ConflictError):
            await self.set_policy(engine, 500)
        self.assertEqual(2, engine.store.writes)
        self.assertEqual(engine.store.data, engine.document)

    async def test_q4b1_replay_receipt_pruned_by_final_projection_is_rejected(self):
        module = load_pure_module("operation_policy_engine")
        data = module._empty()
        data.update(revision=500, clock_floor=model.timestamp(1001))
        for i in range(500):
            target = dict(scope="device", target_id=f"{i:032x}")
            request = f"{i + 10000:032x}"
            data["policies"]["device:" + target["target_id"]] = module.create_policy(
                **target,
                actor_user_id="b" * 32,
                request_id=request,
                created_at=model.timestamp(1001),
                duration_seconds=60,
            )
            data["audit"].append(
                dict(
                    request_id=request,
                    actor_kind="human",
                    actor_user_id="b" * 32,
                    action="set_suppression",
                    target=target,
                    parameters=dict(duration_seconds=60),
                    expected_revision=i,
                    revision=i + 1,
                    occurred_at=model.timestamp(1001),
                    outcome="set",
                )
            )
        engine = await self.engine(LatestStore(data))
        reads = []

        def crossing_clock():
            self.now = 1060 if not reads else 1061
            reads.append(self.now)
            return self.now

        engine.clock = crossing_clock
        with self.assertRaises(model.ConflictError):
            await self.set_policy(engine, 0, f"{10000:032x}", "device", f"{0:032x}")
        self.assertEqual([1060, 1061, 1061], reads)
        self.assertEqual(1, engine.store.writes)
        self.assertEqual(1000, engine.document["revision"])
        self.assertEqual({}, engine.store.data["policies"])
        self.assertTrue(all(r["actor_kind"] == "system" for r in engine.document["audit"]))

    async def test_absence_load_and_strict_schema(self):
        engine = await self.engine()
        snapshot = await engine.async_snapshot()
        self.assertTrue(snapshot["available"])
        self.assertEqual(
            {
                "schema_version",
                "revision",
                "source_revision",
                "available",
                "error",
                "clock_floor",
                "policies",
                "closures",
                "audit",
            },
            set(snapshot),
        )
        self.assertEqual([], snapshot["policies"])
        self.assertEqual(0, self.store.writes)
        for bad in ({}, False, {"schema_version": 2}, dict(engine.document, revision=True)):
            invalid = await self.engine(LatestStore(bad))
            result = await invalid.async_snapshot()
            self.assertFalse(result["available"])
            self.assertEqual("storage_invalid", result["error"])
            self.assertEqual([], result["policies"])


class PauseTtlSourceTests(unittest.IsolatedAsyncioTestCase):
    """B1: audit rows record the TTL source; legacy documents stay valid."""

    async def asyncSetUp(self):
        self.source = model.AlertEngine(MemoryStore(selected=True))
        await self.source.async_load()
        await self.source.async_save_rule(rule(), 0)
        await self.source.async_evaluate({"sensor.temp": "11"}, 1000, 0)
        self.alert_id = self.source.snapshot()["alerts"][0]["id"]
        self.store = LatestStore()
        self.now = 1001.0

    async def engine(self, store=None):
        module = load_pure_module("operation_policy_engine")
        engine = module.OperationPolicyEngine(
            store or self.store, self.source, clock=lambda: self.now, device_exists=lambda _: True
        )
        await engine.async_load()
        return engine

    async def test_ttl_source_is_recorded_persisted_and_replayable(self):
        engine = await self.engine()
        result = await engine.async_set_suppression(
            "incident", self.alert_id, 300, 0, "a" * 32,
            actor_user_id="b" * 32, ttl_source="service",
        )
        self.assertEqual(
            {"duration_seconds": 300, "ttl_source": "service"}, result["operation"]["parameters"]
        )
        self.assertEqual(
            {"duration_seconds": 300, "ttl_source": "service"},
            self.store.data["audit"][0]["parameters"],
        )
        restored = await self.engine(LatestStore(deepcopy(self.store.data)))
        self.assertTrue(restored.available)
        replay = await restored.async_set_suppression(
            "incident", self.alert_id, 300, 0, "a" * 32,
            actor_user_id="b" * 32, ttl_source="service",
        )
        self.assertTrue(replay["replayed"])
        self.assertEqual(1, self.store.writes)

    async def test_omitted_ttl_source_keeps_the_legacy_shape_and_stays_valid(self):
        engine = await self.engine()
        result = await engine.async_set_suppression(
            "incident", self.alert_id, 60, 0, "a" * 32, actor_user_id="b" * 32
        )
        self.assertEqual({"duration_seconds": 60}, result["operation"]["parameters"])
        restored = await self.engine(LatestStore(deepcopy(self.store.data)))
        self.assertTrue(restored.available)
        self.assertEqual({"duration_seconds": 60}, restored.document["audit"][0]["parameters"])

    async def test_legacy_document_without_ttl_source_loads_unchanged(self):
        """A pre-B1 persisted ledger (duration-only rows) must not quarantine."""
        engine = await self.engine()
        await engine.async_set_suppression(
            "incident", self.alert_id, 300, 0, "a" * 32,
            actor_user_id="b" * 32, ttl_source="service",
        )
        data = deepcopy(self.store.data)
        for row in data["audit"]:
            row["parameters"].pop("ttl_source", None)
        restored = await self.engine(LatestStore(data))
        self.assertTrue(restored.available)
        self.assertEqual({"duration_seconds": 300}, restored.document["audit"][0]["parameters"])

    async def test_ttl_source_must_be_one_of_the_closed_literals(self):
        engine = await self.engine()
        for bad in ("bogus", "Service", "", 5, True, ["service"], {"service"}):
            with self.subTest(bad=bad), self.assertRaises(model.ValidationError):
                await engine.async_set_suppression(
                    "incident", self.alert_id, 60, 0, "a" * 32,
                    actor_user_id="b" * 32, ttl_source=bad,
                )
        self.assertEqual(0, self.store.writes)

    async def test_replay_with_a_different_ttl_source_is_rejected(self):
        engine = await self.engine()
        await engine.async_set_suppression(
            "incident", self.alert_id, 300, 0, "a" * 32,
            actor_user_id="b" * 32, ttl_source="service",
        )
        with self.assertRaises(model.ValidationError):
            await engine.async_set_suppression(
                "incident", self.alert_id, 300, 0, "a" * 32,
                actor_user_id="b" * 32, ttl_source="entry_option",
            )
        self.assertEqual(1, self.store.writes)

    async def test_stored_document_with_unknown_ttl_source_is_invalid(self):
        engine = await self.engine()
        await engine.async_set_suppression(
            "incident", self.alert_id, 300, 0, "a" * 32,
            actor_user_id="b" * 32, ttl_source="service",
        )
        data = deepcopy(self.store.data)
        data["audit"][0]["parameters"]["ttl_source"] = "bogus"
        restored = await self.engine(LatestStore(data))
        self.assertFalse(restored.available)
        self.assertEqual("storage_invalid", restored.error)

    async def test_ttl_source_row_with_missing_duration_stays_invalid(self):
        engine = await self.engine()
        await engine.async_set_suppression(
            "incident", self.alert_id, 300, 0, "a" * 32,
            actor_user_id="b" * 32, ttl_source="service",
        )
        data = deepcopy(self.store.data)
        del data["audit"][0]["parameters"]["duration_seconds"]
        restored = await self.engine(LatestStore(data))
        self.assertFalse(restored.available)
        self.assertEqual("storage_invalid", restored.error)
