"""Pure durable acknowledgement workflow; no HA imports or external actions."""

import asyncio
import re
import time
from copy import deepcopy
from datetime import UTC, datetime

from .alerting import MAX_ALERTS, ConflictError, StorageError, ValidationError, finite, timestamp

MAX_REVISION = 2**53 - 2
MAX_AUDIT = 500


def _require(condition):
    if not condition:
        raise ValidationError("Invalid operation data")


def _identifier(value):
    _require(type(value) is str and re.fullmatch(r"[a-f0-9]{32}", value))


def _revision(value):
    _require(type(value) is int and 0 <= value <= MAX_REVISION)


def _utc(value):
    _require(type(value) is str and 1 <= len(value) <= 40)
    try:
        parsed = datetime.fromisoformat(value)
        _require(parsed.tzinfo is not None and parsed.utcoffset().total_seconds() == 0)
        _require(0 <= parsed.timestamp() <= 253402300799)
        return parsed.astimezone(UTC)
    except (ValueError, TypeError, OverflowError, OSError):
        raise ValidationError("Invalid operation data") from None


def validate_document(data, retained_ids=()):
    """Reject the whole ledger, never salvage malformed durable state."""
    _require(
        type(data) is dict
        and set(data) == {"schema_version", "revision", "acknowledgements", "audit"}
    )
    _require(type(data["schema_version"]) is int and data["schema_version"] == 1)
    _revision(data["revision"])
    acks, audit = data["acknowledgements"], data["audit"]
    _require(type(acks) is dict and len(acks) <= MAX_ALERTS)
    _require(type(audit) is list and len(audit) <= MAX_AUDIT)
    for alert_id, ack in acks.items():
        _identifier(alert_id)
        _require(
            type(ack) is dict and set(ack) == {"actor_user_id", "acknowledged_at", "request_id"}
        )
        _identifier(ack["actor_user_id"])
        _identifier(ack["request_id"])
        _utc(ack["acknowledged_at"])
    _require(len({a["request_id"] for a in acks.values()}) == len(acks))
    _require(len(audit) == min(data["revision"], MAX_AUDIT))
    requests = {}
    last_time = None
    first_revision = data["revision"] - len(audit) + 1
    originals = set()
    seen_alerts = set()
    for offset, entry in enumerate(audit):
        _require(
            type(entry) is dict
            and set(entry)
            == {
                "request_id",
                "alert_id",
                "actor_user_id",
                "action",
                "expected_revision",
                "revision",
                "occurred_at",
                "outcome",
            }
        )
        for key in ("request_id", "alert_id", "actor_user_id"):
            _identifier(entry[key])
        _revision(entry["expected_revision"])
        _revision(entry["revision"])
        _require(entry["revision"] == first_revision + offset)
        _require(entry["expected_revision"] == entry["revision"] - 1)
        _require(entry["action"] == "acknowledge")
        _require(entry["outcome"] in ("acknowledged", "already_acknowledged"))
        _require(entry["request_id"] not in requests)
        requests[entry["request_id"]] = entry
        now = _utc(entry["occurred_at"])
        _require(last_time is None or now >= last_time)
        last_time = now
        ack = acks.get(entry["alert_id"])
        _require(entry["alert_id"] not in retained_ids or ack is not None)
        if entry["outcome"] == "acknowledged":
            _require(entry["alert_id"] not in seen_alerts)
            originals.add(entry["alert_id"])
            _require(entry["alert_id"] not in retained_ids or ack is not None)
            if ack is not None:
                _require(
                    ack
                    == {
                        "actor_user_id": entry["actor_user_id"],
                        "request_id": entry["request_id"],
                        "acknowledged_at": entry["occurred_at"],
                    }
                )
        else:
            _require(first_revision > 1 or entry["alert_id"] in originals)
            if ack is not None:
                _require(ack["request_id"] != entry["request_id"])
                _require(_utc(ack["acknowledged_at"]) <= now)
        seen_alerts.add(entry["alert_id"])
    for alert_id, ack in acks.items():
        original = requests.get(ack["request_id"])
        if original is not None:
            _require(original["alert_id"] == alert_id and original["outcome"] == "acknowledged")
            _require(original["actor_user_id"] == ack["actor_user_id"])
            _require(original["occurred_at"] == ack["acknowledged_at"])
        else:
            _require(data["revision"] > MAX_AUDIT)
            _require(_utc(ack["acknowledged_at"]) <= _utc(audit[0]["occurred_at"]))
    return deepcopy(data)


