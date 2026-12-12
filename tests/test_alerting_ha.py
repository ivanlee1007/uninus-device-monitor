"""HA-boundary tests using explicit stubs, NOT a real Home Assistant instance."""

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from pure_module_loader import load_pure_module
from test_alerting import MemoryStore, rule, selected_document


class ExplicitScopeFixture:
    def setUp(self):
        self.module_patch = patch.dict(sys.modules, FakeHass().modules())
        self.module_patch.start()
        self.addCleanup(self.module_patch.stop)


def selected_runtime(adapter, hass, store=None):
    runtime = adapter.AlertRuntime(hass, store)
    runtime.engine.document = selected_document()
    return runtime


def module(name, **attributes):
    result = ModuleType(name)
    result.__dict__.update(attributes)
    return result


class FakeHass:
    def __init__(self):
        self.data = {}
        self.tasks = set()
        self.task_options = []
        self.values = {"sensor.temp": "11"}
        self.listeners = {}
        self.cancelled = []
        self.calls = []
        self.states = SimpleNamespace(
            get=lambda eid: SimpleNamespace(state=self.values[eid]) if eid in self.values else None
        )
        self.bus = SimpleNamespace(async_listen=self.listen, async_listen_once=self.listen_once)
        self.services = SimpleNamespace(
            async_call=self.call,
            async_services=lambda: {
                "persistent_notification": {
                    "create": SimpleNamespace(schema=None, supports_response="none")
                }
            },
        )
        self.user = SimpleNamespace(
            id="fixture-owner", is_admin=True, is_active=True, system_generated=False
        )

        async def get_user(user_id):
            return self.user if user_id == self.user.id else None

        self.auth = SimpleNamespace(async_get_user=get_user)
        self.state = "running"
        rows = {
            eid: SimpleNamespace(id=eid, entity_id=eid, disabled_by=None)
            for eid in ("sensor.temp", "sensor.other", "sensor.always")
        }
        self.registry = SimpleNamespace(
            entities=SimpleNamespace(get_entry=rows.get), async_get=rows.get
        )
        self.interval = None

    def listen(self, event, callback):
        self.listeners[event] = callback

        def cancel():
            self.listeners.pop(event, None)
            self.cancelled.append(event)

        return cancel

    def listen_once(self, event, callback):
        async def once(data):
            cancel()
            await callback(data)

        cancel = self.listen(event, once)
        return cancel

    async def call(self, *args, **kwargs):
        self.calls.append((args, kwargs))

    async def async_add_executor_job(self, fn, *args):
        return fn(*args)

    def async_create_task(self, coroutine, *args, **kwargs):
        self.task_options.append(kwargs)
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    async def drain(self):
        while self.tasks:
            await asyncio.gather(*self.tasks)

    def track(self, hass, callback, interval, **kwargs):
        self.interval = callback
        self.interval_seconds = interval.total_seconds()

        def cancel():
            self.interval = None
            self.cancelled.append("interval")

        return cancel

    def modules(self):
        return {
            "homeassistant": module("homeassistant"),
            "homeassistant.core": module(
                "homeassistant.core",
                callback=lambda fn: fn,
                Context=lambda **kwargs: SimpleNamespace(**kwargs),
                SupportsResponse=SimpleNamespace(ONLY="only", OPTIONAL="optional"),
                CoreState=SimpleNamespace(
                    stopping="stopping", final_write="final_write", stopped="stopped"
                ),
            ),
            "homeassistant.exceptions": module(
                "homeassistant.exceptions", Unauthorized=type("Unauthorized", (Exception,), {})
            ),
            "homeassistant.helpers.config_validation": module(
                "homeassistant.helpers.config_validation", TARGET_SERVICE_FIELDS={}
            ),
            "voluptuous": module("voluptuous", Schema=lambda fields: lambda data: data),
            "homeassistant.helpers.entity_registry": module(
                "homeassistant.helpers.entity_registry", async_get=lambda hass: hass.registry
            ),
            "homeassistant.const": module(
                "homeassistant.const",
                EVENT_STATE_CHANGED="state_changed",
                EVENT_HOMEASSISTANT_STOP="stop",
            ),
            "homeassistant.helpers": module("homeassistant.helpers"),
            "homeassistant.helpers.event": module(
                "homeassistant.helpers.event", async_track_time_interval=self.track
            ),
        }


