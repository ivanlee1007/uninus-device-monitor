"""Unwired independent policy ledger. No runtime registration or HA imports."""

import asyncio
import time
from copy import deepcopy

from .alerting import ConflictError, StorageError, ValidationError, finite, timestamp
from .operation_policy import (
    TTL_SOURCES,
    _identifier,
    _require,
    _utc,
    can_manual_close,
    create_policy,
    validate_closure,
    validate_policies,
)
from .operations import MAX_AUDIT, MAX_REVISION, _revision

EPOCH = "1970-01-01T00:00:00+00:00"


def _empty():
    return dict(schema_version=1, revision=0, clock_floor=EPOCH, policies={}, closures={}, audit=[])


def validate_document(data, retained_ids=()):
    """Validate the entire ledger before publishing it."""
    _require(type(data) is dict and set(data) == set(_empty()))
    _require(type(data["schema_version"]) is int and data["schema_version"] == 1)
    _revision(data["revision"])
    floor = _utc(data["clock_floor"])
    _require(floor.isoformat() == data["clock_floor"])
    _require(type(data["policies"]) is dict)
    rows = validate_policies(list(data["policies"].values()))
    for key, policy in data["policies"].items():
        _require(key == policy["scope"] + ":" + policy["target_id"])
        _require(_utc(policy["created_at"]) <= floor)
    closures = data["closures"]
    _require(type(closures) is dict and len(closures) <= 500)
    for incident_id, metadata in closures.items():
        _identifier(incident_id)
        validate_closure(metadata)
        _require(_utc(metadata["closed_at"]) <= floor)
    _require(len({m["request_id"] for m in closures.values()}) == len(closures))
    _require(not ({m["request_id"] for m in closures.values()} & {p["request_id"] for p in rows}))
    audit = data["audit"]
    _require(type(audit) is list and len(audit) == min(data["revision"], MAX_AUDIT))
    requests = {}
    last = _utc(EPOCH)
    for index, row in enumerate(audit, data["revision"] - len(audit) + 1):
        _require(
            type(row) is dict
            and set(row)
            == {
                "request_id",
                "actor_kind",
                "actor_user_id",
                "action",
                "target",
                "parameters",
                "expected_revision",
                "revision",
                "occurred_at",
                "outcome",
            }
        )
        _revision(row["revision"])
        _revision(row["expected_revision"])
        _require(row["revision"] == index and row["expected_revision"] == index - 1)
        occurred = _utc(row["occurred_at"])
        _require(last <= occurred <= floor)
        last = occurred
        _require(type(row["actor_kind"]) is str and row["actor_kind"] in ("human", "system"))
        if row["actor_kind"] == "human":
            _identifier(row["request_id"])
            _identifier(row["actor_user_id"])
            _require(row["request_id"] not in requests)
            requests[row["request_id"]] = row
        else:
            _require(row["request_id"] is None and row["actor_user_id"] is None)
        _target(row["target"])
        _require(type(row["action"]) is str and type(row["outcome"]) is str)
        _require(type(row["parameters"]) is dict)
        if row["actor_kind"] == "system":
            if row["action"] == "expire_suppression":
                _require(row["outcome"] == "expired")
                _require(set(row["parameters"]) == {"policy_id", "expires_at"})
                _identifier(row["parameters"]["policy_id"])
                _require(_utc(row["parameters"]["expires_at"]) <= occurred)
            else:
                _require(row["action"] == "retire_rule" and row["outcome"] == "retired")
                _require(row["target"]["scope"] == "rule")
                _require(row["parameters"] == {"cause": "rule_write_attempt"})
        elif row["action"] == "set_suppression":
            _require(row["outcome"] == "set")
            parameters = row["parameters"]
            _suppression_parameters(parameters)
            # B4: the optional sibling linkage is recorded sparsely; legacy
            # duration-only rows from before B4 stay valid without quarantine.
            if "include_siblings" in parameters:
                _require(
                    parameters["include_siblings"] is True
                    and row["target"]["scope"] == "rule"
                )
        elif row["action"] == "clear_suppression":
            _require(row["outcome"] in ("cleared", "already_clear") and row["parameters"] == {})
        else:
            _require(row["action"] == "close_alert" and row["target"]["scope"] == "incident")
            _require(row["outcome"] in ("closed", "already_closed"))
            _require(set(row["parameters"]) == {"confirm_condition_active", "reason"})
            _require(row["parameters"]["confirm_condition_active"] is True)
            validate_closure(
                dict(
                    actor_user_id=row["actor_user_id"],
                    request_id=row["request_id"],
                    closed_at=row["occurred_at"],
                    reason=row["parameters"]["reason"],
                )
            )
    current_metadata_ids = {p["policy_id"] for p in rows} | {
        c["request_id"] for c in closures.values()
    }
    expired_ids = set()
    for row in audit:
        if row["action"] == "expire_suppression":
            policy_id = row["parameters"]["policy_id"]
            _require(policy_id not in current_metadata_ids and policy_id not in expired_ids)
            expired_ids.add(policy_id)
            original = requests.get(policy_id)
            if original is not None:
                _require(original["action"] == "set_suppression")
                _require(original["target"] == row["target"])
                policy = create_policy(
                    scope=original["target"]["scope"],
                    target_id=original["target"]["target_id"],
                    actor_user_id=original["actor_user_id"],
                    request_id=policy_id,
                    created_at=original["occurred_at"],
                    duration_seconds=original["parameters"]["duration_seconds"],
                )
                _require(policy["expires_at"] == row["parameters"]["expires_at"])
    for policy in rows:
        original = requests.get(policy["request_id"])
        if original is not None:
            _require(original["action"] == "set_suppression")
            _require(
                original["target"] == dict(scope=policy["scope"], target_id=policy["target_id"])
            )
            _require(original["actor_user_id"] == policy["actor_user_id"])
            _require(original["occurred_at"] == policy["created_at"])
            _require(
                create_policy(
                    scope=policy["scope"],
                    target_id=policy["target_id"],
                    actor_user_id=policy["actor_user_id"],
                    created_at=policy["created_at"],
                    duration_seconds=original["parameters"]["duration_seconds"],
                    request_id=policy["request_id"],
                )
                == policy
            )
        else:
            _require(data["revision"] > MAX_AUDIT)
            _require(_utc(policy["created_at"]) <= _utc(audit[0]["occurred_at"]))
    for incident_id, metadata in closures.items():
        original = requests.get(metadata["request_id"])
        if original is not None:
            _require(original["action"] == "close_alert" and original["outcome"] == "closed")
            _require(original["target"] == dict(scope="incident", target_id=incident_id))
            _require(
                metadata
                == dict(
                    actor_user_id=original["actor_user_id"],
                    closed_at=original["occurred_at"],
                    request_id=original["request_id"],
                    reason=original["parameters"]["reason"],
                )
            )
        else:
            _require(data["revision"] > MAX_AUDIT)
            _require(_utc(metadata["closed_at"]) <= _utc(audit[0]["occurred_at"]))
    if data["revision"] == 0:
        _require(not rows and not data["closures"] and data["clock_floor"] == EPOCH)
    _validate_history(data, retained_ids)
    return deepcopy(data)


