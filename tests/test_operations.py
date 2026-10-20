"""Pure operations workflow tests against the real condition engine."""

import asyncio
import unittest
from copy import deepcopy

from pure_module_loader import load_pure_module
from test_alerting import MemoryStore, rule

model = load_pure_module("alerting")
operations = load_pure_module("operations")


class OperationsTests(unittest.IsolatedAsyncioTestCase):
    async def test_inflight_pause_never_reports_usable_success(self):
        entered, release = asyncio.Event(), asyncio.Event()
        save = self.store.async_save

        async def blocked(data):
            entered.set()
            await release.wait()
            await save(data)

        self.store.async_save = blocked
        task = asyncio.create_task(self.ack())
        await entered.wait()
        self.source.paused = True
        release.set()
        result = await task
        self.assertFalse(result["snapshot"]["available"])
        self.assertEqual([], result["snapshot"]["alerts"])
        self.assertTrue(self.source.paused)
        self.assertEqual(1, len(self.store.saves))
        with self.assertRaises(model.StorageError):
            await self.ack()

    async def test_recovery_waits_for_durable_ack_and_replay_reads_current_state(self):
        entered, release = asyncio.Event(), asyncio.Event()
        save = self.store.async_save

        async def blocked(data):
            entered.set()
            await release.wait()
            await save(data)

        self.store.async_save = blocked
        task = asyncio.create_task(self.ack())
        await entered.wait()
        recovery = asyncio.create_task(self.source.async_evaluate({"sensor.temp": "10"}, 1002, 2))
        await asyncio.sleep(0)
        self.assertFalse(recovery.done())
        release.set()
        await task
        await recovery
        retry = await self.ack()
        self.assertTrue(retry["replayed"])
        self.assertEqual("resolved", retry["snapshot"]["alerts"][0]["status"])
        self.assertEqual(1, len(self.store.saves))

    async def test_loading_absence_does_not_resurrect_cached_ledger(self):
        await self.ack()
        self.store.data = None
        await self.ops.async_load()
        snapshot = await self.ops.async_snapshot()
        self.assertEqual(0, snapshot["revision"])
        self.assertEqual("active", snapshot["alerts"][0]["status"])
        self.assertEqual([], snapshot["audit"])
        self.assertEqual(1, len(self.store.saves))

    async def test_repeat_cannot_precede_original_in_audit(self):
        await self.ack()
        await self.ack(1, "c" * 32)
        data = deepcopy(self.store.data)
        first, second = data["audit"]
        first["request_id"], second["request_id"] = second["request_id"], first["request_id"]
        first["outcome"], second["outcome"] = second["outcome"], first["outcome"]
        engine = operations.OperationEngine(MemoryStore(data), self.source)
        await engine.async_load()
        self.assertFalse((await engine.async_snapshot())["available"])

    async def test_retained_repeat_audit_requires_original_acknowledgement(self):
        await self.ack()
        await self.ack(1, "c" * 32)
        data = deepcopy(self.store.data)
        # Original audit can expire, but retained source incidents still need metadata.
        data["audit"][0]["outcome"] = "already_acknowledged"
        data["acknowledgements"] = {}
        engine = operations.OperationEngine(MemoryStore(data), self.source)
        await engine.async_load()
        self.assertFalse((await engine.async_snapshot())["available"])
        self.assertEqual("storage_invalid", engine.error)

    async def test_corrupt_transport_and_unavailable_load_are_distinct(self):
        for error, code in (
            (model.ValidationError("credential-secret"), "storage_invalid"),
            (OSError("credential-secret"), "storage_unavailable"),
        ):
            store = MemoryStore()

            async def failing(error=error):
                raise error

            store.async_load = failing
            engine = operations.OperationEngine(store, self.source)
            await engine.async_load()
            snapshot = await engine.async_snapshot()
            self.assertFalse(snapshot["available"])
            self.assertEqual(code, snapshot["error"])
            self.assertNotIn("credential-secret", repr(snapshot))
            self.assertEqual([], store.saves)

    async def test_outputs_and_store_payloads_are_defensive_copies(self):
        result = await self.ack()
        original = deepcopy(self.ops.document)
        result["operation"]["actor_user_id"] = "f" * 32
        result["snapshot"]["alerts"][0]["name"] = "changed"
        result["snapshot"]["audit"].clear()
        self.store.saves[0]["acknowledgements"].clear()
        self.store.data["audit"].clear()
        self.assertEqual(original, self.ops.document)
        self.assertEqual("Hot", self.source.snapshot()["alerts"][0]["name"])
        snapshot = await self.ops.async_snapshot()
        self.assertEqual(1, len(snapshot["audit"]))
        self.assertEqual(
            {
                "schema_version",
                "revision",
                "source_revision",
                "available",
                "error",
                "alerts",
                "audit",
            },
            set(snapshot),
        )

    async def test_acknowledgement_never_replays_condition_actions(self):
        calls = []

        async def dispatch(action):
            calls.append(action)

        source = model.AlertEngine(MemoryStore(selected=True), dispatch)
        await source.async_load()
        await source.async_save_rule(
            rule(action={"service": "persistent_notification.create", "data": {"message": "Hot"}}),
            0,
        )
        await source.async_evaluate({"sensor.temp": "11"}, 1000, 0)
        self.source = source
        self.alert_id = source.snapshot()["alerts"][0]["id"]
        self.ops = operations.OperationEngine(self.store, source, clock=lambda: 1001)
        await self.ops.async_load()
        await self.ack()
        await source.async_evaluate({"sensor.temp": "12"}, 1002, 2)
        self.assertEqual(1, len(calls))
        self.assertEqual(1, len(source.snapshot()["alerts"]))
        await source.async_evaluate({"sensor.temp": "10"}, 1003, 3)
        await source.async_evaluate({"sensor.temp": "11"}, 1004, 4)
        snapshot = await self.ops.async_snapshot()
        self.assertEqual(["resolved", "active"], [a["status"] for a in snapshot["alerts"]])
        self.assertIsNone(snapshot["alerts"][-1]["acknowledgement"])
        self.assertEqual("suppressed", snapshot["alerts"][-1]["action_status"])
        self.assertEqual(1, len(calls))

    async def test_backward_clock_cannot_publish_unloadable_audit(self):
        await self.ack()
        self.ops.clock = lambda: 1000
        with self.assertRaises(model.ValidationError):
            await self.ack(1, "c" * 32)
        self.assertEqual(1, len(self.store.saves))

    async def test_revision_headroom_exhaustion_refuses_commit(self):
        await self.ack()
        data = deepcopy(self.store.data)
        original = deepcopy(data["audit"][0])
        data["revision"] = operations.MAX_REVISION
        data["audit"] = []
        for i in range(500):
            entry = dict(
                original,
                request_id=f"{i:032x}",
                outcome="already_acknowledged",
                revision=operations.MAX_REVISION - 499 + i,
                expected_revision=operations.MAX_REVISION - 500 + i,
            )
            data["audit"].append(entry)
        self.store = MemoryStore(data)
        self.ops = operations.OperationEngine(self.store, self.source, clock=lambda: 1001)
        await self.ops.async_load()
        self.assertTrue((await self.ops.async_snapshot())["available"])
        with self.assertRaises(model.ValidationError):
            await self.ack(operations.MAX_REVISION, "f" * 32)
        self.assertEqual(data, self.store.data)
        self.assertEqual([], self.store.saves)

    async def test_prune_only_source_evicted_acknowledgements(self):
        from unittest.mock import patch

        with patch.object(model, "MAX_ALERTS", 3), patch.object(operations, "MAX_ALERTS", 3):
            await self.source.async_save_rule(rule(id="always", entity_id="sensor.always"), 1)
            await self.source.async_evaluate({"sensor.temp": "11", "sensor.always": "11"}, 1001, 1)
            active_id = self.source.snapshot()["alerts"][-1]["id"]
            await self.ack(alert_id=active_id)
            await self.ack(1, "c" * 32)
            evicted_id = self.alert_id
            for i in range(4):
                await self.source.async_evaluate(
                    {"sensor.temp": "10", "sensor.always": "11"}, 1002 + i * 2, 2 + i * 2
                )
                await self.source.async_evaluate(
                    {"sensor.temp": "11", "sensor.always": "11"}, 1003 + i * 2, 3 + i * 2
                )
                self.alert_id = self.source.snapshot()["alerts"][-1]["id"]
                await self.ack(i + 2, f"{i + 1:032x}")
            self.assertNotIn(evicted_id, self.store.data["acknowledgements"])
            self.assertIn(active_id, self.store.data["acknowledgements"])
            self.assertLessEqual(len(self.store.data["acknowledgements"]), 3)
            restored = operations.OperationEngine(self.store, self.source)
            await restored.async_load()
            self.assertTrue((await restored.async_snapshot())["available"])

    async def test_audit_window_expires_retries_after_500_operations(self):
        first = await self.ack()
        for revision in range(1, 501):
            await self.ack(revision, f"{revision:032x}")
            await asyncio.sleep(0)
        self.assertEqual(500, len(self.store.data["audit"]))
        self.assertEqual(501, self.store.data["revision"])
        self.ops = operations.OperationEngine(self.store, self.source)
        await self.ops.async_load()
        self.assertTrue((await self.ops.async_snapshot())["available"])
        with self.assertRaises(model.ConflictError):
            await self.ack()
        self.assertEqual(
            first["snapshot"]["alerts"][0]["acknowledgement"],
            (await self.ops.async_snapshot())["alerts"][0]["acknowledgement"],
        )
        self.assertEqual(501, len(self.store.saves))
        with self.assertRaises(model.ValidationError):
            await self.ack(501)
        self.assertEqual(501, len(self.store.saves))

    async def test_audit_and_acknowledgement_integrity_is_strict(self):
        await self.ack()
        valid = deepcopy(self.store.data)
        changes = []
        for key, value in (
            ("request_id", "A" * 32),
            ("actor_user_id", True),
            ("alert_id", []),
            ("action", "resolve"),
            ("expected_revision", True),
            ("expected_revision", 1),
            ("revision", 2),
            ("outcome", "unknown"),
            ("occurred_at", "1970-01-01"),
            ("occurred_at", "1970-01-01T01:00:00+01:00"),
        ):
            data = deepcopy(valid)
            data["audit"][0][key] = value
            changes.append(data)
        for key, value in (
            ("actor_user_id", "c" * 32),
            ("request_id", "d" * 32),
            ("acknowledged_at", "invalid"),
            ("extra", 1),
        ):
            data = deepcopy(valid)
            data["acknowledgements"][self.alert_id][key] = value
            changes.append(data)
        changes += [
            dict(valid, audit=[]),
            dict(valid, audit=valid["audit"] * 2),
            dict(valid, acknowledgements={}),
            dict(valid, revision=2),
        ]
        for index, data in enumerate(changes):
            with self.subTest(index=index):
                store = MemoryStore(data)
                engine = operations.OperationEngine(store, self.source)
                await engine.async_load()
                self.assertFalse((await engine.async_snapshot())["available"])
                self.assertEqual("storage_invalid", engine.error)
                self.assertEqual(data, store.data)
                self.assertEqual([], store.saves)

    async def test_invalid_document_is_not_salvaged_or_written(self):
        await self.ack()
        valid = deepcopy(self.store.data)
        variants = [
            dict(valid, schema_version=2),
            dict(valid, schema_version=True),
            dict(valid, revision=True),
            dict(valid, revision=2**53 - 1),
            dict(valid, extra="secret"),
            dict(valid, audit=[{}]),
            dict(valid, acknowledgements={"BAD": {}}),
        ]
        for data in variants:
            with self.subTest(data=data):
                store = MemoryStore(data)
                broken = operations.OperationEngine(store, self.source)
                await broken.async_load()
                snapshot = await broken.async_snapshot()
                self.assertFalse(snapshot["available"])
                self.assertEqual("storage_invalid", snapshot["error"])
                self.assertEqual([], snapshot["alerts"])
                self.assertEqual(data, store.data)
                self.assertEqual([], store.saves)
                with self.assertRaises(model.StorageError):
                    await broken.async_acknowledge(
                        self.alert_id, 0, "f" * 32, actor_user_id="b" * 32
                    )

    async def test_cancelled_save_quarantines_uncertain_commit(self):
        before = deepcopy(self.ops.document)
        entered = asyncio.Event()
        save = self.store.async_save

        async def uncertain(data):
            await save(data)
            entered.set()
            await asyncio.Future()

        self.store.async_save = uncertain
        task = asyncio.create_task(self.ack())
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(before, self.ops.document)
        self.assertFalse((await self.ops.async_snapshot())["available"])
        with self.assertRaises(model.StorageError):
            await self.ack()
        self.assertEqual(1, len(self.store.saves))

    async def test_failed_save_disables_writes_without_publication(self):
        before = deepcopy(self.ops.document)
        self.store.fail = True
        with self.assertRaises(Exception) as caught:
            await self.ack()
        self.assertIsInstance(caught.exception, model.StorageError)
        self.assertNotIn("credential-secret", str(caught.exception))
        self.assertEqual(before, self.ops.document)
        snapshot = await self.ops.async_snapshot()
        self.assertFalse(snapshot["available"])
        self.assertEqual([], snapshot["alerts"])
        self.store.fail = False
        with self.assertRaises(model.StorageError):
            await self.ack()
        self.assertEqual([], self.store.saves)

    async def test_inflight_stop_commits_once_but_returns_unavailable(self):
        entered, release = asyncio.Event(), asyncio.Event()
        save = self.store.async_save

        async def blocked(data):
            self.assertTrue(self.source.lock.locked())
            entered.set()
            await release.wait()
            await save(data)

        self.store.async_save = blocked
        task = asyncio.create_task(self.ack())
        await entered.wait()
        recovery = asyncio.create_task(self.source.async_evaluate({"sensor.temp": "10"}, 1002, 2))
        await asyncio.sleep(0)
        self.assertFalse(recovery.done())
        self.source.stop()
        release.set()
        result = await task
        await recovery
        self.assertFalse(result["snapshot"]["available"])
        self.assertEqual([], result["snapshot"]["alerts"])
        self.assertTrue(self.source.stopped)
        self.assertEqual(1, len(self.store.saves))
        with self.assertRaises(model.StorageError):
            await self.ack()

    async def test_unavailable_source_hides_actionable_data(self):
        await self.ack()
        for mode in ("paused", "stopped", "available"):
            setattr(self.source, mode, mode != "available")
            snapshot = await self.ops.async_snapshot()
            self.assertFalse(snapshot["available"])
            self.assertEqual([], snapshot["alerts"])
            self.assertEqual([], snapshot["audit"])
            with self.assertRaises(model.StorageError):
                await self.ack()
            setattr(self.source, mode, mode == "available")
        self.assertEqual(1, len(self.store.saves))

    async def test_strict_identifiers_revisions_and_clock(self):
        for field in ("actor", "request", "alert_id"):
            for value in (None, True, [], "A" * 32, "a" * 31, " a" * 16):
                trial = operations.OperationEngine(MemoryStore(), self.source)
                await trial.async_load()
                args = dict(
                    alert_id=self.alert_id,
                    expected_revision=0,
                    request_id="a" * 32,
                    actor_user_id="b" * 32,
                )
                args[
                    {"actor": "actor_user_id", "request": "request_id", "alert_id": "alert_id"}[
                        field
                    ]
                ] = value
                with (
                    self.subTest(field=field, value=value),
                    self.assertRaises(model.ValidationError),
                ):
                    await trial.async_acknowledge(**args)
        for value in (True, False, -1, 1.0, 2**53 - 1):
            with self.subTest(revision=value), self.assertRaises(model.ValidationError):
                await self.ack(revision=value)
        for value in (float("nan"), float("inf"), -1, True, 253402300800):
            self.ops.clock = lambda value=value: value
            with self.subTest(clock=value), self.assertRaises(model.ValidationError):
                await self.ack()
        self.assertEqual([], self.store.saves)

    async def test_missing_and_recovered_conditions_reject_new_requests(self):
        with self.assertRaises(model.ValidationError):
            await self.ack(alert_id="f" * 32)
        await self.ack()
        await self.source.async_evaluate({"sensor.temp": "10"}, 1002, 2)
        retry = await self.ack()
        self.assertTrue(retry["replayed"])
        self.assertEqual("resolved", retry["snapshot"]["alerts"][0]["status"])
        with self.assertRaises(model.ValidationError):
            await self.ack(1, "c" * 32)
        self.assertEqual(1, len(self.store.saves))

    async def test_new_request_preserves_first_acknowledgement(self):
        first = await self.ack()
        self.ops.clock = lambda: 1002
        second = await self.ack(1, "c" * 32, "d" * 32)
        self.assertEqual("already_acknowledged", second["operation"]["outcome"])
        self.assertEqual(
            first["snapshot"]["alerts"][0]["acknowledgement"],
            second["snapshot"]["alerts"][0]["acknowledgement"],
        )
        self.assertEqual("d" * 32, second["operation"]["actor_user_id"])

    async def test_request_fingerprint_cannot_be_reused(self):
        await self.ack()
        for change in ({"actor": "c" * 32}, {"alert_id": "d" * 32}, {"revision": 1}):
            with self.subTest(change=change), self.assertRaises(model.ValidationError):
                await self.ack(**change)
        self.assertEqual(1, len(self.store.saves))

    async def test_concurrent_stale_writers_only_one_commits(self):
        results = await asyncio.gather(
            self.ack(), self.ack(request="c" * 32), return_exceptions=True
        )
        self.assertEqual(1, sum(isinstance(r, model.ConflictError) for r in results))
        self.assertEqual(1, len(self.store.saves))

    async def test_retry_after_reload_is_one_durable_write(self):
        first = await self.ack()
        self.ops = operations.OperationEngine(self.store, self.source)
        await self.ops.async_load()
        retry = await self.ack()
        self.assertTrue(retry["replayed"])
        self.assertEqual(first["operation"], retry["operation"])
        self.assertEqual(1, len(self.store.saves))

    async def asyncSetUp(self):
        self.source = model.AlertEngine(MemoryStore(selected=True))
        await self.source.async_load()
        await self.source.async_save_rule(rule(), 0)
        await self.source.async_evaluate({"sensor.temp": "11"}, 1000, 0)
        self.alert_id = self.source.snapshot()["alerts"][0]["id"]
        self.store = MemoryStore()
        self.ops = operations.OperationEngine(self.store, self.source, clock=lambda: 1001)
        await self.ops.async_load()

    async def ack(self, revision=0, request="a" * 32, actor="b" * 32, alert_id=None):
        return await self.ops.async_acknowledge(
            self.alert_id if alert_id is None else alert_id,
            revision,
            request,
            actor_user_id=actor,
        )

    async def test_durable_acknowledgement_without_condition_mutation(self):
        before = deepcopy(self.source.document)
        self.assertEqual([], self.store.saves)
        result = await self.ack()
        alert = result["snapshot"]["alerts"][0]
        self.assertEqual("acknowledged", alert["status"])
        self.assertEqual("active", alert["condition_status"])
        self.assertEqual("b" * 32, result["operation"]["actor_user_id"])
        self.assertEqual(before, self.source.document)
        self.assertEqual(1, self.store.data["revision"])
        restored = operations.OperationEngine(self.store, self.source)
        await restored.async_load()
        self.assertEqual("acknowledged", (await restored.async_snapshot())["alerts"][0]["status"])
