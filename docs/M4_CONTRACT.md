# M4 durable alerting implementation contract

Status: implementation acceptance contract, not a completion claim.

## Scope and original requirements

Issue #5 remains authoritative: persistent numeric above/below/range rules, duration,
cooldown, safe restart, approved HA service actions and Card save/readback. M4 also
provides durable deduplicated alert records; acknowledgement, snooze, retention/export
and operator workflow remain M5. No live deployment or physical actions are authorized
by development alone.

## Shared wire contract (schema_version 1)

Administrator-only WebSocket commands (all error responses are explicit failures):

- `uninus_device_monitor/alerting`: no arguments. Returns
  `{schema_version: 1, revision: integer, available: boolean, error: string|null,
  rules: [Rule], alerts: [Alert], allowed_actions: [string]}`.
- `uninus_device_monitor/save_rule`: `{expected_revision: integer, rule: Rule}`.
  Returns the full authoritative alerting snapshot after durable save.
- `uninus_device_monitor/delete_rule`: `{expected_revision: integer, rule_id: string}`.
  Returns the full authoritative snapshot after durable save.

Read and mutations require administrator permission. `revision` is a CONFIGURATION
revision: only an actual rule save/change or delete advances it. Telemetry values,
alert transitions, action completion and restart bookkeeping persist without advancing
this configuration revision, so a changing sensor cannot prevent rule editing.
Mutations enforce revision comparison; stale configuration clients receive a conflict
instead of silently overwriting changes. An identical idempotent rule save returns the
same revision and complete authoritative rule. The frontend confirms full rule equality,
not only its ID, before claiming a successful save. Snapshot read sequence guards still
prevent pre-write reads from replacing a newer write, even with equal revisions.
All human text length bounds count Unicode code points (Python `len`, JavaScript
`Array.from(text).length`), not UTF-16 code units; truncate only on code-point boundaries.
No raw exception strings, attributes, credentials or arbitrary service errors cross
this boundary. An unavailable store must never look like a healthy empty alert list.

Rule fields (no additional fields accepted):

```
{
  "id": "temperature-high",            // [a-z0-9_\-], 1..64
  "name": "High temperature",          // plain text, 1..120
  "entity_id": "sensor.temperature",  // valid lowercase HA entity ID
  "enabled": false,                   // required boolean; UI defaults disabled
  "operator": "above",               // above | below | range
  "threshold": 35,                    // finite number for above/below; null for range
  "minimum": null,                    // finite number for range; otherwise null
  "maximum": null,                    // range requires minimum < maximum
  "duration_seconds": 60,             // finite integer 0..86400 (not boolean)
  "cooldown_seconds": 300,            // finite integer 0..604800 (not boolean)
  "severity": "warning",             // warning | critical
  "action": null,                    // optional approved notification action below
  "notify_on_recovery": false        // M5-B2 opt-in: recovery notification on active→normal
}
```

`notify_on_recovery` is inert without an `action` (no channel, no notification) and
pre-B2 rules/storage that omit it load as `false` (normalize-in-place, never quarantine).

`above` and `below` are strict comparisons; `range` means OUTSIDE the inclusive
normal range: value < minimum OR value > maximum. Non-numeric, non-finite,
unknown/unavailable/missing states interrupt the pending duration and do NOT resolve
an active alert. Disabled/deleted/edited rules explicitly resolve old active alerts
with a reason; pending timers are invalidated. State continuity across HA downtime
is unproven: reset pending duration at startup, retain active alerts and cooldown;
do not replay actions for restored active alerts. Expose interrupted input honestly.

Action shape: `{service: "persistent_notification.create", data: {message: "...",
title: "..."}}`. Initial positive allowlist contains ONLY
`persistent_notification.create`; no arbitrary `domain.service`, templates, scripts,
scenes, remote URLs or actuator targets. Message required 1..1000 and optional title
1..120, plain strings. Deny high-risk domains additionally and reject unknown data
keys. This is a deliberate safe initial supported subset, not unrestricted automation.
Only an administrator can enable an action rule. All rules without action still
produce durable alerts.

Alert public fields:

```
{
 "id": "stable-generated-id", "rule_id": "temperature-high",
 "entity_id": "sensor.temperature", "name": "High temperature",
 "severity": "warning", "status": "active", // active | resolved
 "opened_at": "UTC ISO timestamp", "updated_at": "UTC ISO timestamp",
 "resolved_at": null, "value": 36.0,
 "reason": "condition_met", // includes source_unavailable, recovered, rule_changed, rule_deleted
 "action_status": "none", // none | suppressed | pending | succeeded | failed | interrupted
 "recovery_action_status": "none" // M5-B2; same domain as action_status; resolved records only
}
```

No acknowledging/snoozing controls in this M4 UI. Rule ID is alert dedupe identity
while active; repeated samples update the same alert rather than creating duplicates.
Recovery resolves the active record. A new breach after recovery creates a new record;
notification attempts during cooldown are suppressed. Save intent/state BEFORE action
execution. On save failure, no action; never automatically retry uncertain actions
after restart. Persist action completion and expose failure without service internals.

