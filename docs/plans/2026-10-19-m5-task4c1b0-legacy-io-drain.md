# M5 Task4C1b0 Legacy I/O Drain Implementation Plan

> **For Hermes:** Use subagent-driven-development with strict vertical TDD, independent SPEC then quality/security. The controller owns docs/evidence/publication; implementer cannot commit/push/deploy.

**Goal:** Close proven cancellation and shutdown-deferred-write leaks in the existing source/ack GuardedStore before canonical owner/runtime integration.

**Architecture:** Own each complete legacy load/save transaction in a task, retaining caller cancellation until actual executor/native operation/readback settles. Add an explicit Store drain and reject actual Core stopping/final_write/stopped immediately before raw save. Preserve existing envelope/readback/corruption semantics; this is neither a replacement for the approved policy Store nor completed lifecycle/gate wiring.

**Tech Stack:** Python asyncio; existing HA source/ack adapters; isolated real Core2026.9.1/2026.10.2 on Python3.14; pure tests on3.11/3.14. Baseline `e091aa85b326676dd6430bd7344f431072438851` (clean before this parent-owned plan).

## Recovery and evidence

Both read-only discovery agents reached actual artifacts before HTTP429 prevented their summaries. Preserve, do not regenerate/overwrite:
- `C:/Users/ivanl/.hermes/cache/scratch/m5-4c1b-lifecycle-3c4e0de80a/REPORT.md`, `run-v2/findings.json`, `probe_v2.py`, original invalid-fixture `probe.py`, `probe_owned_boundary.py` and its explicitly scratch-only algorithm proof.
- `C:/Users/ivanl/.hermes/cache/scratch/m5-4c2-gate-design-k6mlrnbc/DESIGN.zh-TW.md`, `results.json`, native handoff probe and its preserved harness failures.

Actual native lifecycle discovery reproduced source save, ack save and load cancellation escaping drain, plus a stopping save that failed readback yet wrote on FINAL_WRITE. Existing unload refusal/exception identity restoration passed. These are baseline observations, not evidence that production is fixed. Existing scratch candidate is not production GREEN/TDD evidence or implementation reference to copy.

## Frozen scope

- Modify **only GuardedStore and its local helpers** in `custom_components/uninus_device_monitor/alerting_ha.py`; add `tests/ha_framework/test_guarded_store_lifecycle.py` and optionally `tests/test_guarded_store_lifecycle.py`.
- Do not change AlertRuntime methods, source/ack domain engines, setup/unload, policy engine/Store, Card, existing test method bodies, CI, schemas or services. If an existing fake needs scaffolding adjustment, report it to controller before widening scope.
- Preserve the approved policy Store bytes and its existing40 Store test bodies; do not generalize/rework that adapter or import its private observer as a shortcut.
- No live HA, browser interaction, device action, credentials, installed Core edits/global monkeypatches, merge/deploy/release. Native fault injection only inside new isolated instances.
- This preparatory sub-slice installs no temporary notification deny-all/availability-only gate. Actual canonical lifecycle+incident gate+common writers remain one later coordinated runtime slice. No claim of single-owner or cross-process safety from this alone.

## Task 1 — Complete legacy transaction ownership

**Modify:** GuardedStore `__init__`, `async_load`, `async_save`, plus narrow owned-task wait helper. Preserve old transaction body/order, return values, exceptions and existing corruption-residue behavior.

1. Add a native source-engine save test: pause the actual atomic executor after entry, cancel the calling mutation repeatedly, invoke runtime drain, assert caller/source lock/drain stay pending until actual I/O and verification settle. Capture complete source/tests, command, time, SHA and output **before RED execution**. Scaffold stubs are permitted, but import/attribute/callable failure is not behavioral RED.
2. Implement only that missing ownership, then rerun GREEN. Own the whole preflight/native/readback task, not merely a single native await. Do not cancel that child on caller cancellation. Wait with cancellation-safe `asyncio.wait`/equivalent and retrieve its final result/exception before re-raising the original cancellation. Avoid Python3.14 shield late-error diagnostics. No guessed rollback/retry/publish.
3. Add genuine RED→GREEN for read transaction ownership as necessary. Cover preflight, native load and postflight; repeated caller cancellation never leaves executor/corruption rename running after its boundary returns. Do not label immediately-green adjacent tests RED.
4. Source/ack engine cancellation must still quarantine and propagate CancelledError after drain; do not convert cancel into success or ordinary suppression. Capture loop exception handler to require no orphan/late-task errors, including an inner I/O failure after outer cancel. Expected injected provider logs remain raw.

## Task 2 — Explicit GuardedStore drain

**Add:** `GuardedStore.async_drain()` for transactions tracked before the first yield.

