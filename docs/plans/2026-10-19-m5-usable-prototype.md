# M5 可用原型：範圍收斂與實作計畫

> **已由2026-10-20新產品目標取代當期優先順序。** 本文件保留舊原型的實作與證據語境，不再阻擋管理者監控清單、MQTT等來源選取及HA既有service告警；新開發以[CURRENT_PRODUCT_GOALS](../CURRENT_PRODUCT_GOALS.md)為準。舊原型部署授權不等於自動部署新行為，歷史CI／審查不代表新目標通過。

> For Hermes: use existing implementation, behavior-first changes and focused independent SPEC then quality. User explicitly permits reducing functionality to reach a usable prototype and forbids further scope expansion. Do not restart foundational design or reconstruct old evidence chains.

**Goal:** Deliver a working administrator workflow: acknowledge an alert, pause that alert's rule notifications for one hour, cancel that pause, and inspect basic actor/time/result records.

**Architecture:** Reuse the existing M4 evaluator, acknowledgement Card/native services, approved policy engine and verified Store. Only expose rule scope with a fixed3600-second TTL. Preserve v1 contracts; use a narrow additive policy-control interface if needed. No new generic framework, storage rewrite, dependency or distributed transaction.

**Tech Stack:** Existing Python/HA integration and bundled JS Card; existing isolated native Core pins and actual Card/Core bridge. Keep PR13 Draft and Issue6 open; no live deployment, merge, release or physical-device operation.

## Current authorization and superseded gates

The user's latest instruction authorizes reasonable functional cuts, prioritizes a usable prototype and forbids expansion. Earlier complete-M5 goals remain backlog, NOT prototype release blockers. It also permits the narrow existing-test synchronization correction needed to unblock CI: retain all safety assertions and original other39 methods, no production change for the harness fix. Do not ask the user to repeat that decision.

Current base790316e: production Store prerequisite passed isolated controller/SPEC/quality gates; exact-head Linux CI still fails one original stop-preflight test. Investigation proves a callback-queueing premise flaw under a controlled scheduler, not conclusive historical Linux attribution. Preserve the original CI failure and witness as evidence. Do not claim it was a production fix or that original CI was green.

## The prototype scope — frozen

### Include

1. Existing admin-only alert acknowledgement and trusted actor/time record.
2. On an alert's Card row, **「暫停此規則通知1小時」**, and **「取消暫停」**. Exactly one scope(rule) and one TTL(3600s), no custom duration selector.
3. Visible state/expiry and basic recent acknowledgement/policy actions with actor/time/result, bounded by existing ledger retention. No export or advanced history browser.
4. Real source observation/recovery/summary continue while muted. Only future notification dispatch is suppressed; no actual device changes.
5. Fixed expiry survives reload/restart as remaining absolute time; unmute/expiry do not replay old notifications or reset M4 cooldown/duration.
6. Editing/deleting the rule retires its pause, including accepted identical saves; recreation does not inherit. Reuse the existing retirement API, no cross-file rollback claims.
7. Existing admin authorization, exact request replay/CAS, durable-before-success and safe rejection remain. Limit concurrency checks to the actual shipped controls and retained invariants; no separate advanced collaboration feature.

### Important product correction from actual source inspection

M4 `AlertEngine.async_evaluate` updates an already-active incident and does not repeatedly notify for it (`alerting.py` active branch). A new notification intent is created for a newly opened incident. Therefore an incident-only snooze applied after the initial notification would normally be ineffective. The prototype's single pause control targets **the displayed alert's rule**, preventing subsequent new-incident notifications while paused. Label it honestly; do not add a repeating-notification feature or pretend to retract already-sent messages. This is the concrete meaning of the announced single-alert pause, not an additional scope.

### Defer — do not implement for prototype

- Device-level mute and a separate incident-snooze scope.
- Manual closure/rearm workflow.
- Optional recovery notification.
- Advanced history filtering/pagination/export, CSV and retention UI.
- Custom TTLs, bulk controls, additional dashboards, new presentation modes.
- M6 HACS release/packaging/install upgrades and broad cross-browser campaign.

Existing unwired support for deferred scopes may remain but is not exposed or advertised. Do not delete approved code merely to reduce source size. A full-M5-complete claim or closing Issue6 is not authorized by finishing this subset.

## Task 0 — unblock the existing CI test, no production changes

**File:** tests/ha_framework/test_operation_policy_store.py, only test_stopping_during_executor_preflight_still_has_zero_raw_calls plus necessary stdlib import.

Capture original case bytes and the genuine controlled scheduler failure as harness evidence. Replace queued-only STOP assumption with a bounded worker/loop barrier signaled after actual state application. Keep StorageError, zero raw calls, no final-write listener and state restoration assertions. Timeout fails, no sleep/skip/retry. Preserve other39 methods AST. Original blocking synthetic executor witness may correctly timeout against the barrier; do not label that as GREEN. Verify the repaired case with the real SDK and an explicit actual-state ordering trace. Both native115 suites, focused review, then new exact-head Linux CI. No new Store redesign.

## Task 1 — one narrow backend workflow, not more unwired layers

