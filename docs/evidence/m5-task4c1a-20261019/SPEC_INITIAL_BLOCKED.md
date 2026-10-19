# Task4C1a independent SPEC review

Verdict: BLOCKED against the literal frozen requirement that swallowed write/serialization errors and failed native replacement must not return success. No quality approval. No repository/evidence/Core installation edits.

## Reviewed candidate
- Repository HEAD ba366a96426f39d6b6eb3ddcb8a165985766ef10; branch feature/m5-operations-workflow.
- Whole new adapter SHA256 1571fc3cf984b4877fd685714d3c08f0ac933a95eb670031b5ff972dd01cdfff
- Whole new tests SHA256 40b267d0cd6e32c7848b550b8cb66dafb5805ea1343829fc11e4bb16acf57702
- const SHA256 cf87a960eeb7606442f1063fb6b90b14b64a61af483cab3c21ce578ed768b38a; diff is exactly the two additive constants.
- Approved 4B engine/test hashes match context before and after; see before.json and after.json. Git status remained the same four paths, including parent-owned untracked plan.

## Concrete blocker
`custom_components/uninus_device_monitor/operation_policy_store_ha.py:148-155`, specifically lines 152-154: raw save is invoked and success is inferred only from equal physical readback. If the pre-existing valid data already equals candidate, a swallowed WriteError, swallowed SerializationError, or a genuinely failed native Windows atomic replacement returns normal success.

Reproduction uses the actual production factory, atomic=True/private=False, both installed native Core pins, Python3.14.5:
1. `await adapter.async_save(_empty())` to create the canonical native file.
2. Hold `Path(adapter.store.path).open('rb')` open on Windows.
3. `await adapter.async_save(_empty())` again.
4. Actual AtomicWriter -> MoveFileExW raises WinError5; Core logs/swallowing occurs; adapter nevertheless returns normally because unchanged old document equals candidate.

This is a direct adapter same-document case. It is not evidence that the existing domain engine publishes a new/different human mutation after failed write: its revision-changing cases correctly fail and quarantine. If equal pre-existing durable content is intended to count as successful idempotent fulfillment despite a failed attempted write, that needs an explicit contract qualification rather than silently claiming the currently absolute fault statement has passed.

`adversarial.py` supplies eight new tests outside the authored31: both pins run8, pass5, fail3, skip0. The three expected StorageError failures are exactly the equal-document WriteError/SerializationError/real-native-replacement cases. `identical_observation.py` independently confirms normal return AND unchanged actual bytes for all three faults on both pins. Native fault is not mocked. Full traces and native versions in per-pin logs.

## Verified positive evidence
- Independently executed `python -m unittest discover -s tests/ha_framework -q` using the actual installed native pinned environment interpreters: Core2026.9.1:67 OK/0skips; Core2026.10.2:67 OK/0skips. Used explicit NODE26.7 and all TMPDIR/TEMP/TMP and caches under this owned scratch. Direct installed interpreters avoid uv cache mutation; actual command paths are recorded in core.json/result.json.
- Both native suites measured actual full-capacity encoding1868792bytes, bound8388608.
- Authored tests exercised descriptor MAX+1 race, factory atomic dispatch/privateFalse, wrong source/ack path/key no damage, actual stopping/final-write events zero raw calls/queued listeners, owner/stop changes during awaited I/O, cancellation after actual executor entry, repeated cancellations preserving source/policy/adapter locks, readback uncertainty/quarantine/receipt reload without TTL extension, unchanged source/ack bytes.
- New five passing adversarial cases: missing-key/BOM/trailing/deep malformed envelopes preserved fail-closed; valid postcommit tamper comparison; multiply-cancelled entered read with late error and waiting caller/no orphan diagnostics; final synchronous preflight-return owner/stop change zero raw calls; transport bool/wrong versions and input alias mutation while waiting for adapter lock.

## Independent full-snapshot TDD audit and replay
- `audit.json`: recomputed all three full-file hashes in all41 original snapshots; compared before/result/index commands/hashes/timestamps and raw log hashes.18 RED/GREEN pairs have byte-identical tests, chronological run metadata, genuine behavioral assertion failures, and actual GREEN return0.5 COVERAGE entries remain labeled already-green, not fabricated RED.
- All41 phases were separately reconstructed from frozen HEAD custom_components/tests/pyproject in newly owned scratch and overlaid with exact three snapshot files. `replay.json`:41/41 original exit status and executed case count matched. No original evidence rewritten.
- Original first RED is preserved, audited and replayed: valid existing envelope actual async_load returnedNone and failed exact `_empty()` equality. Not missing module/method/scaffolding.
- `19-late-error-RED` independently reproduces the Python3.14 shield diagnostic through actual adapter save/native writer fault: `StorageError exception in shielded future`, failing `contexts == []`. Its same-test GREEN passes with owned wait/drain; no global logging suppression.
- Strict-envelope RED includes14 assertion failures plus6 malformed-input production parser/validator exception escapes, not import or fixture failures.

Pure173 Python3.11/3.14 and Node163 Chrome regressions were NOT independently rerun in this SPEC pass; parent planned separate full matrix. No whole-repo quality/CI/deployment/actual mute-delivery approval is made.

## Reuse
`review.py core`, `review.py replay`, `review.py adversarial` reproduce this reviewer workflow using read-only installed native pins and fresh owned subdirectories. Do not reuse existing output names to overwrite proof; allocate a new root before rerunning. `identical_observation.py` is the minimal native blocker diagnostic; set PYTHONPATH to repository + tests/ha_framework and all three temp variables to fresh owned scratch.