1. Test actual entered-I/O load/save via direct GuardedStore calls; drain must wait for the captured owned operations, including when the drain caller itself is repeatedly cancelled. Provide a no-op scaffold if needed to obtain a behavioral assertion RED rather than missing-method error.
2. Drain existing tracked operations without cancelling them, release promptly after settlement, retrieve terminal exceptions and propagate drain caller cancellation only afterward. Test simultaneous operations, success/failure and no-op empty drain. Bound the drain to operations captured at invocation; **closing future admission belongs to the later lifecycle slice**, and cannot be inferred from drain completion.
3. Do not serialize previously unrelated legacy calls or change native save coalescing semantics unnecessarily. Do not wire runtime teardown in this preparatory slice.

## Task 3 — Reject deferred final-write before native entry

1. Native tests set actual CoreState.stopping, final_write and stopped. Assert raw `async_save` called ZERO times, no final-write listener/pending native data, and no file mutation after actual FINAL_WRITE. Existing equal bytes must not turn refusal into success.
2. Test Core state changes while awaited diagnostics are blocked: recheck immediately before raw save with no extra yield to native entry. Permit not_running/starting/running setup as before. Native `HomeAssistant.is_stopping` excludes stopped; do not use it as the sole check.
3. A write already entered in the native executor before STOP remains owned and is drained, not cancelled/rolled back. Do not advertise this as current owner/lifecycle admission; those callbacks are later work.

## Gates and commands

- Vertical genuine behavioral RED→GREEN, exact full source/test snapshots per execution, immutable original logs. Coverage probes that pass initially are labeled coverage.
- Both pins: `uv run --no-project --offline --python 3.14 --with homeassistant==PIN python -m unittest discover -s tests/ha_framework -q` (existing76 plus new tests, zero skips).
- Pure3.11/3.14 full suite (existing173 plus any new tests).
- Required owned headless Chrome, local Node26.7: `--test --test-reporter=tap tests/card.test.cjs tests/card.geometry.test.cjs` (existing163); do not separately list imported operations suite. CI remains Node20.
- Explicit repo+tests PYTHONPATH, NODE `C:/Users/ivanl/.hermes/tools/node-26.7.0-win32-x64/node.exe`, fresh managed scratch TMPDIR/TEMP/TMP and output/log/cache/profile paths. Never create repo .venv/uv.lock or overwrite prior evidence.
- Active `ruff check custom_components tests`, format owned files, compile/JSON/JS syntax and diff check. Whole-repo62 immutable Task3 diagnostics remain baseline, not a clean-global claim.
- Controller independently reruns, then fresh SPEC verifies original native failure paths plus adjacent probes and provenance; only after SPEC PASS run independent quality/security. No completion claim until both pass and exact-head CI for any later publication passes.

## Remaining runtime work (not delivered here)

### Q1 mandatory revision gate

Pre-joint-review cleanup: after GuardedStore task-tracking correction, controller reproduced a distinct creation-error cleanup gap on real Core2026.10.2 (`guard-registration-parent-red-4h1tmb7c`): a per-instance public task API refusal leaves the transaction CORO_CREATED rather than CORO_CLOSED. Add one genuine RED→GREEN that closes only the unstarted coroutine, preserves the original exception and zero I/O, with no native fallback. Existing24 methods and the completed policy correction remain frozen. This resource-cleanup correction does not replace Q1 actual-STOP evidence or expand lifecycle scope.

Initial quality found a real Core STOP regression at frozen source `499fe898…` / tests `3947f06b…`: raw asyncio-owned child is absent from `hass._tasks`, so its native executor futures are background and cancelled by Core STOP Stage2 while physical I/O still runs. Both pins reproduced, baseline exact-source controls passed, and controller independently reproduced both failures. Failure/candidate snapshots are sealed in `docs/evidence/m5-task4c1b0-20261019/quality-initial-fail.zip` and `q1-parent-red.zip` before changes. This is inside the required already-entered native I/O boundary, not outside scope.

Add actual `hass.async_stop(force=True)` behavioral RED→GREEN and adjacent first-executor/load/readback/ack cases. Use correct public framework task ownership before the first executor submission, retaining delayed/eager-start semantics and dependency-free fake compatibility; don't manually patch private SDK task sets, copy SDK code or alter installed Core. Investigate eager task start before assuming registration precedes first I/O. Preserve all18 existing test methods and old1280 snapshot bytes. A parallel read-only investigation checks the same raw-child pattern in approved4C1a; no policy Store edits are authorized in this GuardedStore-only correction. New candidate requires independent full regression and fresh SPEC then quality.

Retained lifecycle lock/owner reservation, epoch admission and reversible unload; source-load/policy-expiry/ack/observation ordering; Registry-ready tri-state; incident-aware no-yield native gate and explicit outcomes; accepted same-content common rule retirement; authenticated v2/native APIs; Card; recovery/history/export/races; separately authorized .223 live gates. All remain pending.
