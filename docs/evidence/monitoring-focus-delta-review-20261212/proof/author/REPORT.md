# Repository-only monitoring-search repair — review handoff

## Outcome and scope
- Working tree based on unchanged HEAD `d6254597ee904567d8cb25d6472d253e7360baf0`; only two tracked files modified. No commits, pushes, deployments, SDK/backend/schema/storage/version/CI/docs changes, credentials or live HA/browser interactions.
- Production `custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js`: preserve an already-complete, authorized, non-writing monitoring dialog for ordinary renders, not just background renders. Reconcile dependent rows, selected counts, button state, and error text from the existing escaped renderer. Retain search/source/bulk controls, the open native modal, list element, and still-visible checkbox nodes. Install each checkbox listener once, including newly filtered-in rows. Existing draft-identity, source-CAS, catalog-completeness, authority and inflight gates remain unchanged.
- Permanent regression `tests/card.selected-scope.browser.test.cjs`: extend existing 430px and 1920px real-Chrome cases (suite case count intentionally stays five). CDP keyDown/text/keyUp types a complete six-character search without refilling/refocusing. Assert trusted inputs, zero native blur, continuous dialog/input identity, focus/caret after every character including background refresh; check zero/nonzero filter results, trusted Backspace and middle-caret insertText, Cancel zero writes, source filtering/reopen, selected/clear/bulk counts and checkbox continuity, exact original-CAS Save payload, native rule-editor continuity, and denial purging private editor/focus with no stale-event resurrection.
- Browser fixture HTML unchanged. No disabling HA shortcuts, pausing polling, deleting input events, or overriding native methods.

## Genuine RED / GREEN and evidence qualification
- `red-blur/` is the behavioral RED captured BEFORE production edits: both widths fail on first trusted key because the original native search emits trusted blur with relatedTarget=null and is replaced along with its open modal. The standalone fixture can subsequently regain final focus automatically; it does not claim to reproduce the live HA shell's permanent post-event lost-focus/Assist symptom. It proves the matching destructive rerender/focus-continuity defect with actual Chrome keyboard events.
- Earlier `red/` and `red-keyboard/` identity failures are retained, not misrepresented as final-state focus-loss reproductions.
- `red-final-baseline-replay/`: supplementary replay of the FINAL frozen regression against baseline HEAD JavaScript in a separate thin fixture tree, both widths fail on the identical trusted-blur assertion. Baseline Git blob uses repository-normalized line endings; original pre-edit working bytes remain in `red-blur/snapshot/`. Final regression test hash equals all final GREEN runs.
- `browser-final-2/` and `browser-final-unset/`: final candidate source and tests pass every native keyboard/focus/filter/security assertion at both widths, plus unchanged geometry tests. All final gate snapshots/hash comparisons match the current candidate.

## Final verification (not summed across reruns)
| Gate | Result | Evidence directory |
|---|---|---|
| Node 20.19.0 contract entries | 192 pass, 0 fail/cancel/skip, rc=0 | contracts-final |
| Node 20.19.0 required Chrome browser entries, explicit proof root | 5 pass, 0 fail/cancel/skip, rc=0 | browser-final-2 |
| Same browser entries, CARD_SCOPE_PROOF_DIR unset (actual CI default) | 5 pass, 0 fail/cancel/skip, rc=0 | browser-final-unset |
| Python 3.14 + actual Core 2026.9.1 affected shipped Card/native wire entries | 23 pass, rc=0, no skips | native-2026.9.1-capture-unset |
| Python 3.14 + actual Core 2026.10.2 same affected entries | 23 pass, rc=0, no skips | native-2026.10.2-capture-unset |
| Node syntax for both changed files; git diff --check | rc=0 | final-summary.json checks |

Native scope deliberately covers directly affected shipped Card bridges, not the unchanged whole 212-case backend foundation. Native calls use real Core/Auth/ServiceRegistry/Store; only local DOM/JSON-lines transport/inert services are fixtures. Expected Unauthorized/unavailable/conflict fault-injection diagnostics are retained. SELECTED_WIRE_CAPTURE, CARD_SCOPE_PROOF_DIR, CARD_BRIDGE_CAPTURE and RULE_CARD_CAPTURE explicitly unset in final native reruns. NODE explicitly points to v20.19.0 for Python-spawned bridges.

