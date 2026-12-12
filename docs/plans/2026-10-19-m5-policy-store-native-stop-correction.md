# M5 Task4C1a Real Core STOP Correction Implementation Plan

> **For Hermes:** Use strict vertical behavioral TDD and fresh SPEC then independent quality. Parent owns docs/evidence/publication. This is a newly confirmed defect reopening an earlier approval, not a claim the old tests never ran.

**Goal:** Preserve policy Store/source/policy/alias locks, native outcome observation and physical readback until actual entered I/O settles during real Core STOP Stage2.

**Architecture:** Correct the policy adapter's framework task ownership before its first executor submission, preserving its existing drain/observer/alias/verified-persistence algorithm. No source/ack/runtime/domain/API/Card wiring. The related GuardedStore correction is separately implemented and both frozen corrections will be regressed/reviewed together.

**Tech Stack:** Real production factory on Core2026.9.1 and2026.10.2, Python3.14; existing pure3.11/3.14 and required Chrome gates. Baseline HEAD `e091aa85b326676dd6430bd7344f431072438851`.

## Confirmed new blocker and frozen original

Approved `operation_policy_store_ha.py` SHA `04b7f657dd7943b4383f6ad9c8a688f4a208659fad3f79f399f63a85bb1d44e4`; original native40 tests SHA `eedfc8de73634a787956d31c380ded9b7da7e8d8d6ff7ee75b48761f4c2f41e3`. Earlier SPEC/quality and e091 CI were real, but do not cover this newly reproduced native STOP path; approval is reopened.

Read-only investigator `policy-native-stop-wvrthkm6/REPORT.md` reproduced five production-factory scenarios per pin; controller independently copied the original probe and reproduced all five per pin at `policy-stop-parent-red-xb43990o`. Real `hass.async_stop(force=True)`, alive Stage2 listener, actual executor still blocked: caller CancelledError, source/policy/alias locks released; write attempt observer restored prematurely; successful native commit lacks postwrite readback. Engine quarantine does not repair lifetime/locking.

Cases: write_success, real Windows replace-denied write, load_read, postcommit readback, first diagnostic. Neither process/loop destruction nor shutdown timeout is involved. No caller was deliberately untracked: public hass.async_create_task(...,eager_start=False) caller is foreground; the adapter's raw asyncio child is not.

Both native SDKs bucket executor futures by current task membership in `_tasks`; Core Stage2 cancels background futures directly. Public task API defaults eager=True, which can submit first executor before registration. Use an appropriate public API with registration-before-I/O semantics; do not patch private buckets or SDK/writer code. Core also replaces its tracked set during STOP, so inspect post-STOP readback ordering rather than infer full-stage protection.

## Frozen edit scope

- Modify ONLY `custom_components/uninus_device_monitor/operation_policy_store_ha.py`, minimally the task-creation boundary; add native tests to `tests/ha_framework/test_operation_policy_store.py` while preserving all40 existing method bodies byte-for-byte. Alternatively add a new uniquely named framework test file if that better preserves existing tests; report exact inventory.
- Preserve existing bounded single-descriptor8MiB reader, strict envelope/ledger validator, production factory1/1 atomicTrue/privateFalse, exact Store/task/payload attempt observer, alias-shared lock, cancellation/late-error drain, pre-entry owner/HA stop guards and unknown-commit reconciliation. Do not copy/replace native writer or weaken identical-save failure semantics.
- No changes to already revised GuardedStore candidate SHA `49bfb0b20acf33f567e666f1f58fbf4eb5a751396e07b1cd2dc03fe583367357` / lifecycle tests `3fe2baa61e6cf63029e34889240efd441b0b781de7419d2aca674a62708831fd`; no domain engine/4A/4B/setup/unload/Card/CI/schema/service edits.
- Original policy engine SHA `739e3994ccc3b9b58b02f4d0e16a45baf0cee4d12e59c98247ff6d9275f0858f`,55 tests and historical evidence stay unchanged.
- No live HA/browser/device/credential access, commit/push/merge/deploy/release. Only owned headless local browser tests permitted. No installed SDK edits/global monkeypatches.

## Vertical TDD sequence

1. Add one genuine native STOP regression reproducing a real production-factory write/operation with actual atomic executor entered, real Core STOP Stage2 kept alive, valid ledger and original observer/alias locks. Assert caller and source/policy/alias locks cannot finish/release or restore observer before physical settlement. Capture exact full source/test bytes, command/time/hash BEFORE RED; confirm behavioral assertion (not fixture/import/presence error).
2. Apply minimal framework-aware task ownership correction; capture before GREEN and rerun same test unchanged on both pins. Keep original cancellation semantics; no guessed rollback or retries. Public API failure must not silently fall back to untracked native tasks.
3. Add neighboring cases for first diagnostic/read, actual postcommit readback, aliases, real late native replace failure and repeated cancellation. Cover default eager registration trap with native evidence. New immediately-green checks are coverage, not business RED. Release every gate in finally, wait native executor/STOP settlement, require no orphan handler diagnostics. Do not hide actual provider/shutdown logs.
4. Independently rerun original five-scenario read-only probe unchanged. It intentionally encodes old-failure observations, so report its raw exit and actual scenario state accurately; do not rewrite the old probe/results or force its old failure-count exit to mean GREEN. New fixed-behavior tests establish GREEN directly.

## Regression and revision gates

Full framework both pins now has base100 tests (including the separate corrected GuardedStore24); add exact new count, no skips. Pure3.11/3.14 each173, required Node26.7/owned headlessChrome163, active Ruff/ownedformat/compile/JSON/JS/diffcheck. Old62 immutable Task3 driver Ruff diagnostics remain, no global clean claim. No inflated overlap counts.

Use uv --no-project --offline --python3.14 --with homeassistant==PIN with separated flags, explicit repo+tests PYTHONPATH/NODE26.7, PYTHONDONTWRITEBYTECODE1, new owned TMPDIR/TEMP/TMP/output paths. Normal shared immutable SDK cache works; no giant cache bootstrap or repo .venv/uv.lock.

Controller verifies both revised components, then fresh joint SPEC/provenance/native adversarial review and only afterward quality/security. No publication until exact-head CI passes. No actual runtime wiring before this reopened policy Store defect is closed. Future owner/lifecycle/gate/writer/v2/Card/live scope remains unfinished.