class RuntimeBoundaryTests(ExplicitScopeFixture, unittest.IsolatedAsyncioTestCase):
    async def test_once_stop_listener_is_not_unsubscribed_twice(self):
        adapter = load_pure_module("alerting_ha")
        hass = FakeHass()
        with patch.dict(sys.modules, hass.modules()):
            runtime = selected_runtime(adapter, hass, MemoryStore(selected=True))
            await runtime.async_start()
            runtime.subscribe(lambda: None)
            await hass.listeners["stop"](SimpleNamespace())
            runtime.stop()
            await runtime.async_shutdown()
            await runtime.async_shutdown()
            self.assertEqual(1, hass.cancelled.count("stop"))
            self.assertEqual(1, hass.cancelled.count("state_changed"))
            self.assertEqual(1, hass.cancelled.count("interval"))
            self.assertEqual({}, hass.listeners)
            self.assertFalse(runtime.listeners)
            self.assertFalse(runtime.unsubscribers)
            self.assertFalse(runtime.tasks)
            self.assertEqual([], hass.calls)

    async def test_runtime_cooldown_anchors_dispatch_after_blocked_intent(self):
        adapter = load_pure_module("alerting_ha")
        hass, store = FakeHass(), MemoryStore(selected=True)
        runtime = selected_runtime(adapter, hass, store)
        clock = [1000, 0]
        runtime.wall_time = lambda: clock[0]
        runtime.monotonic = lambda: clock[1]
        await runtime.engine.async_load()
        action = {"service": "persistent_notification.create", "data": {"message": "Hot"}}
        await runtime.async_save_rule(rule(action=action), 0, owner_id=hass.user.id)
        entered, release = asyncio.Event(), asyncio.Event()
        save = store.async_save
        attempts = []

        async def dispatch(*args, **kwargs):
            attempts.append(clock[1])

        hass.services.async_call = dispatch

        async def blocked(data):
            if data["alerts"] and data["alerts"][-1]["action_status"] == "pending":
                entered.set()
                await release.wait()
            await save(data)

        store.async_save = blocked
        runtime._enqueue({"sensor.temp": "11"}, 1000, 0)
        await entered.wait()
        runtime._enqueue({"sensor.temp": "10"}, 1061, 61)
        runtime._enqueue({"sensor.temp": "11"}, 1062, 62)
        clock[:] = [1100, 100]
        release.set()
        await hass.drain()
        self.assertEqual([100], attempts)
        self.assertEqual(1100, store.data["cooldowns"]["hot"])
        self.assertEqual("recovered", store.data["alerts"][0]["reason"])
        await runtime.async_shutdown()

    async def test_coalesced_input_cannot_use_duration_before_a_discarded_interruption(self):
        adapter = load_pure_module("alerting_ha")
        hass = FakeHass()
        with patch.dict(sys.modules, hass.modules()):
            runtime = selected_runtime(adapter, hass, MemoryStore(selected=True))
            await runtime.async_start()
            await runtime.async_save_rule(rule(duration_seconds=5), 0, owner_id=hass.user.id)
            runtime.monotonic = lambda: 0
            await hass.interval(None)
            await runtime.engine.lock.acquire()
            try:
                callback = hass.listeners["state_changed"]
                for value, instant in [(None, 1), ("11", 10), ("10", 11)] + [(None, 12)] * 100:
                    runtime.monotonic = lambda instant=instant: instant
                    callback(
                        SimpleNamespace(
                            data={
                                "entity_id": "sensor.temp",
                                "new_state": None
                                if value is None
                                else SimpleNamespace(state=value),
                            }
                        )
                    )
            finally:
                runtime.engine.lock.release()
                await hass.drain()
            self.assertEqual([], runtime.engine.snapshot()["alerts"])
            self.assertEqual({"hot"}, runtime.engine.interrupted)
            runtime.monotonic = lambda: 20
            await hass.interval(None)
            self.assertEqual([], runtime.engine.snapshot()["alerts"])
            runtime.monotonic = lambda: 25
            await hass.interval(None)
            self.assertEqual(1, len(runtime.engine.snapshot()["alerts"]))
            await runtime.async_shutdown()

    async def test_pause_resume_during_intent_io_invalidates_old_dispatch(self):
        adapter = load_pure_module("alerting_ha")
        hass, store = FakeHass(), MemoryStore(selected=True)
        runtime = selected_runtime(adapter, hass, store)
        await runtime.engine.async_load()
        action = {"service": "persistent_notification.create", "data": {"message": "Hot"}}
        await runtime.async_save_rule(rule(action=action), 0, owner_id=hass.user.id)
        entered, release = asyncio.Event(), asyncio.Event()
        save = store.async_save

        async def blocked(data):
            if data["alerts"] and data["alerts"][-1]["action_status"] == "pending":
                entered.set()
                await release.wait()
            await save(data)

        store.async_save = blocked
        runtime._enqueue({"sensor.temp": "11"}, 100, 0)
        await entered.wait()
        runtime.pause()
        runtime.resume()
        release.set()
        await hass.drain()
        self.assertEqual([], hass.calls, "Resume must not reauthorize pre-pause intent")
        self.assertEqual("interrupted", store.data["alerts"][-1]["action_status"])
        await runtime.async_shutdown()

    async def test_pause_during_intent_save_drains_without_dispatch_or_replay_on_resume(self):
        adapter = load_pure_module("alerting_ha")
        hass = FakeHass()
        store = MemoryStore(selected=True)
        with patch.dict(sys.modules, hass.modules()):
            runtime = selected_runtime(adapter, hass, store)
            await runtime.async_start()
            action = {"service": "persistent_notification.create", "data": {"message": "Hot"}}
            await runtime.async_save_rule(rule(action=action), 0, owner_id=hass.user.id)
            save = store.async_save
            entered, release = asyncio.Event(), asyncio.Event()

            async def paused(data):
                if data["alerts"] and data["alerts"][-1]["action_status"] == "pending":
                    entered.set()
                    await release.wait()
                await save(data)

            store.async_save = paused
            tick = asyncio.create_task(hass.interval(None))
            await entered.wait()
            runtime.pause()
            draining = asyncio.create_task(runtime.async_drain())
            await asyncio.sleep(0)
            self.assertFalse(draining.done())
            release.set()
            await asyncio.gather(tick, draining)
            self.assertEqual([], hass.calls)
            self.assertEqual("interrupted", store.data["alerts"][-1]["action_status"])
            runtime.resume()
            await hass.interval(None)
            self.assertEqual([], hass.calls)
            self.assertTrue(runtime.engine.snapshot()["available"])
            await runtime.async_shutdown()

    async def test_event_storm_uses_one_bounded_worker_and_retains_input_transitions(self):
        adapter = load_pure_module("alerting_ha")
        hass = FakeHass()
        store = MemoryStore(selected=True)
        with patch.dict(sys.modules, hass.modules()):
            runtime = selected_runtime(adapter, hass, store)
            await runtime.async_start()
            await runtime.async_save_rule(rule(), 0, owner_id=hass.user.id)
            await hass.interval(None)
            original = runtime.engine.snapshot()["alerts"][0]["id"]
            await runtime.engine.lock.acquire()
            try:
                callback = hass.listeners["state_changed"]
                for value in [None, "10"] + ["11"] * 2000:
                    callback(
                        SimpleNamespace(
                            data={
                                "entity_id": "sensor.temp",
                                "new_state": None
                                if value is None
                                else SimpleNamespace(state=value),
                            }
                        )
                    )
                queued_tasks = len(hass.tasks)
                self.assertLessEqual(queued_tasks, 1, "One task per event is unbounded under I/O")
                self.assertTrue(
                    all(options.get("eager_start") is False for options in hass.task_options)
                )
                self.assertLessEqual(
                    sum(len(queue) for queue in runtime.pending_observations.values()),
                    adapter.MAX_PENDING_PER_RULE,
                )
            finally:
                runtime.engine.lock.release()
                await hass.drain()
                await runtime.async_shutdown()
            alerts = runtime.engine.snapshot()["alerts"]
            self.assertEqual("recovered", alerts[0]["reason"])
            self.assertEqual("resolved", alerts[0]["status"])
            self.assertNotEqual(original, alerts[-1]["id"])
            self.assertEqual("active", alerts[-1]["status"])
            self.assertTrue(
                any(
                    a["reason"] == "source_unavailable"
                    for saved in store.saves
                    for a in saved["alerts"]
                )
            )

    async def test_unrelated_mutation_preserves_queued_samples_before_and_during_io(self):
        adapter = load_pure_module("alerting_ha")
        for operation in ("save", "delete"):
            for during_io in (False, True):
                with self.subTest(operation=operation, during_io=during_io):
                    hass, store = FakeHass(), MemoryStore(selected=True)
                    runtime = selected_runtime(adapter, hass, store)
                    await runtime.engine.async_load()
                    await runtime.async_save_rule(
                        rule(duration_seconds=10), 0, owner_id=hass.user.id
                    )
                    await runtime.async_save_rule(
                        rule(id="other", enabled=False), 1, owner_id=hass.user.id
                    )
                    entered, release = asyncio.Event(), asyncio.Event()
                    save = store.async_save

                    async def blocked(data, entered=entered, release=release, save=save):
                        entered.set()
                        await release.wait()
                        await save(data)

                    store.async_save = blocked
                    await runtime.engine.lock.acquire()
                    mutation = asyncio.create_task(
                        runtime.async_delete_rule("other", 2, owner_id=hass.user.id)
                        if operation == "delete"
                        else runtime.async_save_rule(
                            rule(id="other", enabled=False, threshold=20), 2, owner_id=hass.user.id
                        )
                    )
                    await asyncio.sleep(0)
                    if during_io:
                        runtime.engine.lock.release()
                        await entered.wait()
                    runtime._enqueue({"sensor.temp": "11"}, 100, 0)
                    if not during_io:
                        runtime.engine.lock.release()
                        await entered.wait()
                    release.set()
                    await mutation
                    # A fresh enqueue must not prune the unaffected pre-edit sample.
                    runtime._enqueue({"sensor.temp": "11"}, 110, 10)
                    await hass.drain()
                    self.assertEqual(1, len(runtime.engine.snapshot()["alerts"]))
                    self.assertEqual(3, runtime.engine.snapshot()["revision"])
                    await runtime.async_shutdown()

    async def test_callback_captures_generation_before_queued_worker_runs(self):
        adapter = load_pure_module("alerting_ha")
        hass = FakeHass()
        with patch.dict(sys.modules, hass.modules()):
            runtime = selected_runtime(adapter, hass, MemoryStore(selected=True))
            await runtime.async_start()
            await runtime.async_save_rule(rule(duration_seconds=10), 0, owner_id=hass.user.id)
            runtime.monotonic = lambda: 0
            hass.listeners["state_changed"](
                SimpleNamespace(
                    data={"entity_id": "sensor.temp", "new_state": SimpleNamespace(state="11")}
                )
            )
            # No event-loop yield: mutation commits before the queued callback task runs.
            await runtime.async_save_rule(rule(duration_seconds=5), 1, owner_id=hass.user.id)
            await hass.drain()
            runtime.monotonic = lambda: 10
            await hass.interval(None)
            self.assertEqual([], runtime.engine.snapshot()["alerts"])
            runtime.monotonic = lambda: 15
            await hass.interval(None)
            self.assertEqual(1, len(runtime.engine.snapshot()["alerts"]))
            await runtime.async_shutdown()

    async def test_default_store_path_roundtrip_and_notification_adapter(self):
        import json

        adapter = load_pure_module("alerting_ha")
        hass = FakeHass()
        created = []
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as directory:

            class FileStore:
                def __init__(self, hass, version, key, *, atomic_writes):
                    self.path = str(Path(directory) / key)
                    self.key = key
                    self.version = version
                    created.append((version, key, atomic_writes))

                async def async_load(self):
                    path = Path(self.path)
                    return (
                        json.loads(path.read_text(encoding="utf8"))["data"]
                        if path.exists()
                        else None
                    )

                async def async_save(self, data):
                    path = Path(self.path)
                    temporary = path.with_suffix(".tmp")
                    temporary.write_text(
                        json.dumps(
                            {
                                "version": self.version,
                                "minor_version": 1,
                                "key": self.key,
                                "data": data,
                            }
                        ),
                        encoding="utf8",
                    )
                    temporary.replace(path)

            modules = hass.modules() | {
                "homeassistant.helpers.storage": module(
                    "homeassistant.helpers.storage", Store=FileStore
                )
            }
            with patch.dict(sys.modules, modules):
                runtime = selected_runtime(adapter, hass)
                await runtime.async_start()
                action = {"service": "persistent_notification.create", "data": {"message": "Hot"}}
                await runtime.async_save_rule(rule(action=action), 0, owner_id=hass.user.id)
                await hass.interval(None)
                self.assertEqual(
                    [
                        (
                            ("persistent_notification", "create", {"message": "Hot"}),
                            {
                                "blocking": True,
                                "target": {},
                                "context": unittest.mock.ANY,
                                "return_response": False,
                            },
                        )
                    ],
                    hass.calls,
                )
                saved = runtime.engine.snapshot()
                self.assertEqual("succeeded", saved["alerts"][0]["action_status"])
                await runtime.async_shutdown()
                restarted = selected_runtime(adapter, hass)
                await restarted.async_start()
                self.assertEqual(saved, restarted.engine.snapshot())
                self.assertEqual(1, len(hass.calls), "Restored active actions cannot replay")
                self.assertEqual([(1, "uninus_device_monitor.alerting", True)] * 2, created)
                await restarted.async_shutdown()

    async def test_shutdown_waits_for_mutation_and_snapshot_cannot_claim_available(self):
        adapter = load_pure_module("alerting_ha")
        hass = FakeHass()
        store = MemoryStore(selected=True)
        runtime = selected_runtime(adapter, hass, store)
        await runtime.engine.async_load()
        entered, release = asyncio.Event(), asyncio.Event()
        save = store.async_save

        async def paused(data):
            entered.set()
            await release.wait()
            await save(data)

        store.async_save = paused
        mutation = asyncio.create_task(runtime.async_save_rule(rule(), 0, owner_id=hass.user.id))
        await entered.wait()
        shutdown = asyncio.create_task(runtime.async_shutdown())
        await asyncio.sleep(0)
        try:
            self.assertFalse(shutdown.done(), "Unload must drain durable WebSocket mutations too")
            self.assertFalse(runtime.engine.snapshot()["available"])
        finally:
            release.set()
            await asyncio.gather(mutation, shutdown)

    async def test_runtime_evaluates_state_and_tick_without_browser_then_cleans_up(self):
        adapter = load_pure_module("alerting_ha")
        hass = FakeHass()
        with patch.dict(sys.modules, hass.modules()):
            runtime = selected_runtime(adapter, hass, MemoryStore(selected=True))
            await runtime.async_start()
            await runtime.async_save_rule(rule(duration_seconds=5), 0, owner_id=hass.user.id)
            with patch.object(runtime, "monotonic", return_value=10):
                hass.listeners["state_changed"](
                    SimpleNamespace(
                        data={"entity_id": "sensor.temp", "new_state": SimpleNamespace(state="11")}
                    )
                )
                await hass.drain()
            self.assertEqual([], runtime.engine.snapshot()["alerts"])
            with patch.object(runtime, "monotonic", return_value=15):
                await hass.interval(None)
            self.assertEqual(1, len(runtime.engine.snapshot()["alerts"]))
            self.assertGreater(hass.interval_seconds, 0)
            self.assertLessEqual(hass.interval_seconds, 30)
            # An unavailable event must not be lost even if current state already recovered.
            hass.listeners["state_changed"](
                SimpleNamespace(data={"entity_id": "sensor.temp", "new_state": None})
            )
            await hass.drain()
            self.assertEqual("source_unavailable", runtime.engine.snapshot()["alerts"][0]["reason"])
            runtime.stop()
            await runtime.async_shutdown()
            self.assertTrue(runtime.engine.stopped)
            self.assertIsNone(hass.interval)
            self.assertEqual({}, hass.listeners)
            self.assertFalse(hass.tasks)


