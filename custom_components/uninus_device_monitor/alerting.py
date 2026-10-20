"""Bounded numeric alerting model. No Home Assistant imports or implicit actions."""

from __future__ import annotations

import asyncio
import math
import re
from copy import deepcopy
from datetime import UTC, datetime
from uuid import uuid4

SCHEMA_VERSION = 1
MAX_RULES = 100
MAX_ALERTS = 500
ALLOWED_ACTIONS = ["persistent_notification.create"]
DENIED_ACTION_DOMAINS = frozenset(
    {
        "alarm_control_panel",
        "automation",
        "button",
        "climate",
        "cover",
        "homeassistant",
        "light",
        "lock",
        "remote",
        "rest_command",
        "scene",
        "script",
        "shell_command",
        "switch",
    }
)
RULE_FIELDS = {
    "id",
    "name",
    "entity_id",
    "enabled",
    "operator",
    "threshold",
    "minimum",
    "maximum",
    "duration_seconds",
    "cooldown_seconds",
    "severity",
    "action",
}


class ConflictError(ValueError):
    """Optimistic revision no longer matches."""


class StorageError(RuntimeError):
    """Storage unavailable; never include provider exception details."""


class ValidationError(ValueError):
    """Invalid untrusted rule or stored document (message deliberately generic)."""


def _require(condition):
    if not condition:
        raise ValidationError("Invalid alerting data")


def plain_text(value, maximum):
    """Allow bounded literal text, not templates, control characters or URLs."""
    return (
        isinstance(value, str)
        and 1 <= len(value) <= maximum
        and bool(value.strip())
        and not any(ord(c) < 32 for c in value)
        and "{{" not in value
        and "{%" not in value
        and "://" not in value
    )


