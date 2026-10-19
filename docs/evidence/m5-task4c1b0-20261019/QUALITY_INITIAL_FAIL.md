# Independent QUALITY/SECURITY review: FAIL

## Reviewed freeze

Baseline: `e091aa85b326676dd6430bd7344f431072438851`.

- Full 463-line `custom_components/uninus_device_monitor/alerting_ha.py` read, SHA256 `499fe898f4773ccb0264666a5ce829b74ca4bbb1b173b26ee9bd21140470c063`.
- Full 576-line new lifecycle test read, SHA256 `3947f06b7193051382fafd91430f2956fa8e593fc2997fae4a62e8da8bd3c864`; 18 native test methods.
- Read relevant source AlertEngine load/publish/mutation lock/quarantine paths, OperationEngine load/acknowledgement double-lock/quarantine paths, HA operations adapter, and unchanged AlertRuntime shutdown/drain.
- Read actual installed Store and Core stop/executor/task APIs for both requested pins. Extracted sections identical across pins, except reported source paths/full-core file hashes. No installed SDK files edited.
- Canonical-EOL baseline comparison confirms header and AlertRuntime-to-EOF unchanged; candidate source adds exactly 56 lines.

## Blocking logic error Q1 (high): child task loses native Core executor tracking

Location: `alerting_ha.py:69-73`, especially `asyncio.create_task(transaction)` at line 70; native executor awaits at lines 141, 143, 160, 169, 172.

Core's actual `async_add_executor_job` selects `_tasks` only when the submitting current task is itself in `hass._tasks`; otherwise it adds the executor future to `_background_tasks` (both pins' sdk.log lines 567-579). The new child uses raw asyncio task creation and is not HA-tracked, even when its calling source mutation is HA-tracked. Thus its actual executor future becomes a background future. Core's real async_stop Stage 2 directly cancels those background futures (sdk.log lines 468-488). GuardedStore's asyncio.wait protects its child against caller cancellation but cannot prevent this independent native future cancellation.

Reproduced under actual HomeAssistant.async_stop(force=True), with a normal HA-tracked source mutation blocked in the real native atomic writer, per-instance writer/verification instrumentation, and a STOP event listener holding Stage 2 alive. Before releasing the physical executor, both pins produced:

```
caller_ha_tracked=True
background_executors_before_stop=1
caller_done=True
caller_cancelled=True
source_lock_held=False
executor_finished=False
verified=[]
operations=0
core_state=STOPPING
stop_done=False
```

The child already exited, the operation disappeared from the owned set, and the source caller released its lock while actual native I/O was still blocked. Verification never runs after that child cancellation. A drain cannot represent this physical I/O once the child is gone. This violates the narrow already-entered-native-write-before-STOP settlement contract. It is not process destruction, event-loop destruction, shutdown timeout, cross-process interference, or a demand to implement future owner-epoch/admission wiring: failure happens in live Core STOP Stage 2, deliberately held open.

The identical probe replayed against the baseline module extracted into this review's scratch PASSES both pins: background executor count 0, caller unfinished, source lock held throughout blocked I/O, and verification completes after release. This establishes a new child-provenance regression rather than an existing broad lifecycle omission.

Existing candidate test `test_native_write_already_entered_before_stop_is_drained_and_verified` only invokes set_state(stopping), bypassing Core's real background-future cancellation. Its green result therefore does not cover this boundary.

## Actual verification

Full exact commands/environment/timestamps are recorded in execution.json and the native-stop execution manifests. All execution uses offline uv, requested exact pins, Python 3.14, isolated fresh TMPDIR/TEMP/TMP per pin, explicit repo/tests/framework/reviewer PYTHONPATH, PYTHONDONTWRITEBYTECODE=1, and specified Node executable. No live HA, browser, device, credentials, publication, SDK alteration, or repo writes.

For each of 2026.9.1 and 2026.10.2:

1. `uv run --no-project --offline --python 3.14 --with homeassistant==PIN python -m unittest discover -s tests/ha_framework -q`: 94 PASS, 0 skipped; exit 0.
2. `uv run --no-project --offline --python 3.14 --with homeassistant==PIN python -m unittest test_quality_probes -v`: 4 PASS, 0 skipped; exit 0. Neighboring boundaries: cancellation of secondary native-coalesced load does not poison shared future; shared native failure identity preserved for two callers plus drain; three independent drains with repeated cancellation preserve original readback error and cancellation messages; queued source mutation remains quarantined after a cancelled commit.
3. `uv run --no-project --offline --python 3.14 --with homeassistant==PIN python -m unittest test_native_stop_probe -v`: 1 FAIL, 0 skipped; exit 1. Concrete Q1 assertion: caller escaped active physical I/O during actual Core STOP.
4. `uv run --no-project --offline --python 3.14 --with homeassistant==PIN python -m unittest test_baseline_exact_native_stop_probe -v`: 1 PASS, 0 skipped; exit 0. Same native-stop behavior against byte-exact baseline source, scratch-loaded under a distinct module name; no SDK/global monkeypatch. An earlier baseline extraction through terminal text lost only its final newline (also passed both pins); that original artifact/log is preserved. The later baseline_alerting_ha_exact.py matches git-show bytes exactly; final-exact-integrity.json records the successful check. baseline-exact-native-stop-execution.json records both authoritative baseline commands.

All barriers are per-instance injection into native operations. Native scheduling/atomic-writing/loading/stop behavior is real. Every blocked worker is released and settled in finally before fixture cleanup. Framework logs include intentional fault-injection diagnostics; no claim that repository-wide Ruff is clean. No pure/Node re-run or TDD replay was needed.

## Integrity and limitations

See integrity.json and before/after fingerprint manifests. 120 nonmetadata files fingerprinted; no differences. Exclusions are docs/**, evidence/**, .git/**, explicitly allowing parent-owned metadata changes. All tracked protected nonmetadata files canonical-EOL equal baseline. No whole-repository unchanged claim. New test/source reviewed hashes match exact freeze. Final protected policy-store and SDK hashes are recorded separately in final-integrity.json.

No security issues found in inspected changes; no secrets, unsafe deserialization, shell/eval execution, or expanded external access in the candidate. This is a logic/concurrency blocker, not an identified security exploit.

Remaining owner lifecycle/admission integration, policy gate, source reload availability semantics, cross-process guarantees and legacy swallowed-identical-write failure behavior remain outside this review's approval scope. No fixes made.