class SensorBoundaryTests(ExplicitScopeFixture, unittest.IsolatedAsyncioTestCase):
    async def test_summary_sensor_exposes_counts_not_private_rules_and_unsubscribes(self):
        class SensorEntity:
            async def async_added_to_hass(self):
                pass

            def async_on_remove(self, callback):
                self.remove_callback = callback

            def async_write_ha_state(self):
                self.writes = getattr(self, "writes", 0) + 1

        hass = FakeHass()
        adapter = load_pure_module("alerting_ha")
        runtime = selected_runtime(adapter, hass, MemoryStore(selected=True))
        await runtime.engine.async_load()
        await runtime.async_save_rule(rule(), 0, owner_id=hass.user.id)
        await runtime.engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
        modules = {
            "homeassistant.components.sensor": module(
                "homeassistant.components.sensor", SensorEntity=SensorEntity
            )
        }
        entities = []
        with patch.dict(sys.modules, modules):
            sensor = load_pure_module("sensor")
            await sensor.async_setup_entry(
                hass, SimpleNamespace(entry_id="one", runtime_data=runtime), entities.extend
            )
            self.assertEqual(1, len(entities))
            entity = entities[0]
            self.assertEqual(1, entity.native_value)
            self.assertTrue(entity.available)
            self.assertNotIn("sensor.temp", repr(entity.extra_state_attributes))
            self.assertEqual(1, entity.extra_state_attributes["rule_count"])
            await runtime.engine.async_evaluate({"sensor.temp": None}, 101, 1)
            self.assertEqual(1, entity.extra_state_attributes["interrupted_rule_count"])
            await entity.async_added_to_hass()
            runtime._notify()
            self.assertEqual(1, entity.writes)
            entity.remove_callback()
            self.assertFalse(runtime.listeners)
            runtime.stop()
            self.assertFalse(entity.available)


