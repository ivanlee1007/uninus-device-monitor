"""Unwired, policy-only native HA persistence; no runtime registration.

A successful save requires the exact native write attempt to finish normally
AND a strict bounded physical readback to match an independent candidate.
Core's raw async_save return or pre-existing matching bytes are not proof.
Any failure after dispatch is an unknown outcome: the existing domain engine
quarantines it and requires explicit reload; never roll back or blindly retry.

The synchronous owner callback belongs to the future single-owner lifecycle.
This is neither distributed CAS nor protection against arbitrary concurrent
external file writers. Cancellation drains owned operations while preserving
source -> policy -> adapter lock order; it never acquires lifecycle locks.
"""

import asyncio
import inspect
import json
from copy import deepcopy
from pathlib import Path

from homeassistant.core import CoreState
from homeassistant.helpers.storage import Store

from .alerting import StorageError
from .const import POLICY_MAX_STORAGE_BYTES, POLICY_STORAGE_KEY
from .operation_policy_engine import validate_document


def _invalid_constant(value):
    raise ValueError("Non-finite JSON constant")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


class VerifiedPolicyStore:
    """Verified isolated policy transport."""

    def __init__(self, hass, store, *, owner_is_current):
        self.hass = hass
        self.store = store
        self.owner_is_current = owner_is_current
        # Aliases of this exact native Store share the I/O/observer lifetime.
        # This is instance-local coordination, not a cross-Store/file CAS lock.
        self._lock = store.__dict__.setdefault("_uninus_policy_io_lock", asyncio.Lock())

    def _read_bytes(self):
        with Path(self.store.path).open("rb") as descriptor:
            raw = descriptor.read(POLICY_MAX_STORAGE_BYTES + 1)
        if len(raw) > POLICY_MAX_STORAGE_BYTES:
            raise StorageError("Policy storage too large")
        return raw

    def _check_identity(self):
        canonical = Path(self.hass.config.path(".storage", POLICY_STORAGE_KEY))
        if (
            self.store.hass is not self.hass
            or self.store.key != POLICY_STORAGE_KEY
            or Path(self.store.path) != canonical
            or type(self.store.version) is not int
            or self.store.version != 1
            or type(self.store.minor_version) is not int
            or self.store.minor_version != 1
        ):
            raise StorageError("Noncanonical policy store")

    def _check_owner(self):
        self._check_identity()
        try:
            result = self.owner_is_current()
            current = result is True
            if inspect.iscoroutine(result):
                result.close()
        except Exception:
            current = False
        if not current:
            raise StorageError("Policy owner is not current")

    async def async_load(self):
        async with self._lock:
            return await self._drain(self._load())

    async def _drain(self, operation):
        """Keep caller and adapter locks until every owned I/O has settled."""
        # Register with Core before the first executor submission. Eager start
        # runs before Core tracks the task and misclassifies that I/O as background.
        try:
            child = self.hass.async_create_task(operation, eager_start=False)
        except BaseException:
            operation.close()
            raise
        cancelled = False
        while not child.done():
            try:
                # wait() never propagates cancellation into the owned child and
                # avoids shield()'s late-error logging callbacks on Python 3.14.
                await asyncio.wait((child,))
            except asyncio.CancelledError:
                cancelled = True
        if cancelled:
            if not child.cancelled():
                child.exception()
            raise asyncio.CancelledError
        return child.result()

    async def _load(self):
        self._check_owner()
        path = Path(self.store.path)
        if await self.hass.async_add_executor_job(
            lambda: any(path.parent.glob(path.name + ".corrupt.*"))
        ):
            raise StorageError("Policy corruption residue")
        try:
            raw = await self.hass.async_add_executor_job(self._read_bytes)
        except FileNotFoundError:
            self._check_owner()
            return None
        except OSError as err:
            raise StorageError("Policy storage unreadable") from err
        self._check_owner()
        try:
            envelope = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_unique_object,
                parse_constant=_invalid_constant,
            )
            if (
                type(envelope) is not dict
                or set(envelope) != {"version", "minor_version", "key", "data"}
                or any(
                    type(envelope[k]) is not int or envelope[k] != 1
                    for k in ("version", "minor_version")
                )
                or envelope["key"] != POLICY_STORAGE_KEY
            ):
                raise ValueError("Invalid native envelope")
            return validate_document(envelope["data"])
        except (ValueError, TypeError, KeyError, RecursionError) as err:
            raise StorageError("Invalid policy storage") from err

    async def async_save(self, data):
        candidate = validate_document(data)
        async with self._lock:
            await self._drain(self._save(candidate))

    def _check_writable(self):
        self._check_owner()
        if self.hass.state in (CoreState.stopping, CoreState.final_write, CoreState.stopped):
            raise StorageError("Policy storage is stopping")

    async def _save(self, candidate):
        self._check_writable()
        await self._load()
        self._check_writable()
        store = self.store
        payload = deepcopy(candidate)
        task = asyncio.current_task()
        native_write = store._async_write_data
        prior = store.__dict__.get("_async_write_data")
        had_override = "_async_write_data" in store.__dict__
        entered = completed = 0

        async def observe_write(envelope):
            nonlocal entered, completed
            # Only this exact native attempt counts, not an unrelated Store,
            # task, delayed write, or another adapter sharing this instance.
            expected = asyncio.current_task() is task and envelope.get("data") is payload
            if expected:
                entered += 1
            await native_write(envelope)
            if expected:
                completed += 1

        # Observe below Core's exception-swallowing boundary without replacing
        # its serializer, executor, atomic writer, constructor or logging. Both
        # serializer modes finish inside this awaited native method. Read-only
        # and consumed/no-write exits never enter it and cannot prove success.
        store._async_write_data = observe_write
        try:
            try:
                await store.async_save(payload)
            except Exception as err:
                raise StorageError("Policy native write failed") from err
            if entered != 1 or completed != 1:
                raise StorageError("Policy native write did not complete")
        finally:
            # Restore the exact instance shape, including a pre-existing hook.
            if had_override:
                store._async_write_data = prior
            else:
                del store._async_write_data
        if await self._load() != candidate:
            raise StorageError("Policy write could not be verified")
        self._check_writable()


def create_policy_store(hass, *, owner_is_current):
    """Create the canonical native atomic Store, without runtime registration."""
    return VerifiedPolicyStore(
        hass,
        Store(hass, 1, POLICY_STORAGE_KEY, minor_version=1, atomic_writes=True),
        owner_is_current=owner_is_current,
    )
