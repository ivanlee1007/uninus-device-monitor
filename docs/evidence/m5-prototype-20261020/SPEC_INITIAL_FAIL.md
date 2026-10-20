# Independent joint SPEC review

Status: FAIL — one reproduced basic-records/reopen defect. Review complete; no quality or publication approval. Frozen 15-file candidate byte-checked before/after and unchanged.

## Blocking finding P2: last-rule history becomes inaccessible after reopening

`custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js:566-568` returns before reading rule policy state whenever both the current rule list and the Card policy cache are empty. Repro: actual shipped button pauses rule → native deletion of last rule retires pause → existing Card reload correctly shows set/retire audit → disconnect/reopen a fresh Card → snapshot stays null and recent records says no available records. Manual reread also emits zero policy requests. The real native ledger remains available at revision/source_revision 2 with both actor/time/result records. Thus this is not missing backend data, policy expiry, or a deferred advanced-history feature.

Independent bounded actual shipped Card ↔ ActiveConnection/AuthManager/ServiceRegistry/physical Store probe failed the same acceptance assertion on Core 2026.9.1 and 2026.10.2. See `adjacent-2026.9.1.log`, `adjacent-2026.10.2.log`, respective observations JSON, and `adjacent-*/wire/`. Existing 17 backend + 7 Card/native cases independently passed on each pin. No source/test/SDK edits or deployment performed.

## Review and positive acceptance

Read all authorized tracked diffs and full new adapter/bridge/native test files, against the reduced prototype plan. Checked actual startup prepare/load/start, source-locked pending-intent gate and final generation/current-owner handoff, fixed 3600s native services/four-key input, trusted AuthManager actor, source/policy CAS separation, exact registered WS schema and native response wrapper, expiry/replay/current-state projection, identical-save/edit/delete durable retirement, and common Card authority/pending promise gates. The shipped Card makes rule scope, future-new-incident-only effect and no notification retraction explicit. Existing acknowledgement remains usable, with an independently rerun real native ACK button/Auth/Store roundtrip passing.

The original last-rule-deletion bridge case passes and is not the finding: it retains an already-populated Card policy cache. The focused counterexample adds only reopen/cache loss to that same basic-records workflow. It falls within plan Include #3, refresh/reopen retention, and required last-rule history, not advanced filtering/export. Backend safety and successful pause/clear are not disproven by this UI read-admission defect.

## Independent execution

| Gate | Actual result |
| --- | --- |
| Core 2026.9.1, 17 backend + 7 shipped Card/native | 24 PASS |
| Core 2026.10.2, 17 backend + 7 shipped Card/native | 24 PASS |
| Node 26.7.0, existing `tests/card.test.cjs` entry | 168 PASS; 0 fail/cancel/skip |
| Core 2026.10.2 existing ACK actual-button/native/Auth/Store case | 1 PASS |
| Adjacent reopen/basic-records case, Core 2026.9.1 | 1 genuine assertion FAIL |
| Same adjacent case, Core 2026.10.2 | 1 genuine assertion FAIL |

These are overlapping gates, not a summed count of distinct tests. This independent Node entry excludes the 3 geometry cases; the parent full matrix/geometry proof is separate and was not relabeled as this reviewer's execution. Exact commands/environment and raw logs are in this directory; bridge captures are local synthetic DOM/transport against real isolated native Core/Store, never live HA.

## Bounded behavior-first provenance inspection

Inspected authentic new source-CAS and retirement tracer pairs 04→05 and 06→07, checking captured source/test bytes against their preexecution hashes and raw assertion failures/successes. The failing assertions exercise stale source rejection and actual pause retirement, not module-existence scaffolding; test files are unchanged across each selected pair. Also inspected Card `native-red-1`, `native-green-1`, `native-green-2`: names are not verdicts (`native-green-1` really fails durable policy revision 1 != 0); the following captured source fixes readiness/button binding and `native-green-2` passes with unchanged bridge/test bytes. Verified those captured source/test hashes and saved the narrow source diff. Did not replay old Store phases or reconstruct prior foundational history.

## Artifact and scope limits

- Frozen exact 15-file map: `candidate-before.json` and `candidate-after.json`, identical to the parent candidate map; source candidate remains unchanged.
- Structured report: `verdict.json`. Probe: `test_adjacent_reopen.py`; commands/logs/observations and exact native bridge captures retained beside it.
- All created/modified outputs are in this new managed scratch directory only. No production, repository tests, old logs, dependency/SDK, CI, version, browser profile, credential, device or live HA changes.
- No fixes applied. No commit/push/deploy/publication. No full-M5/M6 completion, current CI, broad security/quality approval, or live acceptance claim.
- Deferred device scope, separate incident snooze, manual closure/recovery notifications/export/redesign remain out of scope.

