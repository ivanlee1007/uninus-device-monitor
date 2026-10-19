# M5 Alert Operations Implementation Plan

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task.

**Goal:** Complete Issue #6's acknowledged/snoozed/resolved workflow, device/rule muting, recovery notification, trustworthy audit and cross-browser safety, without changing M4 numeric-condition semantics.

**Architecture:** Preserve M4's condition engine and schema-1 store; add a separate operations ledger and an explicitly versioned operations projection. Acknowledging is operator workflow, not recovery: the underlying condition remains active, deduplication/cooldown/summary remain unchanged. Serialize every operation under the existing condition-engine lock followed by the operations lock; copy, durably save one ledger containing workflow changes plus audit, then publish. Never write the M4 condition store for an acknowledgement.

**Tech Stack:** Python asyncio/unittest, existing AlertEngine and Store interface, Home Assistant 2026.9.1/2026.10.2, native response-only services/WebSocket, bundled dependency-free Card and Chrome geometry tests.

---

## Baseline, boundaries and full completion inventory

- Base: verified main `856fd4ebf13d859a30348272776438d2a3dcff2b` (PR #12 merged; Issue #5 completed; main CI successful).
- Branch: `feature/m5-operations-workflow`; isolated clone only. Do not touch the dirty original checkout.
- This first change is **only the isolated acknowledgement/audit domain slice**. No new HA services, frontend controls, live deployment, restart, tag or release yet. M4 remains running on `.223`.
- Issue #6 remains open until the entire phase and live gates pass. Never use `Closes #6` on the first-slice Draft PR.
- Full phase must cover: lifecycle active/acknowledged/snoozed/resolved; single-device and rule mute; optional recovery notification; service success/failure plus trusted actor; concurrency and non-replay; history retention/export; native UI and complete authorized live verification.
- Future services must derive operator from HA authenticated context, never accept a browser-supplied actor identity. M4 nonadmin evidence does not prove M5 authorization.

## Frozen first-slice domain contract

Create `custom_components/uninus_device_monitor/operations.py` and `tests/test_operations.py` only for production/test changes in Task 1.

### Public API

```python
engine = OperationEngine(store, alert_engine, *, clock=time.time)
await engine.async_load()
snapshot = await engine.async_snapshot()
result = await engine.async_acknowledge(
    alert_id, expected_revision, request_id, *, actor_user_id
)
```

Reuse public `ConflictError`, `StorageError`, `ValidationError` from `alerting.py`. `actor_user_id` is a trusted internal parameter; the later HA adapter must supply it from context and reject client actor fields. No HA imports, services, notifications or dynamic code in this module.

Ledger exact keys: `schema_version=1`, `revision`, `acknowledgements`, `audit`. Revision is an integer, never bool, in the same safe-JSON range as M4. Acknowledgement map keys are 32-lowercase-hex alert IDs, values have exactly `actor_user_id`, `acknowledged_at`, `request_id`. All three IDs are validated 32-lowercase-hex; timestamps are bounded, valid UTC ISO timestamps. Audit is at most 500 chronological records; each has exactly `request_id`, `alert_id`, `actor_user_id`, `action`, `expected_revision`, `revision`, `occurred_at`, `outcome`. Action is `acknowledge`; outcome is `acknowledged` or `already_acknowledged`. Validate uniqueness, revision ordering/linkage and consistency when an acknowledgement's original audit is still retained. The transport must distinguish missing file from corrupt/unsupported envelope; the HA GuardedStore adaptation is Task 2, not done here.

Acknowledgement map is bounded by existing `MAX_ALERTS` (500); on a successful mutation prune only IDs no longer in the condition engine's retained alerts. Never evict acknowledgements for retained active incidents. Audit and durable request deduplication window is the last 500 operations. Older exact retries carry stale observed revision and must conflict, not replay a mutation.

Projection exact top-level keys: `schema_version`, `revision`, `source_revision`, `available`, `error`, `alerts`, `audit`. `revision` belongs to operations; `source_revision` is M4 rules revision. Each projected alert copies the real condition record and adds `condition_status` and `acknowledgement`; effective `status` is acknowledged only when the source remains active and has acknowledgement metadata. Source resolved always wins; no resurrection. Unavailable operations/source fail closed with empty alerts/audit and a sanitized error, never expose cached actionable workflow data.

Mutation rules:
1. Validate all IDs and observed revision (no coercion, no extra caller-controlled actor fields).
2. Acquire `alert_engine.lock` then operations lock in every method needing both. Check both availability and source paused/stopped flags.
3. Find retained request ID before stale-revision rejection. Exact same actor/alert/observed-revision fingerprint returns original operation, `replayed=true` and **current authoritative projection**, without another write. Reuse with a different fingerprint is ValidationError and exposes no prior data.
4. New request requires exact operations revision, an existing source-active incident, and revision headroom. Missing/resolved incidents reject without writing.
5. First acknowledgement preserves original actor/time permanently for that incident. A new correctly revised request on an already-acknowledged active incident logs `already_acknowledged` but does not replace that original metadata.
6. One candidate ledger, one awaited save, then publish and return `{operation, snapshot, replayed:false}`. No external service or condition-store write. Failure/cancellation fail closed with generic errors and no optimistic partial publication; no guessed rollback when disk completion is uncertain.
7. An in-flight confirmed durable commit may finish during source pause/stop, but must not report usable success while source is unavailable; never restart/resurrect source. The future adapter drains through the existing condition lock.
8. Returned snapshots/results are deep copies. Corrupt or unsupported stored data is never salvaged or overwritten. Missing store starts revision 0 without an eager write.

## Task 1: One durable acknowledgement tracer bullet

**Objective:** Make a real M4 active incident acknowledgeable through the pure domain API, atomically recorded with actor and safe retry behavior, while preserving the underlying condition.

**Files:** Create `custom_components/uninus_device_monitor/operations.py`; create `tests/test_operations.py`. Read existing `alerting.py`, `tests/test_alerting.py`, `tests/pure_module_loader.py`; do not modify those unless an independently justified compatibility blocker is reported first.

**Step 1 — RED, real domain happy path:** Use the existing pure module loader, `MemoryStore` and `rule` pattern. Build the source with actual AlertEngine, not a fake incident list:

```python
source = model.AlertEngine(MemoryStore())
await source.async_load()
await source.async_save_rule(rule(), 0)
await source.async_evaluate({'sensor.temp': '11'}, 1000, 0)
alert_id = source.snapshot()['alerts'][0]['id']
ledger = MemoryStore()
ops = operations.OperationEngine(ledger, source, clock=lambda: 1001)
await ops.async_load()
before = deepcopy(source.document)
result = await ops.async_acknowledge(
    alert_id, 0, 'a' * 32, actor_user_id='b' * 32
)
self.assertEqual(result['snapshot']['alerts'][0]['status'], 'acknowledged')
self.assertEqual(result['snapshot']['alerts'][0]['condition_status'], 'active')
self.assertEqual(result['operation']['actor_user_id'], 'b' * 32)
self.assertEqual(source.document, before)
self.assertEqual(ledger.data['revision'], 1)
reloaded = operations.OperationEngine(ledger, source, clock=lambda: 1002)
await reloaded.async_load()
self.assertEqual((await reloaded.async_snapshot())['alerts'][0]['status'], 'acknowledged')
```

Run `python -m unittest discover -s tests -p test_operations.py -v`. Require an actual failing assertion identifying missing behavior, not an import/setup error; create only a minimal API shell if necessary to reach that assertion. Save RED output under scratch, not production files.

**Step 2 — GREEN:** Implement only enough validated copy/save/publish behavior to satisfy the tracer bullet. Rerun focused and existing Python suites.

**Step 3 — subsequent vertical RED/GREEN cycles, one behavior at a time:** exact retry survives reload with one durable write; stale concurrent writers yield one success/one conflict; request-ID reuse by a different actor/target/revision rejects; actual source recovery dominates acknowledgement and a retry returns current resolved projection; acknowledgement never generates another source incident/action; already-acknowledged preserves first operator; missing/resolved and bad IDs/bool revisions reject; corrupt/unsupported document rejects without writes; write failure and cancellation don't publish and disable writes; paused/stopped source and in-flight stop cannot report usable success; bounded/pruned history never removes retained active acknowledgement; deep-copy isolation.

**Step 4 — full verification:**

```bash
python -m unittest discover -s tests -q
uvx ruff check .
python -m compileall -q custom_components tests
git diff --check
```

Use installed Node 26.7.0 for later Card tests, not system Node 18.6. Keep measured case counts and actual RED/GREEN logs; no fabricated console output.

**Step 5 — reviews, then commit:** Independent specification compliance first, then independent quality/security review. Fix named issues using new RED/GREEN tests and repeat the failed review. Controller commits only after both approve. No push/merge from implementer.

## Task 2: Guarded HA storage and native acknowledgement service

### Task 2 frozen integration details

- Canonical runtime pointer: `hass.data[DOMAIN]['operations_engine']`, paired with the current `AlertRuntime.engine`; `entry.runtime_data` remains AlertRuntime for existing sensors. Source loads before operations. Corrupt operations ledger leaves operations unavailable without resetting either Store or disabling independent M4 monitoring.
- Reuse GuardedStore through backwards-compatible optional expected-key/validator parameters; original default key, envelope checks, residue policy and readback verification remain unchanged. New atomic Store key is `uninus_device_monitor.operations`, envelope version/minor 1/1. No duplicated permissive adapter.
- Registered read-only WebSocket is `uninus_device_monitor/operations`; require administrator before runtime lookup. Missing runtime produces schema_version=1/revision=0/source_revision=0/available=false/error=not_loaded/alerts=[]/audit=[].
- Native response-only `acknowledge_alert` accepts exactly alert_id/expected_revision/request_id. Resolve a real active administrator through `hass.auth.async_get_user(call.context.user_id)` before target/runtime access. Missing/system/disabled/nonadmin identities and supplied actor extras are rejected. No arbitrary client-selected actor, target or service.
- Native error intent: Unauthorized for authorization; translated ServiceValidationError keys operation_conflict / operation_invalid / operation_unavailable, and a sanitized operation_failed for unexpected errors. Capture the actual pinned Core call_service response/error envelope in tests before freezing Card consumption; do not invent successful error-shaped responses or assume SDK serialization.
- Preserve source pause/drain/refused-unload resume and matching-pointer cleanup. A save that committed during pause/stop must not be presented as a usable native service success; retry later uses its original request ID. No new tick/listener, automatic rollback, notification or device command.
- Backend wiring uses M5 **development candidate 0.6.0**, not a release/completion declaration. Bump manifest, const, pyproject and Card VERSION together after a version-contract RED; only the Card version/header metadata may change in this task, no frontend behavior. Historical M4 evidence stays 0.5.0; live host stays on M4.
- TDD through actual registered ServiceRegistry/ServiceCall/AuthManager and native call_service WebSocket dispatch; real Store corruption across two starts, unsupported/missing-data envelope, swallowed writes, actual filesystem failure and setup/unload races. Framework user fixtures are not live-user proof. Parent owns docs/reviews/commits; no deployment, push or tag from implementer.

- Create `operations_ha.py`, adapt setup/unload in `__init__.py`, and add service metadata/translations and real framework tests.
- Freeze the first wire contract before editing frontend: planned `uninus_device_monitor/operations` admin-only read; native `uninus_device_monitor.acknowledge_alert`, fields `alert_id`, `expected_revision`, `request_id` only; response-only `{operation,snapshot,replayed}`.
- Derive actual administrator from `ServiceCall.context.user_id` and `hass.auth.async_get_user`; missing/inactive/nonadmin actor denied before target/storage inspection. Reject user-supplied actor extras. Preserve M4 endpoints and permissions.
- Guard outer Store envelope and inner ledger. Real Store filesystem corrupt/unwritable/cancellation probes, restart restoration and unload drain are required. Do not add a Store adapter that interprets corrupt JSON as a fresh empty ledger.
- RED registered handler -> GREEN -> real HA 2026.9.1 and 2026.10.2 framework tests -> spec review -> quality review -> commit.

## Task 3: Native Card acknowledgement UI

> Local engineering slice: independent SPEC and quality/security PASS for Card SHA-256 `67a8b39eb56217d3d346a5d36bf7ed0f2de987c138dba81d8f39555caba997f1`; Node/required Chrome 163, pure Python 101, each pinned Core 36. Exact-head Node20 CI must be verified after publication; no phase completion, deployment or release approval. Evidence: `docs/M5_TASK3_VERIFICATION.md`.

### Authorized authority-ownership redesign

After repeated independent review found shared-denial gaps and then same-ID admin→viewer inventory leakage, the user explicitly approved: **unify Card authority ownership and fully verify; do not change backend or deploy**. Stop leaf-by-leaf patches.

Use one captured authority context/epoch covering principal ID, primitive role, transport identity/observed connection state, and normalized relevant scope. Same-identity/same-role/same-transport hass updates are not authority changes. Every data/operation request and deferred callback must belong to that context, with local sequence numbers retained only for ordering. Capture previous role as a primitive, not through a mutable old hass.user reference.

On demotion/promotion, including same ID and unchanged states reference: synchronously invalidate old inventory request ownership/generation, clear cache/detail and admin data, then get fresh permission-reduced inventory; do not require a manual refresh. Retain any dispatched native-write flight gate until its promise settles, but never accept its old metadata after context change. Connection replacement/reconnect, identity/scope changes and explicit denial use the same ownership rules; denied admin capability must not create request storms or unnecessarily forbid ordinary viewer inventory.

Known authority changes must not expose former admin `hass.states` through a generic-error legacy fallback. Keep ordinary stable-context legacy behavior, but use only current-context proven-safe data (or explicitly fail closed) after transitions. Normal permission-reduced empty inventory is not a denial. Preserve old M4 rules/editor behavior on unrelated feature errors and same-context refreshes, native form focus/buffer/scroll, and existing pre-mount/lifecycle semantics.

Mandatory first REDs: loaded admin cache demoted to viewer; old admin in-flight response arriving after demotion; no manual `_queueRefresh` in these tests. Add inverse promotion, in-place mutable user role, identical states reference, fresh-read failure with cached legacy data, old success after transition, reconnect and same-context non-storm cases. Existing full authority matrix, pending flight, Core bridge and Chrome gates must all pass again. Independent spec then quality review remain required.

### Task 3 frozen acceptance boundary

- Baseline `aa63a6a` has reviewed native backend and passing exact-head CI. Preserve all production Python/backend/Store semantics; modify actual shipped Card and test/CI harnesses only. Keep unpublished candidate 0.6.0 coherent; no tag/release/live deployment. Parent owns documentation and commits.
- Reuse the existing persistent-alert list and rule-list styles, not a duplicate alert panel or broad dashboard redesign. Show workflow `待確認` / `已確認（條件仍作用中）` versus real `已解除`; acknowledgement must never visually imply healthy/recovered. The same stable incident ID owns the new `確認` action. No snooze/mute/manual-resolve controls in this slice.
- Keep M4 alerting feed/rule editing independent. Read the new admin-only operations feed, validate the complete bounded schema/metadata/audit, and render only authoritative data. Unavailable/malformed operations disables acknowledgement and displays an honest notice without deleting healthy inventory or a rule draft. Generic operation errors do not clear the unrelated editor. Genuine identity/permission loss purges privileged data.
- Use `callWS({type:'call_service',domain:'uninus_device_monitor',service:'acknowledge_alert',service_data:{alert_id,expected_revision,request_id},return_response:true})`. Never send actor/context/targets. Unwrap `{context,response}` before validating exact operation/snapshot/replayed. Generate 32 lowercase hex request IDs with HTTP-compatible `crypto.getRandomValues`; no dependency on secure-context-only randomUUID. If secure random generation is unavailable, no write.
- Native error mapping is frozen by Task2 actual Core: service Unauthorized is home_assistant_error + Unauthorized without integration translation; read denial is unauthorized; integration service_validation_error keys operation_conflict/invalid/unavailable, unexpected operation_failed; invalid_format and service_lacks_response_request are not success. Show bounded mapped text, never raw server exception. No automatic mutation retry.
- One request ownership object captures incident/user/scope/epoch/observed operations revision/request ID. Suppress double clicks; pending writes stay gated until settlement even if reads finish. Disconnect, actor/role or relevant scope changes invalidate ownership and timers; late responses cannot show success, restore data or clear a newer operation. A dispatched backend write is not rolled back by UI cancellation.
- Polling is bounded read-only and completion-based, canceled on disconnect. Same-identity hass/config updates must not duplicate polling or remount unchanged controls. New operations updates preserve the actual connected rule form/native numeric edit buffer, focused control, device dialog and composed-tree/page scroll. Bind operation handlers outside the existing rule form's `_alertHandlersInstalled` early return; otherwise a preserved form silently prevents refreshed acknowledgement buttons from working.
- Ops revision orders manual changes, NOT telemetry. Source resolved is terminal for that incident ID even when a later-arriving stale acknowledgement response has equal operations/source revisions. Never resurrect known-resolved records. Respect known M4 source revision changes and keep the rule editor's observed revision frozen. Exact replay may return an older operation with a newer CURRENT snapshot; don't reject legitimate replay merely because their revisions differ or install the cached historical state.
- Prove actual emitted Card payloads against production registered HA call_service/permissions using isolated real Core and real Store, with bidirectional JSON-lines if needed. No adapter may rename/repair fields to make it pass. Node VM/Fake DOM/auth transport are explicit test boundaries, not Live HA. Add an explicit Node20 setup to the ha-framework CI job if the new bridge needs Node; do not rely on an unpinned preinstalled runner binary. Preserve dependency-free Node and fail-closed Chrome gates.
- Real shipped-bundle browser cases at card widths 1920/3840/430: A/B/C, pending/acknowledged/resolved/error states, long literal fields, no document/card/control horizontal overflow, new actions at least44x44px, rule editor focus/node/scroll through operation refresh. Capture local screenshots and label them synthetic harness, not live HA. Existing M4 fake-DOM cases may need an explicit unavailable operations fixture, but do not weaken original assertions or grant fake mocks permissive mutations.
- Required RED/GREEN behaviors: actual button payload and wrapper; wrong-target/wrong-actor/nonpersisted/malformed success rejection; CAS conflict with two actual Card instances; role loss/nonadmin zero requests; disconnect/reconnect/scope/late reads and mutations; native HTTP random ID fallback; unavailable source and independent rule drafts; source recovery wins equal-revision late service; actual Core frontend bridge; responsive browser geometry. All existing Python/Core/Node tests, ordered spec then quality review and exact-head CI before commit acceptance.

- Modify actual bundled JS and its tests, not a stand-in UI. Consume only the frozen operations envelope and native response-only service using `callWS({type:'call_service',domain:'uninus_device_monitor',service:'acknowledge_alert',service_data,return_response:true})`.
- Keep authoritative condition versus operator status legible, preserve selection/focus/drafts, reject late generations and mismatched incidents, and never optimistically claim ack success.
- Two real Card instances -> actual domain bridge, unauthorized/stale/failed writes unchanged, HTTP-origin-compatible request ID generation, desktop/mobile geometry and screenshots. Version/cache keys move together when the actual feature is wired, not for the unexposed pure module.

## Task 4: Snooze, mute and deliberate manual resolution

> The user explicitly approved backend AND Card changes for this slice after completing Task3; the previous Card-only restriction is lifted for Task4. Keep Draft PR #13 and Issue #6 open; no merge, deployment, release, live HA changes or physical-device commands. Baseline is reviewed/CI-passing `3a5c71634866c02ed262a915e4c84e5d56b6eb5f`. First reconcile actual Issue #6 and freeze policy semantics, notification linearization/lock ordering, persistence/expiry and old Card/ledger compatibility before implementation. Do not present an unwired policy foundation as delivered mute capability.

Task4A pure policy and Task4B unwired durable ledger completed local SPEC then quality/security review. The four redo operations have genuine fresh behavioral RED/GREEN; original scaffolding-only evidence remains invalid and archived. Q4B-1 post-await clock/expiry settling was fixed through six additional behavior cycles, exact-stage independent reruns and fresh ordered reviews. Current full pure173 per supported Python, required Node/Chrome163, Core2026.9.1/2026.10.2 each36 passed without skips. See `docs/M5_TASK4B_VERIFICATION.md`. These are component/regression gates, not actual HA Store/Auth/Registry/notification/API/Card delivery. 4C and 4D remain pending; do not close Task4/M5 or merge/deploy/release.

4C1a policy-specific native verified Store also passed SPEC then quality/security. Native completion and independent disk readback are both required, including identical-existing-content write failures; cancellation drains actual executor/readback. Core2026.9.1/2026.10.2 framework each76, pure173 per Python, required Chrome163 passed without skips. Store remains unwired; lifecycle/gate/writers/API/Card are not complete. See `docs/M5_TASK4C1A_VERIFICATION.md`.

- Freeze exact target identities and policy precedence (incident/device/rule); finite expiry persisted; restart honors remaining time without extending it. No mutation of HA automation/device states.
- Separate condition from workflow; acknowledged/snoozed incidents still deduplicate. Expiry never replays notifications; manual resolution while source remains breached needs explicit confirmation and a defined rearm policy, not a hidden reset.
- Each behavior has RED/GREEN, actual handler tests, actual Card payload bridge and ordered reviews before moving on.

## Task 5: Recovery actions, audit and retention/export

- Recovery notification explicitly opt-in and safe action subset remains unchanged. Record system versus authenticated human actor honestly; legacy actor is unknown, not invented.
- Persist intent/outcome with stable event identity; cancellation/restart does not replay uncertain effects. Decide cross-store crash behavior explicitly before dispatch implementation.
- Audit success/failure/conflict without secrets/raw service errors; bounded history and request retention with active incidents protected. Paginate UI, export exact scoped bounded records.

## Task 6: Full phase gate and authorized live acceptance

- Complete all Issue #6 criteria, source-to-frontend bridge, existing Python/Core/Node/Chrome suites, strict validators, syntax/lint/security scans, independent spec then quality review, exact-head CI.
- Only then request/confirm authorized `.223` deployment gate, backups, candidate version/served bytes, native UI save/reopen, real admin/nonadmin tests, two-browser races, restart/unload and scoped fixture cleanup. M4 permission evidence is not reused as M5 proof.
- Keep Draft/Issue #6 open until all gates pass. No GitHub Release or M6 completion claim. A first-slice green suite is not phase completion.
