# Independent SPEC verdict: BLOCKED (evidence completeness only)

Frozen candidate engine 64ab3c7c797f7936740144c6c617709c0397482191016e2f550f848650357c3b; tests 356cb350ec0eb108d90c1041676bc63300893e6c580b3768bd7f1023d767cb41. Before/after hashes unchanged; baseline HEAD 345e16f6155d27f53b9e0ed027b8466703a3ad41; tracked source/tests diff empty.

Read actual Task4 contract, frozen Task4B plan, complete implementation and 40-test file. No concrete durable-engine behavior violation found in inspection or independent execution. This is not quality approval or HA Store/Auth/Registry/wiring proof.

## Blocking evidence gap

The supplied task4b-fresh-redo-zs6tnzab directory has only final-operation_policy_engine.py and final-test_operation_policy_engine.py as candidate snapshots. There is no initial four-None-shell source snapshot or per-cycle RED/GREEN source/test snapshot. The fresh initial directory task4b-user-authorized-fresh-redo-3588e72a02e1489cac53b50864154eac contains initial.json (hashes only) and run.py. The supplied runner run.py lines 16 and 22-23 hashes files and saves logs/metadata but never saves their bytes. Thus the required before-shell inspection, independently recomputed per-stage source/test hashes, test-definition equality, helper-unchanged comparison, and only-four-bodies-after-RED proof cannot be completed from provided artifacts. Do not manufacture historical snapshots now; provide original captured bytes/authoritative contemporaneous evidence if available.

Raw logs do show real first-call Store write-count assertion failures: set/close expected1 actual0; clear/retire expected4 actual3. They are NOT missing method/import/NoneType errors. Metadata pairs report equal test hashes, RED preceding GREEN, and expected production hash chain. Current four tests exercise exact policy/expiry/replay, orphan clear preserving other scopes, first-close metadata, source-held rule retirement and non-resurrection. These are credible behavioral RED logs, not old scaffolding proof. Historical old SPEC remains BLOCKED and is not rewritten. The outstanding gap is independent source-byte provenance verification, not relabeling the new behavior logs as scaffolding.

## Actual independent commands and results

With explicit repo+tests PYTHONPATH, PYTHONDONTWRITEBYTECODE=1 and each process's own TMP/TEMP/TMPDIR:
- uv run --no-project --offline --python 3.11 python -B -m unittest test_operation_policy_engine -q: 40 OK, 0 skips (Python 3.11.15).
- Same Python 3.14: 40 OK, 0 skips (Python 3.14.5).
- uv run --no-project --offline --python 3.11 python -B -m unittest discover -s tests -q: 158 OK, 0 skips.
- Same Python 3.14: 158 OK, 0 skips.
- Each interpreter: python -B <this-directory>/adversarial.py: 8 OK, 0 skips. New independent tests cover strict trusted-probe admission/CAS/fingerprint ordering; save/load alias isolation; resolved exact-close replay and literal first reason; pause during all four save paths; repeated cancellation holding both locks through transport settlement, quarantine and reload receipt; 8 corrupt crosslink variants; combined production-capacity 1100-policy expiry in ONE save with 1100 revision steps and last500 system audit rows; receipt pruned by expiry then stale CAS denial without resurrection.

Focused/full overlap; do not sum as distinct cases. Eight independent cases are outside implementer's 40; parameter/subcases are not additional runner tests. Core/Node reruns left to parent as requested. Asyncio slow-task diagnostics under parallel capacity runs are retained in raw logs; no failures/skips.

Files written only inside this unique scratch directory: runners, adversarial probe, metadata/audit/outputs and this report. No repo edits, commits, deploy, network/device/user-browser actions or quality approval.
