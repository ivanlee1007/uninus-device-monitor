# Configuration-readiness fix — implementation handoff (not review approval)

## Outcome / owned changes

Candidate shipped Card SHA256: `67a8b39eb56217d3d346a5d36bf7ed0f2de987c138dba81d8f39555caba997f1`.
Input Card was `5aea69fbca5e8bd57bc023dd3efafe2b1ed53cd87449e3d46939d442916ab6f5`.

Only repository files changed by this subagent:
- `custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js`: introduce central `_inventoryReady()` and use it at `_queueRefresh()` and `_loadInventory()` boundaries. Missing config/hass/usable authority retains at most one `_refreshNeeded` intent, without dispatch, loading/generation changes or retry timers. Inventory-denial latch still prevents retry. Direct/deferred loaders check generation before readiness so stale work cannot revive intent.
- `tests/card.operations.test.cjs`: three registered regression gates, included through existing `card.test.cjs` entry. Node child collects real unhandled rejections independently of node:test; browser gate requires actual installed Chrome and owns a disposable profile. One controlled-timer test covers queue/direct/deferred readiness.
- New `tests/card.operations.initialization.cjs`: shared 34-case actual-Card lifecycle matrix.
- New `tests/card.operations.initialization.html`: owned file-based Chrome fixture, real custom element mounting and window error/unhandledrejection observers.

No backend, versions, CSS/layout, CI, docs, shared harness or original independent SPEC changes; no commit/push/deploy, live HA, user browser or credentials. Pre-existing parent-owned changes remain untouched. One general lifecycle skill lesson was updated outside the repository under the active default profile as required by developer workflow instructions.

## Genuine RED → GREEN

Before changing production, ran the exact public `fresh Card -> admin hass -> mount -> /alerting recognized denial -> event-loop turn -> first setConfig` against all five supported envelopes:
1. unauthorized
2. forbidden
3. nested forbidden
4. native home_assistant_error / Unauthorized
5. nested native home_assistant_error / Unauthorized

`m5-t3-config-readiness-red.log`: two Node runner assertions FAIL; child Node reports all five real production failures, and real Chrome records five FAIL rows with exactly one unhandled `TypeError: Cannot read properties of undefined (reading 'entity_ids')` each from production `_loadInventory` catch. The first payload field dereference fails because config is absent; the catch then throws again while trying entity_ids fallback. These are production-boundary failures, not import/path/fixture setup errors.

`m5-t3-config-readiness-red-chrome.json`: 5 failed rows / 5 unhandled.
`m5-t3-config-readiness-green.log`: unchanged focused tests, 2/2 PASS, 0 skip.
`m5-t3-config-readiness-green-chrome.json`: 5 passed rows / 0 unhandled.
RED log SHA256: `60f67be59512ec8fab542cb0e5a6e73ac4dff8f284d84bde20b1869b80bf8858`.

Supplementary matrix cases and direct/deferred probes are explicitly NOT counted as additional RED evidence. No prior assertion was weakened.

## Initialization matrix and preserved policy

Final shared matrix: **34/34 Node and 34/34 actual owned Chrome; zero unhandled errors/rejections**.
- Original five pre-config denial envelopes.
- Six hass/config/mount permutations for admin and viewer (12).
- All five envelopes at synchronous rejection during first config, current-scope delayed denial after config, and stale pre-config delayed denial after config (15).
- Pre-config disconnect/config/remount for admin and viewer (2).

Asserts no inventory dispatch without config; exactly one initial/replacement ordinary inventory when appropriate, no assignment/request/timer storms, ordinary empty permission-reduced inventory accepted, viewer never makes privileged calls, recognized current denial disables privileged capabilities and cached-state fallback, initial scope binding preserves prior denial and unsafe legacy flag, stale pre-config denial cannot revoke new scope, and detach cannot re-enable legacy fallback.

Authorized M4 prefetch is deliberately retained: `_canAlert` may fetch alerting before config, because this endpoint does not read config. `_canOperate` still requires config. The received denial must remain latched across first binding; no unconditional re-enable/reset and no blanket exception swallowing were introduced. Existing actual pending native-service tests remain unchanged and passed: denial, role/transport/scope/disconnect transitions and timeout/read reconciliation do not release `_operationsFlight` until its actual promise settles.

## Configuration/deferred-stage audit

