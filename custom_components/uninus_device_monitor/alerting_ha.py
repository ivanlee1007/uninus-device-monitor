"""Home Assistant lifecycle, storage and permission boundary for numeric alerting."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from .alerting import (
    ALLOWED_ACTIONS,
    AlertEngine,
    ConflictError,
    StorageError,
    ValidationError,
    breached,
    numeric_state,
    validate_document,
)
from .const import DOMAIN

MAX_STORAGE_BYTES = 2 * 1024 * 1024
MAX_PENDING_PER_RULE = 32


@dataclass(slots=True)
class Observation:
    sequence: int
    generation: tuple[int, int]
    category: str
    value: float | None
    wall: float
    monotonic: float
    reset_duration: bool = False


class GuardedStore:
    """Distinguish absent data from Core's corrupt-JSON -> rename -> None path.

    Residue deliberately requires operator repair. Never delete evidence, silently
    initialize over it, or treat a second restart as an empty healthy database.
    Filesystem checks run in HA's executor, not the event loop.
    """

    def __init__(
        self, hass, store, *, expected_key=f"{DOMAIN}.alerting", validator=validate_document
    ):
        self.hass = hass
        self.store = store
        self.expected_key = expected_key
        self.validator = validator
        self._operations = set()

    @staticmethod
    async def _async_wait_owned(tasks):
        """Wait without cancelling children or shield's late-error callbacks."""
        pending = set(tasks)
        cancelled = None
        while pending:
            try:
                _, pending = await asyncio.wait(pending)
            except asyncio.CancelledError as err:
                if cancelled is None:
                    cancelled = err
        return cancelled

    async def _async_own(self, transaction):
        create_task = getattr(self.hass, "async_create_task", None)
        try:
            if create_task is None:
                # Dependency-free legacy fakes have no Core task/executor registry.
                task = asyncio.create_task(transaction)
            else:
                # Core must register ownership before even the first executor submit.
                # Eager start runs the coroutine before Core adds it to its task set.
                task = create_task(transaction, eager_start=False)
        except BaseException:
            transaction.close()
            raise
        self._operations.add(task)
        task.add_done_callback(self._operations.discard)
        cancelled = await self._async_wait_owned((task,))
        if cancelled is not None:
            # Retrieve even a late failure before preserving caller cancellation.
            try:
                task.result()
            except BaseException:
                pass
            raise cancelled
        return task.result()

    async def async_drain(self):
        """Settle captured I/O, then propagate cancellation; do not close admission."""
        tasks = tuple(self._operations)
        cancelled = await self._async_wait_owned(tasks)
        for task in tasks:
            # The operation's caller owns its outcome, including late failures.
            # Also retrieve here when the drain wins the completion scheduling race.
            try:
                task.result()
            except BaseException:
                pass
        if cancelled is not None:
            raise cancelled

    def _diagnostics(self):
        path = Path(self.store.path)
        if any(path.parent.glob(path.name + ".corrupt.*")):
            raise ValidationError("Storage corruption requires repair")
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            return False
        if size > MAX_STORAGE_BYTES:
            raise ValidationError("Storage exceeds size limit")
        return True

    def _read_envelope(self):
        with Path(self.store.path).open("rb") as stream:
            raw = stream.read(MAX_STORAGE_BYTES + 1)
        if len(raw) > MAX_STORAGE_BYTES:
            raise ValidationError("Storage exceeds size limit")
        envelope = json.loads(raw)
        if (
            type(envelope) is not dict
            or set(envelope) != {"version", "minor_version", "key", "data"}
            or type(envelope["version"]) is not int
            or envelope["version"] != 1
            or type(envelope["minor_version"]) is not int
            or envelope["minor_version"] != 1
            or envelope["key"] != self.expected_key
        ):
            raise ValidationError("Unsupported storage envelope")
        return envelope

    def _preflight(self):
        existed = self._diagnostics()
        if existed:
            try:
                self._read_envelope()
            except (json.JSONDecodeError, UnicodeDecodeError):
                # Let Core produce its official corruption diagnostics and preserved file.
                pass
        return existed

    async def async_load(self):
        return await self._async_own(self._async_load_transaction())

    async def _async_load_transaction(self):
        existed = await self.hass.async_add_executor_job(self._preflight)
        result = await self.store.async_load()
        await self.hass.async_add_executor_job(self._diagnostics)
        if existed and result is None:
            raise ValidationError("Existing storage returned no data")
        return result

    def _verify_saved(self, data):
        try:
            self._diagnostics()
            if self.validator(self._read_envelope()["data"]) != data:
                raise StorageError("Storage verification failed")
        except (OSError, ValueError, RecursionError):
            raise StorageError("Storage verification failed") from None

    async def async_save(self, data):
        return await self._async_own(self._async_save_transaction(data))

    async def _async_save_transaction(self, data):
        await self.hass.async_add_executor_job(self._diagnostics)
        state = getattr(self.hass, "state", None)
        if state is not None:
            # Lazy import preserves the dependency-free FakeHass boundary.
            from homeassistant.core import CoreState

            if state in (CoreState.stopping, CoreState.final_write, CoreState.stopped):
                raise StorageError("Storage unavailable during shutdown")
        # No yield between the Core-state check and entering native async_save.
        await self.store.async_save(data)
        # Store can swallow WriteError or defer a write during HA shutdown. Never
        # authorize an action based on its return alone (nor on its cached load).
        await self.hass.async_add_executor_job(self._verify_saved, data)