class OperationEngine:
    """Independent ledger, always locked after the source condition engine.

    The transport returns None only for absence and raises ValidationError for
    corrupt storage; other transport exceptions mean unavailable storage.
    actor_user_id is trusted internal context, not a client-supplied identity.
    A future HA adapter must derive it from the administrator ServiceCall.context.
    """

    def __init__(self, store, alert_engine, *, clock=time.time):
        self.store = store
        self.source = alert_engine
        self.clock = clock
        self.lock = asyncio.Lock()
        self.document = {"schema_version": 1, "revision": 0, "acknowledgements": {}, "audit": []}
        self.available = False
        self.error = None

    async def async_load(self):
        async with self.source.lock, self.lock:
            self.available = False
            try:
                data = await self.store.async_load()
                document = (
                    None
                    if data is None
                    else validate_document(data, {a["id"] for a in self.source.document["alerts"]})
                )
            except ValidationError:
                self.error = "storage_invalid"
                return
            except asyncio.CancelledError:
                self.error = "storage_unavailable"
                raise
            except Exception:
                self.error = "storage_unavailable"
                return
            self.document = (
                document
                if document is not None
                else {"schema_version": 1, "revision": 0, "acknowledgements": {}, "audit": []}
            )
            self.available = True
            self.error = None

    def _snapshot(self):
        source = self.source.snapshot()
        available = self.available and source["available"]
        alerts = source["alerts"] if available else []
        for alert in alerts:
            alert["condition_status"] = alert["status"]
            # The operations ledger is a separate strict read contract: B2
            # recovery facts stay in the alerting contract and never leak here
            # (same whitelist discipline as the Card's _rememberResolved import).
            alert.pop("recovery_action_status", None)
            ack = deepcopy(self.document["acknowledgements"].get(alert["id"]))
            alert["acknowledgement"] = ack
            if ack and alert["status"] == "active":
                alert["status"] = "acknowledged"
        return {
            "schema_version": 1,
            "revision": self.document["revision"],
            "source_revision": source["revision"],
            "available": self.available and source["available"],
            "error": None if available else self.error or "source_unavailable",
            "alerts": alerts,
            "audit": deepcopy(self.document["audit"]) if available else [],
        }

    async def async_snapshot(self, *, admission=None):
        async with self.source.lock, self.lock:
            if admission is not None:
                await admission()
            return self._snapshot()

    async def async_acknowledge(
        self, alert_id, expected_revision, request_id, *, actor_user_id, admission=None
    ):
        for value in (alert_id, request_id, actor_user_id):
            _identifier(value)
        _revision(expected_revision)
        async with self.source.lock, self.lock:
            # Trusted admission follows every serialization wait and precedes
            # protected projection, receipt lookup and physical I/O.
            if admission is not None:
                await admission()
            if not self.available or not self.source.snapshot()["available"]:
                raise StorageError("Storage unavailable")
            prior = next((a for a in self.document["audit"] if a["request_id"] == request_id), None)
            if prior is not None:
                if (prior["alert_id"], prior["actor_user_id"], prior["expected_revision"]) != (
                    alert_id,
                    actor_user_id,
                    expected_revision,
                ):
                    raise ValidationError("Invalid operation data")
                return {
                    "operation": deepcopy(prior),
                    "snapshot": self._snapshot(),
                    "replayed": True,
                }
            if expected_revision != self.document["revision"]:
                raise ConflictError("Revision conflict; refresh before saving")
            if not any(
                a["id"] == alert_id and a["status"] == "active"
                for a in self.source.document["alerts"]
            ):
                raise ValidationError("Invalid operation data")
            _require(self.document["revision"] < MAX_REVISION)
            candidate = deepcopy(self.document)
            retained_ids = {a["id"] for a in self.source.document["alerts"]}
            candidate["acknowledgements"] = {
                key: value
                for key, value in candidate["acknowledgements"].items()
                if key in retained_ids
            }
            try:
                seconds = self.clock()
                _require(finite(seconds) and 0 <= seconds <= 253402300799)
                now = timestamp(seconds)
                if candidate["audit"]:
                    _require(_utc(now) >= _utc(candidate["audit"][-1]["occurred_at"]))
            except Exception:
                raise ValidationError("Invalid operation clock") from None
            candidate["revision"] += 1
            already = alert_id in candidate["acknowledgements"]
            if not already:
                candidate["acknowledgements"][alert_id] = {
                    "actor_user_id": actor_user_id,
                    "acknowledged_at": now,
                    "request_id": request_id,
                }
            operation = {
                "request_id": request_id,
                "alert_id": alert_id,
                "actor_user_id": actor_user_id,
                "action": "acknowledge",
                "expected_revision": expected_revision,
                "revision": candidate["revision"],
                "occurred_at": now,
                "outcome": "already_acknowledged" if already else "acknowledged",
            }
            candidate["audit"].append(operation)
            candidate["audit"] = candidate["audit"][-MAX_AUDIT:]
            candidate = validate_document(candidate, retained_ids)
            try:
                await self.store.async_save(deepcopy(candidate))
            except asyncio.CancelledError:
                self.available = False
                self.error = "storage_unavailable"
                raise
            except Exception:
                self.available = False
                self.error = "storage_unavailable"
                raise StorageError("Storage unavailable") from None
            self.document = candidate
            return {
                "operation": deepcopy(operation),
                "snapshot": self._snapshot(),
                "replayed": False,
            }