| Entry/stage | Readiness/ownership boundary |
|---|---|
| hass setter | captures authority scalars and syncs M4 safely; returns before configuration-dependent refresh when config absent |
| first setConfig | normalizes all ID arrays/debounce before readers; preserves existing initial-scope denial/legacy policy; queues once for first scope when hass present |
| connected/disconnected | M4 sync remains config-independent; inventory requires config/hass; disconnect invalidates epochs, cancels timers, retains intent for remount |
| shared denial | quarantine/latches are unchanged; replacement read goes through the common inventory boundary rather than a denial-specific workaround |
| queue immediate/debounced | `_inventoryReady` precedes config.refresh_debounce, generation/loading state and dispatch; missing prereqs only remember one intent |
| queued callback | original epoch/generation gate, then direct loader readiness; controlled stale callback cannot dispatch or spin |
| direct loader | generation first, shared readiness second, then config ID fields; same guard protects direct callers and deferred entry |
| inventory await/catch/finally | original generation/authority gates remain; public config replacement invalidates old completions; legacySnapshot only called within this guarded configured load |
| scopeKey/render/view UI | scopeKey only consumes normalized config; render returns without config; view handlers are only installed by configured render |
| M4 read/poll/mutation | config-independent payloads; existing sequence/authority guards and shared denial handling unchanged |
| M5 read/poll/native write | `_canOperate` requires config; owner/epoch and native-flight separation unchanged |
| ResizeObserver/render callbacks | preconfig render is a no-op; no configuration-dependent I/O |

A defensive test temporarily removes internal config only to prove direct/queued loader enforcement; that is clearly separated from the genuine public-lifecycle RED and public matrix.

## Final execution evidence

All paths below are under managed scratch `C:/Users/ivanl/.hermes/cache/scratch/`.

Final artifact directory: `m5-t3-config-readiness-final/`.
- `node.log`: exact `REQUIRE_BROWSER=1 Node26.7 --test tests/card.test.cjs tests/card.geometry.test.cjs` (Ops file NOT additionally listed): **163 tests, 163 pass, 0 fail/cancel/skip**.
- `matrix-node.json`, `matrix-chrome.json`: each 34 PASS / 0 unhandled.
- `summary.json`: programmatically aggregated counts, geometry and hashes.
- `m5-t3-synthetic-local-{1920,3840,430}.{json,png}`: 36 operations geometry profiles, maximum measured overflow 0, smallest action 92x44. Same native form/input nodes, connected/focused, unfinished numeric buffer retained; continued `-5`, scroll **650 -> 650**, rebound clicks retained at all widths. Synthetic local fixtures, not live HA evidence.
- `syntax-card.log`, `syntax-tests.log`, `syntax-fixture.log`, `ruff.log`, `compile.log`, `diff-check.log`: all exit 0.
- `backend-diff.log`: zero bytes, `git diff aa63a6a -- custom_components :!custom_components/uninus_device_monitor/www`.

Other new unique evidence:
- `m5-t3-config-readiness-pure.log`: pure unittest **101**, OK.
- `m5-t3-config-readiness-core-2026.9.1.log`: actual installed Core **2026.9.1**, **36**, OK.
- `m5-t3-config-readiness-core-2026.10.2.log`: actual installed Core **2026.10.2**, **36**, OK.
- `m5-t3-config-readiness-bridge-{2026.9.1,2026.10.2}/`: five actual registered Core/AuthManager/Store-to-shipped-Card bridge captures each. Fault-injected Unauthorized/storage failure/conflict diagnostics are expected and retained raw.
- `m5-t3-config-readiness-{red,green,matrix,full-node}.log` and corresponding uniquely prefixed JSON preserve intermediate execution evidence; not rewritten as final logs.
- `m5-t3-config-readiness-final-verify.py`: actual final verification/aggregation driver.

Commands used managed scratch for TMPDIR/TEMP/TMP, explicit full Node path `C:/Users/ivanl/.hermes/tools/node-26.7.0-win32-x64/node.exe`, offline uv `--no-project --offline --python 3.14`; Core runs used `--with homeassistant==<pinned-version>` and `NODE=<full path>`. Final browser execution clears fake missing-browser environment and uses an isolated owned profile. Original independent SPEC source/result/HTML/Chrome-result hashes were verified unchanged before and after final verification; values are in summary.json.

## Evidence handling note

The first full geometry run used the managed scratch root rather than a dedicated new output subdirectory; its existing geometry helper wrote/regenerated conventional root `m5-t3-synthetic-local-*` screenshot/JSON filenames. Those generic scratch geometry products have no before-byte snapshot from this subagent, so their original bytes cannot be certified. No independent SPEC probe/result/log or raw evidence log was overwritten. Final full execution was repeated into a fresh unique `m5-t3-config-readiness-final/` directory; all final outputs there are isolated. Four immutable original SPEC references are explicitly hash-verified, including restored original authority results hash `39b7549269b7692c61def9837422773639c54feb475b0b4b3e99d14b15bc3ed4`.

## Working-tree SHA256 (not Git blob / release claims)

- Card JS: `67a8b39eb56217d3d346a5d36bf7ed0f2de987c138dba81d8f39555caba997f1`
- operations tests: `cb2bb4c4d930250cad008a8dba5fb6bb5d18965d962ec750d2180c829adee563`
- initialization CJS: `1994d58a10468a00c6ec663f0b0bdba2fffdd1a8dd85a608d423c78378dabd43`
- initialization HTML: `b5553e9d5045624a2bda47ac5d0f6150690ecffee281f7c453444ea05862b10b`

## Still required

Parent must rerun independent SPEC against this exact candidate, then independent quality/security review before any commit. These implementation regressions do not self-approve the candidate. No commit/deployment/live acceptance claim.