def finite(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def numeric_state(value):
    """HA string states are parsed independently from strict JSON configuration."""
    if type(value) is str and len(value) <= 255:
        try:
            value = float(value)
        except (ValueError, OverflowError):
            return None
    return float(value) if finite(value) else None


def validate_rule(source):
    _require(type(source) is dict and set(source) == RULE_FIELDS)
    rule = source
    _require(isinstance(rule["id"], str) and re.fullmatch(r"[a-z0-9_-]{1,64}", rule["id"]))
    _require(plain_text(rule["name"], 120))
    _require(
        isinstance(rule["entity_id"], str)
        and len(rule["entity_id"]) <= 255
        and re.fullmatch(r"[a-z_][a-z0-9_]*\.[a-z0-9_]+", rule["entity_id"])
    )
    _require(type(rule["enabled"]) is bool)
    _require(rule["operator"] in ("above", "below", "range"))
    if rule["operator"] == "range":
        _require(
            rule["threshold"] is None
            and finite(rule["minimum"])
            and finite(rule["maximum"])
            and rule["minimum"] < rule["maximum"]
        )
    else:
        _require(finite(rule["threshold"]) and rule["minimum"] is None and rule["maximum"] is None)
    for key, maximum in (("duration_seconds", 86400), ("cooldown_seconds", 604800)):
        _require(type(rule[key]) is int and 0 <= rule[key] <= maximum)
    _require(rule["severity"] in ("warning", "critical"))
    action = rule["action"]
    if action is not None:
        _require(type(action) is dict and set(action) == {"service", "data"})
        _require(isinstance(action["service"], str) and action["service"] in ALLOWED_ACTIONS)
        _require(action["service"].partition(".")[0] not in DENIED_ACTION_DOMAINS)
        data = action["data"]
        _require(type(data) is dict and {"message"} <= set(data) <= {"message", "title"})
        _require(plain_text(data["message"], 1000))
        _require("title" not in data or plain_text(data["title"], 120))
    return deepcopy(rule)


def breached(rule, value):
    if rule["operator"] == "above":
        return value > rule["threshold"]
    if rule["operator"] == "below":
        return value < rule["threshold"]
    return value < rule["minimum"] or value > rule["maximum"]


def timestamp(seconds):
    return datetime.fromtimestamp(seconds, UTC).isoformat()


ALERT_FIELDS = {
    "id",
    "rule_id",
    "entity_id",
    "name",
    "severity",
    "status",
    "opened_at",
    "updated_at",
    "resolved_at",
    "value",
    "reason",
    "action_status",
}


def _valid_timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        return False
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.tzinfo is not None and parsed.utcoffset().total_seconds() == 0
    except ValueError:
        return False


def validate_document(source):
    """Reject malformed/unsupported storage wholesale; never salvage and overwrite."""
    _require(
        type(source) is dict
        and set(source) == {"schema_version", "revision", "rules", "alerts", "cooldowns"}
    )
    _require(type(source["schema_version"]) is int and source["schema_version"] == SCHEMA_VERSION)
    _require(type(source["revision"]) is int and 0 <= source["revision"] < 2**53 - 1)
    _require(type(source["rules"]) is list and len(source["rules"]) <= MAX_RULES)
    rules = [validate_rule(rule) for rule in source["rules"]]
    rule_ids = {rule["id"] for rule in rules}
    _require(len(rule_ids) == len(rules))
    cooldowns = source["cooldowns"]
    _require(type(cooldowns) is dict and set(cooldowns) <= rule_ids)
    _require(all(finite(value) and 0 <= value <= 253402300799 for value in cooldowns.values()))
    alerts = source["alerts"]
    _require(type(alerts) is list and len(alerts) <= MAX_ALERTS)
    ids = set()
    active_rules = set()
    for alert in alerts:
        _require(type(alert) is dict and set(alert) == ALERT_FIELDS)
        _require(isinstance(alert["id"], str) and re.fullmatch(r"[a-f0-9]{32}", alert["id"]))
        _require(alert["id"] not in ids)
        ids.add(alert["id"])
        _require(
            isinstance(alert["rule_id"], str)
            and re.fullmatch(r"[a-z0-9_-]{1,64}", alert["rule_id"])
        )
        _require(
            isinstance(alert["entity_id"], str)
            and len(alert["entity_id"]) <= 255
            and re.fullmatch(r"[a-z_][a-z0-9_]*\.[a-z0-9_]+", alert["entity_id"])
        )
        _require(plain_text(alert["name"], 120) and alert["severity"] in ("warning", "critical"))
        _require(alert["status"] in ("active", "resolved") and finite(alert["value"]))
        _require(_valid_timestamp(alert["opened_at"]) and _valid_timestamp(alert["updated_at"]))
        _require(
            alert["reason"]
            in ("condition_met", "source_unavailable", "recovered", "rule_changed", "rule_deleted")
        )
        _require(
            alert["action_status"]
            in ("none", "pending", "succeeded", "failed", "suppressed", "interrupted")
        )
        if alert["status"] == "active":
            _require(
                alert["resolved_at"] is None
                and alert["rule_id"] in rule_ids
                and alert["rule_id"] not in active_rules
            )
            _require(
                any(
                    r["id"] == alert["rule_id"]
                    and r["enabled"]
                    and all(r[key] == alert[key] for key in ("entity_id", "name", "severity"))
                    for r in rules
                )
            )
            active_rules.add(alert["rule_id"])
        else:
            _require(_valid_timestamp(alert["resolved_at"]))
    return deepcopy(source)


class AlertEngine:
    """Serialize durable copy/save/publish transitions, independent of any UI."""

    def __init__(self, store, dispatch=None, *, execution_clock=None):
        self.store = store
        self.dispatch = dispatch
        self.notification_gate = None
        self.retire_rule_pause = None
        # Optional (UTC seconds, monotonic seconds) processing clock. Legacy pure
        # callers can continue driving both clocks with their evaluation arguments.
        self.execution_clock = execution_clock
        self.lock = asyncio.Lock()
        self.document = {
            "schema_version": SCHEMA_VERSION,
            "revision": 0,
            "rules": [],
            "alerts": [],
            "cooldowns": {},
        }
        self.available = False
        self.error = None
        self.pending = {}
        self.interrupted = set()
        self.stopped = False
        self.paused = False
        self.config_generation = 0
        self.mutating = set()
        self.rule_generations = {}
        self.next_rule_generation = 0
        self.cooldown_started = {}

    def observation_generation(self):
        """Capture synchronously with state/time, never after a queued task starts."""
        return {
            r["id"]: (self.config_generation, self.rule_generations.get(r["id"], 0))
            for r in self.document["rules"]
            if r["id"] not in self.mutating
        }

    async def _publish_config(self, document, rule_id):
        # Invalidate BEFORE the write yields: observations during I/O still see
        # the old document, and must not be relabelled as new configuration.
        # Other rules retain their duration and observation tokens.
        self.next_rule_generation += 1
        self.rule_generations[rule_id] = self.next_rule_generation
        self.mutating.add(rule_id)
        self.pending.pop(rule_id, None)
        try:
            await self._publish(document)
        finally:
            self.mutating.discard(rule_id)

    def stop(self):
        """Synchronous invalidation is visible even while a durable save awaits I/O."""
        self.stopped = True
        self.pending.clear()

    def snapshot(self):
        return {
            key: deepcopy(self.document[key])
            for key in ("schema_version", "revision", "rules", "alerts")
        } | {
            "available": self.available and not self.stopped and not self.paused,
            "error": "stopped" if self.stopped else "unloading" if self.paused else self.error,
            "allowed_actions": list(ALLOWED_ACTIONS),
        }

    async def async_load(self):
        async with self.lock:
            self.pending.clear()
            try:
                source = await self.store.async_load()
            except ValidationError:
                self.error = "storage_invalid"
                return
            except Exception:
                self.error = "storage_unavailable"
                return
            try:
                document = None if source is None else validate_document(source)
            except (ValidationError, TypeError, ValueError, OverflowError):
                self.error = "storage_invalid"
                return
            self.available = True
            if document is not None:
                self.document = document
                interrupted = deepcopy(document)
                for alert in interrupted["alerts"]:
                    if alert["action_status"] == "pending":
                        alert["action_status"] = "interrupted"
                if interrupted != document:
                    try:
                        await self._publish(interrupted)
                    except StorageError:
                        return

    async def _publish(self, document):
        # Drop oldest resolved history only. Active records are never evicted.
        excess = len(document["alerts"]) - MAX_ALERTS
        if excess > 0:
            retained = []
            for alert in document["alerts"]:
                if excess and alert["status"] == "resolved":
                    excess -= 1
                else:
                    retained.append(alert)
            _require(excess == 0)
            document["alerts"] = retained
        try:
            await self.store.async_save(deepcopy(document))
        except asyncio.CancelledError:
            # Disk I/O may have completed despite cancellation. Never evaluate or
            # dispatch again in this process with an uncertain durable revision.
            self.available = False
            self.error = "storage_unavailable"
            raise
        except Exception:
            self.available = False
            self.error = "storage_unavailable"
            raise StorageError("Storage unavailable") from None
        self.document = document

    def _check_revision(self, revision):
        _require(type(revision) is int and 0 <= revision <= 2**53 - 1)
        if not self.available or self.stopped or self.paused:
            raise StorageError("Storage unavailable")
        if revision != self.document["revision"]:
            raise ConflictError("Revision conflict; refresh before saving")

    @staticmethod
    def _resolve(document, rule_id, reason):
        now = datetime.now(UTC).isoformat()
        for alert in document["alerts"]:
            if alert["rule_id"] == rule_id and alert["status"] == "active":
                alert.update(status="resolved", reason=reason, updated_at=now, resolved_at=now)

    async def async_save_rule(self, source, expected_revision):
        rule = validate_rule(source)
        async with self.lock:
            self._check_revision(expected_revision)
            document = deepcopy(self.document)
            existing = next((r for r in document["rules"] if r["id"] == rule["id"]), None)
            _require(existing is not None or len(document["rules"]) < MAX_RULES)
            _require(existing == rule or document["revision"] < 2**53 - 2)
            if self.retire_rule_pause is not None:
                await self.retire_rule_pause(rule["id"])
                self._check_revision(expected_revision)
            if existing == rule:
                return self.snapshot()
            self._resolve(document, rule["id"], "rule_changed")
            document["rules"] = [r for r in document["rules"] if r["id"] != rule["id"]]
            document["rules"].append(rule)
            _require(document["revision"] < 2**53 - 2)
            document["revision"] += 1
            await self._publish_config(document, rule["id"])
            self.pending.pop(rule["id"], None)
            self.interrupted.discard(rule["id"])
            return self.snapshot()

    async def async_delete_rule(self, rule_id, expected_revision):
        _require(isinstance(rule_id, str) and re.fullmatch(r"[a-z0-9_-]{1,64}", rule_id))
        async with self.lock:
            self._check_revision(expected_revision)
            document = deepcopy(self.document)
            _require(any(r["id"] == rule_id for r in document["rules"]))
            _require(document["revision"] < 2**53 - 2)
            if self.retire_rule_pause is not None:
                await self.retire_rule_pause(rule_id)
                self._check_revision(expected_revision)
            self._resolve(document, rule_id, "rule_deleted")
            document["rules"] = [r for r in document["rules"] if r["id"] != rule_id]
            document["cooldowns"].pop(rule_id, None)
            _require(document["revision"] < 2**53 - 2)
            document["revision"] += 1
            await self._publish_config(document, rule_id)
            self.pending.pop(rule_id, None)
            self.cooldown_started.pop(rule_id, None)
            self.rule_generations.pop(rule_id, None)
            self.interrupted.discard(rule_id)
            return self.snapshot()

    async def async_evaluate(
        self,
        states,
        wall_time,
        monotonic_time,
        generation=None,
        *,
        rule_ids=None,
        reset_duration=False,
    ):
        if generation is None:
            generation = self.observation_generation()
        async with self.lock:
            if not self.available or self.stopped or self.paused:
                return
            document = deepcopy(self.document)
            execution_wall, execution_mono = (
                (wall_time, monotonic_time)
                if self.execution_clock is None
                else self.execution_clock()
            )
            now = timestamp(wall_time)
            actions = []
            current_generation = self.observation_generation()
            for rule in document["rules"]:
                rid = rule["id"]
                if rid not in generation or generation[rid] != current_generation.get(rid):
                    continue
                if rule_ids is not None and rid not in rule_ids:
                    continue
                if reset_duration:
                    self.pending.pop(rid, None)
                if rid not in self.cooldown_started and rid in document["cooldowns"]:
                    # Restart bridge only: UTC age is clamped to [0, cooldown].
                    # A future timestamp (arbitrary backward clock skew) incurs
                    # at most one full cooldown from this first observation.
                    age = min(
                        rule["cooldown_seconds"],
                        max(0, execution_wall - document["cooldowns"][rid]),
                    )
                    self.cooldown_started[rid] = execution_mono - age
                if not rule["enabled"]:
                    self.pending.pop(rid, None)
                    continue
                value = numeric_state(states.get(rule["entity_id"]))
                active = next(
                    (
                        a
                        for a in document["alerts"]
                        if a["rule_id"] == rid and a["status"] == "active"
                    ),
                    None,
                )
                if value is None:
                    self.interrupted.add(rid)
                    self.pending.pop(rid, None)
                    if active and active["reason"] != "source_unavailable":
                        active.update(reason="source_unavailable", updated_at=now)
                    continue
                self.interrupted.discard(rid)
                if not breached(rule, value):
                    self.pending.pop(rid, None)
                    if active:
                        active.update(
                            status="resolved",
                            reason="recovered",
                            resolved_at=now,
                            updated_at=now,
                            value=value,
                        )
                    continue
                if active:
                    if active["value"] != value or active["reason"] != "condition_met":
                        active.update(value=value, reason="condition_met", updated_at=now)
                    continue
                start = self.pending.setdefault(rid, monotonic_time)
                if monotonic_time - start < rule["duration_seconds"]:
                    continue
                self.pending.pop(rid, None)
                alert = {
                    "id": uuid4().hex,
                    "rule_id": rid,
                    "entity_id": rule["entity_id"],
                    "name": rule["name"],
                    "severity": rule["severity"],
                    "status": "active",
                    "opened_at": now,
                    "updated_at": now,
                    "resolved_at": None,
                    "value": value,
                    "reason": "condition_met",
                    "action_status": "none",
                }
                if rule["action"] is not None:
                    last_attempt = self.cooldown_started.get(rid)
                    if (
                        last_attempt is not None
                        and execution_mono - last_attempt < rule["cooldown_seconds"]
                    ):
                        alert["action_status"] = "suppressed"
                    else:
                        alert["action_status"] = "pending"
                        # Pending intent reserves a full cooldown on restart even
                        # if persistence stalls arbitrarily before dispatch. Completion
                        # replaces this conservative UTC anchor with the attempt time.
                        document["cooldowns"][rid] = 253402300799
                        actions.append((alert["id"], rid, rule["action"]))
                document["alerts"].append(alert)
            if document != self.document:
                await self._publish(document)
            for alert_id, rid, action in actions:
                invalidated = (
                    self.stopped
                    or self.paused
                    or generation.get(rid) != self.observation_generation().get(rid)
                )
                allowed = True
                if not invalidated and self.notification_gate is not None:
                    alert = next(a for a in self.document["alerts"] if a["id"] == alert_id)
                    try:
                        allowed = (
                            await self.notification_gate(
                                {
                                    "incident_id": alert_id,
                                    "rule_id": rid,
                                    "entity_id": alert["entity_id"],
                                    "generation": generation.get(rid),
                                }
                            )
                            is True
                        )
                    except Exception:
                        allowed = False
                    # Policy maintenance yields; invalidation still wins. No await
                    # may separate this final check from dispatcher entry.
                    invalidated = (
                        self.stopped
                        or self.paused
                        or generation.get(rid) != self.observation_generation().get(rid)
                    )
                attempt_wall, attempt_mono = (
                    (wall_time, monotonic_time)
                    if self.execution_clock is None
                    else self.execution_clock()
                )
                self.cooldown_started[rid] = attempt_mono
                status = "interrupted" if invalidated else "succeeded" if allowed else "suppressed"
                try:
                    if not invalidated and allowed:
                        if self.dispatch is None:
                            raise RuntimeError("No notification dispatcher")
                        await self.dispatch(deepcopy(action))
                except Exception:
                    status = "failed"
                completion = deepcopy(self.document)
                completion["cooldowns"][rid] = attempt_wall
                next(a for a in completion["alerts"] if a["id"] == alert_id)["action_status"] = (
                    status
                )
                await self._publish(completion)
