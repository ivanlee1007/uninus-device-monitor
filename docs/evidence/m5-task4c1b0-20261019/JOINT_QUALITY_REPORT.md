# Independent JOINT QUALITY / SECURITY review — PASS

## Verdict and scope

No blocking security concern, logic error, or regression was found in the frozen four-file corrective foundation. This is an independent QUALITY verdict based on source inspection and new executions, not a relabeling of SPEC or parent results. It does **not** approve full M5, publication, runtime owner/lifecycle/admission/gate wiring, all later shutdown stages, or process/loop destruction.

Repository: `C:/Users/ivanl/.hermes/cache/scratch/device-monitor-m4-live`

HEAD: `e091aa85b326676dd6430bd7344f431072438851`

Reviewer artifacts: `C:/Users/ivanl/.hermes/cache/scratch/m5-joint-quality-5pqq1klf/`

| Frozen file | Raw SHA256 |
|---|---|
| custom_components/uninus_device_monitor/alerting_ha.py | 9401fa5f8b1720ee63e5c0d99ebcee201a9ffee0ef5870e0502d71677e9dd205 |
| tests/ha_framework/test_guarded_store_lifecycle.py | 3362caa4380944c67233df45c3f43e0e12e793332c17f6081193eb8dbe2ca0c5 |
| custom_components/uninus_device_monitor/operation_policy_store_ha.py | 42c76c590558b0325f43c8f3535c62eed76e38d49798f794c3c25af92b03f39c |
| tests/ha_framework/test_policy_store_native_stop.py | 2df265f47774fb52b8492aa5686cc36389efa656b5e89f5dc73d76264991d26b |

The same bytes were checked before/after execution and copied to `frozen-candidate/`. `before.json`, `after.json`, `preservation.json`, and `method-preservation.json` establish preservation independently. All 25 original tracked test files remain canonical-EOL identical to HEAD. The prior 24 Guarded test methods remain AST-identical in the final 27-method file; the original policy 40-method file and policy engine retain the supplied exact raw hashes. Guarded's prefix and AlertRuntime-to-EOF remain canonical-EOL identical to HEAD. All production/test-tree inventory hashes remained unchanged during this review.

## Actual independent executions

All native executions used offline uv, actual Home Assistant distributions, **Python 3.14.5** (observed in the uv environment), and Windows 10. Each run recorded explicit NODE, PYTHONPATH, PYTHONDONTWRITEBYTECODE, and reviewer-owned TMPDIR/TEMP/TMP in its `execution.json`. No SDK files or repository files were modified.

| Group | HA 2026.9.1 | HA 2026.10.2 | Skips |
|---|---:|---:|---:|
| Full native framework discovery | 115 PASS | 115 PASS | 0 |
| Byte-exact original quality probes 4 + original actual STOP probe 1 | 5 PASS | 5 PASS | 0 |
| Newly authored adjacent adversarial probes | 5 PASS | 5 PASS | 0 |
| Original policy `run_scenario` functions with a fresh assertion wrapper | 5 scenarios PASS | 5 scenarios PASS | 0 |

Programmatically aggregated: **250 unittest executions**, plus **10 policy scenarios**, across eight successful test/scenario subprocesses. The new registration method contains 12 adapter/error/operation combinations per pin, 24 executions of those combinations across the two pins; these are included in the five new methods, not additional distinct test methods. Two further subprocesses only captured actual SDK source and versions; they are not counted as tests.

Commands and child exit codes are preserved in `initial-results.json`, `adversarial-results.json`, `policy-results.json`, and `review-results.json`; every per-run directory contains `execution.json` and unedited `output.log`. `run_review.py`, `test_fresh_adversarial.py`, `policy_wrapper.py`, and the byte-exact original probes make the executions reproducible. Original policy `main()` was deliberately **not** called: its old-source hash guard is inappropriate for this candidate. The unchanged scenario functions were imported from a byte-exact copy and assigned a new output root. Both wrappers asserted SDK/source before-after equality; SDK freezes covered 10029 and 10280 Python files respectively.

### Fresh nearby counterexamples attempted

1. **Actual Stage 2 + two coalesced native loads + cancellation of both callers and two drains.** Both transactions were registered before executor submissions. One real native file read served both loads; cancellation did not poison Core's shared `_load_future`. Repeated cancellation could not finish any caller/drain before release. Both postflight diagnostics ran; all four tasks preserved their first cancellation arguments, including empty arguments. No late loop diagnostics.
2. **Actual Stage 2 + late readback error + three independent drains.** A real successful save and physical verification were followed by an injected StorageError behind a thread barrier. One drain was repeatedly cancelled, two were not. The noncancelled caller retained the exact original error object; drains could not steal it or escape early. The first empty cancellation was preserved; physical bytes remained valid.
3. **Drain capture time.** A drain coroutine was created before an operation, but its body began only after the native preflight had entered. It correctly captured and waited for that operation. This rules out capture at coroutine-object creation rather than body entry.
4. **Registration boundaries on both adapters, load and save.** Direct BaseException, empty-arguments CancelledError, and TypeError were each raised by the public creator before starting the transaction. Every combination closed the unstarted coroutine, propagated the exact original error, created no fallback task, and performed zero executor I/O. The policy alias lock was released without observer pollution.
5. **Actual Stage 2 + cancelled queued policy alias + cancelled late physical readback failure.** After a real policy commit, an alias save was cancelled while waiting for the same adapter mutex. It could not disturb the active readback. Repeated cancellation of the active engine caller retained source/policy/adapter locks until physical settlement. Durable revision became 1, published revision remained 0, and the engine quarantined the outcome. No orphan error or observer pollution.