class InitBoundaryTests(ExplicitScopeFixture, unittest.IsolatedAsyncioTestCase):
    async def test_actual_setup_registers_and_entry_lifecycle_owns_runtime(self):
        from unittest.mock import AsyncMock, Mock

        hass = FakeHass()
        modules = hass.modules()

        def identity(*args, **kwargs):
            return str

        modules["voluptuous"] = module(
            "voluptuous",
            Schema=lambda data: lambda payload: payload,
            Required=lambda key: key,
            Optional=lambda key, **kwargs: key,
            All=identity,
            Coerce=identity,
            Range=identity,
        )
        modules["homeassistant.components"] = module("homeassistant.components")
        modules["homeassistant.components.http"] = module(
            "homeassistant.components.http", StaticPathConfig=identity
        )
        modules["homeassistant.const"].ATTR_ENTITY_ID = "entity_id"
        modules["homeassistant.const"].Platform = SimpleNamespace(SENSOR="sensor")
        modules["homeassistant.core"].HomeAssistant = object
        modules["homeassistant.core"].ServiceCall = object
        modules["homeassistant.core"].SupportsResponse = SimpleNamespace(ONLY="only")
        cv = module(
            "homeassistant.helpers.config_validation",
            entity_id=str,
            boolean=bool,
            TARGET_SERVICE_FIELDS={},
        )
        modules["homeassistant.helpers"].config_validation = cv
        modules["homeassistant.helpers.config_validation"] = cv
        modules["homeassistant.util"] = module(
            "homeassistant.util", dt=SimpleNamespace(utcnow=lambda: None)
        )
        hass.http = SimpleNamespace(async_register_static_paths=AsyncMock())
        hass.services.has_service = lambda *args: False
        hass.services.async_register = Mock()
        hass.config_entries = SimpleNamespace(
            async_forward_entry_setups=AsyncMock(),
            async_unload_platforms=AsyncMock(return_value=True),
            async_entries=lambda domain: [entry],
            async_loaded_entries=lambda domain: [entry],
        )
        entry = SimpleNamespace(entry_id="one", async_on_unload=Mock())
        with patch.dict(sys.modules, modules):
            bootstrap = load_pure_module("__init__")
            adapter = load_pure_module("alerting_ha")
            runtime = selected_runtime(adapter, hass, MemoryStore(selected=True))

            async def create_rule_notifications(hass, runtime, entry=None):
                # Pure lifecycle fixture only: native tests own Auth and Store proof.
                policy = SimpleNamespace(source=runtime.engine, lock=asyncio.Lock())
                runtime.policy_engine = policy
                hass.data["uninus_device_monitor"]["rule_notifications_engine"] = policy

                async def allow_current_owner(_context):
                    data = hass.data["uninus_device_monitor"]
                    return (
                        data.get("alerting_runtime") is runtime
                        and data.get("rule_notifications_engine") is policy
                        and not runtime.engine.stopped
                        and not runtime.engine.paused
                    )

                runtime.engine.notification_gate = allow_current_owner
                return policy

            with (
                patch.object(bootstrap, "async_register_inventory_websocket") as inventory,
                patch.object(
                    load_pure_module("monitoring_ha"), "async_register_monitoring_websocket"
                ),
                patch.object(
                    load_pure_module("action_services_ha"),
                    "async_register_action_services_websocket",
                ),
                patch.object(
                    load_pure_module("history_ha"), "async_register_history_websocket"
                ) as history,
                patch.object(bootstrap, "async_register_alerting_websocket") as alerting,
                patch.object(bootstrap, "async_register_operations_service"),
                patch.object(bootstrap, "async_register_operations_websocket"),
                patch.object(bootstrap, "async_register_rule_notifications"),
                patch.object(
                    bootstrap,
                    "async_create_rule_notifications",
                    new=AsyncMock(side_effect=create_rule_notifications),
                ),
                patch.object(
                    bootstrap,
                    "async_create_operations_engine",
                    new=AsyncMock(return_value=SimpleNamespace(source=runtime.engine, store=None)),
                ),
                patch.object(bootstrap, "AlertRuntime", return_value=runtime),
            ):
                self.assertTrue(await bootstrap.async_setup(hass, {}))
                inventory.assert_called_once_with(hass)
                alerting.assert_called_once_with(hass)
                history.assert_called_once_with(hass)
                self.assertTrue(await bootstrap.async_setup_entry(hass, entry))
                self.assertIs(runtime, entry.runtime_data)
                self.assertIs(runtime, hass.data["uninus_device_monitor"]["alerting_runtime"])
                hass.config_entries.async_forward_entry_setups.assert_awaited_once_with(
                    entry, ["sensor"]
                )
                original_listeners = dict(hass.listeners)
                interval = hass.interval
                sensor_updates = []
                runtime.subscribe(lambda: sensor_updates.append(True))
                sensor_listeners = set(runtime.listeners)

                async def refuse_unload(*args):
                    self.assertFalse(runtime.engine.snapshot()["available"])
                    await runtime.engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
                    self.assertEqual([], hass.calls)
                    return False

                hass.config_entries.async_unload_platforms.side_effect = refuse_unload
                self.assertFalse(await bootstrap.async_unload_entry(hass, entry))
                self.assertFalse(runtime.engine.stopped, "Failed unload left a stopped singleton")
                self.assertTrue(runtime.engine.snapshot()["available"])
                self.assertIs(runtime, hass.data["uninus_device_monitor"]["alerting_runtime"])
                self.assertEqual(original_listeners, hass.listeners)
                self.assertIs(interval, hass.interval)
                self.assertEqual(sensor_listeners, runtime.listeners)
                action = {"service": "persistent_notification.create", "data": {"message": "Hot"}}
                await runtime.async_save_rule(rule(action=action), 0, owner_id=hass.user.id)
                await hass.interval(None)
                self.assertEqual(1, len(hass.calls), "Restored runtime must evaluate and dispatch")
                self.assertTrue(sensor_updates)
                hass.config_entries.async_unload_platforms.side_effect = None
                self.assertTrue(await bootstrap.async_unload_entry(hass, entry))
                self.assertTrue(runtime.engine.stopped)
                self.assertNotIn("alerting_runtime", hass.data["uninus_device_monitor"])
                self.assertFalse(hass.listeners)


