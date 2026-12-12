# Initial scope-binding fix handoff

Repo: C:/Users/ivanl/.hermes/cache/scratch/device-monitor-m4-live
Baseline: aa63a6a; feature/m5-operations-workflow. Existing parent work preserved.
Only repo files changed by this slice:
- custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js
- tests/card.operations.test.cjs

## Transition policy
_replaceAuthority centrally distinguishes initial scope binding (captured old scope null, configured new scope non-null, every other captured authority value unchanged) from genuine authority replacement. Binding still invalidates epoch/read owners, snapshots, editors and pollers, but does not revoke an already-safe initial legacy state and does not clear denial identity, inventory denial or permission notice. It NEVER sets legacyAuthoritySafe=true. A previously false value remains false. In-place role/user/connection changes captured before first setConfig are genuine boundaries; configured scope changes, demotion, promotion, reconnect and detach remain fail-closed. Native operationsFlight retention was not modified.

## Assertion RED/GREEN
m5-t3-initial-binding-red.log: exactly 2 tests executed, 0 pass/2 fail; real public Card hass-before-config with safe sensor fixture and generic transport / unknown_command inventory rejection. Both fail the required source equality, actual inventory != expected legacy; not harness/import errors.
m5-t3-initial-binding-green.log: same 2 tests, 2 pass/0 fail/0 skip after minimal central fix.
14 additional adjacent tests are verification coverage, NOT RED claims. These cover config-first parity; first config concurrent in-place role, user, transport and connected-value changes; earlier genuine revocation; retained denial latch/notice; later scope/role/reconnect revocations; late pre-config privileged read ownership. The prior denial adjacency directly invokes the common denial transition with inventoryDenied=true, not a new public transport denial fixture.

## Full actual verification
- REQUIRE_BROWSER=1 Node 26.7.0, exact entry: --test tests/card.test.cjs tests/card.geometry.test.cjs. 160 tests / 160 pass / 0 fail / 0 cancel / 0 skip. Operations module imported by card.test.cjs, not double-listed. Fake missing-browser environment cleared.
- Pure Python: 101 tests OK (offline uv, Python 3.14).
- Pinned Core 2026.9.1: 36 tests OK, including 5 actual Card/native Core bridge tests.
- Pinned Core 2026.10.2: 36 tests OK, including 5 actual Card/native Core bridge tests.
- Core confirmed runs capture imported installed Core version, subprocess exit=0, exact 36 count and OK. Intentional Unauthorized/storage-failure diagnostics remain in untrimmed logs.
- Required owned headless browser geometry: 36 A/B/C x four-state profiles across 1920/3840/430. Maximum measured overflow 0, smallest action 92x44px. Native form/input nodes and focus retained, incomplete number buffer retained, continued -5, scroll 650->650, rebound click retained at each width.
- Additional owned Chrome synthetic fixture runs actual shipped Card in both input orders x transport/unknown_command: 4/4 legacy fallback safe/visible, one inventory request each. No user browser/session or HA network used.
- Ruff check ., both JS syntax checks, compileall, git diff --check: exit=0.
- git diff aa63a6a -- custom_components ':!custom_components/uninus_device_monitor/www': empty; backend production unchanged.

## Source SHA-256 (working-tree bytes)
Card JS: 5aea69fbca5e8bd57bc023dd3efafe2b1ed53cd87449e3d46939d442916ab6f5
operations tests: 93a6d6bb57c16a96b03c6ba0bc0f0bd59d71d4faa90997fd3353afe4e60285c7

## Evidence (all managed scratch, not parent docs/evidence)
Prefix: C:/Users/ivanl/.hermes/cache/scratch/m5-t3-initial-binding-
red.log, green.log, node.log, pure.log, core-2026.9.1.log, core-2026.10.2.log,
core-2026.9.1-confirmed.log, core-2026.10.2-confirmed.log, static.log,
chrome.html, chrome.log, chrome.json, verify.py, handoff.md.
Original ownership and SPEC raw probes/logs untouched. Existing generic geometry runner emits its usual synthetic-local width JSON/PNG paths.

## Issues / remaining gates
Standalone extra Chrome fixture initially guessed a noninstalled Chrome path, then had a head/body timing setup error. Both were fixture-only, corrected using installed-browser discovery and explicit body; neither counted as RED. Final extra Chrome 4/4 and complete browser suite passed. Existing parent plan CRLF conversion warning remains informational.
No backend, version, layout, commit, push, deployment, live HA, credentials or configuration changes.
Parent must repeat independent SPEC against these exact source hashes, then quality/security review before any commit. These implementation tests are not self-approval or live acceptance.