These probes do not replace the original failures: the original four quality probes, actual STOP probe, and five policy scenarios were also independently rerun successfully against the exact candidate.

## Source quality analysis

- `alerting_ha.py:56-106`: wait-based ownership does not propagate caller/drain cancellation into its children. The operation caller still receives its own result/error. Captured drains retrieve late outcomes without changing their callers' results. The operation set is bounded to unfinished transactions and the snapshot does not serialize or close later admission.
- `alerting_ha.py:69-92`: actual Core creation uses public `hass.async_create_task(..., eager_start=False)` before first executor I/O. Unstarted transactions are closed if creation raises. The no-task-API fallback remains confined to the legacy-fake compatibility path; actual creator exceptions do not trigger fallback.
- `alerting_ha.py:148-183`: ownership spans load preflight, native load, postflight; and save diagnostics, native atomic I/O, physical verification. Terminal state is rechecked after the last pre-save diagnostic and immediately before raw async_save, without an intervening yield. Native not_running/starting/running remain permitted. This does not change legacy identical-bytes swallowed-write semantics or add a new common writer policy.
- `operation_policy_store_ha.py:89-110`: the only production correction is the public non-eager Core creator and close/re-raise creation boundary. The surrounding native exact-attempt observer, strict bounded reader, canonical identity, owner checks, alias mutex, independent candidate/readback, and engine quarantine remain intact.
- Read the full two new test files, both production adapters, production diff against HEAD, and surrounding source/ack/policy consumers and cancellation handlers. Neither adapter mutates SDK private task buckets or globally monkeypatches SDK behavior. Per-instance native observer state is restored on all existing save paths. Policy's pre-existing runtime-cancellation behavior is not silently broadened into a new first-message-preservation contract; the first-cancellation preservation claim here is for Guarded caller/drain handling and rejected-creation identity.
- Inspected actual SDK source from both pins (`sdk-*/output.log`). The default eager creator runs before registration; executor classification depends on membership in Core's current task set; Stage 2 cancels background futures and swaps the foreground set. Explicit non-eager registration addresses that actual failure trajectory, not just a synthetic cancellation path. Later submissions after the swap need not remain in the old foreground set; the held Stage 2 probes prove their settlement before caller release, not a guarantee across arbitrary later stages.

## Security and full change inventory

`change-inventory.json` and `git-status.txt` enumerate six tracked modified paths and 37 untracked paths, including documentation and archived records. Empty staging was not treated as an empty change. Production scope is the frozen adapters and two full new tests; documentation/evidence are records, not additional executable features.

`review_static.py` scanned added lines of all modified tracked files and the complete contents of all new UTF-8 text files: 27 textual paths, with no secret-assignment/token, shell-injection, eval/exec, pickle/YAML, SQL-interpolation, or external-network pattern matches in that changed-text scope. Manual source review also found no new untrusted path input, unsafe deserialization, exfiltration, authorization bypass, or unsafe execution primitive. Pattern silence alone was not used as approval.

All 16 new evidence ZIPs were additionally inspected **as data, without extraction or execution**. `archive-security-scan.json` records 4691 file entries, 4679 decoded text entries, and zero unsafe archive member names. Its 92 credential-pattern matches are copies of the existing `tests/card.test.cjs:943` synthetic secret-rejection/rendering fixture. Each matching entire archived file was verified byte-identical to the tracked fixture; context at lines 935-950 establishes deliberate rejection/non-rendering, not credentials. `security-triage.json` records every location and disposition without emitting credential values. Binary member payloads were not text-scanned. No confirmed security concern remains.

## Additional quality gates

`quality-static-results.json` and associated raw logs record:

- active Ruff over `custom_components` and `tests`: exit 0;
- Ruff format check of exactly the frozen four files: exit 0;
- AST parsing and in-memory compile of all four files: PASS, no pyc write;
- `git diff HEAD --check`: exit 0.

The shell PATH had no standalone Ruff; the offline uv Ruff environment succeeded. No global-repository Ruff-clean claim is made; immutable archived Task3 diagnostics are outside this active gate. No extra pure-suite, standalone browser, or Chrome-version gate was run or claimed here; parent results remain parent results. The required NODE was supplied for native discovery, including its existing Card bridge checks. 163 denotes the parent's distinct TAP case count, not a browser version requirement.

## Limits, warnings, and write boundary

- The original actual STOP probe still emits Core's task-running-after-final-writes warning. It is preserved in both `original-*/output.log` files, not suppressed or relabeled as warning-free. The Stage 2 lifetime assertions pass; this approval does not cover all later stages or process destruction.
- The native denial tests really exercised Windows held-open replacement denial and retained native WriteError logs. The non-Windows test branch uses an actual nonreplaceable-directory fixture and appears suitable by inspection, but **Linux execution was not performed** here.
- Existing old REDs, historical wrapper mistakes, and the implementer's missing-NODE failures were not rewritten or rerun as invented historical successes. No long provenance replay was needed for this independent quality pass.
- All created scripts, new probes, copied candidate/probe bytes, temporary native stores, logs, JSON, source captures, and this report are confined to this new reviewer directory. No source/test/evidence/SDK edit, code fix, commit, push, merge, deployment, release, live HA, interactive browser, device, or credential operation was performed.

Machine-readable result: `verdict.json`. Aggregated real results: `review-results.json`. Artifact integrity: `MANIFEST_SHA256.json` plus `verify_artifacts.py`. No remaining blocking finding; publication decisions remain with the parent.