class WebsocketBoundaryTests(ExplicitScopeFixture, unittest.IsolatedAsyncioTestCase):
    async def test_admin_guard_first_authoritative_mutations_and_safe_errors(self):
        adapter = load_pure_module("alerting_ha")
        model = load_pure_module("alerting")
        commands = {}

        def command(schema):
            def decorate(fn):
                commands[schema["type"]] = fn
                return fn

            return decorate

        ws = module(
            "homeassistant.components.websocket_api",
            websocket_command=command,
            async_response=lambda fn: fn,
            async_register_command=lambda *args: None,
        )
        vol = module(
            "voluptuous",
            Required=lambda key: key,
            Optional=lambda key, **kw: key,
            Schema=lambda fields: lambda data: data,
        )
        hass = FakeHass()
        runtime = selected_runtime(adapter, hass, MemoryStore(selected=True))
        await runtime.engine.async_load()
        hass.data["uninus_device_monitor"] = {"alerting_runtime": runtime}
        results, errors = [], []
        connection = SimpleNamespace(
            user=hass.user,
            send_result=lambda *args: results.append(args),
            send_error=lambda *args: errors.append(args),
        )
        modules = {
            "homeassistant.components": module("homeassistant.components", websocket_api=ws),
            "homeassistant.components.websocket_api": ws,
            "voluptuous": vol,
        }
        with patch.dict(sys.modules, modules):
            connection.user.is_admin = False
            adapter.async_register_alerting_websocket(hass)
            self.assertEqual(3, len(commands))
            for name, handler in commands.items():
                # No rule/revision: permission check must precede accessing either.
                await handler(hass, connection, {"id": 1, "type": name})
                self.assertEqual("unauthorized", errors[-1][1])
            self.assertFalse(results)
            connection.user.is_admin = True
            await commands["uninus_device_monitor/save_rule"](
                hass,
                connection,
                {
                    "id": 2,
                    "type": "uninus_device_monitor/save_rule",
                    "expected_revision": 0,
                    "rule": rule(),
                },
            )
            self.assertEqual(1, results[-1][1]["revision"])
            self.assertEqual(runtime.engine.snapshot(), results[-1][1])
            await commands["uninus_device_monitor/save_rule"](
                hass, connection, {"id": 3, "expected_revision": 0, "rule": rule(id="other")}
            )
            self.assertEqual("conflict", errors[-1][1])
            await commands["uninus_device_monitor/save_rule"](
                hass, connection, {"id": 4, "expected_revision": 1, "rule": rule(threshold=True)}
            )
            self.assertEqual("validation_error", errors[-1][1])
            runtime.engine.store.fail = True
            await commands["uninus_device_monitor/delete_rule"](
                hass, connection, {"id": 5, "expected_revision": 1, "rule_id": "hot"}
            )
            self.assertEqual("storage_unavailable", errors[-1][1])
            await commands["uninus_device_monitor/alerting"](hass, connection, {"id": 6})
            self.assertFalse(results[-1][1]["available"])
            self.assertNotIn("credential-secret", repr(errors) + repr(results))
            self.assertIsInstance(runtime.engine, model.AlertEngine)