def _validate_history(data, retained_ids):
    """Replay only known tail transitions; never invent a pruned original receipt."""
    known_policies = {}
    known_closures = {}
    seen_closures = set()
    complete = data["revision"] <= MAX_AUDIT
    for row in data["audit"]:
        scope, target_id = row["target"]["scope"], row["target"]["target_id"]
        key = scope + ":" + target_id
        action = row["action"]
        if action == "set_suppression":
            known_policies[key] = create_policy(
                scope=scope,
                target_id=target_id,
                actor_user_id=row["actor_user_id"],
                created_at=row["occurred_at"],
                request_id=row["request_id"],
                duration_seconds=row["parameters"]["duration_seconds"],
            )
        elif action in ("clear_suppression", "expire_suppression", "retire_rule"):
            if key in known_policies or complete:
                prior = known_policies.get(key)
                if action == "clear_suppression":
                    _require((prior is not None) == (row["outcome"] == "cleared"))
                else:
                    _require(prior is not None)
                    if action == "expire_suppression":
                        _require(
                            row["parameters"]
                            == dict(policy_id=prior["policy_id"], expires_at=prior["expires_at"])
                        )
            known_policies[key] = None
        else:
            if row["outcome"] == "closed":
                _require(target_id not in seen_closures)
                known_closures[target_id] = dict(
                    actor_user_id=row["actor_user_id"],
                    request_id=row["request_id"],
                    closed_at=row["occurred_at"],
                    reason=row["parameters"]["reason"],
                )
            else:
                _require(not complete or target_id in known_closures)
                metadata = known_closures.get(target_id) or data["closures"].get(target_id)
                if metadata is not None:
                    _require(metadata["request_id"] != row["request_id"])
                    _require(_utc(metadata["closed_at"]) <= _utc(row["occurred_at"]))
            seen_closures.add(target_id)
            if target_id in retained_ids:
                _require(target_id in data["closures"])
    for key, policy in known_policies.items():
        _require(data["policies"].get(key) == policy)
    for target_id, metadata in known_closures.items():
        if target_id in data["closures"]:
            _require(data["closures"][target_id] == metadata)


