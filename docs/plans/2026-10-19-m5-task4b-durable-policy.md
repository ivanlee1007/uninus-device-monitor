# M5 Task 4B Durable Policy Engine Plan

> **For Hermes:** Use subagent-driven-development, strict vertical TDD, independent SPEC then quality review.

**Goal:** Implement the independently testable durable policy engine without wiring HA, source dispatch, services or Card yet.

**Architecture:** Reuse the reviewed Task4A pure model and existing source engine. A separate policy ledger atomically contains policy/closure metadata, audit, request fingerprints and committed clock high-water. Locks are source → policy; future combined v2 projection adds acknowledgement lock between them. Source/ack v1 formats remain unchanged.

**Tech Stack:** Python >=3.11, asyncio, injected Store/source/clock/device existence probe; no Home Assistant imports. Baseline is reviewed/CI-green `345e16f6155d27f53b9e0ed027b8466703a3ad41`.

## Scope and files

Only new `custom_components/uninus_device_monitor/operation_policy_engine.py` and `tests/test_operation_policy_engine.py`. Reuse `operation_policy.py`, `alerting.ValidationError/ConflictError/StorageError`, source `lock`, `document`, `snapshot()`. No modification of existing runtime/API/Card/policy module, no deployment/commit by implementer. It remains **unwired**, not delivered muting.

## Frozen internal API

- `OperationPolicyEngine(store, alert_engine, *, clock=time.time, device_exists=None)`; own `lock`, `document`, `available`, `error`. Device existence probe is trusted synchronous bool-returning dependency; absence/lookup failure never authorizes a new device mute.
- `async_load()`, `async_snapshot()`.
- `async_set_suppression(scope,target_id,duration_seconds,expected_revision,request_id,*,actor_user_id)`.
- `async_clear_suppression(scope,target_id,expected_revision,request_id,*,actor_user_id)`.
- `async_close_alert(alert_id,confirm_condition_active,reason,expected_revision,request_id,*,actor_user_id)`.
- `async_expire_due()` for system maintenance.
- Internal `_async_retire_rule_under_source_lock(rule_id)` for the future common rule writer. Caller already holds source lock; acquire only policy lock. Current user choice ends the rule mute on every accepted edit/delete/recreation attempt; this stage does not attach the hook.
- Optional internal `_async_decide_under_source_lock(context,*,device_id=None)` uses only policy lock and the pure decision; it may be included if needed by tests, but no dispatcher/source attachment. Context must match current source record and caller provides confirmed current registry mapping. Lifecycle/state is rechecked after awaited persistence.

Public methods take source → policy locks. Do not call public snapshot while already holding source lock. Snapshot exact keys: schema_version=1,revision,source_revision,available,error,clock_floor,policies,closures,audit; policies is an independently copied deterministically ordered list, closures map, audit bounded list. Unavailable snapshots return no cached operable policy/closure/audit data. This is an internal policy snapshot, NOT operations_v1/v2 public feed.

## Exact persisted document

`{schema_version:1, revision, clock_floor, policies, closures, audit}`.

- revision strict int 0..existing MAX_REVISION (`2**53-2`), no bool/coercion; reject insufficient revision space before I/O.
- clock_floor canonical bounded UTC string; initial floor is Unix epoch. Successful human/system commit advances to the current validated server UTC, never decreases.
- policies map key is exact `scope:target_id`, value is Task4A policy record. Scope capacities remain incident500/device500/rule100. Expired policies are removed only via a durable system maintenance commit before inactivity is published. Do not evict a still-effective policy.
- closures map incident ID → Task4A closure, <=500. Retain source-retained closures, prune only source-evicted entries during successful commits; do not drop active closures for capacity.
- audit exact fields: request_id,actor_kind,actor_user_id,action,target,parameters,expected_revision,revision,occurred_at,outcome. Target always exact `{scope,target_id}`; close uses incident scope.
- Human actions: set_suppression (`parameters={duration_seconds}`, outcome=set), clear_suppression (`parameters={}`, outcome=cleared/already_clear), close_alert (`parameters={confirm_condition_active:true,reason}`, outcome=closed/already_closed). Human request/actor are strict IDs. No-op successful human actions still commit one audit row/revision; first closure metadata stays unchanged.
- System expiry: expire_suppression, actor_kind=system, request/user null, parameters exact `{policy_id,expires_at}`, outcome=expired. One row per expired policy, increasing revision per row; one verified Store save for the entire batch, retain last500 rows. Avoid an unbounded list of expired IDs in every audit row.
- System rule retirement: retire_rule, null human IDs, parameters `{cause:rule_write_attempt}`, outcome=retired. This records policy retirement due to a source change *attempt*, not a claim that a second source Store committed. No retained rule policy means no retirement write.
- Audit retains last500, consecutive revisions with last revision equal document revision, expected revision each row=previous revision; valid action/target/parameter/outcome combinations; finite chronology and floor. Crosslink still-retained original human rows to policy/closure metadata. A valid old original row may have aged out. No duplicate human request IDs; no reused active metadata request ID to create an unrelated record after its audit aged out.