class AlertRuntime:
    """Own the engine, HA subscriptions and in-flight evaluations for one entry."""

    def __init__(self, hass, store=None):
        self.hass = hass
        self.monotonic = time.monotonic
        self.wall_time = time.time
        if store is None:
            from homeassistant.helpers.storage import Store

            store = GuardedStore(hass, Store(hass, 1, f"{DOMAIN}.alerting", atomic_writes=True))
        self.engine = AlertEngine(
            store, self._dispatch, execution_clock=lambda: (self.wall_time(), self.monotonic())
        )
        self.unsubscribers = []
        self.tasks = set()
        self.listeners = set()
        self.tick_running = False
        self.pending_observations = {}
        self.worker = None
        self.sequence = 0
        self.operations_engine = None
        self.policy_engine = None

    async def _dispatch(self, action):
        # Defense in depth: no provider-selected domain, service, targets or templates.
        if (
            action["service"] != "persistent_notification.create"
            or self.engine.stopped
            or self.engine.paused
        ):
            raise ValidationError("Notification dispatch denied")
        async with asyncio.timeout(15):
            await self.hass.services.async_call(
                "persistent_notification", "create", action["data"], blocking=True
            )

    def _states(self):
        return {
            r["entity_id"]: None
            if (state := self.hass.states.get(r["entity_id"])) is None
            else state.state
            for r in self.engine.document["rules"]
        }

    def _notify(self):
        for listener in tuple(self.listeners):
            listener()

    def subscribe(self, listener):
        self.listeners.add(listener)
        return lambda: self.listeners.discard(listener)

    def _enqueue(self, states, wall, monotonic):
        """One worker, <=32 samples/rule, retaining interruption/recovery on overflow."""
        generation = self.engine.observation_generation()
        if self.engine.stopped or self.engine.paused:
            return self.worker
        self.pending_observations = {
            rid: queue
            for rid, queue in self.pending_observations.items()
            if queue[0].generation == generation.get(rid)
        }
        for rule in self.engine.document["rules"]:
            if (
                not rule["enabled"]
                or rule["entity_id"] not in states
                or rule["id"] not in generation
            ):
                continue
            value = numeric_state(states[rule["entity_id"]])
            category = (
                "unavailable" if value is None else "breach" if breached(rule, value) else "normal"
            )
            self.sequence += 1
            sample = Observation(
                self.sequence, generation[rule["id"]], category, value, wall, monotonic
            )
            queue = self.pending_observations.setdefault(rule["id"], [])
            queue.append(sample)
            if len(queue) > MAX_PENDING_PER_RULE:
                # Keep the latest representative of EACH semantic category, in
                # original order. Never hide a recovery/unavailable in a breach
                # storm. Discarded continuity cannot satisfy a duration timer.
                latest = {item.category: item for item in queue}
                queue[:] = sorted(latest.values(), key=lambda item: item.sequence)
                queue[0].reset_duration = True
        if self.pending_observations and (self.worker is None or self.worker.done()):
            self.worker = self.hass.async_create_task(self._work(), eager_start=False)
            self.tasks.add(self.worker)
            self.worker.add_done_callback(self.tasks.discard)
        return self.worker

    async def _work(self):
        try:
            while self.pending_observations and not self.engine.stopped and not self.engine.paused:
                rid = min(
                    self.pending_observations,
                    key=lambda key: self.pending_observations[key][0].sequence,
                )
                queue = self.pending_observations[rid]
                sample = queue.pop(0)
                if not queue:
                    del self.pending_observations[rid]
                rule = next((r for r in self.engine.document["rules"] if r["id"] == rid), None)
                if rule is None:
                    continue
                try:
                    await self.engine.async_evaluate(
                        {rule["entity_id"]: sample.value},
                        sample.wall,
                        sample.monotonic,
                        {rid: sample.generation},
                        rule_ids={rid},
                        reset_duration=sample.reset_duration,
                    )
                except StorageError:
                    self.pending_observations.clear()
                finally:
                    self._notify()
        finally:
            self.worker = None

    async def _tick(self, _now):
        if self.tick_running or self.engine.stopped or self.engine.paused:
            return
        self.tick_running = True
        try:
            worker = self._enqueue(self._states(), self.wall_time(), self.monotonic())
            if worker is not None:
                await asyncio.shield(worker)
        finally:
            self.tick_running = False

    async def async_prepare(self):
        """Load durable source before any observation subscriptions start."""
        await self.engine.async_load()

    async def async_start(self, *, prepared=False):
        from homeassistant.const import EVENT_HOMEASSISTANT_STOP, EVENT_STATE_CHANGED
        from homeassistant.core import callback
        from homeassistant.helpers.event import async_track_time_interval

        if not prepared:
            await self.async_prepare()

        @callback
        def state_changed(event):
            if (
                self.engine.stopped
                or self.engine.paused
                or event.data.get("entity_id") not in self._states()
            ):
                return
            state = event.data.get("new_state")
            self._enqueue(
                {event.data["entity_id"]: None if state is None else state.state},
                self.wall_time(),
                self.monotonic(),
            )

        async def stopping(_event):
            # Core removes once-listeners before invoking their callbacks.
            # Forget the consumed handle so stop() does not unsubscribe it twice.
            if stop_unsubscribe in self.unsubscribers:
                self.unsubscribers.remove(stop_unsubscribe)
            self.stop()
            await self.async_shutdown()

        stop_unsubscribe = self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stopping)
        self.unsubscribers.extend(
            [
                self.hass.bus.async_listen(EVENT_STATE_CHANGED, state_changed),
                stop_unsubscribe,
                async_track_time_interval(self.hass, self._tick, timedelta(seconds=5)),
            ]
        )
        await self._tick(None)

    async def async_save_rule(self, rule, expected_revision):
        try:
            return await self.engine.async_save_rule(rule, expected_revision)
        finally:
            self._notify()

    async def async_delete_rule(self, rule_id, expected_revision):
        try:
            return await self.engine.async_delete_rule(rule_id, expected_revision)
        finally:
            self._notify()

    def pause(self):
        """Quiesce without destroying subscriptions if platform unload is refused."""
        self.engine.paused = True
        self.engine.config_generation += 1
        self.engine.pending.clear()
        self.pending_observations.clear()
        self._notify()

    def resume(self):
        self.engine.paused = False
        self._notify()

    def stop(self):
        self.engine.stop()
        self.pending_observations.clear()
        while self.unsubscribers:
            self.unsubscribers.pop()()

    async def async_drain(self):
        current = asyncio.current_task()
        tasks = [task for task in self.tasks if task is not current]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        async with self.engine.lock:
            pass  # Also drains source-first policy/ack commands and their owned I/O.
        stores = [self.engine.store]
        if self.operations_engine is not None:
            stores.append(self.operations_engine.store)
        for store in stores:
            drain = getattr(store, "async_drain", None)
            if drain is not None:
                await drain()

    async def async_shutdown(self):
        self.stop()
        await self.async_drain()
        self.listeners.clear()