M5-B2 recovery notification: when an opted-in rule (`notify_on_recovery: true` with an
`action`) transitions active→normal, the same rule action fires once through the same
service channel as the alert; the outcome is recorded on the resolved record's
`recovery_action_status` (durable intent → dispatch → completion, identical lifecycle
to alert actions, including pending→interrupted on restart). Recovery shares the
rule's per-rule cooldown window: a recovery inside `cooldown_seconds` of the last
notification attempt (alert or recovery) is recorded `suppressed` without dispatch.
Steady normal never repeats a recovery. Only condition-based recovery (`reason:
recovered`) notifies; rule edits/deletes resolve through `_resolve()` (`rule_changed`/
`rule_deleted`) and never notify — the B3 manual-close boundary: a future manual
close resolves incidents without a `recovered` reason and therefore stays silent.
Rule pause (`pause_rule_notifications`) suppresses recovery exactly like alert actions
(the notification gate denies dispatch → `suppressed`); lifecycle pause/stopping
invalidates pre-dispatch recovery intents. The operations acknowledgement ledger is a
separate strict read contract: its projection strips `recovery_action_status`, so B2
facts never leak into operations snapshots.
M5-B3 manual close: the `uninus_device_monitor.close_alert` service (administrator-only,
response-only, five literal fields: alert_id, confirm_condition_active, reason,
expected_revision, request_id) manually resolves an active persistent incident. Close is
a policy-ledger decision, not a condition transition: it appends a `close_alert` audit row
and a `closures` entry (actor_user_id, closed_at, request_id, reason) to the operation
policy ledger and leaves the alert record untouched — the condition alert keeps tracking
silently (no dispatch, no rewrite) while the incident is closed. Eligibility is strict:
only active incidents with `reason: condition_met` can be newly closed
(`can_manual_close`); source-unavailable and resolved records are rejected, and
`confirm_condition_active` must be exactly true. The actor is trusted internal context
(ServiceCall.context.user_id, re-admitted as an active non-system administrator after
both locks and before any persistence); an `actor_user_id` field on the wire is rejected.
Retries with the same request_id and payload replay the original receipt; a different
request on an already-closed incident records `already_closed` and preserves the first
closure metadata. A closed incident never fires notifications: close is not an alerting
state transition, and the B2 recovery notification only fires on condition-based
active→normal recovery of the alert record — a later breach after natural recovery opens
a NEW incident (new id, not in `closures`, independently closeable). Audit history is
append-only; bounded retention follows the existing ledger semantics (audit ≤500 rows;
closures are keyed to retained alert records). The card validates `closures` and
`close_alert` audit rows exactly (reason domain identical to the backend: 1..240 code
points, no Cc/Cf/Cs), offers the close entry only for eligible incidents with a fresh
policy feed, and renders the closed state escaped.

- Health snapshots and numeric alerts remain separate; availability alone is not process safety.
- Pending duration uses observed monotonic time; notification cooldown uses the actual
  execution clock after durable intent save. Delayed I/O and queued recovery/rebreach
  cannot consume cooldown before the first action attempt. An unfinished intent stores
  a conservative UTC anchor and restores at most one full cooldown without replay.
- Rule generations are scoped to the edited/deleted rule; unrelated saves/deletes
  preserve continuously breached duration and unaffected queued observations. Lifecycle
  pause/resume invalidates pre-pause dispatch even if persistence was awaiting I/O.
- Active alert identity (entity, name, severity) must match its enabled rule; corrupt
  cross-record relationships fail closed. Resolved history retains original identity.
- Notification pause is scope-independent (M5-B4): the policy ledger accepts rule,
  device and incident scopes and suppressions union. A device pause suppresses
  notifications for every rule of that device only — device membership is the current
  registry value at gate time, so rules added later are covered too; an incident
  pause suppresses only that incident (a later incident of the same rule is a new
  identity and still fires); the optional same-device sibling linkage
  (`include_siblings`, rule scope only, exactly true, recorded sparsely in the
  set_suppression audit parameters) also suppresses sibling rules whose entity maps
  to the same device. Deviceless entities never match a device scope. Device
  admission requires registry membership; incident admission requires an active
  alert; resume clears one scope only. The card keeps its rule-scoped toggle and
  validates all three scopes plus the sparse linkage flag fail-closed.

## Runtime and lifecycle

HA Store uses versioned validated data and atomic writes. Restore malformed or
unsupported data fail-closed without overwriting it; treat a missing store separately
from damaged storage. Serialize mutations/evaluations through a lock. Rule changes,
time callbacks, evaluation, unload and action dispatch must not race stale actions.
Use HA state events plus a bounded periodic tick so duration expiry and source recovery
do not require a browser or new sample; cancel listeners/timers at unload and stop.
Expose a backend summary sensor/feed if feasible within existing config-entry model;
Card snapshot remains authoritative and does not evaluate numeric rules itself.
Cap rules/history and preserve active alerts; bounded state scalar/string fields.