## Commands and environment
All commands run with cwd `C:/Users/ivanl/.hermes/cache/scratch/device-monitor-m4-live`.

Node executable: `C:/Users/ivanl/.hermes/cache/scratch/selected-node20-compat-mgjo80x5/node.exe`.
Chrome executable: `C:/Users/ivanl/AppData/Local/ms-playwright/chromium-1248/chrome-win64/chrome.exe`.

```
NODE --test --test-reporter=tap tests/card.test.cjs tests/card.selected-scope.test.cjs
NODE --experimental-websocket --test --test-reporter=tap tests/card.geometry.test.cjs tests/card.selected-scope.browser.test.cjs
NODE --experimental-websocket --test --test-reporter=tap tests/card.selected-scope.browser.test.cjs
uv run --no-project --offline --python 3.14 --with homeassistant==2026.9.1 python -m unittest -v test_selected_scope_card_wire test_rule_notifications_card_wire test_card_operations_bridge
uv run --no-project --offline --python 3.14 --with homeassistant==2026.10.2 python -m unittest -v test_selected_scope_card_wire test_rule_notifications_card_wire test_card_operations_bridge
```

Browser env: REQUIRE_BROWSER=1, BROWSER_PATH_ONLY=1, CHROME_PATH as above; TMPDIR/TEMP/TMP each the run-owned existing `tmp` directory. Explicit proof root run uses its own `proof`; default run removes CARD_SCOPE_PROOF_DIR. Native env additionally PYTHONNOUSERSITE=1, PYTHONPATH=`repo;repo/tests;repo/tests/ha_framework`, NODE as above. Exact absolute commands, timestamps, source/test hashes, env, raw child logs and return codes are recorded per run in before.json/result.json/raw.log. Source/test bytes copied before execution under each snapshot directory. Runner scripts run_gate.py/run_native.py/replay_red.py are also retained here.

## Intermediate failures retained honestly
- `green/`: typing assertions passed, but a newly added Escape-after-nonempty-search assumption failed because native search consumes Escape to clear itself; switched that probe to the actual Cancel button, retaining the existing independent keyboard Escape test.
- `green-3/`: added denial probe changed fixture.hass rather than the current cloned card._hass transport; corrected only the isolated fixture routing.
- First native runs each had 4 failures/3 errors: an attempted delegated checkbox listener changed the non-bubbling bridge's existing event contract. Removed that attempt and retained original direct checkbox listener semantics with once-per-node binding; both pins then pass all 23 cases twice. No backend or frozen Python tests changed.
- `green-final/`: Chrome DevToolsActivePort EBUSY harness startup race at 430px; `browser-final/`: pending Browser.close CDP cleanup cancellation after the 430px result file had recorded all assertions PASS. Neither is counted as behavioral RED nor successful gate. Current frozen bytes then pass two full browser reruns (explicit/default proof roots), no skips/cancellations. No unrelated harness changes made.
- Git warns test file LF would normalize to CRLF when Git next touches it; source retains original CRLF. No staging performed. Parent must account for normalization when freezing reviewed/committed bytes.

## Candidate SHA-256
- `custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js`: `b6aaa84504b6adbc9f5487a73203685bf73984dfcc2d98ea058c8aa15461fb8b`
- `tests/card.selected-scope.browser.test.cjs`: `96799999296a6be196098cbca1a6a7309a95332c918b0c62881c0194c05e550b`
- `candidate-tracked-manifest.json` records all 712 tracked working-file SHA-256 values. `final-summary.json` aggregates all runs without hiding failures; before/result metadata retain exact commands/env.

No owned Chrome processes with this evidence-root command-line marker remained on final process inspection. No live acceptance claimed. Parent independent SPEC then quality review, and any subsequently authorized live .223 acceptance, remain outside this repository-only repair.