class StorageBoundaryTests(ExplicitScopeFixture, unittest.IsolatedAsyncioTestCase):
    async def test_same_config_revision_requires_full_action_intent_disk_equality(self):
        import json

        adapter = load_pure_module("alerting_ha")
        model = load_pure_module("alerting")
        hass = FakeHass()
        store = MemoryStore(selected=True)
        configured = model.AlertEngine(store)
        await configured.async_load()
        action = {"service": "persistent_notification.create", "data": {"message": "Hot"}}
        await configured.async_save_rule(rule(action=action), 0)
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as directory:
            store.path = str(Path(directory) / "test.store")
            Path(store.path).write_text(
                json.dumps(
                    {
                        "version": 1,
                        "minor_version": 1,
                        "key": "uninus_device_monitor.alerting",
                        "data": store.data,
                    }
                ),
                encoding="utf8",
            )
            runtime = selected_runtime(adapter, hass, adapter.GuardedStore(hass, store))
            await runtime.engine.async_load()
            # The provider updates its cache but silently fails to persist the intent.
            with self.assertRaises(model.StorageError):
                await runtime.engine.async_evaluate({"sensor.temp": "11"}, 100, 0)
            self.assertEqual(1, store.data["revision"])
            self.assertEqual("pending", store.data["alerts"][-1]["action_status"])
            self.assertEqual(
                [], json.loads(Path(store.path).read_text(encoding="utf8"))["data"]["alerts"]
            )
            self.assertEqual([], hass.calls)
            self.assertFalse(runtime.engine.snapshot()["available"])
            self.assertEqual([], runtime.engine.snapshot()["alerts"])

    async def test_silent_core_write_failure_requires_exact_disk_readback(self):
        import json

        adapter = load_pure_module("alerting_ha")
        model = load_pure_module("alerting")
        hass = FakeHass()
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as directory:
            store = MemoryStore(selected=True)
            store.path = str(Path(directory) / "test.store")
            store.key = "uninus_device_monitor.alerting"
            guarded = adapter.GuardedStore(hass, store)
            data = selected_document()
            # Core can log an I/O error and return None without raising.
            with self.assertRaises(model.StorageError):
                await guarded.async_save(data)
            Path(store.path).write_text(
                json.dumps({"version": 1, "minor_version": 1, "key": store.key, "data": data}),
                encoding="utf8",
            )
            await guarded.async_save(data)
            changed = dict(data, revision=1)
            with self.assertRaises(model.StorageError):
                await guarded.async_save(changed)
            # Equality alone is insufficient: Python considers True equal to 1.
            Path(store.path).write_text(
                json.dumps(
                    {
                        "version": 1,
                        "minor_version": 1,
                        "key": store.key,
                        "data": dict(data, revision=True),
                    }
                ),
                encoding="utf8",
            )
            with self.assertRaises(model.StorageError):
                await guarded.async_save(changed)
            # An unsupported envelope is rejected BEFORE Core could migrate/rewrite it.
            Path(store.path).write_text(
                json.dumps({"version": 2, "minor_version": 1, "key": store.key, "data": data}),
                encoding="utf8",
            )
            with self.assertRaises(model.ValidationError):
                await guarded.async_load()
            invalid = model.AlertEngine(guarded)
            await invalid.async_load()
            self.assertEqual("storage_invalid", invalid.snapshot()["error"])
            with patch.object(adapter, "MAX_STORAGE_BYTES", 2):
                with self.assertRaises(model.ValidationError):
                    await guarded.async_load()

    async def test_store_none_is_missing_only_without_existing_or_corrupt_evidence(self):
        adapter = load_pure_module("alerting_ha")
        model = load_pure_module("alerting")

        async def executor(fn, *args):
            return fn(*args)

        hass = SimpleNamespace(async_add_executor_job=executor)
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as directory:
            path = Path(directory) / "test.store"
            store = MemoryStore()
            store.path = str(path)
            guarded = adapter.GuardedStore(hass, store)
            self.assertIsNone(await guarded.async_load())
            path.write_text("broken JSON", encoding="utf8")
            with self.assertRaises(model.ValidationError):
                await guarded.async_load()

            # Simulates Core's JSON corruption branch: move file, return None.
            async def corrupt_load():
                path.rename(str(path) + ".corrupt.example")
                return None

            store.async_load = corrupt_load
            with self.assertRaises(model.ValidationError):
                await guarded.async_load()
            self.assertFalse(path.exists())
            # On subsequent starts Core sees a missing path; residue still blocks it.
            store.async_load = MemoryStore().async_load
            with self.assertRaises(model.ValidationError):
                await adapter.GuardedStore(hass, store).async_load()
            self.assertEqual([], store.saves)
            self.assertTrue(Path(str(path) + ".corrupt.example").exists())
