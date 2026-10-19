# Task4A independent SPEC review: PASS

No blocking contract deviation found. Read-only repository review; only reviewer-owned scratch files created.

## Independently executed
- Python 3.14.7: focused 17/17, full pure 118/118, additional adversarial 12/12; no skips.
- Python 3.11.15: focused 17/17, full pure 118/118, additional adversarial 12/12; no skips.
- Adversarial suite includes all byte-range Cc/Cf controls, full Unicode Cf/Cs sweep, seeded 1200 TTL/calendar cases with three expiry microsecond comparisons each, strict flags/container subclasses, timestamp domain edges, OR ordering, device A/B/None binding, malformed unrelated closures, source-resolution precedence, literal text preservation, deepcopy separation and retirement scope collisions.
- Audited 13 recorded RED/GREEN cycles: all RED logs include actual assertion failures, no import failures; corresponding GREEN logs pass. Two stale-write false RED attempts explicitly excluded by implementer. Cycle 10 includes an additional genuine boundary TypeError, not an import/fixture failure.
- Independent tracked custom_components/tests/.github comparison: 43 existing files equal baseline after line-ending equivalence; no existing-code delta. Exact SHA256 of both new files matches parent-supplied hashes.

## Evidence
- focused314.log / focused311.log
- pure314.log / pure311.log
- verified-adversarial314.log / verified-adversarial311.log
- verified-adversarial-results.json
- review-results.json (includes original RED/GREEN excerpts and baseline/hash checks)
- adversarial_review.py / run_review.py

Initial adversarial logs intentionally retained: test_01 initially misclassified U+00AD (Cf) as acceptable, causing one reviewer-probe error on each interpreter. Corrected only the scratch probe to reject Cf as specified; verified-adversarial-* are the final results. No production change was needed.

## Scope and qualifications
- Rule-policy retirement is a pure candidate helper; common rule-writer persistence remains 4C. Actual mutation/recreation noninheritance is not yet delivered.
- Registry lookup/error tri-state, persisted expiry/clock floor, authorization, Store/locking, dispatch gate and UI confirmation are future adapter/runtime work, not claims made by 4A.
- No live HA, network, browser/device operations, commits, deployment or frozen artifact modification.
- Parent separately reports required-Chrome Node 163/163 with zero skips and Core 36/36 on each pin; not independently rerun by this SPEC reviewer.
- Parent identifies 62 pre-existing whole-repo Ruff diagnostics in two immutable Task3 evidence scripts, exactly HEAD; active custom_components/tests Ruff passes. Therefore a whole-repository Ruff-clean claim must be qualified, not treated as a new 4A regression.
