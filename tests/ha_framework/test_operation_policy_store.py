"""Policy adapter probes on real isolated Core filesystem stores."""

import asyncio
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util.file import WriteError

from custom_components.uninus_device_monitor.alerting import StorageError
from custom_components.uninus_device_monitor.const import (
    POLICY_MAX_STORAGE_BYTES,
    POLICY_STORAGE_KEY,
)
from custom_components.uninus_device_monitor.operation_policy_engine import _empty
from custom_components.uninus_device_monitor.operation_policy_store_ha import (
    VerifiedPolicyStore,
    create_policy_store,
)


class PolicyStoreTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=os.environ["TMPDIR"])
        self.hass = HomeAssistant(self.directory.name)
        self.adapter = create_policy_store(self.hass, owner_is_current=lambda: True)
        self.path = Path(self.adapter.store.path)

    async def asyncTearDown(self):
        await self.hass.async_block_till_done()
        await self.hass.async_stop(force=True)
        await asyncio.to_thread(self.directory.cleanup)

    def write(self, data=None, **envelope):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        value = dict(
            version=1,
            minor_version=1,
            key=POLICY_STORAGE_KEY,
            data=_empty() if data is None else data,
        )
        value.update(envelope)
        self.path.write_text(json.dumps(value), encoding="utf-8")

    async def policy_engine(self):
        from custom_components.uninus_device_monitor.alerting import AlertEngine
        from custom_components.uninus_device_monitor.operation_policy_engine import (
            OperationPolicyEngine,
        )
        from custom_components.uninus_device_monitor.operations import OperationEngine

        source_store = Store(self.hass, 1, "uninus_device_monitor.alerting", atomic_writes=True)
        source = AlertEngine(source_store)
        await source.async_load()
        await source_store.async_save(source.document)
        ack_store = Store(self.hass, 1, "uninus_device_monitor.operations", atomic_writes=True)
        acknowledgements = OperationEngine(ack_store, source)
        await acknowledgements.async_load()
        await ack_store.async_save(acknowledgements.document)
        self.other_bytes = {
            Path(store.path): Path(store.path).read_bytes() for store in (source_store, ack_store)
        }
        self.now = 1001.0
        engine = OperationPolicyEngine(
            self.adapter, source, clock=lambda: self.now, device_exists=lambda _: True
        )
        await engine.async_load()
        return engine

    async def set_device(self, engine):
        return await engine.async_set_suppression(
            "device", "d" * 32, 60, 0, "a" * 32, actor_user_id="b" * 32
        )

    def assert_other_bytes_unchanged(self):
        for path, before in self.other_bytes.items():
            self.assertEqual(path.read_bytes(), before)

    async def test_identical_existing_document_swallowed_write_error_is_not_success(self):
        await self.adapter.async_save(_empty())
        before = self.path.read_bytes()
        with patch(
            "homeassistant.helpers.storage.write_utf8_file_atomic",
            side_effect=WriteError("identical-document native writer fault"),
        ) as writer:
            with self.assertLogs("homeassistant.helpers.storage", level="ERROR"):
                with self.assertRaises(StorageError):
                    await self.adapter.async_save(_empty())
        writer.assert_called_once()
        self.assertEqual(self.path.read_bytes(), before)

    async def test_identical_serialization_failures_both_modes_and_direct_store(self):
        from homeassistant.helpers import storage

        for direct in (False, True):
            for in_loop in (False, True):
                with self.subTest(direct=direct, serialize_in_event_loop=in_loop):
                    adapter = (
                        VerifiedPolicyStore(
                            self.hass,
                            Store(
                                self.hass,
                                1,
                                POLICY_STORAGE_KEY,
                                minor_version=1,
                                atomic_writes=True,
                                serialize_in_event_loop=in_loop,
                            ),
                            owner_is_current=lambda: True,
                        )
                        if direct
                        else self.adapter
                    )
                    adapter.store._serialize_in_event_loop = in_loop
                    await adapter.async_save(_empty())
                    before = self.path.read_bytes()
                    with patch.object(
                        storage.json_helper,
                        "prepare_save_json",
                        side_effect=storage.json_util.SerializationError("secret serializer fault"),
                    ) as serializer:
                        with self.assertLogs("homeassistant.helpers.storage", level="ERROR"):
                            with self.assertRaises(StorageError) as error:
                                await adapter.async_save(_empty())
                    serializer.assert_called_once()
                    self.assertNotIn("secret", str(error.exception))
                    self.assertEqual(self.path.read_bytes(), before)
                    self.assertNotIn("_async_write_data", adapter.store.__dict__)
                    await adapter.async_save(_empty())
                    self.assertEqual(await adapter.async_load(), _empty())

    async def test_identical_real_native_replace_denial_is_not_success(self):
        import atomicwrites
        from homeassistant.helpers import storage

        await self.adapter.async_save(_empty())
        before = self.path.read_bytes()
        blocker = self.path.with_name("identical-replacement-blocker")
        blocker.mkdir()
        native_replace = atomicwrites.replace_atomic

        def deny_replace(source, target):
            self.assertEqual(Path(target), self.path)
            return native_replace(source, str(blocker))

        failure = (
            self.path.open("rb")
            if os.name == "nt"
            else patch.object(atomicwrites, "replace_atomic", deny_replace)
        )
        with failure:
            with patch.object(
                storage, "write_utf8_file_atomic", wraps=storage.write_utf8_file_atomic
            ) as writer:
                with self.assertLogs("homeassistant", level="ERROR") as logs:
                    with self.assertRaises(StorageError):
                        await self.adapter.async_save(_empty())
        writer.assert_called_once()
        if os.name == "nt":
            self.assertIn("WinError 5", "\n".join(logs.output))
        print("expected identical native replacement failure:\n" + "\n".join(logs.output))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertNotIn("_async_write_data", self.adapter.store.__dict__)
        await self.adapter.async_save(_empty())

    async def test_identical_success_failure_success_calls_native_every_time(self):
        from homeassistant.helpers import storage

        with patch.object(
            storage, "write_utf8_file_atomic", wraps=storage.write_utf8_file_atomic
        ) as writer:
            await self.adapter.async_save(_empty())
            await self.adapter.async_save(_empty())
            before = self.path.read_bytes()
            writer.side_effect = WriteError("secret atomic fault")
            with self.assertLogs("homeassistant.helpers.storage", level="ERROR"):
                with self.assertRaises(StorageError) as error:
                    await self.adapter.async_save(_empty())
            self.assertNotIn("secret", str(error.exception))
            self.assertEqual(self.path.read_bytes(), before)
            writer.side_effect = None
            await self.adapter.async_save(_empty())
            self.assertEqual(writer.call_count, 4)
        self.assertNotIn("_async_write_data", self.adapter.store.__dict__)

    async def test_identical_read_only_or_consumed_no_write_never_succeeds(self):
        await self.adapter.async_save(_empty())
        before = self.path.read_bytes()
        native_save = self.adapter.store.async_save

        async def consume_without_write(data):
            # Exercise Core's consumed-data early return, not a fake successful writer.
            self.adapter.store._data = None
            await self.adapter.store._async_handle_write_data()

        with patch.object(self.adapter.store, "_read_only", True):
            with self.assertRaises(StorageError):
                await self.adapter.async_save(_empty())
        with patch.object(self.adapter.store, "async_save", consume_without_write):
            with self.assertRaises(StorageError):
                await self.adapter.async_save(_empty())
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.adapter.store.async_save, native_save)
        self.assertNotIn("_async_write_data", self.adapter.store.__dict__)
        await self.adapter.async_save(_empty())

    async def test_unrelated_native_failure_does_not_contaminate_attempt(self):
        import logging

        from homeassistant.helpers import storage

        other = Store(self.hass, 1, "unrelated-correction-probe", atomic_writes=True)
        native_save = self.adapter.store.async_save
        original_hook = self.adapter.store._async_write_data
        calls = []

        async def existing_hook(envelope):
            calls.append(envelope["key"])
            await original_hook(envelope)

        async def save_with_unrelated_error(data):
            with patch.object(storage, "write_utf8_file_atomic", side_effect=WriteError("other")):
                await other.async_save({"unrelated": True})
            logging.getLogger("homeassistant.helpers.storage").error("unrelated external error")
            await native_save(data)

        with patch.object(self.adapter.store, "_async_write_data", existing_hook):
            with patch.object(self.adapter.store, "async_save", save_with_unrelated_error):
                with self.assertLogs("homeassistant.helpers.storage", level="ERROR"):
                    await self.adapter.async_save(_empty())
            self.assertIs(self.adapter.store.__dict__["_async_write_data"], existing_hook)
        self.assertEqual(calls, [POLICY_STORAGE_KEY])
        self.assertFalse(Path(other.path).exists())
        self.assertEqual(await self.adapter.async_load(), _empty())

    async def test_other_task_native_write_cannot_supply_missing_attempt_receipt(self):
        await self.adapter.async_save(_empty())
        native_save = self.adapter.store.async_save

        async def dispatch_in_unowned_task(data):
            await asyncio.create_task(native_save(data))

        with patch.object(self.adapter.store, "async_save", dispatch_in_unowned_task):
            with self.assertRaises(StorageError):
                await self.adapter.async_save(_empty())
        self.assertEqual(await self.adapter.async_load(), _empty())
        self.assertNotIn("_async_write_data", self.adapter.store.__dict__)
        await self.adapter.async_save(_empty())

    async def test_alias_adapters_serialize_native_observers_and_restore_instance(self):
        from homeassistant.helpers import storage

        alias = VerifiedPolicyStore(self.hass, self.adapter.store, owner_is_current=lambda: True)
        entered, release = threading.Event(), threading.Event()
        native = storage.write_utf8_file_atomic
        writes = 0

        def pause_first(*args, **kwargs):
            nonlocal writes
            writes += 1
            if writes == 1:
                entered.set()
                if not release.wait(10):
                    raise TimeoutError("alias native gate")
            return native(*args, **kwargs)

        first = second = None
        with patch.object(storage, "write_utf8_file_atomic", pause_first):
            try:
                first = asyncio.create_task(self.adapter.async_save(_empty()))
                for _ in range(200):
                    if entered.is_set() or first.done():
                        break
                    await asyncio.sleep(0.01)
                self.assertTrue(entered.is_set())
                second = asyncio.create_task(alias.async_save(_empty()))
                await asyncio.sleep(0.05)
                self.assertFalse(second.done())
            finally:
                release.set()
                results = await asyncio.gather(
                    *(task for task in (first, second) if task is not None),
                    return_exceptions=True,
                )
        self.assertEqual(results, [None, None])
        self.assertEqual(writes, 2)
        self.assertNotIn("_async_write_data", self.adapter.store.__dict__)

    async def test_cancel_identical_failed_write_drains_then_restores_observer(self):
        await self.adapter.async_save(_empty())
        before = self.path.read_bytes()
        entered, release = threading.Event(), threading.Event()
        loop = asyncio.get_running_loop()
        diagnostics = []
        previous = loop.get_exception_handler()
        loop.set_exception_handler(lambda _, context: diagnostics.append(context))
        self.addCleanup(loop.set_exception_handler, previous)

        def late_failure(*args, **kwargs):
            entered.set()
            if not release.wait(10):
                raise TimeoutError("identical cancellation gate")
            raise WriteError("expected identical late writer fault")

        task = None
        with patch("homeassistant.helpers.storage.write_utf8_file_atomic", late_failure):
            with self.assertLogs("homeassistant.helpers.storage", level="ERROR"):
                try:
                    task = asyncio.create_task(self.adapter.async_save(_empty()))
                    for _ in range(200):
                        if entered.is_set() or task.done():
                            break
                        await asyncio.sleep(0.01)
                    self.assertTrue(entered.is_set())
                    for _ in range(3):
                        task.cancel()
                        await asyncio.sleep(0.01)
                    self.assertFalse(task.done())
                    self.assertTrue(self.adapter._lock.locked())
                finally:
                    release.set()
                    if task is not None:
                        await asyncio.gather(task, return_exceptions=True)
        self.assertTrue(task.cancelled())
        self.assertFalse(self.adapter._lock.locked())
        self.assertNotIn("_async_write_data", self.adapter.store.__dict__)
        self.assertEqual(self.path.read_bytes(), before)
        await self.adapter.async_save(_empty())
        await asyncio.sleep(0.02)
        self.assertEqual(diagnostics, [])

    async def test_max_legal_metadata_fits_native_encoding_and_eight_mib_bound(self):
        from custom_components.uninus_device_monitor.operation_policy import create_policy
        from custom_components.uninus_device_monitor.operation_policy_engine import (
            validate_document,
        )
        from custom_components.uninus_device_monitor.operations import MAX_REVISION

        document = _empty()
        now = "2000-01-01T00:00:00.999999+00:00"
        document.update(revision=MAX_REVISION, clock_floor=now)
        serial = 0
        for scope, cap in (("incident", 500), ("device", 500), ("rule", 100)):
            for index in range(cap):
                serial += 1
                target = f"{index:064x}" if scope == "rule" else f"{index:032x}"
                policy = create_policy(
                    scope=scope,
                    target_id=target,
                    actor_user_id="b" * 32,
                    request_id=f"{serial:032x}",
                    created_at=now,
                    duration_seconds=604800,
                )
                document["policies"][scope + ":" + target] = policy
        reason = "\U0010ffff" * 240
        for index in range(500):
            target, request = f"{index:032x}", f"{index + 2000:032x}"
            document["closures"][target] = dict(
                actor_user_id="b" * 32, request_id=request, closed_at=now, reason=reason
            )
            revision = MAX_REVISION - 499 + index
            document["audit"].append(
                dict(
                    actor_kind="human",
                    actor_user_id="b" * 32,
                    request_id=request,
                    action="close_alert",
                    target=dict(scope="incident", target_id=target),
                    parameters=dict(confirm_condition_active=True, reason=reason),
                    expected_revision=revision - 1,
                    revision=revision,
                    occurred_at=now,
                    outcome="closed",
                )
            )
        self.assertEqual(validate_document(document), document)
        await self.adapter.async_save(document)
        physical = self.path.stat().st_size
        self.assertLess(physical, POLICY_MAX_STORAGE_BYTES)
        self.assertEqual(await self.adapter.async_load(), document)
        self.assertEqual(len(document["policies"]), 1100)
        self.assertEqual(len(document["closures"]), 500)
        self.assertEqual(len(document["audit"]), 500)
        print(f"max legal native bytes={physical}; bound={POLICY_MAX_STORAGE_BYTES}")

    async def test_replaced_path_at_open_still_uses_one_bounded_binary_descriptor(self):
        self.write()
        valid = self.path.read_bytes()
        replacement = self.path.with_name("replacement")
        replacement.write_bytes(valid + b" " * POLICY_MAX_STORAGE_BYTES)
        original_open = Path.open
        reads = []
        path = self.path

        class Probe:
            def __init__(self, descriptor):
                self.descriptor = descriptor

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.descriptor.close()

            def read(self, size=-1):
                reads.append(size)
                return self.descriptor.read(size)

        def replace_before_open(current, *args, **kwargs):
            if current == path and args == ("rb",):
                os.replace(replacement, path)
                return Probe(original_open(current, *args, **kwargs))
            return original_open(current, *args, **kwargs)

        with (
            patch.object(Path, "open", replace_before_open),
            patch.object(
                self.adapter.store, "async_load", side_effect=AssertionError("raw reload forbidden")
            ),
        ):
            with self.assertRaises(StorageError):
                await self.adapter.async_load()
        self.assertEqual(reads, [POLICY_MAX_STORAGE_BYTES + 1])
        # Exact descriptor limit remains accepted when it contains one valid JSON value.
        self.path.write_bytes(valid + b" " * (POLICY_MAX_STORAGE_BYTES - len(valid)))
        self.assertEqual(await self.adapter.async_load(), _empty())

    async def test_factory_selects_real_atomic_writer_on_normal_success(self):
        from homeassistant.helpers import storage

        with (
            patch.object(
                storage, "write_utf8_file_atomic", wraps=storage.write_utf8_file_atomic
            ) as atomic,
            patch.object(
                storage,
                "write_utf8_file",
                side_effect=AssertionError("non-atomic writer forbidden"),
            ),
        ):
            await self.adapter.async_save(_empty())
        atomic.assert_called_once()
        self.assertEqual(atomic.call_args.args[0], str(self.path))
        self.assertEqual(self.adapter.store.version, 1)
        self.assertEqual(self.adapter.store.minor_version, 1)
        self.assertTrue(self.adapter.store._atomic_writes)
        self.assertFalse(self.adapter.store._private)
        self.assertEqual(json.loads(self.path.read_bytes())["data"], _empty())

    async def test_actual_core_stop_events_never_queue_a_policy_final_write(self):
        from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE, EVENT_HOMEASSISTANT_STOP

        outcomes = []
        raw = AsyncMock(wraps=self.adapter.store.async_save)

        async def attempt(event):
            try:
                await self.adapter.async_save(_empty())
            except StorageError:
                outcomes.append((event.event_type, self.hass.state))

        for event in (EVENT_HOMEASSISTANT_STOP, EVENT_HOMEASSISTANT_FINAL_WRITE):
            self.hass.bus.async_listen(event, attempt)
        with patch.object(self.adapter.store, "async_save", raw):
            await self.hass.async_stop(force=True)
            with self.assertRaises(StorageError):
                await self.adapter.async_save(_empty())
        self.assertEqual(
            [state for _, state in outcomes], [CoreState.stopping, CoreState.final_write]
        )
        self.assertEqual(self.hass.state, CoreState.stopped)
        raw.assert_not_called()
        self.assertIsNone(self.adapter.store._unsub_final_write_listener)
        self.assertFalse(self.path.exists())

    async def test_stopping_during_executor_preflight_still_has_zero_raw_calls(self):
        self.write()
        read = self.adapter._read_bytes
        stopped = threading.Event()

        def apply_stop():
            self.hass.set_state(CoreState.stopping)
            stopped.set()

        def stop_during_read():
            result = read()
            # Queuing STOP alone does not order it before a completed executor Future.
            self.hass.loop.call_soon_threadsafe(apply_stop)
            self.assertTrue(stopped.wait(5), "Core STOP was not applied before preflight returned")
            return result

        raw = AsyncMock(wraps=self.adapter.store.async_save)
        original = self.hass.state
        try:
            with (
                patch.object(self.adapter, "_read_bytes", stop_during_read),
                patch.object(self.adapter.store, "async_save", raw),
            ):
                with self.assertRaises(StorageError):
                    await self.adapter.async_save(_empty())
            raw.assert_not_called()
            self.assertIsNone(self.adapter.store._unsub_final_write_listener)
        finally:
            self.hass.set_state(original)

    async def test_owner_loss_after_commit_preserves_bytes_without_publication(self):
        engine = await self.policy_engine()
        native = self.adapter.store.async_save

        async def commit_then_replace_owner(data):
            await native(data)
            self.adapter.owner_is_current = lambda: False

        with patch.object(self.adapter.store, "async_save", commit_then_replace_owner):
            with self.assertRaises(StorageError):
                await self.set_device(engine)
        self.assertEqual(json.loads(self.path.read_bytes())["data"]["revision"], 1)
        self.assertFalse(engine.available)
        self.assertEqual(engine.document, _empty())
        self.assert_other_bytes_unchanged()

    async def test_cancel_entered_load_drains_and_holds_source_policy_adapter_locks(self):
        engine = await self.policy_engine()
        self.write()
        entered, release = threading.Event(), threading.Event()
        read = self.adapter._read_bytes

        def paused_read():
            entered.set()
            if not release.wait(10):
                raise TimeoutError("read gate not released")
            return read()

        task = None
        with patch.object(self.adapter, "_read_bytes", paused_read):
            try:
                task = asyncio.create_task(engine.async_load())
                for _ in range(200):
                    if entered.is_set() or task.done():
                        break
                    await asyncio.sleep(0.01)
                self.assertTrue(entered.is_set())
                for _ in range(3):
                    task.cancel()
                    await asyncio.sleep(0.02)
                self.assertFalse(task.done())
                self.assertTrue(engine.lock.locked())
                self.assertTrue(engine.source.lock.locked())
                self.assertTrue(self.adapter._lock.locked())
            finally:
                release.set()
                if task is not None:
                    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 5)
        self.assertTrue(task.cancelled())
        self.assertFalse(engine.available)
        self.assertFalse(self.adapter._lock.locked())
        await engine.async_load()
        self.assertTrue(engine.available)
        self.assert_other_bytes_unchanged()

    async def test_cancel_consumes_late_native_failure_after_draining(self):
        loop = asyncio.get_running_loop()
        contexts = []
        previous = loop.get_exception_handler()
        loop.set_exception_handler(lambda _, context: contexts.append(context))
        self.addCleanup(loop.set_exception_handler, previous)
        engine = await self.policy_engine()
        entered, release = threading.Event(), threading.Event()

        def late_failure(*args, **kwargs):
            entered.set()
            if not release.wait(10):
                raise TimeoutError("late fault gate not released")
            raise WriteError("injected late atomic fault")

        task = None
        with patch("homeassistant.helpers.storage.write_utf8_file_atomic", late_failure):
            with self.assertLogs("homeassistant.helpers.storage", level="ERROR") as logs:
                try:
                    task = asyncio.create_task(self.set_device(engine))
                    for _ in range(200):
                        if entered.is_set() or task.done():
                            break
                        await asyncio.sleep(0.01)
                    self.assertTrue(entered.is_set())
                    for _ in range(3):
                        task.cancel()
                        await asyncio.sleep(0.02)
                    self.assertFalse(task.done())
                    self.assertTrue(engine.source.lock.locked())
                finally:
                    release.set()
                    if task is not None:
                        await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 5)
        self.assertTrue(task.cancelled())
        self.assertIn("injected late atomic fault", "\n".join(logs.output))
        await asyncio.sleep(0.02)
        self.assertEqual(
            contexts, [], "late child failures must be consumed without orphan diagnostics"
        )
        self.assertFalse(self.path.exists())
        self.assertFalse(engine.available)
        self.assertFalse(engine.lock.locked())
        self.assert_other_bytes_unchanged()

    async def test_unknown_readback_requires_reload_then_replays_receipt_without_extension(self):
        engine = await self.policy_engine()
        self.write()
        read = self.adapter._read_bytes
        reads = 0

        def fail_only_verification_read():
            nonlocal reads
            reads += 1
            if reads == 2:
                raise PermissionError("injected postcommit readback fault")
            return read()

        raw = AsyncMock(wraps=self.adapter.store.async_save)
        with patch.object(self.adapter.store, "async_save", raw):
            with patch.object(self.adapter, "_read_bytes", fail_only_verification_read):
                with self.assertRaises(StorageError):
                    await self.set_device(engine)
            committed = self.path.read_bytes()
            durable = json.loads(committed)["data"]
            self.assertEqual(durable["revision"], 1)
            self.assertFalse(engine.available)
            self.assertEqual(engine.document, _empty())
            with self.assertRaises(StorageError):
                await self.set_device(engine)
            self.assertEqual(raw.await_count, 1)
            self.now = 1005
            await engine.async_load()
            result = await self.set_device(engine)
            self.assertTrue(result["replayed"])
            self.assertEqual(result["operation"], durable["audit"][0])
            self.assertEqual(
                result["snapshot"]["policies"][0]["expires_at"], "1970-01-01T00:17:41+00:00"
            )
            self.assertEqual(raw.await_count, 1)
            self.assertEqual(self.path.read_bytes(), committed)
        self.assert_other_bytes_unchanged()

    async def test_readback_compares_independent_candidate_not_native_argument(self):
        engine = await self.policy_engine()
        native = self.adapter.store.async_save

        async def mutate_then_commit(data):
            data.clear()
            data.update(_empty())
            await native(data)

        with patch.object(self.adapter.store, "async_save", mutate_then_commit):
            with self.assertRaises(StorageError):
                await self.set_device(engine)
        self.assertFalse(engine.available)
        self.assertEqual(engine.document, _empty())
        self.assert_other_bytes_unchanged()

    async def test_stop_after_disk_commit_never_advertises_healthy_publisher(self):
        engine = await self.policy_engine()
        native = self.adapter.store.async_save

        async def commit_then_stop(data):
            await native(data)
            self.hass.set_state(CoreState.stopping)

        original = self.hass.state
        try:
            with patch.object(self.adapter.store, "async_save", commit_then_stop):
                with self.assertRaises(StorageError):
                    await self.set_device(engine)
        finally:
            self.hass.set_state(original)
        self.assertEqual(json.loads(self.path.read_bytes())["data"]["revision"], 1)
        self.assertFalse(engine.available)
        self.assertEqual(engine.document, _empty())
        self.assert_other_bytes_unchanged()

    async def test_repeated_cancel_drains_entered_atomic_executor_and_holds_all_locks(self):
        engine = await self.policy_engine()
        entered, release = threading.Event(), threading.Event()
        from homeassistant.helpers import storage

        real_atomic = storage.write_utf8_file_atomic

        def paused_atomic(*args, **kwargs):
            entered.set()
            if not release.wait(10):
                raise TimeoutError("test executor gate not released")
            return real_atomic(*args, **kwargs)

        task = reader = None
        with patch.object(storage, "write_utf8_file_atomic", paused_atomic):
            try:
                task = asyncio.create_task(self.set_device(engine))
                for _ in range(200):
                    if entered.is_set() or task.done():
                        break
                    await asyncio.sleep(0.01)
                self.assertTrue(entered.is_set(), "must cancel after actual writer entry")
                for _ in range(3):
                    task.cancel()
                    await asyncio.sleep(0.02)
                self.assertFalse(task.done(), "cancel must drain physical executor")
                self.assertTrue(engine.source.lock.locked())
                self.assertTrue(engine.lock.locked())
                reader = asyncio.create_task(self.adapter.async_load())
                await asyncio.sleep(0.03)
                self.assertFalse(reader.done(), "adapter must serialize against in-flight save")
            finally:
                release.set()
                if task is not None:
                    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 5)
                if reader is not None:
                    await asyncio.wait_for(asyncio.gather(reader, return_exceptions=True), 5)
        self.assertTrue(task.cancelled())
        self.assertFalse(engine.available)
        self.assertFalse(engine.lock.locked())
        self.assertFalse(engine.source.lock.locked())
        self.assertEqual(json.loads(self.path.read_bytes())["data"]["revision"], 1)
        self.assert_other_bytes_unchanged()

    async def test_native_atomic_replacement_failure_prevents_policy_publication(self):
        engine = await self.policy_engine()
        self.write()
        before = self.path.read_bytes()
        # Windows denies replacement of this open native file (no mocked writer).
        # POSIX permits that replacement: inject a real filesystem failure by
        # redirecting only the final native replace to an existing directory.
        import atomicwrites
        from homeassistant.helpers import storage

        replacement = atomicwrites.replace_atomic
        blocker = self.path.with_name("replacement-blocker")
        blocker.mkdir()

        def replace_with_directory(source, target):
            self.assertEqual(Path(target), self.path)
            return replacement(source, str(blocker))

        failure = (
            self.path.open("rb")
            if os.name == "nt"
            else patch.object(atomicwrites, "replace_atomic", replace_with_directory)
        )
        with failure:
            with patch.object(
                storage, "write_utf8_file_atomic", wraps=storage.write_utf8_file_atomic
            ) as atomic:
                with self.assertLogs("homeassistant", level="ERROR") as logs:
                    with self.assertRaises(StorageError):
                        await self.set_device(engine)
        atomic.assert_called_once()
        self.assertIn("Error writing config", "\n".join(logs.output))
        print("expected native atomic replacement failure:\n" + "\n".join(logs.output))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(engine.document, _empty())
        self.assertFalse(engine.available)
        self.assert_other_bytes_unchanged()

    async def test_wrong_injected_path_or_key_never_touches_other_ledgers(self):
        self.write()
        for wrong_key in ("uninus_device_monitor.alerting", "uninus_device_monitor.operations"):
            other = Store(self.hass, 1, wrong_key, atomic_writes=True)
            await other.async_save({"sentinel": wrong_key})
            target = Path(other.path)
            # Misplaced policy-shaped bytes must never authorize a foreign path.
            target.write_bytes(self.path.read_bytes())
            before = target.read_bytes()
            for mode in ("key", "path"):
                with self.subTest(key=wrong_key, mode=mode):
                    store = (
                        other
                        if mode == "key"
                        else Store(self.hass, 1, POLICY_STORAGE_KEY, atomic_writes=True)
                    )
                    if mode == "path":
                        store.path = str(target)
                    raw = AsyncMock(wraps=store.async_save)
                    with patch.object(store, "async_save", raw):
                        with self.assertRaises(StorageError):
                            adapter = VerifiedPolicyStore(
                                self.hass, store, owner_is_current=lambda: True
                            )
                            await adapter.async_save(_empty())
                    raw.assert_not_called()
                    self.assertEqual(target.read_bytes(), before)

    async def test_owner_loss_during_preflight_rejects_before_native_save(self):
        self.write()
        original = self.adapter._read_bytes

        def lose_owner():
            raw = original()
            self.adapter.owner_is_current = lambda: False
            return raw

        raw_save = AsyncMock(wraps=self.adapter.store.async_save)
        with (
            patch.object(self.adapter, "_read_bytes", lose_owner),
            patch.object(self.adapter.store, "async_save", raw_save),
        ):
            with self.assertRaises(StorageError):
                await self.adapter.async_save(_empty())
        raw_save.assert_not_called()
        self.assertIsNone(self.adapter.store._unsub_final_write_listener)

    async def test_cancel_entered_postcommit_readback_does_not_release_caller_locks(self):
        engine = await self.policy_engine()
        self.write()
        entered, release = threading.Event(), threading.Event()
        read = self.adapter._read_bytes
        reads = 0

        def paused_verification():
            nonlocal reads
            reads += 1
            if reads == 2:
                entered.set()
                if not release.wait(10):
                    raise TimeoutError("verification gate not released")
            return read()

        task = None
        with patch.object(self.adapter, "_read_bytes", paused_verification):
            try:
                task = asyncio.create_task(self.set_device(engine))
                for _ in range(200):
                    if entered.is_set() or task.done():
                        break
                    await asyncio.sleep(0.01)
                self.assertTrue(entered.is_set())
                self.assertEqual(json.loads(self.path.read_bytes())["data"]["revision"], 1)
                for _ in range(3):
                    task.cancel()
                    await asyncio.sleep(0.02)
                self.assertFalse(task.done())
                self.assertTrue(engine.lock.locked())
                self.assertTrue(engine.source.lock.locked())
                self.assertTrue(self.adapter._lock.locked())
            finally:
                release.set()
                if task is not None:
                    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 5)
        self.assertTrue(task.cancelled())
        self.assertFalse(engine.available)
        self.assertEqual(engine.document, _empty())
        committed = self.path.read_bytes()
        await engine.async_load()
        self.assertTrue((await self.set_device(engine))["replayed"])
        self.assertEqual(self.path.read_bytes(), committed)
        self.assert_other_bytes_unchanged()

    async def test_save_preflight_rejects_residue_and_invalid_envelopes_without_writes(self):
        self.write()
        valid = self.path.read_bytes()
        residue = self.path.with_name(self.path.name + ".corrupt.saved")
        cases = [
            b"",
            b"null",
            b"{}",
            b"{",
            b"\xff",
            valid.replace(b'"version": 1', b'"version": true'),
            valid.replace(b'"revision": 0', b'"revision": true'),
            valid + b" " * POLICY_MAX_STORAGE_BYTES,
        ]
        raw_save = AsyncMock(wraps=self.adapter.store.async_save)
        with patch.object(self.adapter.store, "async_save", raw_save):
            for raw in cases:
                with self.subTest(raw=raw[:80]):
                    self.path.write_bytes(raw)
                    with self.assertRaises(StorageError):
                        await self.adapter.async_save(_empty())
                    self.assertEqual(self.path.read_bytes(), raw)
            self.path.unlink()
            residue.write_bytes(b"evidence")
            with self.assertRaises(StorageError):
                await self.adapter.async_save(_empty())
        raw_save.assert_not_called()
        self.assertFalse(self.path.exists())
        self.assertEqual(residue.read_bytes(), b"evidence")
        self.assertIsNone(self.adapter.store._unsub_final_write_listener)

    async def test_input_is_validated_before_any_executor_or_native_io(self):
        with patch.object(
            self.hass, "async_add_executor_job", wraps=self.hass.async_add_executor_job
        ) as executor:
            with self.assertRaises(ValueError):
                await self.adapter.async_save(dict(_empty(), revision=True))
        executor.assert_not_called()
        self.assertFalse(self.path.exists())

    async def test_already_stopped_save_performs_no_executor_io(self):
        original = self.hass.state
        try:
            self.hass.set_state(CoreState.stopping)
            with patch.object(
                self.hass, "async_add_executor_job", wraps=self.hass.async_add_executor_job
            ) as executor:
                with self.assertRaises(StorageError):
                    await self.adapter.async_save(_empty())
            executor.assert_not_called()
        finally:
            self.hass.set_state(original)

    async def test_stop_states_reject_without_native_or_final_write(self):
        original = self.hass.state
        try:
            for state in (CoreState.stopping, CoreState.final_write, CoreState.stopped):
                with self.subTest(state=state):
                    self.hass.set_state(state)
                    raw = AsyncMock(wraps=self.adapter.store.async_save)
                    with patch.object(self.adapter.store, "async_save", raw):
                        with self.assertRaises(StorageError):
                            await self.adapter.async_save(_empty())
                    raw.assert_not_called()
                    self.assertIsNone(self.adapter.store._unsub_final_write_listener)
                    self.assertIsNone(self.adapter.store._data)
                    self.assertFalse(self.path.exists())
        finally:
            self.hass.set_state(original)

    async def test_async_owner_is_rejected_without_creating_unawaited_coroutines(self):
        import gc
        import warnings

        async def owner():
            return True

        self.adapter.owner_is_current = owner
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            with self.assertRaises(StorageError):
                await self.adapter.async_save(_empty())
            gc.collect()
        self.assertEqual([w for w in caught if issubclass(w.category, RuntimeWarning)], [])
        self.assertFalse(self.path.exists())

    async def test_only_literal_current_owner_can_save(self):
        def broken():
            raise RuntimeError("lost owner")

        for callback in (lambda: False, lambda: 1, lambda: None, broken):
            with self.subTest(callback=callback):
                self.adapter.owner_is_current = callback
                raw = AsyncMock(wraps=self.adapter.store.async_save)
                with patch.object(self.adapter.store, "async_save", raw):
                    with self.assertRaises(StorageError):
                        await self.adapter.async_save(_empty())
                raw.assert_not_called()
                self.assertIsNone(self.adapter.store._unsub_final_write_listener)
                self.assertFalse(self.path.exists())

    async def test_native_swallowed_serialization_error_prevents_publication(self):
        engine = await self.policy_engine()
        self.write()
        before = self.path.read_bytes()
        from homeassistant.helpers import storage

        with patch.object(
            storage.json_helper,
            "prepare_save_json",
            side_effect=storage.json_util.SerializationError("injected serialization fault"),
        ):
            with self.assertLogs("homeassistant.helpers.storage", level="ERROR") as logs:
                with self.assertRaises(StorageError):
                    await self.set_device(engine)
        self.assertIn("injected serialization fault", "\n".join(logs.output))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(engine.available)
        self.assertEqual(engine.document, _empty())
        self.assert_other_bytes_unchanged()

    async def test_swallowed_native_write_error_is_not_success(self):
        with patch(
            "homeassistant.helpers.storage.write_utf8_file_atomic",
            side_effect=WriteError("injected native writer fault"),
        ) as atomic:
            with self.assertLogs("homeassistant.helpers.storage", level="ERROR") as logs:
                with self.assertRaises(StorageError):
                    await self.adapter.async_save(_empty())
        atomic.assert_called_once()
        self.assertIn("injected native writer fault", "\n".join(logs.output))
        self.assertFalse(self.path.exists())

    async def test_save_rejects_corrupt_preexisting_file_before_raw_call(self):
        self.write()
        self.path.write_bytes(b"broken original")
        raw = AsyncMock(wraps=self.adapter.store.async_save)
        with patch.object(self.adapter.store, "async_save", raw):
            with self.assertRaises(StorageError):
                await self.adapter.async_save(_empty())
        raw.assert_not_called()
        self.assertEqual(self.path.read_bytes(), b"broken original")

    async def test_native_factory_save_reaches_disk_and_returns_independent_copy(self):
        candidate = _empty()
        await self.adapter.async_save(candidate)
        self.assertTrue(self.path.is_file(), "native factory must physically commit")
        envelope = json.loads(self.path.read_bytes())
        self.assertEqual(envelope["data"], candidate)
        candidate["policies"]["mutated"] = {}
        loaded = await self.adapter.async_load()
        self.assertEqual(loaded, _empty())
        loaded["audit"].append("mutation")
        self.assertEqual(await self.adapter.async_load(), _empty())

    async def test_descriptor_read_is_bounded_even_valid_oversize_json(self):
        self.write()
        raw = self.path.read_bytes() + b" " * POLICY_MAX_STORAGE_BYTES
        self.path.write_bytes(raw)
        with self.assertRaises(StorageError):
            await self.adapter.async_load()
        self.assertEqual(self.path.stat().st_size, len(raw))

    async def test_only_true_absence_is_none(self):
        try:
            result = await self.adapter.async_load()
        except Exception as err:
            result = err
        self.assertIsNone(result)
        self.assertFalse(self.path.exists())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        residue = self.path.with_name(self.path.name + ".corrupt.saved")
        residue.write_bytes(b"corruption evidence")
        with self.assertRaises(StorageError):
            await self.adapter.async_load()
        self.assertEqual(residue.read_bytes(), b"corruption evidence")
        self.assertFalse(self.path.exists())

    async def test_strict_native_envelope_validation(self):
        self.write()
        valid = self.path.read_bytes()
        value = json.loads(valid)
        variants = []
        for name in ("version", "minor_version"):
            for bad in (True, 0, 2, 1.0, "1", None):
                variants.append(json.dumps(dict(value, **{name: bad})).encode())
        variants += [
            json.dumps(dict(value, extra=1)).encode(),
            b"{}",
            b"[]",
            b"null",
            b"\xff",
            b"{",
            valid.replace(b'"version": 1', b'"version": 1, "version": 1'),
            valid.replace(b'"revision": 0', b'"revision": NaN'),
            valid.replace(b'"revision": 0', b'"revision": Infinity'),
        ]
        for raw in variants:
            with self.subTest(raw=raw[:100]):
                self.path.write_bytes(raw)
                with self.assertRaises(StorageError):
                    await self.adapter.async_load()
                self.assertEqual(self.path.read_bytes(), raw)
                self.assertEqual(list(self.path.parent.glob("*.corrupt.*")), [])

    async def test_load_valid_native_envelope(self):
        self.write()
        self.assertEqual(await self.adapter.async_load(), _empty())

    async def test_reject_wrong_envelope_key_without_mutating_bytes(self):
        self.write(key="uninus_device_monitor.operations")
        before = self.path.read_bytes()
        with self.assertRaises(StorageError):
            await self.adapter.async_load()
        self.assertEqual(self.path.read_bytes(), before)
