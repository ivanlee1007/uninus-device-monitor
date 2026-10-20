"""Native, isolated legacy Store transaction ownership regressions."""

import asyncio
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers.storage import Store
from test_runtime import rule

from custom_components.uninus_device_monitor.alerting import StorageError
from custom_components.uninus_device_monitor.alerting_ha import AlertRuntime, GuardedStore


class GuardedStoreLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=os.environ["TMPDIR"])
        self.hass = HomeAssistant(self.directory.name)
        self.runtime = AlertRuntime(self.hass)
        await self.runtime.engine.async_load()
        from scope_fixtures import seed_scope

        self.admin = await seed_scope(self.hass, self.runtime.engine, persist=False)

        async def notification(call):
            pass

        self.hass.services.async_register("persistent_notification", "create", notification)
        self.guarded = self.runtime.engine.store
        self.raw = self.guarded.store
        self.loop = asyncio.get_running_loop()
        self.diagnostics = []
        self.previous_handler = self.loop.get_exception_handler()
        self.loop.set_exception_handler(lambda loop, context: self.diagnostics.append(context))

    async def asyncTearDown(self):
        await self.runtime.async_shutdown()
        await self.hass.async_block_till_done()
        await self.hass.async_stop(force=True)
        await asyncio.sleep(0)
        self.loop.set_exception_handler(self.previous_handler)
        await asyncio.to_thread(self.directory.cleanup)
        self.assertEqual([], self.diagnostics, "No orphan/late child diagnostics")

    async def test_actual_core_stop_retains_entered_atomic_write(self):
        from homeassistant.const import EVENT_HOMEASSISTANT_STOP

        entered, stopping, continue_stop = asyncio.Event(), asyncio.Event(), asyncio.Event()
        release, finished = threading.Event(), threading.Event()
        original, original_verify = self.raw._write_prepared_data, self.guarded._verify_saved
        verified = []

        def write(*args):
            self.loop.call_soon_threadsafe(entered.set)
            if not release.wait(10):
                raise AssertionError("Native STOP atomic barrier timed out")
            try:
                return original(*args)
            finally:
                finished.set()

        def verify(data):
            original_verify(data)
            verified.append(True)

        async def hold_stop(event):
            stopping.set()
            await continue_stop.wait()

        self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, hold_stop)
        with (
            patch.object(self.raw, "_write_prepared_data", write),
            patch.object(self.guarded, "_verify_saved", verify),
        ):
            caller = self.hass.async_create_task(
                self.runtime.async_save_rule(rule(), 0, owner_id=self.admin.id), eager_start=False
            )
            stop = drain = None
            try:
                await asyncio.wait_for(entered.wait(), 5)
                stop = asyncio.create_task(self.hass.async_stop(force=True))
                await asyncio.wait_for(stopping.wait(), 5)
                for _ in range(20):
                    await asyncio.sleep(0)
                self.assertFalse(finished.is_set())
                self.assertFalse(stop.done(), "actual Core STOP Stage 2 must remain alive")
                self.assertFalse(caller.done(), "caller escaped actual atomic I/O during STOP")
                self.assertTrue(self.runtime.engine.lock.locked())
                self.assertEqual(1, len(self.guarded._operations))
                self.assertEqual([], verified)
                caller.cancel()
                drain = asyncio.create_task(self.guarded.async_drain())
                await asyncio.sleep(0)
                for _ in range(3):
                    caller.cancel("later caller cancellation")
                    drain.cancel("first drain cancellation")
                    await asyncio.sleep(0)
                    self.assertFalse(caller.done())
                    self.assertFalse(drain.done())
                    self.assertTrue(self.runtime.engine.lock.locked())
            finally:
                release.set()
                await asyncio.gather(caller, *([drain] if drain else []), return_exceptions=True)
                continue_stop.set()
                if stop:
                    await stop
            self.assertTrue(finished.is_set())
            self.assertEqual([True], verified, "STOP skipped physical readback")
            with self.assertRaises(asyncio.CancelledError) as caught:
                caller.result()
            self.assertEqual((), caught.exception.args)
            with self.assertRaises(asyncio.CancelledError) as caught:
                drain.result()
            self.assertEqual(("first drain cancellation",), caught.exception.args)
            self.assertEqual(set(), self.guarded._operations)
            self.assertEqual(
                [rule()], json.loads(Path(self.raw.path).read_bytes())["data"]["rules"]
            )

    async def _actual_stop_at_boundary(self, operation, guarded, install, locks):
        from homeassistant.const import EVENT_HOMEASSISTANT_STOP

        entered, stopping, continue_stop = asyncio.Event(), asyncio.Event(), asyncio.Event()
        release = threading.Event()
        completed = []
        submissions = []
        submit = self.hass.async_add_executor_job

        def executor(function, *args):
            # Inspect, never mutate, Core ownership at every executor submission.
            submissions.append(asyncio.current_task() in self.hass._tasks)
            return submit(function, *args)

        def barrier(function, *args):
            self.loop.call_soon_threadsafe(entered.set)
            if not release.wait(10):
                raise AssertionError("Actual STOP boundary timed out")
            try:
                return function(*args)
            finally:
                completed.append(True)

        async def hold_stop(event):
            stopping.set()
            await continue_stop.wait()

        self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, hold_stop)
        with patch.object(self.hass, "async_add_executor_job", executor), install(barrier):
            caller = self.hass.async_create_task(operation(), eager_start=False)
            stop = drain = None
            try:
                await asyncio.wait_for(entered.wait(), 5)
                self.assertTrue(submissions)
                self.assertTrue(all(submissions), "executor submitted before Core registration")
                self.assertEqual(0, len(self.hass._background_tasks))
                stop = asyncio.create_task(self.hass.async_stop(force=True))
                await asyncio.wait_for(stopping.wait(), 5)
                for _ in range(20):
                    await asyncio.sleep(0)
                self.assertFalse(stop.done(), "Stage 2 must remain alive")
                self.assertFalse(caller.done(), "actual STOP escaped entered executor")
                self.assertEqual([], completed)
                self.assertTrue(all(lock.locked() for lock in locks))
                self.assertEqual(1, len(guarded._operations))
                caller.cancel()
                drain = asyncio.create_task(guarded.async_drain())
                await asyncio.sleep(0)
                drain.cancel()
                await asyncio.sleep(0)
                for _ in range(3):
                    caller.cancel("later")
                    drain.cancel("later")
                    await asyncio.sleep(0)
                    self.assertFalse(caller.done())
                    self.assertFalse(drain.done())
                    self.assertTrue(all(lock.locked() for lock in locks))
            finally:
                release.set()
                await asyncio.gather(caller, *([drain] if drain else []), return_exceptions=True)
                continue_stop.set()
                if stop:
                    await stop
            self.assertEqual([True], completed)
            for task in (caller, drain):
                with self.assertRaises(asyncio.CancelledError) as caught:
                    task.result()
                self.assertEqual((), caught.exception.args)
            self.assertEqual(set(), guarded._operations)
            # Stage 2 replaces Core's task bucket. Later readback submissions
            # need not remain in that old bucket, but must still finish here.

    async def test_actual_stop_first_save_executor_is_registered_before_running(self):
        original = self.guarded._diagnostics
        with patch.object(self.raw, "async_save", wraps=self.raw.async_save) as native:
            await self._actual_stop_at_boundary(
                lambda: self.runtime.async_save_rule(rule(), 0, owner_id=self.admin.id),
                self.guarded,
                lambda barrier: patch.object(
                    self.guarded, "_diagnostics", lambda: barrier(original)
                ),
                (self.runtime.engine.lock,),
            )
            self.assertEqual(0, native.call_count)
        self.assertIsNone(self.raw._data)
        self.assertIsNone(self.raw._unsub_final_write_listener)
        self.assertFalse(Path(self.raw.path).exists())
        self.assertFalse(self.runtime.engine.snapshot()["available"])

    async def test_actual_stop_first_load_preflight_remains_owned(self):
        await self.runtime.async_save_rule(rule(), 0, owner_id=self.admin.id)
        original = self.guarded._preflight
        await self._actual_stop_at_boundary(
            self.runtime.engine.async_load,
            self.guarded,
            lambda barrier: patch.object(self.guarded, "_preflight", lambda: barrier(original)),
            (self.runtime.engine.lock,),
        )
        self.assertTrue(self.runtime.engine.snapshot()["available"])
        self.assertEqual([rule()], self.runtime.engine.snapshot()["rules"])

    async def test_actual_stop_physical_readback_finishes_before_cancelled_return(self):
        original = self.guarded._verify_saved
        await self._actual_stop_at_boundary(
            lambda: self.runtime.async_save_rule(rule(), 0, owner_id=self.admin.id),
            self.guarded,
            lambda barrier: patch.object(
                self.guarded, "_verify_saved", lambda data: barrier(original, data)
            ),
            (self.runtime.engine.lock,),
        )
        self.assertEqual([rule()], json.loads(Path(self.raw.path).read_bytes())["data"]["rules"])
        self.assertFalse(self.runtime.engine.snapshot()["available"])

    async def test_actual_stop_ack_native_write_retains_both_locks_and_readback(self):
        from custom_components.uninus_device_monitor.operations_ha import (
            async_create_operations_engine,
        )

        await self.runtime.async_save_rule(rule(action=None), 0, owner_id=self.admin.id)
        await self.runtime.engine.async_evaluate({"sensor.framework_temperature": "36"}, 1000, 1000)
        source = self.runtime.engine.snapshot()
        operations = await async_create_operations_engine(self.hass, self.runtime.engine)
        raw = operations.store.store
        original = raw._write_prepared_data
        original_verify = operations.store._verify_saved
        verified = []

        def verify(data):
            original_verify(data)
            verified.append(True)

        with patch.object(operations.store, "_verify_saved", verify):
            await self._actual_stop_at_boundary(
                lambda: operations.async_acknowledge(
                    source["alerts"][0]["id"], 0, "a" * 32, actor_user_id="b" * 32
                ),
                operations.store,
                lambda barrier: patch.object(
                    raw, "_write_prepared_data", lambda *args: barrier(original, *args)
                ),
                (self.runtime.engine.lock, operations.lock),
            )
        self.assertEqual([True], verified)
        self.assertEqual(1, json.loads(Path(raw.path).read_bytes())["data"]["revision"])
        self.assertEqual(0, operations.document["revision"])
        self.assertEqual(source, self.runtime.engine.snapshot())
        self.assertFalse((await operations.async_snapshot())["available"])

    async def test_legacy_executor_fake_without_task_api_keeps_owned_load(self):
        from types import SimpleNamespace

        entered, release = asyncio.Event(), asyncio.Event()

        async def executor(function, *args):
            return await asyncio.to_thread(function, *args)

        async def native_load():
            entered.set()
            await release.wait()
            return None

        fake = SimpleNamespace(async_add_executor_job=executor)
        raw = SimpleNamespace(
            path=str(Path(self.directory.name) / "legacy-fake"), async_load=native_load
        )
        guarded = GuardedStore(fake, raw)
        caller = asyncio.create_task(guarded.async_load())
        drain = None
        try:
            await asyncio.wait_for(entered.wait(), 5)
            caller.cancel()
            drain = asyncio.create_task(guarded.async_drain())
            await asyncio.sleep(0)
            caller.cancel("later")
            await asyncio.sleep(0)
            self.assertFalse(caller.done())
            self.assertFalse(drain.done())
            self.assertEqual(1, len(guarded._operations))
        finally:
            release.set()
            await asyncio.gather(caller, *([drain] if drain else []), return_exceptions=True)
        with self.assertRaises(asyncio.CancelledError) as caught:
            caller.result()
        self.assertEqual((), caught.exception.args)
        self.assertIsNone(drain.result())
        self.assertEqual(set(), guarded._operations)

    async def test_cancelled_source_mutation_retains_lock_and_runtime_drain_until_atomic_settlement(
        self,
    ):
        entered = asyncio.Event()
        release = threading.Event()
        original = self.raw._write_prepared_data
        verification = []
        original_verify = self.guarded._verify_saved

        def blocked(*args):
            self.loop.call_soon_threadsafe(entered.set)
            if not release.wait(10):
                raise AssertionError("Atomic write barrier timed out")
            return original(*args)

        def verify(data):
            original_verify(data)
            verification.append(data)

        with (
            patch.object(self.raw, "_write_prepared_data", blocked),
            patch.object(self.guarded, "_verify_saved", verify),
        ):
            caller = asyncio.create_task(
                self.runtime.async_save_rule(rule(), 0, owner_id=self.admin.id)
            )
            drain = None
            try:
                await asyncio.wait_for(entered.wait(), 5)
                caller.cancel("original cancellation")
                await asyncio.sleep(0.02)
                caller.cancel("repeated cancellation")
                drain = asyncio.create_task(self.runtime.async_drain())
                await asyncio.sleep(0.02)
                self.assertFalse(caller.done(), "caller escaped actual atomic executor")
                self.assertTrue(self.runtime.engine.lock.locked())
                self.assertFalse(drain.done(), "runtime drain escaped active transaction")
            finally:
                release.set()
                await asyncio.gather(caller, *([drain] if drain else []), return_exceptions=True)
            self.assertTrue(caller.cancelled())
            with self.assertRaises(asyncio.CancelledError) as cancelled:
                caller.result()
            self.assertEqual(("original cancellation",), cancelled.exception.args)
            self.assertEqual(1, len(verification))
            self.assertFalse(self.runtime.engine.snapshot()["available"])
            self.assertEqual(
                [rule()], json.loads(Path(self.raw.path).read_bytes())["data"]["rules"]
            )

    async def _cancel_at_executor_boundary(self, operation, install):
        entered = asyncio.Event()
        release = threading.Event()
        completed = []

        def barrier(function, *args):
            self.loop.call_soon_threadsafe(entered.set)
            if not release.wait(10):
                raise AssertionError("Executor boundary timed out")
            try:
                return function(*args)
            finally:
                completed.append(True)

        with install(barrier):
            caller = asyncio.create_task(operation())
            drain = None
            try:
                await asyncio.wait_for(entered.wait(), 5)
                caller.cancel("boundary cancellation")
                await asyncio.sleep(0.02)
                caller.cancel("boundary repeated cancellation")
                drain = asyncio.create_task(self.guarded.async_drain())
                await asyncio.sleep(0.02)
                self.assertFalse(caller.done(), "caller escaped executor boundary")
                self.assertFalse(drain.done(), "Store drain escaped executor boundary")
                self.assertEqual([], completed)
            finally:
                release.set()
                await asyncio.gather(caller, *([drain] if drain else []), return_exceptions=True)
            self.assertEqual([True], completed)
            self.assertTrue(caller.cancelled())
            with self.assertRaises(asyncio.CancelledError) as cancelled:
                caller.result()
            self.assertEqual(("boundary cancellation",), cancelled.exception.args)
            self.assertIsNone(drain.result())

    async def test_native_load_executor_is_owned_through_repeated_cancel(self):
        from homeassistant.util import json as json_util

        await self.guarded.async_save(self.runtime.engine.document)
        submit = self.hass.async_add_executor_job

        def install(barrier):
            def add(function, *args):
                if function is json_util.load_json:
                    return submit(barrier, function, *args)
                return submit(function, *args)

            return patch.object(self.hass, "async_add_executor_job", add)

        await self._cancel_at_executor_boundary(self.guarded.async_load, install)

    async def test_load_postflight_executor_is_owned_through_repeated_cancel(self):
        await self.guarded.async_save(self.runtime.engine.document)
        original = self.guarded._diagnostics
        count = 0

        def install(barrier):
            def diagnostics():
                nonlocal count
                count += 1
                # First diagnostic is called inside preflight, second is postflight.
                if count == 2:
                    return barrier(original)
                return original()

            return patch.object(self.guarded, "_diagnostics", diagnostics)

        await self._cancel_at_executor_boundary(self.guarded.async_load, install)
        self.assertEqual(2, count)

    async def test_save_diagnostics_executor_is_owned_through_repeated_cancel(self):
        original = self.guarded._diagnostics
        count = 0

        def install(barrier):
            def diagnostics():
                nonlocal count
                count += 1
                return barrier(original) if count == 1 else original()

            return patch.object(self.guarded, "_diagnostics", diagnostics)

        await self._cancel_at_executor_boundary(
            lambda: self.guarded.async_save(self.runtime.engine.document), install
        )
        self.assertEqual(
            self.runtime.engine.document, json.loads(Path(self.raw.path).read_bytes())["data"]
        )

    async def test_save_physical_readback_is_owned_through_repeated_cancel(self):
        original = self.guarded._verify_saved
        await self._cancel_at_executor_boundary(
            lambda: self.guarded.async_save(self.runtime.engine.document),
            lambda barrier: patch.object(
                self.guarded, "_verify_saved", lambda data: barrier(original, data)
            ),
        )

    async def test_late_native_write_failure_is_retrieved_without_orphan_diagnostics(self):
        from homeassistant.util.file import WriteError

        def fail(*args):
            raise WriteError("injected late legacy atomic failure")

        with self.assertLogs("homeassistant.helpers.storage", level="ERROR") as logs:
            await self._cancel_at_executor_boundary(
                lambda: self.guarded.async_save(self.runtime.engine.document),
                lambda barrier: patch.object(
                    self.raw, "_write_prepared_data", lambda *args: barrier(fail, *args)
                ),
            )
        self.assertTrue(any("injected late legacy atomic failure" in text for text in logs.output))
        print("\n".join(logs.output))
        self.assertFalse(Path(self.raw.path).exists())
        await asyncio.sleep(0.02)
        self.assertEqual([], self.diagnostics)

    async def test_ack_mutation_holds_both_locks_and_drains_true_atomic_write(self):
        from custom_components.uninus_device_monitor.operations_ha import (
            async_create_operations_engine,
        )

        await self.runtime.async_save_rule(rule(action=None), 0, owner_id=self.admin.id)
        await self.runtime.engine.async_evaluate({"sensor.framework_temperature": "36"}, 1000, 1000)
        source = self.runtime.engine.snapshot()
        operations = await async_create_operations_engine(self.hass, self.runtime.engine)
        raw = operations.store.store
        entered = asyncio.Event()
        release = threading.Event()
        original = raw._write_prepared_data

        def blocked(*args):
            self.loop.call_soon_threadsafe(entered.set)
            if not release.wait(10):
                raise AssertionError("Ack atomic barrier timed out")
            return original(*args)

        with patch.object(raw, "_write_prepared_data", blocked):
            caller = asyncio.create_task(
                operations.async_acknowledge(
                    source["alerts"][0]["id"], 0, "a" * 32, actor_user_id="b" * 32
                )
            )
            runtime_drain = store_drain = None
            try:
                await asyncio.wait_for(entered.wait(), 5)
                caller.cancel("ack cancellation")
                await asyncio.sleep(0.02)
                caller.cancel("ack repeated cancellation")
                runtime_drain = asyncio.create_task(self.runtime.async_drain())
                store_drain = asyncio.create_task(operations.store.async_drain())
                await asyncio.sleep(0.02)
                self.assertFalse(caller.done())
                self.assertTrue(self.runtime.engine.lock.locked())
                self.assertTrue(operations.lock.locked())
                self.assertFalse(runtime_drain.done())
                self.assertFalse(store_drain.done())
            finally:
                release.set()
                await asyncio.gather(
                    caller,
                    *([runtime_drain, store_drain] if runtime_drain else []),
                    return_exceptions=True,
                )
            self.assertTrue(caller.cancelled())
            self.assertFalse((await operations.async_snapshot())["available"])
            self.assertEqual(source, self.runtime.engine.snapshot())
            self.assertEqual(0, operations.document["revision"])
            self.assertEqual(1, json.loads(Path(raw.path).read_bytes())["data"]["revision"])

    async def test_drain_is_bounded_to_captured_operations_without_serializing_new_loads(self):
        entered = [asyncio.Event() for _ in range(3)]
        release = [threading.Event() for _ in range(3)]
        original = self.guarded._preflight
        lock = threading.Lock()
        count = 0

        def preflight():
            nonlocal count
            with lock:
                index = count
                count += 1
            self.loop.call_soon_threadsafe(entered[index].set)
            if not release[index].wait(10):
                raise AssertionError("Captured operations barrier timed out")
            return original()

        callers = []
        drain = None
        with patch.object(self.guarded, "_preflight", preflight):
            try:
                for index in range(2):
                    callers.append(asyncio.create_task(self.guarded.async_load()))
                    await asyncio.wait_for(entered[index].wait(), 5)
                drain = asyncio.create_task(self.guarded.async_drain())
                await asyncio.sleep(0.02)
                callers.append(asyncio.create_task(self.guarded.async_load()))
                await asyncio.wait_for(entered[2].wait(), 5)
                self.assertFalse(drain.done())
                release[0].set()
                await asyncio.wait_for(asyncio.shield(callers[0]), 5)
                self.assertFalse(drain.done(), "drain forgot second captured operation")
                release[1].set()
                await asyncio.wait_for(asyncio.shield(drain), 5)
                self.assertFalse(callers[2].done(), "drain waited for future operation")
                self.assertEqual(3, count, "unrelated calls were unexpectedly serialized")
            finally:
                for gate in release:
                    gate.set()
                await asyncio.gather(*callers, *([drain] if drain else []), return_exceptions=True)
        self.assertEqual([None, None, None], [caller.result() for caller in callers])
        await self.guarded.async_drain()

    async def test_empty_drain_does_no_io(self):
        with patch.object(
            self.hass,
            "async_add_executor_job",
            side_effect=AssertionError("empty drain performed I/O"),
        ):
            await self.guarded.async_drain()

    async def test_stop_during_blocked_diagnostics_rejects_before_native_entry(self):
        entered = asyncio.Event()
        release = threading.Event()
        original = self.guarded._diagnostics

        def blocked():
            self.loop.call_soon_threadsafe(entered.set)
            if not release.wait(10):
                raise AssertionError("Stop diagnostic barrier timed out")
            return original()

        with (
            patch.object(self.guarded, "_diagnostics", blocked),
            patch.object(self.raw, "async_save", wraps=self.raw.async_save) as save,
        ):
            caller = asyncio.create_task(self.guarded.async_save(self.runtime.engine.document))
            try:
                await asyncio.wait_for(entered.wait(), 5)
                self.assertFalse(self.hass.is_stopping)
                self.hass.set_state(CoreState.stopping)
                self.assertTrue(self.hass.is_stopping)
                release.set()
                with self.assertRaises(StorageError):
                    await caller
                self.assertEqual(0, save.call_count)
                self.assertIsNone(self.raw._data)
                self.assertIsNone(self.raw._unsub_final_write_listener)
                self.hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
                await self.hass.async_block_till_done()
                self.assertFalse(Path(self.raw.path).exists())
            finally:
                release.set()
                await asyncio.gather(caller, return_exceptions=True)
                self.hass.set_state(CoreState.not_running)

    async def test_native_write_already_entered_before_stop_is_drained_and_verified(self):
        original = self.raw._write_prepared_data

        def install(barrier):
            def blocked(*args):
                self.loop.call_soon_threadsafe(self.hass.set_state, CoreState.stopping)
                return barrier(original, *args)

            return patch.object(self.raw, "_write_prepared_data", blocked)

        try:
            await self._cancel_at_executor_boundary(
                lambda: self.guarded.async_save(self.runtime.engine.document), install
            )
            self.assertEqual(
                self.runtime.engine.document, json.loads(Path(self.raw.path).read_bytes())["data"]
            )
            self.assertIsNone(self.raw._data)
            self.assertIsNone(self.raw._unsub_final_write_listener)
        finally:
            self.hass.set_state(CoreState.not_running)

    async def test_setup_core_states_allow_native_atomic_saves(self):
        for state in (CoreState.not_running, CoreState.starting, CoreState.running):
            with self.subTest(state=state):
                self.hass.set_state(state)
                await self.guarded.async_save(self.runtime.engine.document)
                self.assertEqual(self.runtime.engine.document, await self.guarded.async_load())
        self.hass.set_state(CoreState.not_running)

    async def test_uncancelled_transaction_preserves_error_identity(self):
        error = StorageError("identity fixture")
        with patch.object(self.guarded, "_preflight", side_effect=error):
            with self.assertRaises(StorageError) as caught:
                await self.guarded.async_load()
            self.assertIs(error, caught.exception)
        with patch.object(self.raw, "async_save", side_effect=error):
            with self.assertRaises(StorageError) as caught:
                await self.guarded.async_save(self.runtime.engine.document)
            self.assertIs(error, caught.exception)
        await self.guarded.async_drain()

    async def test_cancelled_native_corruption_rename_preserves_exact_residue_before_return(self):
        path = Path(self.raw.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        corrupt = b"{isolated corrupt JSON"
        path.write_bytes(corrupt)
        submit = self.hass.async_add_executor_job

        def install(barrier):
            def add(function, *args):
                if function is os.rename and args[0] == self.raw.path:
                    return submit(barrier, function, *args)
                return submit(function, *args)

            return patch.object(self.hass, "async_add_executor_job", add)

        with self.assertLogs("homeassistant", level="ERROR") as logs:
            await self._cancel_at_executor_boundary(self.guarded.async_load, install)
        print("\n".join(logs.output))
        self.assertTrue(
            any("Could not parse JSON content" in message for message in logs.output),
            logs.output,
        )
        residue = list(path.parent.glob(path.name + ".corrupt.*"))
        # Core uses an ISO timestamp containing ':' for its rename target. On
        # Windows the real rename can fail, leaving original bytes in place.
        # Preserve either native outcome, never repair Core's pathname in a test.
        evidence = [path] if path.exists() else residue
        self.assertEqual(1, len(evidence))
        self.assertEqual(corrupt, evidence[0].read_bytes())
        if residue:
            self.assertTrue(
                any("Unrecoverable error decoding storage" in message for message in logs.output),
                logs.output,
            )

    async def test_successful_load_and_save_preserve_transaction_order(self):
        order = []
        preflight = self.guarded._preflight
        diagnostics = self.guarded._diagnostics
        verify = self.guarded._verify_saved
        raw_load = self.raw.async_load
        raw_save = self.raw.async_save

        def marked_preflight():
            order.append("preflight")
            return preflight()

        def marked_diagnostics():
            order.append("diagnostics")
            return diagnostics()

        def marked_verify(data):
            order.append("readback")
            return verify(data)

        async def marked_load():
            order.append("native-load")
            return await raw_load()

        async def marked_save(data):
            order.append("native-save")
            return await raw_save(data)

        with (
            patch.object(self.guarded, "_preflight", marked_preflight),
            patch.object(self.guarded, "_diagnostics", marked_diagnostics),
            patch.object(self.guarded, "_verify_saved", marked_verify),
            patch.object(self.raw, "async_load", marked_load),
            patch.object(self.raw, "async_save", marked_save),
        ):
            self.assertIsNone(await self.guarded.async_load())
            self.assertEqual(["preflight", "diagnostics", "native-load", "diagnostics"], order)
            order.clear()
            await self.guarded.async_save(self.runtime.engine.document)
            self.assertEqual(["diagnostics", "native-save", "readback", "diagnostics"], order)
            order.clear()
            self.assertEqual(self.runtime.engine.document, await self.guarded.async_load())
            self.assertEqual(["preflight", "diagnostics", "native-load", "diagnostics"], order)

    async def test_terminal_core_states_never_enter_raw_save_or_defer_identical_data(self):
        data = self.runtime.engine.document
        for state in (CoreState.stopping, CoreState.final_write, CoreState.stopped):
            for existing in (False, True):
                with self.subTest(state=state, existing=existing):
                    self.hass.set_state(CoreState.not_running)
                    key = f"lifecycle-{state.name}-{existing}"
                    raw = Store(self.hass, 1, key, minor_version=1, atomic_writes=True)
                    guarded = GuardedStore(self.hass, raw, expected_key=key)
                    if existing:
                        await guarded.async_save(data)
                    path = Path(raw.path)
                    before = path.read_bytes() if existing else None
                    self.hass.set_state(state)
                    # Prime Core's cached_property through its actual state API.
                    self.assertEqual(
                        state in (CoreState.stopping, CoreState.final_write), self.hass.is_stopping
                    )
                    try:
                        with patch.object(raw, "async_save", wraps=raw.async_save) as save:
                            with self.assertRaises(StorageError):
                                await guarded.async_save(data)
                            self.assertEqual(
                                0, save.call_count, "terminal save reached native staging"
                            )
                            self.assertIsNone(raw._data)
                            self.assertIsNone(raw._unsub_final_write_listener)
                            self.hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
                            await self.hass.async_block_till_done()
                            self.assertEqual(0, save.call_count)
                            self.assertEqual(before, path.read_bytes() if path.exists() else None)
                    finally:
                        self.hass.set_state(CoreState.not_running)

    async def test_drain_cancellation_waits_for_entered_native_save(self):
        entered = asyncio.Event()
        release = threading.Event()
        original = self.raw._write_prepared_data

        def blocked(*args):
            self.loop.call_soon_threadsafe(entered.set)
            if not release.wait(10):
                raise AssertionError("Drain atomic barrier timed out")
            return original(*args)

        with patch.object(self.raw, "_write_prepared_data", blocked):
            caller = asyncio.create_task(self.guarded.async_save(self.runtime.engine.document))
            drain = None
            try:
                await asyncio.wait_for(entered.wait(), 5)
                drain = asyncio.create_task(self.guarded.async_drain())
                await asyncio.sleep(0.02)
                drain.cancel("original drain cancellation")
                await asyncio.sleep(0.02)
                drain.cancel("repeated drain cancellation")
                await asyncio.sleep(0.02)
                self.assertFalse(drain.done(), "cancelled drain escaped entered native save")
                self.assertFalse(caller.done())
                self.assertFalse(Path(self.raw.path).exists())
            finally:
                release.set()
                await asyncio.gather(caller, *([drain] if drain else []), return_exceptions=True)
            self.assertIsNone(caller.result())
            self.assertTrue(drain.cancelled())
            with self.assertRaises(asyncio.CancelledError) as cancelled:
                drain.result()
            self.assertEqual(("original drain cancellation",), cancelled.exception.args)
            self.assertEqual(
                self.runtime.engine.document, json.loads(Path(self.raw.path).read_bytes())["data"]
            )

    async def test_cancelled_load_preflight_retains_source_lock_until_transaction_finishes(self):
        await self.runtime.async_save_rule(rule(), 0, owner_id=self.admin.id)
        entered = asyncio.Event()
        release = threading.Event()
        original = self.guarded._preflight
        completed = []

        def blocked():
            self.loop.call_soon_threadsafe(entered.set)
            if not release.wait(10):
                raise AssertionError("Preflight barrier timed out")
            result = original()
            completed.append(True)
            return result

        with patch.object(self.guarded, "_preflight", blocked):
            caller = asyncio.create_task(self.runtime.engine.async_load())
            drain = None
            try:
                await asyncio.wait_for(entered.wait(), 5)
                caller.cancel("load cancellation")
                await asyncio.sleep(0.02)
                caller.cancel("load repeated cancellation")
                drain = asyncio.create_task(self.runtime.async_drain())
                await asyncio.sleep(0.02)
                self.assertFalse(caller.done(), "load escaped entered preflight executor")
                self.assertTrue(self.runtime.engine.lock.locked())
                self.assertFalse(drain.done())
            finally:
                release.set()
                await asyncio.gather(caller, *([drain] if drain else []), return_exceptions=True)
            self.assertEqual([True], completed)
            self.assertTrue(caller.cancelled())
            # Legacy reload itself does not reset availability on cancellation;
            # GuardedStore preserves that engine contract (mutations quarantine).
            self.assertEqual([rule()], self.runtime.engine.snapshot()["rules"])

    async def _assert_rejected_registration_closes_transaction(self, error):
        import inspect

        captured = []
        before_tasks = asyncio.all_tasks()

        def reject(transaction, *, eager_start):
            captured.append(transaction)
            self.assertIs(eager_start, False)
            self.assertEqual(inspect.CORO_CREATED, inspect.getcoroutinestate(transaction))
            raise error

        with (
            patch.object(self.hass, "async_create_task", reject),
            patch.object(
                self.hass, "async_add_executor_job", wraps=self.hass.async_add_executor_job
            ) as executor,
            patch.object(self.raw, "async_load", wraps=self.raw.async_load) as load,
            patch.object(self.raw, "async_save", wraps=self.raw.async_save) as save,
        ):
            try:
                for operation in (
                    self.guarded.async_load,
                    lambda: self.guarded.async_save(self.runtime.engine.document),
                ):
                    with self.assertRaises(type(error)) as caught:
                        await operation()
                    self.assertIs(error, caught.exception)
                    await asyncio.sleep(0)
                    self.assertEqual(0, executor.call_count)
                    self.assertEqual(0, load.call_count)
                    self.assertEqual(0, save.call_count)
                    self.assertEqual(set(), self.guarded._operations)
                    self.assertEqual(before_tasks, asyncio.all_tasks(), "No fallback task")
                    self.assertEqual(inspect.CORO_CLOSED, inspect.getcoroutinestate(captured[-1]))
                self.assertEqual(2, len(captured))
            finally:
                # Keep genuine RED from leaking the rejected unstarted coroutine.
                for transaction in captured:
                    transaction.close()

    async def test_native_registration_runtime_error_closes_unstarted_transaction(self):
        await self._assert_rejected_registration_closes_transaction(
            RuntimeError("native registration rejected")
        )

    async def test_native_registration_type_error_closes_unstarted_transaction(self):
        await self._assert_rejected_registration_closes_transaction(
            TypeError("native registration rejected")
        )

    async def test_native_registration_cancellation_closes_unstarted_transaction(self):
        await self._assert_rejected_registration_closes_transaction(
            asyncio.CancelledError("native registration rejected")
        )