Validate exact root/nested types, keys, UTC/calendar/microseconds, caps, duplicate identities, revision chronology and metadata crosslinks. Missing Store is distinct from corrupt/unsupported Store; only None means absence. Do not reject legitimate orphan/dormant policies merely because a source target disappeared after their commit; new mutations still validate current targets. Every input/candidate/result/Store argument must be independently copied.

## Mutation and clock ordering

1. Strict input validation, lock source→policy, require healthy loaded subsystem and usable source. Resolve trusted device probe only after engine admission. Actual HA AuthManager validation is future 4C, not caller payload.
2. Check retained request fingerprint for actor/action/exact target/exact parameters/expected revision; mismatch rejects generically with zero command I/O and no original actor disclosure.
3. Reconcile due expiry durably before returning an available projection or applying new CAS. Recheck retained request after maintenance: if its receipt aged out due to system audit pruning, reject as expired/conflict rather than execute it again.
4. Exact replay returns retained original operation + CURRENT snapshot, no command re-execution, no new expiry. Independent due-expiry maintenance may legitimately write its own system rows; never count that as a replayed set/close or conceal it in human audit.
5. New request CAS after maintenance, then current-target validation: incident must be current active; rule current source rule; device trusted canonical existence. Clear permits a retained orphan/dormant policy even if target disappeared; without a retained policy, already-clear needs a valid current target. New manual close always needs active/condition_met, explicit true confirmation and strict reason, including repeated new requests.
6. Build bounded candidate+audit, validate, await one save (transport contract promises verified durability), then publish. None return value alone is not a true HA filesystem proof; real GuardedStore wiring and fault probes remain 4C.
7. Save exception/cancellation makes engine unavailable; no optimistic publish or rollback guessing. Drain/await semantics must keep locks until the actual injected save settles if shielding is used. Uncertain on-disk commit can later be reconciled only by explicit reload and exact receipt.

Clock is injected trusted server Unix seconds, converted through the existing canonical timestamp helper and strict pure UTC validation. Reject bool/nonfinite/out-of-range. Keep an in-memory observed high-water; a regression below observed or persisted floor makes the subsystem unavailable, blocking writes/notification decisions, not silently unmuting. Across restart only the persisted floor is available; do not claim detection of arbitrary offline rollback still above that floor. Durable expiration removes the policy and advances floor before returning inactive, so already-committed expired policies cannot resurrect after reload. Never reconstruct remaining TTL as now+original duration.

Source pause/stop/unavailable denies admission. If it occurs during a durable save, preserve the verified commit but return an unavailable projection and never a new allow decision; do not undo committed data or restart source. Existing source and ack documents must remain untouched.

## Required vertical RED→GREEN slices

1. New empty load/strict unsupported/corrupt schema and unavailable projection; standalone import has zero HA effects.
2. Durable set/clear single save, independent current projection, scope bounds/overlap and first expiry timestamps.
3. CAS race and retained replay, changed actor/parameters/target fingerprints, no duplicate execution/expiry extension; exact restart replay.
4. Close eligibility, explicit confirmation/reason, first actor/time retained; source unavailable/recovered precedence; source eviction pruning/capacity.
5. Expiry equality/microseconds, atomic multi-policy expiry, system audit bounds/chronology, 500/501 request retention, MAX_REVISION exhaustion, clock rollback and reload/no resurrection.
6. Rule retirement under held source lock (no deadlock), other scopes preserved, same-ID recreation not restoring retired mute; no attached writer claim.
7. Failed/uncertain/cancelled load/save, mutation racing snapshot/source recovery/pause; all locks released appropriately, no publish on unverified failure, reload reconciliation.
8. Exact configured capacities N/N+1 (500/100/500), bounded memory latest-value Store rather than retaining every candidate, deep-copy and malformed ledger cases.

Each behavior must have real assertion RED before minimal GREEN. Already-green boundary probes are coverage, not RED. Existing full pure suite, both pinned Core regressions, Node/owned Chrome gates, active-code Ruff/format/compile/diff and independent spec→quality follow. Whole-repo Ruff has 62 baseline diagnostics in two immutable Task3 replay drivers; do not edit frozen evidence or claim global lint clean.
