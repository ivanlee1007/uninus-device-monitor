# Independent final SPEC: FAIL (new adjacent initialization/denial blocker)

Reviewed shipped Card SHA256 `5aea69fbca5e8bd57bc023dd3efafe2b1ed53cd87449e3d46939d442916ab6f5`.
No repository/source/test/backend edits, commit, push, deployment or user browser used.

## Original blocker fixed
- Immutable original independent probe code rerun against actual shipped Card: 75/75 pass, 0 fail, 0 skip.
- Immutable original browser initialization fixture: config-first/hass-first x transport/unknown_command all 4 pass; safe legacy visible, one inventory request each.
- Central initial-scope exception at Card lines 150-161 compares captured primitives and preserves already-false legacy safety and denial latches; no unconditional re-enable.

## New reachable blocker (P2)
`custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js:416` starts inventory refresh on a public pre-configuration M4 denial without checking configuration. `_loadInventory` first accesses missing configuration at line 863 and its catch dereferences `this._config.entity_ids` at line 883, throwing an unhandled asynchronous TypeError.

Reproduction uses only public lifecycle, no `_denyOperations` invocation:
1. Create actual Card, assign valid admin hass before setConfig.
2. Mount/connectedCallback. Initial `/alerting` call rejects with authoritative denial before configuration arrives.
3. Allow one event-loop turn; browser emits `unhandledrejection: TypeError: Cannot read properties of undefined (reading 'entity_ids')`.
4. First setConfig then preserves the denial and accepts fresh ordinary empty inventory correctly, but cannot undo the uncaught exception.

Five accepted denial envelopes tested: unauthorized, forbidden, nested forbidden, native home_assistant_error/Unauthorized, nested native error.
- Independent added Node probes: 0/5 pass, 5/5 fail solely on actual unhandled rejection (all other latch/ordinary-inventory/no-storm assertions passed).
- Own isolated real headless Chrome: 5/5 public-lifecycle cases independently reproduced exactly one unhandled rejection each. No live HA or user session.
- Evidence: adjacent-probes.cjs, adjacent-results.json, adjacent-chrome.html, adjacent-chrome.json, adjacent-chrome.log under this directory.
- This is not a demonstrated privilege leak: denial latch and legacy quarantine remain intact. It is an unhandled initialization error on the real public denial route, missed by the implementer's direct `_denyOperations(..., true)` adjacent fixture.

## Other rerun gates
- Exact required Node entry only: REQUIRE_BROWSER=1 Node26.7 --test tests/card.test.cjs tests/card.geometry.test.cjs: 160 pass / 0 fail / 0 skip / 0 cancelled.
- Geometry actual shipped Card: 36 profiles, widths 1920/3840/430, all measured overflow 0; smallest action 92x44. Form/input/focus/bad number buffer retained; continued -5; scroll 650->650; rebound click retained at all widths.
- Core 2026.9.1 and 2026.10.2 actual installed imports: 36/36 each, no skips. Each includes 5 actual registered ActiveConnection/AuthManager/Store-to-Card bridge tests, with five new native-wire capture JSON files per version.
- Backend production diff against aa63a6a remains zero bytes.
- Logs: node.log, authority-probes.log, initialization-chrome.json, core-2026.9.1.log, core-2026.10.2.log. Machine-readable aggregate in summary.json (aggregate predates extra adjacent failure; this verdict is the overall result).

## Evidence handling incident
First rerun output redirection compared Windows backslash path against the probe's forward-slash literal, so the original root results JSON was transiently overwritten by the successful 75/75 result. Immediately saved those new bytes as authority-probes-first-run-results.json and restored the original old 73/75 JSON byte-for-byte from the untouched parent docs/evidence archive. Restored SHA256 is `39b7549269b7692c61def9837422773639c54feb475b0b4b3e99d14b15bc3ed4`, identical to the archived original. Original probe code, original HTML, original Chrome JSON and old logs were not modified. Corrected rerun writes only new-prefix output and verifies original/reference hashes unchanged before/after. Also corrected an owned Chrome fixture UTF-8 serialization issue; fixture setup failures are not behavior RED evidence.

Verdict: do not advance to independent quality/commit gate until the public pre-config denial exception is addressed and independently rerun. No merge/release/live acceptance claim.