def _duration(value):
    _require(type(value) is int and 60 <= value <= 604800)


def _suppression_parameters(parameters):
    """Accept duration-only, B1 ttl_source, and B4 include_siblings shapes."""
    _require(type(parameters) is dict)
    keys = set(parameters)
    base = {"duration_seconds"}
    _require(keys in (base, base | {"ttl_source"}, base | {"include_siblings"},
                      base | {"ttl_source", "include_siblings"}))
    _duration(parameters["duration_seconds"])
    if "ttl_source" in parameters:
        _require(
            type(parameters["ttl_source"]) is str and parameters["ttl_source"] in TTL_SOURCES
        )
    if "include_siblings" in parameters:
        # Sparse linkage: present only when explicitly enabled.
        _require(parameters["include_siblings"] is True)


def _target(target):
    _require(type(target) is dict and set(target) == {"scope", "target_id"})
    _require(type(target["scope"]) is str and target["scope"] in ("incident", "device", "rule"))
    _identifier(target["target_id"], rule=target["scope"] == "rule")


class OperationPolicyEngine:
    """Locks source → policy; trusted actor identity is a future adapter duty.

    UTC is a trusted injected server clock. Observed rollback quarantines the
    ledger. On restart only committed clock_floor survives; an offline rollback
    still above that floor cannot be detected. Store success must mean verified
    persistence; this isolated component does not establish HA filesystem proof.
    Plain awaited transport follows OperationEngine cancellation semantics (no
    shielded background I/O, no optimistic publish on unknown commit outcome).
    """

    def __init__(self, store, alert_engine, *, clock=time.time, device_exists=None):
        self.store = store
        self.source = alert_engine
        self.clock = clock
        self.device_exists = device_exists
        self.lock = asyncio.Lock()
        self.document = _empty()
        self.available = False
        self.error = None
        self._observed = _utc(EPOCH)

    async def async_load(self):
        async with self.source.lock, self.lock:
            self.available = False
            try:
                data = await self.store.async_load()
                candidate = (
                    _empty() if data is None else validate_document(data, self._retained_ids())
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
            try:
                self._now(floor=candidate["clock_floor"])
            except ValidationError:
                return
            self.document = candidate
            self.available = True
            self.error = None

    def _snapshot(self):
        source = self.source.snapshot()
        available = self.available and source["available"]
        return dict(
            schema_version=1,
            revision=self.document["revision"],
            source_revision=source["revision"],
            available=available,
            error=None if available else self.error or "source_unavailable",
            clock_floor=self.document["clock_floor"],
            policies=[
                deepcopy(self.document["policies"][k]) for k in sorted(self.document["policies"])
            ]
            if available
            else [],
            closures=deepcopy(self.document["closures"]) if available else {},
            audit=deepcopy(self.document["audit"]) if available else [],
        )

    def _admit(self):
        if not self.available or not self.source.snapshot()["available"]:
            raise StorageError("Storage unavailable") from None

    def _now(self, *, floor=None):
        try:
            seconds = self.clock()
            _require(finite(seconds) and 0 <= seconds <= 253402300799)
            now = timestamp(seconds)
            parsed = _utc(now)
            committed_floor = self.document["clock_floor"] if floor is None else floor
            _require(parsed >= self._observed and parsed >= _utc(committed_floor))
            self._observed = parsed
            return now
        except Exception:
            self.available = False
            self.error = "clock_invalid"
            raise ValidationError("Invalid operation clock") from None

    def _current_target(self, target):
        scope, target_id = target["scope"], target["target_id"]
        if scope == "incident":
            valid = any(
                a["id"] == target_id and a["status"] == "active"
                for a in self.source.document["alerts"]
            )
        elif scope == "rule":
            valid = any(r["id"] == target_id for r in self.source.document["rules"])
        else:
            try:
                valid = self.device_exists is not None and self.device_exists(target_id) is True
            except Exception:
                valid = False
        _require(valid)

    def _row(
        self, candidate, *, request_id, actor_user_id, action, target, parameters, now, outcome
    ):
        _require(candidate["revision"] < MAX_REVISION)
        previous = candidate["revision"]
        candidate["revision"] += 1
        candidate["clock_floor"] = now
        row = dict(
            request_id=request_id,
            actor_kind="system" if request_id is None else "human",
            actor_user_id=actor_user_id,
            action=action,
            target=deepcopy(target),
            parameters=deepcopy(parameters),
            expected_revision=previous,
            revision=candidate["revision"],
            occurred_at=now,
            outcome=outcome,
        )
        candidate["audit"] = (candidate["audit"] + [row])[-MAX_AUDIT:]
        return row

    async def _save(self, candidate):
        candidate = validate_document(candidate, self._retained_ids())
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

    async def _expire(self, now):
        due = [
            (key, policy)
            for key, policy in sorted(self.document["policies"].items())
            if _utc(now) >= _utc(policy["expires_at"])
        ]
        if not due:
            return
        _require(self.document["revision"] <= MAX_REVISION - len(due))
        candidate = self._candidate()
        for key, policy in due:
            del candidate["policies"][key]
            self._row(
                candidate,
                request_id=None,
                actor_user_id=None,
                action="expire_suppression",
                target=dict(scope=policy["scope"], target_id=policy["target_id"]),
                parameters=dict(policy_id=policy["policy_id"], expires_at=policy["expires_at"]),
                now=now,
                outcome="expired",
            )
        await self._save(candidate)

    async def _settle(self):
        """Drain at most the locked entry policy count, resampling after each save.

        Each saving pass removes at least one policy and adds none. Source and
        policy locks exclude new policies, so even a clock advancing on every
        save needs at most N saves plus one final no-I/O sample (N <= 1100).
        """
        for _ in range(len(self.document["policies"]) + 1):
            self._admit()
            now = self._now()
            if not any(
                _utc(now) >= _utc(p["expires_at"]) for p in self.document["policies"].values()
            ):
                return now
            try:
                await self._expire(now)
            except ValidationError:
                self.available = False
                self.error = self.error or "maintenance_unavailable"
                raise
        self.available = False
        self.error = "maintenance_unavailable"
        raise StorageError("Storage unavailable") from None

    async def _prepare(
        self,
        action,
        target,
        parameters,
        expected_revision,
        request_id,
        actor_user_id,
        expected_source_revision=None,
    ):
        self._admit()
        prior = self._receipt(
            action, target, parameters, expected_revision, request_id, actor_user_id
        )
        if prior is None and expected_source_revision is not None:
            _revision(expected_source_revision)
            if expected_source_revision != self.source.document["revision"]:
                raise ConflictError("Source revision conflict; refresh before saving") from None
        now = await self._settle()
        self._admit()
        if prior is not None:
            retained = self._receipt(
                action, target, parameters, expected_revision, request_id, actor_user_id
            )
            if retained is None:
                raise ConflictError("Request expired; refresh before saving") from None
        else:
            self._cas(expected_revision, request_id)
        return prior, now

    async def async_expire_due(self):
        async with self.source.lock, self.lock:
            self._admit()
            await self._settle()
            return self._snapshot()

    def _receipt(self, action, target, parameters, expected_revision, request_id, actor_user_id):
        prior = next((r for r in self.document["audit"] if r["request_id"] == request_id), None)
        if prior is not None:
            _require(
                (
                    prior["action"],
                    prior["target"],
                    prior["parameters"],
                    prior["expected_revision"],
                    prior["actor_user_id"],
                )
                == (action, target, parameters, expected_revision, actor_user_id)
            )
        return prior

    def _cas(self, expected_revision, request_id):
        if expected_revision != self.document["revision"]:
            raise ConflictError("Revision conflict; refresh before saving") from None
        _require(not any(p["request_id"] == request_id for p in self.document["policies"].values()))
        _require(not any(c["request_id"] == request_id for c in self.document["closures"].values()))

    async def _result(self, row, *, replayed=False):
        snapshot = await self._projection()
        if replayed and not any(
            r["request_id"] == row["request_id"] for r in self.document["audit"]
        ):
            raise ConflictError("Request expired; refresh before saving") from None
        return dict(operation=deepcopy(row), snapshot=snapshot, replayed=replayed)

    async def async_set_suppression(
        self,
        scope,
        target_id,
        duration_seconds,
        expected_revision,
        request_id,
        *,
        actor_user_id,
        expected_source_revision=None,
        admission=None,
        ttl_source=None,
        include_siblings=False,
    ):
        target = dict(scope=scope, target_id=target_id)
        _target(target)
        _duration(duration_seconds)
        if ttl_source is not None:
            _require(type(ttl_source) is str and ttl_source in TTL_SOURCES)
        _revision(expected_revision)
        _identifier(request_id)
        _identifier(actor_user_id)
        # The sibling linkage only exists for rule pauses and is recorded
        # sparsely in the audit parameters; the policy row shape never changes.
        _require(type(include_siblings) is bool and (not include_siblings or scope == "rule"))
        parameters = dict(duration_seconds=duration_seconds)
        if ttl_source is not None:
            parameters["ttl_source"] = ttl_source
        if include_siblings:
            parameters["include_siblings"] = True
        async with self.source.lock, self.lock:
            # _prepare can persist expiry maintenance: authorize before it.
            if admission is not None:
                await admission()
            prior, now = await self._prepare(
                "set_suppression",
                target,
                parameters,
                expected_revision,
                request_id,
                actor_user_id,
                expected_source_revision,
            )
            if prior is not None:
                return await self._result(prior, replayed=True)
            self._current_target(target)
            candidate = self._candidate()
            candidate["policies"][scope + ":" + target_id] = create_policy(
                scope=scope,
                target_id=target_id,
                duration_seconds=duration_seconds,
                created_at=now,
                request_id=request_id,
                actor_user_id=actor_user_id,
            )
            row = self._row(
                candidate,
                request_id=request_id,
                actor_user_id=actor_user_id,
                action="set_suppression",
                target=target,
                parameters=parameters,
                now=now,
                outcome="set",
            )
            await self._save(candidate)
            return await self._result(row)

    async def async_clear_suppression(
        self,
        scope,
        target_id,
        expected_revision,
        request_id,
        *,
        actor_user_id,
        expected_source_revision=None,
        admission=None,
    ):
        target = dict(scope=scope, target_id=target_id)
        _target(target)
        _revision(expected_revision)
        _identifier(request_id)
        _identifier(actor_user_id)
        async with self.source.lock, self.lock:
            if admission is not None:
                await admission()
            prior, now = await self._prepare(
                "clear_suppression",
                target,
                {},
                expected_revision,
                request_id,
                actor_user_id,
                expected_source_revision,
            )
            if prior is not None:
                return await self._result(prior, replayed=True)
            key = scope + ":" + target_id
            if key not in self.document["policies"]:
                self._current_target(target)
            candidate = self._candidate()
            removed = candidate["policies"].pop(key, None)
            row = self._row(
                candidate,
                request_id=request_id,
                actor_user_id=actor_user_id,
                action="clear_suppression",
                target=target,
                parameters={},
                now=now,
                outcome="cleared" if removed is not None else "already_clear",
            )
            await self._save(candidate)
            return await self._result(row)

    def _retained_ids(self):
        return {a["id"] for a in self.source.document["alerts"]}

    def _candidate(self):
        candidate = deepcopy(self.document)
        retained = self._retained_ids()
        candidate["closures"] = {k: v for k, v in candidate["closures"].items() if k in retained}
        return candidate

    async def async_close_alert(
        self,
        alert_id,
        confirm_condition_active,
        reason,
        expected_revision,
        request_id,
        *,
        actor_user_id,
        admission=None,
    ):
        _identifier(alert_id)
        _identifier(request_id)
        _identifier(actor_user_id)
        _revision(expected_revision)
        _require(confirm_condition_active is True)
        validate_closure(
            dict(actor_user_id=actor_user_id, request_id=request_id, closed_at=EPOCH, reason=reason)
        )
        target = dict(scope="incident", target_id=alert_id)
        parameters = dict(confirm_condition_active=True, reason=reason)
        async with self.source.lock, self.lock:
            # _prepare can persist expiry maintenance: authorize before it.
            if admission is not None:
                await admission()
            prior, now = await self._prepare(
                "close_alert", target, parameters, expected_revision, request_id, actor_user_id
            )
            if prior is not None:
                return await self._result(prior, replayed=True)
            alert = next((a for a in self.source.document["alerts"] if a["id"] == alert_id), None)
            _require(alert is not None)
            _require(
                can_manual_close(
                    {k: alert[k] for k in ("id", "rule_id", "entity_id", "status", "reason")}
                )
            )
            candidate = self._candidate()
            already_closed = alert_id in candidate["closures"]
            if not already_closed:
                candidate["closures"][alert_id] = dict(
                    actor_user_id=actor_user_id, closed_at=now, request_id=request_id, reason=reason
                )
            row = self._row(
                candidate,
                request_id=request_id,
                actor_user_id=actor_user_id,
                action="close_alert",
                target=target,
                parameters=parameters,
                now=now,
                outcome="already_closed" if already_closed else "closed",
            )
            await self._save(candidate)
            return await self._result(row)

    async def _async_retire_rule_under_source_lock(self, rule_id):
        _identifier(rule_id, rule=True)
        async with self.lock:
            self._admit()
            now = await self._settle()
            self._admit()
            key = "rule:" + rule_id
            if key not in self.document["policies"]:
                return None
            candidate = self._candidate()
            del candidate["policies"][key]
            self._row(
                candidate,
                request_id=None,
                actor_user_id=None,
                action="retire_rule",
                target=dict(scope="rule", target_id=rule_id),
                parameters=dict(cause="rule_write_attempt"),
                now=now,
                outcome="retired",
            )
            await self._save(candidate)
            await self._settle()
            return None

    async def _projection(self):
        """Called with both locks held; never discard a verified human receipt."""
        if self.available and self.source.snapshot()["available"]:
            try:
                await self._settle()
            except (StorageError, ValidationError):
                self.available = False
                self.error = self.error or "maintenance_unavailable"
        return self._snapshot()

    async def async_snapshot(self, *, admission=None):
        async with self.source.lock, self.lock:
            if admission is not None:
                await admission()
            return await self._projection()
