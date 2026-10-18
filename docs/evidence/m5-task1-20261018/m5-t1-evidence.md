# M5 Task 1 pure-domain evidence

Repository: C:/Users/ivanl/.hermes/cache/scratch/device-monitor-m4-live
Owned additions only: custom_components/uninus_device_monitor/operations.py; tests/test_operations.py.
No commit, push, deployment, HA access, configuration changes, device service calls, tag, or release.

## Final measured verification

- Python 3.14.7.
- m5-t1-final-operations.log: unittest discover test_operations.py, 25 tests, 4.488s, OK, zero skips.
- m5-t1-final-full.log: unittest discover tests, 101 tests, 5.467s, OK, zero skips.
- m5-t1-final-quality.log: uvx ruff check . passed; compileall custom_components tests passed; git diff --check passed. git status listed only the two owned new files.
- Additional git diff --no-index --check against /dev/null showed no whitespace errors in either untracked addition. Git emitted LF-to-CRLF warnings and its normal difference exit code 1.

## Vertical RED/GREEN logs

All files are in C:/Users/ivanl/.hermes/cache/scratch/.
Actual assertion RED followed by GREEN: m5-t1-{NN}-red.log and m5-t1-{NN}-green.log for NN=01,02,03,04,05,06,07,08,10,11,12,13,14,15,16,17,19,20,21,23 (20 measured assertion-RED cycles).
Cycle 01 is the real AlertEngine durable acknowledgement tracer bullet: active versus acknowledged assertion failed, then one test passed.
Cycle 07 includes input-validation assertion failures and a wrong-exception behavioral error (not import/setup failure).
Cycle 09 filename m5-t1-09-red.log is NOT RED evidence: the in-flight stop verification already passed because lock/availability behavior was implemented in preceding slices. No implementation was changed for it.
m5-t1-18-verification.log (20 tests) and m5-t1-22-verification.log (25 tests) are additional already-green regression proofs, not RED evidence.

## Domain choices to review

- Backward injected wall time is rejected rather than writing a nonchronological, unloadable audit.
- Deduplication replays only the retained 500 audit requests. An expired original retry at its old observed revision conflicts. Reusing its request ID with a NEW observed revision while that ID remains in original acknowledgement metadata is rejected by strict candidate-ledger validation, not replayed or written.
- Store protocol: None means genuine absence; ValidationError means corrupt data; other exceptions mean unavailable storage. The future guarded HA transport must preserve this distinction.
- A confirmed save during synchronous source pause/stop can publish once, but returns available=false with no alerts/audit and never changes source state. Cancellation or write failure quarantines this operations engine until an explicit successful reload.
- This implements only M5 Task 1. Task 2 HA transport/adapter, administrator context derivation, integration/UI workflow, and complete M5 acceptance remain outside scope.