def async_register_alerting_websocket(hass):
    """Register literal schemas; enforce admin before runtime lookup or validation."""
    import voluptuous as vol
    from homeassistant.components import websocket_api

    async def handle(hass, connection, msg, operation):
        if not connection.user.is_admin:
            connection.send_error(msg["id"], "unauthorized", "Administrator required")
            return
        try:
            runtime = hass.data.get(DOMAIN, {}).get("alerting_runtime")
            if operation == "alerting":
                snapshot = (
                    {
                        "schema_version": 1,
                        "revision": 0,
                        "available": False,
                        "error": "not_loaded",
                        "rules": [],
                        "alerts": [],
                        "allowed_actions": list(ALLOWED_ACTIONS),
                    }
                    if runtime is None
                    else runtime.engine.snapshot()
                )
            else:
                if runtime is None:
                    raise StorageError("Alerting is not loaded")
                if operation == "save_rule":
                    snapshot = await runtime.async_save_rule(msg["rule"], msg["expected_revision"])
                else:
                    snapshot = await runtime.async_delete_rule(
                        msg["rule_id"], msg["expected_revision"]
                    )
            connection.send_result(msg["id"], snapshot)
        except ConflictError:
            connection.send_error(msg["id"], "conflict", "Revision conflict; refresh before saving")
        except (ValidationError, KeyError, TypeError, ValueError, OverflowError):
            connection.send_error(msg["id"], "validation_error", "Invalid alerting data")
        except StorageError:
            connection.send_error(msg["id"], "storage_unavailable", "Alerting storage unavailable")
        except Exception:
            connection.send_error(msg["id"], "internal_error", "Alerting request failed")

    @websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/alerting"})
    @websocket_api.async_response
    async def alerting(hass, connection, msg):
        await handle(hass, connection, msg, "alerting")

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/save_rule",
            vol.Required("expected_revision"): object,
            vol.Required("rule"): object,
        }
    )
    @websocket_api.async_response
    async def save_rule(hass, connection, msg):
        await handle(hass, connection, msg, "save_rule")

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/delete_rule",
            vol.Required("expected_revision"): object,
            vol.Required("rule_id"): object,
        }
    )
    @websocket_api.async_response
    async def delete_rule(hass, connection, msg):
        await handle(hass, connection, msg, "delete_rule")

    for command in (alerting, save_rule, delete_rule):
        websocket_api.async_register_command(hass, command)
