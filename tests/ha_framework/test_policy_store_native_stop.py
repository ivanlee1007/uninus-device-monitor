"""Actual Core STOP Stage 2 lifetime regressions, using isolated native stores."""

import asyncio
import inspect
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers.storage import Store

from custom_components.uninus_device_monitor.alerting import AlertEngine, StorageError
from custom_components.uninus_device_monitor.operation_policy_engine import (
    OperationPolicyEngine,
    _empty,
    validate_document,
)
from custom_components.uninus_device_monitor.operation_policy_store_ha import (
    VerifiedPolicyStore,
    create_policy_store,
)


class PolicyNativeStopTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=os.environ["TMPDIR"])
        self.hass = HomeAssistant(self.directory.name)
        self.adapter = create_policy_store(self.hass, owner_is_current=lambda: True)
        self.raw = self.adapter.store
        self.path = Path(self.raw.path)
        self.alias = VerifiedPolicyStore(self.hass, self.raw, owner_is_current=lambda: True)
        source_store = Store(self.hass, 1, "uninus_device_monitor.alerting", atomic_writes=True)
        self.source = AlertEngine(source_store)
        await self.source.async_load()
        await source_store.async_save(self.source.document)
        self.source_path = Path(source_store.path)
        self.source_before = self.source_path.read_bytes()
        self.engine = OperationPolicyEngine(
            self.adapter, self.source, clock=lambda: 1001.0, device_exists=lambda _: True
        )
        await self.engine.async_load()
        await self.adapter.async_save(_empty())

    async def asyncTearDown(self):
        if self.hass.state is not CoreState.stopped:
            await self.hass.async_stop(force=True)
        await asyncio.to_thread(self.directory.cleanup)

    async def set_device(self):
        return await self.engine.async_set_suppression(
            "device", "d" * 32, 60, 0, "a" * 32, actor_user_id="b" * 32
        )

    async def exercise_stop_write(self, kind="write", *, cancel=False, queue_alias=False):
        """Hold real STOP Stage 2, never substitute state-only shutdown or SDK I/O."""
        loop = asyncio.get_running_loop()
        entered, stop_entered, stop_release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        release, settled = threading.Event(), threading.Event()
        native_write = self.raw._write_prepared_data
        native_hook = self.raw._async_write_data
        native_read = self.adapter._read_bytes
        native_executor = self.hass.async_add_executor_job
        before = self.path.read_bytes()
        reads, submissions, diagnostics, native_outcomes = [], [], [], []
        handler = loop.get_exception_handler()
        loop.set_exception_handler(lambda _, context: diagnostics.append(context))
        caller = stop = alias_caller = None
        denied_handle = self.path.open("rb") if kind == "denied" and os.name == "nt" else None
        read_count = diagnostic_count = 0

        def gate(function, *args):
            loop.call_soon_threadsafe(entered.set)
            try:
                if not release.wait(15):
                    raise TimeoutError("native executor gate was not released")
                return function(*args)
            finally:
                settled.set()

        def write(*args):
            if kind in ("write", "denied"):
                if kind == "denied" and os.name != "nt":
                    # A real non-replaceable directory, not a fabricated writer result.
                    self.path.rename(self.path.with_name("policy-before-denial"))
                    self.path.mkdir()
                return gate(native_write, *args)
            return native_write(*args)

        def read():
            nonlocal read_count
            read_count += 1
            if (kind == "load" and read_count == 1) or (kind == "readback" and read_count == 2):
                value = gate(native_read)
            else:
                value = native_read()
            reads.append(settled.is_set())
            return value

        def executor(target, *args):
            nonlocal diagnostic_count
            if target.__name__ == "<lambda>":
                diagnostic_count += 1
                if kind == "diagnostic" and diagnostic_count == 1:
                    original_target, original_args = target, args

                    def target():
                        return gate(original_target, *original_args)

                    args = ()
            future = native_executor(target, *args)
            submissions.append(
                (future, asyncio.current_task() in self.hass._tasks, self.hass.state)
            )
            return future

        async def prior_hook(envelope):
            try:
                await native_hook(envelope)
            except BaseException as err:
                native_outcomes.append(type(err).__name__)
                raise
            else:
                native_outcomes.append("completed")

        async def hold_stage2(event):
            stop_entered.set()
            await stop_release.wait()

        self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, hold_stage2)
        try:
            with (
                patch.object(self.raw, "_write_prepared_data", write),
                patch.object(self.raw, "_async_write_data", prior_hook),
                patch.object(self.adapter, "_read_bytes", read),
                patch.object(self.hass, "async_add_executor_job", executor),
            ):
                try:
                    operation = (
                        self.engine.async_load()
                        if kind in ("load", "diagnostic")
                        else self.set_device()
                    )
                    caller = self.hass.async_create_task(operation, eager_start=False)
                    await asyncio.wait_for(entered.wait(), 5)
                    self.assertIn(caller, self.hass._tasks)
                    self.assertTrue(self.raw._atomic_writes)
                    self.assertFalse(self.raw._private)
                    self.assertEqual((self.raw.version, self.raw.minor_version), (1, 1))
                    if queue_alias:
                        alias_caller = asyncio.create_task(self.alias.async_save(_empty()))
                        await asyncio.sleep(0)
                        self.assertFalse(alias_caller.done())
                    stop = asyncio.create_task(self.hass.async_stop(force=True))
                    await asyncio.wait_for(stop_entered.wait(), 5)
                    for _ in range(40):
                        await asyncio.sleep(0)
                    if cancel:
                        for _ in range(3):
                            caller.cancel()
                            await asyncio.sleep(0)
                    self.assertIs(self.hass.state, CoreState.stopping)
                    self.assertFalse(stop.done())
                    self.assertFalse(settled.is_set())
                    self.assertFalse(
                        caller.done(), "caller released before actual executor settlement"
                    )
                    self.assertTrue(
                        self.source.lock.locked(), "source lock released during native I/O"
                    )
                    self.assertTrue(
                        self.engine.lock.locked(), "policy lock released during native I/O"
                    )
                    self.assertIs(self.alias._lock, self.adapter._lock)
                    self.assertTrue(
                        self.alias._lock.locked(), "alias lock released during native I/O"
                    )
                    if kind in ("write", "denied"):
                        self.assertIsNot(self.raw.__dict__["_async_write_data"], prior_hook)
                    self.assertTrue(all(tracked for _, tracked, _ in submissions))
                    self.assertFalse(any(future.cancelled() for future, _, _ in submissions))
                    if alias_caller is not None:
                        self.assertFalse(alias_caller.done())
                finally:
                    release.set()
                    try:
                        if entered.is_set():
                            self.assertTrue(await asyncio.to_thread(settled.wait, 5))
                        if caller is not None:
                            result = (await asyncio.gather(caller, return_exceptions=True))[0]
                        if alias_caller is not None:
                            alias_result = (
                                await asyncio.gather(alias_caller, return_exceptions=True)
                            )[0]
                    finally:
                        stop_release.set()
                        if stop is not None:
                            await stop
                self.assertIs(self.raw.__dict__["_async_write_data"], prior_hook)
            if kind == "denied" and os.name != "nt":
                # Verify genuine replacement failure before restoring the moved fixture.
                self.assertTrue(self.path.is_dir())
                original = self.path.with_name("policy-before-denial")
                self.assertEqual(original.read_bytes(), before)
                self.path.rmdir()
                original.rename(self.path)
            # STOP may reject a receipt after committing: never publish usable success.
            if cancel:
                self.assertIsInstance(result, asyncio.CancelledError)
            elif kind in ("load", "diagnostic"):
                self.assertIsNone(result)
            else:
                self.assertIsInstance(result, StorageError)
            if alias_caller is not None:
                self.assertIsInstance(alias_result, StorageError)
            physical = validate_document(json.loads(self.path.read_bytes())["data"])
            if kind in ("write", "readback"):
                self.assertEqual(
                    reads, [False, True], "postcommit physical verification must finish"
                )
                self.assertEqual(physical["revision"], 1)
                self.assertEqual(native_outcomes, ["completed"])
            else:
                self.assertEqual(physical, _empty())
                if kind == "denied":
                    self.assertEqual(native_outcomes, ["WriteError"])
                    self.assertEqual(self.path.read_bytes(), before)
                else:
                    self.assertEqual(reads, [True])
                    self.assertEqual(native_outcomes, [])
            self.assertEqual(self.engine.available, kind in ("load", "diagnostic") and not cancel)
            self.assertEqual(self.engine.document, _empty())
            self.assertFalse(self.adapter._lock.locked())
            self.assertFalse(self.source.lock.locked())
            self.assertFalse(self.engine.lock.locked())
            self.assertEqual(self.source_path.read_bytes(), self.source_before)
            await asyncio.sleep(0)
            self.assertEqual(diagnostics, [])
            print(
                "native STOP settled:",
                kind,
                "cancel=",
                cancel,
                "alias=",
                queue_alias,
                "outcome=",
                type(result).__name__,
                "physical_revision=",
                physical["revision"],
                "executor_tracked_at_submission=",
                [tracked for _, tracked, _ in submissions],
            )
        finally:
            release.set()
            stop_release.set()
            if denied_handle is not None:
                denied_handle.close()
            loop.set_exception_handler(handler)

    async def test_actual_stop_keeps_atomic_write_and_observer_owned(self):
        await self.exercise_stop_write()

    async def test_actual_stop_keeps_first_diagnostic_executor_owned(self):
        await self.exercise_stop_write("diagnostic")

    async def test_actual_stop_keeps_load_descriptor_read_owned(self):
        await self.exercise_stop_write("load")

    async def test_actual_stop_keeps_postcommit_physical_readback_owned(self):
        await self.exercise_stop_write("readback")

    async def test_actual_stop_repeated_caller_cancel_drains_native_write(self):
        await self.exercise_stop_write(cancel=True)

    async def test_actual_stop_repeated_caller_cancel_drains_readback(self):
        await self.exercise_stop_write("readback", cancel=True)

    async def test_actual_stop_alias_cannot_replace_active_attempt_observer(self):
        await self.exercise_stop_write(queue_alias=True)

    async def test_actual_stop_drains_real_atomic_replace_denial(self):
        with self.assertLogs("homeassistant", level="ERROR") as logs:
            await self.exercise_stop_write("denied")
        self.assertIn("Error writing config", "\n".join(logs.output))
        if os.name == "nt":
            self.assertIn("WinError 5", "\n".join(logs.output))
        print("expected actual STOP atomic denial:\n" + "\n".join(logs.output))

    async def test_actual_stop_repeated_cancel_owns_late_native_failure(self):
        with self.assertLogs("homeassistant", level="ERROR") as logs:
            await self.exercise_stop_write("denied", cancel=True)
        self.assertIn("Error writing config", "\n".join(logs.output))
        print("expected cancelled late atomic denial:\n" + "\n".join(logs.output))

    async def test_actual_sdk_eager_first_executor_trap(self):
        native_executor = self.hass.async_add_executor_job
        records = []

        def executor(target, *args):
            future = native_executor(target, *args)
            records.append(
                (asyncio.current_task() in self.hass._tasks, future in self.hass._background_tasks)
            )
            return future

        async def first_io():
            await self.hass.async_add_executor_job(lambda: None)

        with patch.object(self.hass, "async_add_executor_job", executor):
            await self.hass.async_create_task(first_io())
            await self.hass.async_create_task(first_io(), eager_start=False)
        self.assertEqual(records, [(False, True), (True, False)])

    async def test_unavailable_public_task_api_does_not_fall_back_to_untracked_child(self):
        operation = self.adapter._load()
        before = self.path.read_bytes()
        with patch.object(self.hass, "async_create_task", None):
            with self.assertRaises(TypeError):
                await self.adapter._drain(operation)
        self.assertEqual(inspect.getcoroutinestate(operation), inspect.CORO_CLOSED)
        self.assertEqual(self.path.read_bytes(), before)

    async def test_public_registration_failure_closes_unstarted_io_without_fallback(self):
        operations = []
        before = self.path.read_bytes()

        def reject(operation, *, eager_start):
            operations.append(operation)
            self.assertFalse(eager_start)
            raise RuntimeError("native public registration refused")

        with patch.object(self.hass, "async_create_task", reject):
            with self.assertRaisesRegex(RuntimeError, "registration refused"):
                await self.adapter.async_save(_empty())
        self.assertEqual(len(operations), 1)
        try:
            self.assertEqual(inspect.getcoroutinestate(operations[0]), inspect.CORO_CLOSED)
            self.assertEqual(self.path.read_bytes(), before)
            self.assertFalse(self.adapter._lock.locked())
            self.assertNotIn("_async_write_data", self.raw.__dict__)
        finally:
            operations[0].close()
