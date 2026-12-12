# Task 3 shared-authority fix: handoff for independent specification re-review

Scope: modified only shipped Card JS and tests/card.operations.test.cjs. No commit, push, deployment, browser-user session, live HA, credentials, config, device or production Python changes. All browser runs used owned headless Chrome profiles with synthetic local file fixtures in managed scratch. Existing parent documentation/evidence/CI changes preserved.

## Every shipped callWS response/catch path

| Route | Current ownership guard | Recognized authority denial | Generic failure / late success |
|---|---|---|---|
| M4 `uninus_device_monitor/alerting` | `_alertSequence` and `_canAlert()` | Existing firstfix routes `_operationError().kind === denied` to `_denyOperations()` | Old sequence cannot accept a snapshot. Generic error retains original M4 clear/editor-reset/retry, does not revoke M5. |
| M4 `uninus_device_monitor/save_rule` | `_alertSequence` and `_canAlert()` | NEW: shared mapper and `_denyOperations()` before feature-local error/reset handling | Ordinary validation/conflict/storage_unavailable/transport errors preserve M5 + inventory, retain original M4 editor reset/retry. |
| M4 `uninus_device_monitor/delete_rule` | Same common `_mutateAlerting()` guard | NEW: same shared denial handler; removed obsolete leaf-only unauthorized/forbidden message branch | Same per-feature semantics. Old mutation completion after operations denial cannot restore data or success notice because sequence changed. |
| M5 `uninus_device_monitor/operations` | Captured epoch/actor/scope owner and `_operationsRead` identity | Existing shared mapper and `_denyOperations()` | Generic failure clears only operations; revoked read owners cannot install late data or schedule polls. |
| M5 native `call_service` acknowledge_alert | Captured epoch/actor/scope + `_operationsPending` identity | Existing shared mapper and `_denyOperations()` | `_operationsFlight` is retained until the actual native promise settles. Revoked success cannot install or poll; finally only releases its own flight. |
| Inventory `uninus_device_monitor/inventory` | Inventory generation | NEW: same mapper and `_denyOperations(message, true)` | Confirmed concrete gap: auth error used legacy fallback to cached hass.states. Shared handler now invalidates inventory generation, cache/detail/debounce/active-read/loading, sets inventory-denied latch and blocks fresh reads until actual actor/role/reconnection transition. Ordinary scoped empty viewer results and generic legacy fallback remain usable. |

The shared recognized contracts remain `unauthorized`, `forbidden`, or untranslated `home_assistant_error` with exact `Unauthorized`. Nested `error` envelopes use the same mapper. Arbitrary `unknown_error` text `Unauthorized` is not authority evidence.

`_clearAlerting()` calls `_clearOperations()`: this invalidates privileged data/editor/delete candidate, M4 sequence and M5 epoch/read/pending ownership, timeout, both polling timers. It deliberately does not clear an unsettled `_operationsFlight`. Inventory quarantine is only enabled for a recognized inventory denial; an admin-only M4 denial does not imply ordinary permission-filtered inventory is forbidden.

## Genuine RED -> GREEN evidence

All below are in C:/Users/ivanl/.hermes/cache/scratch/; no firstfix logs overwritten.

- `m5-t3-authority-mutation-red.log`: 8 assertion failures. save_rule/delete_rule x unauthorized/forbidden, both pending native and no-pending cases. Pending cases retained M5 snapshot; no-pending cases sent call_service (1 instead of 0).
- `m5-t3-authority-mutation-green.log`: identical 8 cases passed after shared M4 mutation routing.
- `m5-t3-authority-inventory-red.log`: 2 assertion failures proved unauthorized/forbidden inventory denial repopulated private legacy data from cached hass.states. 3 adjacent probes were already green (not claimed as RED).
- `m5-t3-authority-shared-green.log`: 39 actual shipped-Card operations cases passed, including inventory quarantine, no retry loop, pending ownership/gate, late native/read quarantine and reconnection, ordinary viewer data, original M4 generic-error behavior and late M4 mutation success suppression.
- Final test assertion tightening uses the actual backend `storage_unavailable` error code and explicitly proves that the inventory test had dispatched and still owned a native write. Final combined suite below verifies these exact final files.

## Final executed verification

| Check | Result | Evidence |
|---|---|---|
| Node 26.7.0: `node --test tests/card.test.cjs tests/card.geometry.test.cjs`, REQUIRE_BROWSER=1, actual installed Chrome | 128 tests/pass, 0 fail/cancel/skip | `m5-t3-authority-node-final.log` |
| Pure Python `python -m unittest discover -s tests -q` | 101 tests OK | `m5-t3-authority-pure.log` |
| `uv run --no-project --offline --python 3.14 --with homeassistant==2026.9.1 python -m unittest discover -s tests/ha_framework -q`, NODE=installed 26.7 | 36 tests OK | `m5-t3-authority-core-2026.9.1.log` |
| Same pinned Core 2026.10.2 | 36 tests OK | `m5-t3-authority-core-2026.10.2.log` |
| JS syntax (shipped bundle and owned test), Ruff, compileall, diff whitespace | passed | `m5-t3-authority-static-final.log` |

Core runs include expected asserted fault-injection diagnostics, including real atomic filesystem write failure and native Unauthorized/conflict errors. Those are not fabricated successes. Each Core bridge capture directory `m5-t3-authority-core-bridge-<version>/` holds 5 real isolated-Core JSON proofs.

Final browser TMPDIR/TEMP/TMP explicitly set to `C:/Users/ivanl/.hermes/cache/scratch/m5-t3-authority-browser`; actual Chrome `C:/Program Files (x86)/Google/Chrome/Application/chrome.exe`, BROWSER_PATH_ONLY=1. Geometry/screenshot JSON/PNG at 1920/3840/430 are in that new directory, not overwritten firstfix artifacts. Geometry suite's internal deliberately-missing-browser negative test was retained unchanged; outer invocation used the real browser and no fake skip environment.

Production Python relative to baseline aa63a6a remains unchanged (`git diff aa63a6a --name-only -- custom_components` lists only shipped Card JS). No source version bump or layout changes.

## Review status

Implementation and executed checks are ready for the parent/controller's repeated independent specification review. No independent specification PASS or quality/security approval is claimed by this implementer. Repeat specification review first; only after PASS proceed to independent quality/security review. No commit/deploy performed.