**Files:** existing __init__.py, alerting.py, alerting_ha.py, operations_ha.py or a single clearly bounded HA policy adapter if necessary; reuse operation_policy_engine.py and operation_policy_store_ha.py. Add native/pure regression tests only for changed behavior.

1. Reuse one canonical policy owner per active source runtime and the existing `alerting_setup_lock`; extend that same retained lock to unload rather than inventing a new lifecycle framework. Prepare source/load policy before the first notification-capable observation. Gate unavailable policy without dropping source observations/recovery/summary.
2. Gate actual durable pending-intent dispatch using rule/incident/entity context under existing source lock. Only the final current source/generation checks and native service handoff must be yield-free; do not derive identity from notification text. No Registry/device resolution is required for the exposed rule-only prototype.
3. Hook the existing common rule save/delete path after accepted CAS/validation and before persistence or unchanged return. Retire an existing rule pause durably; on failure reject the source mutation. Keep existing M4 identical-save revision/duration semantics.
4. Native admin-only set/clear services resolve the real AuthManager active non-system admin before target/store lookup; whitelist fixed rule scope and3600s TTL. Reject stale displayed rule/config revision as well as policy CAS. Preserve old v1 ack/feed shapes, use one narrow additive policy-state response rather than a full new workflow schema.
5. Read/control responses expose only rule policy state and bounded relevant basic audit. A failure never advertises a successful pause; no speculative rollback. Use existing expiry/clock/replay machinery, no new scheduler framework.

Behavioral sequence: real notification before pause; actual set through native service; recover then rebreach creates an alert but no notification; clear then later new incident can notify subject to unchanged cooldown; expiry and restart preserve meaning; edit/delete retires pause; denied user/stale request fails without disk or notification side effects. Use existing helpers instead of new extensive scenario infrastructure.

Do not publish a temporary permanent-deny-all or availability-only allow gate. Backend slice must actually deliver the rule-only policy decision before it is called complete.

### Frozen prototype wire contract

- New WS read command: `uninus_device_monitor/rule_notifications`, request only `{type}`. Return the existing policy engine snapshot shape unchanged (`schema_version`, `revision`, `source_revision`, `available`, `error`, `clock_floor`, `policies`, `closures`, `audit`). The prototype only creates rule policies; no closure/device/incident controls. Preserve all old ack v1 endpoints exactly.
- New response-only native services: `pause_rule_notifications` and `resume_rule_notifications`. Exact input keys: `rule_id`, `expected_source_revision`, `expected_revision`, `request_id`; no caller actor, scope, TTL, action or context. Pause always uses rule scope/3600s. `expected_revision` is policy revision, `expected_source_revision` is source configuration revision; validate source revision atomically under source lock before applying a new request. Do not reacquire source lock through a wrapper and deadlock existing engine methods.
- Response uses existing engine `{operation,snapshot,replayed}` inside native HA `{context,response}`. Source CAS conflicts are sanitized native operation conflicts. Bounded retained replay preserves idempotence; stale rule edits/deletion/recreation never apply a request to a replacement rule. Freeze any unavoidable contract change with controller before Card implementation.

## Task 2 — the existing Card controls, no redesign

**Files:** existing bundled www/uninus-device-monitor-card.js and tests/card*.cjs plus real native Card/Core bridge tests.

Reuse existing authority epochs, pending mutation gates, ack UI and native call_service/return_response validation. Add only the fixed-one-hour pause/cancel controls, expiry/status and basic relevant record display in the existing alert workflow. Preserve focus, input/scroll and existing compact layout. The button names must identify rule scope and state that already-sent notifications are not retracted.

Verify shipped button payload -> real registered Core/Auth -> existing verified Store -> native response -> actual Card state. Refresh/reopen retains state; cancellation/revocation/stale replies do not show false success. One normal desktop and one narrow Card geometry check is enough supplemental UI evidence; existing automated geometry suite still runs, no new exhaustive screenshot campaign.

## Execution boundary — one prototype delivery slice

Backend and Card are two file-disjoint workstreams of the same prototype, not separately published foundation milestones. After the fixed wire contract and real backend native acceptance are available, their isolated worktrees may progress concurrently. Integrate their outputs, run the actual Card/Core bridge and full regression once, then perform joint independent SPEC followed by quality/security and exact-head CI. No implementer self-approval, early unreviewed publication, or repetitive layer-by-layer historical replay. The CI test-only unblock remains a completed separate prerequisite.

## Completion boundary

Prototype is usable only when the above end-to-end controls work, exact current CI passes and the isolated native/Card acceptance is recorded. Tests/reviews remain required but bounded to changed contracts; no repetitive replay of already-audited historical chains or expanding adversarial matrices without a concrete new blocker. Record actual commands/counts and known limitations once. Evidence completeness is not a separate feature.

Provide the reviewed Draft PR and a concise prototype-use guide with explicit deferred features. Live installation/admin/nonadmin acceptance requires separate authorization; do not silently deploy to.223. Until then call it an isolated-verified installable prototype, not live-delivered M5 or full M5 completion.