## Frontend

Keep A/B/C and existing device detail behavior intact. Add an administrator-only
alerting section with rule list, create/edit/delete, numeric operator fields, duration,
cooldown, severity and disabled-by-default enable checkbox. Action opt-in only, with
an explicit notification-only label. Render durable active/resolved records separately
from inventory availability, making that semantic distinction visible. Fetch snapshots
on connection, after writes and at a bounded cadence while connected; stale responses
cannot overwrite a newer write. Clear administrative data on disconnect, user change
or permission failure. Never make monitoring inventory depend on alerting availability.
Save must read authoritative response, show validation/conflict errors and not pretend
an unsaved configuration succeeded. Escape all text and preserve focus where relevant.

## Verification

TDD vertical slices: observed failing tests followed by passing implementation.
Pure tests cover strict threshold/range boundaries, duration at exact boundary,
invalid inputs, cooldown, dedupe/recovery, restart/no replay, corruption/versioning,
save failure, revisions, action allowlist and service failure containment. Adapter tests
cover real registration/setup paths where possible, permissions, state/timer scheduling
and cleanup. Frontend tests cover persisted payload/readback, operator validation,
admin gate, races, failure states, escaped content and teardown. Real browser geometry
covers original A/B/C and new form at desktop/4K/430px. Distinguish simulated adapter
fixtures from real HA tests; no simulated evidence is called Live HA verification.

## Advanced history/export wire contract (M5-B5, schema_version 1)

Administrator-only WebSocket commands over the three durable ledgers
(alerting records, acknowledgement audit, policy audit). Authorization
precedes any ledger lookup; the read holds the house lock order
(source -> operations -> policy) so one query sees one atomic ledger state.
Unknown keys are rejected by the strict command schema (`invalid_format`);
domain violations return `validation_error`; internal errors are sanitized.
An unavailable ledger never looks like a healthy empty history: all three
ledgers must be available, otherwise `available: false` plus a closed error
vocabulary, empty records and no partial export.

- `uninus_device_monitor/history`: optional `start`, `end` (UTC ISO strings,
  inclusive boundaries, `start <= end`), `rule_id` (`[a-z0-9_-]{1,64}`),
  `scope` (rule|device|incident), `limit` (int 1..500, default 100),
  `cursor` (opaque, <=2048 chars). Returns `{schema_version: 1, available,
  error, filters, records, next_cursor, total_matched}`. Records form one
  deterministic timeline: alert (13-key closed set), acknowledge (9-key) and
  policy (11-key) rows ordered by (parsed UTC time, kind rank, unique
  tie-break; system rows tie-break on a zero-padded revision). The cursor is
  a float-safe keyset token: continuation compares parsed datetimes
  (integer-microsecond exact) and string tie-breaks, never a boundary-exact
  float delta against a >= gate (M6_RELEASE flake root cause).
  `total_matched` counts the whole filtered set and is constant across pages.
- `uninus_device_monitor/export`: the same filters plus required `format`
  (json|csv); no pagination. Returns `{schema_version: 1, available, error,
  format, filename, content, encoding, sha256, byte_length, record_count,
  filters}`. Bytes are canonical and reproducible — no wall clock, no
  randomness: JSON is one compact UTF-8 line (sorted keys, no trailing
  newline); CSV is a fixed 25-column header (always present), LF endings,
  minimal quoting, sparse cells empty, nested values as compact sorted JSON
  cells. `sha256` covers the exact UTF-8 bytes of `content`; the Card
  re-verifies it client-side whenever WebCrypto is available and fails
  closed (no download) on mismatch. The export includes the full audit
  chain (acknowledgement and policy rows, including system rows) and is
  bounded only by the ledgers' own retention (<=1500 records worst case).
- Filter semantics compose with AND. The time range is inclusive; `rule_id`
  keeps alerts of that rule and acknowledgement/policy rows linked to them
  through a retained alert (a pruned alert never links, it is excluded);
  `scope` returns only policy audit rows of that target scope — alert and
  acknowledgement records carry no policy scope and are excluded while a
  scope filter is set.
- The alert projection is whitelisted to the durable 12-field alert schema
  plus `kind`: alerting-only fields introduced elsewhere (for example a
  future recovery status field) never leak into history/export bytes;
  adopting one is an explicit contract change.

See [ADR 0009](decisions/0009-advanced-history-export.md) for the design
rationale (keyset pagination, reproducibility, admin boundary).

## Official API references inspected

- Home Assistant Core `homeassistant/helpers/storage.py` (Store async_load/async_save,
  atomic_writes; current dev source).
- Core `homeassistant/helpers/event.py` (state tracking and interval callbacks).
- Home Assistant contributor documentation, Actions in integrations (service registration).

Release/merge and production deployment remain gated by independent review and real HA
verification. No M4 completion label solely from pure tests or fake HA adapters.
