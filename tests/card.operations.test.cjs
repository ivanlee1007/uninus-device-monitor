"use strict";
const assert = require("node:assert/strict");
const { beforeEach, test } = require("node:test");
const { Card, storage } = require("./card-harness.cjs").installHarness();
const { selectedMonitoring, actionServices } = require("./card-selected-fixtures.cjs");
const actor = "a".repeat(32), incident = "b".repeat(32), at = "2026-10-18T00:00:00+00:00";
const sourceAlert = () => ({ id: incident, rule_id: "temperature", entity_id: "sensor.temperature", name: "Temperature", severity: "critical", status: "active", opened_at: at, updated_at: at, resolved_at: null, value: 36, reason: "condition_met", action_status: "none" });
const feed = () => ({ schema_version: 1, revision: 0, source_revision: 0, available: true, error: null, alerts: [{ ...sourceAlert(), condition_status: "active", acknowledgement: null }], audit: [] });
const alerting = () => ({ schema_version: 2, revision: 0, available: true, error: null, rules: [], alerts: [sourceAlert()], action_mode: "registered_services", authorized_rule_ids: [] });
// The refactored card only opens the L tab's command/alerting panel when the
// inventory carries devices or orphan entities; one neutral orphan keeps the
// moved controls reachable without changing any device-count assertion.
const fixtureOrphan = { entity_id: "sensor.fixture_orphan", name: "Fixture Orphan", domain: "sensor", platform: null, state: null, unit_of_measurement: null, last_changed: null, last_updated: null, safe_attributes: {}, projection: { safe_attribute_count: 0, attributes_omitted: false }, availability: "missing", disabled: false, area: null, health: { level: "unknown", reasons: [] } };
const inventory = { schema_version: 2, devices: [], orphan_entities: [fixtureOrphan], areas: [] };
const tick = () => new Promise(resolve => setImmediate(resolve));
// Tab switches persist the selected view into the harness storage; keep every
// test on the documented default view instead of leaking the previous test's tab.
beforeEach(() => { storage.clear(); });
function nativeResult(payload, snapshot = feed()) {
  const operation = { request_id: payload.service_data.request_id, alert_id: incident, actor_user_id: actor, action: "acknowledge", expected_revision: 0, revision: 1, occurred_at: at, outcome: "acknowledged" };
  snapshot.revision = 1; snapshot.audit = [operation];
  snapshot.alerts[0].status = "acknowledged";
  snapshot.alerts[0].acknowledgement = { actor_user_id: actor, acknowledged_at: at, request_id: operation.request_id };
  return { context: { id: "synthetic-context", user_id: actor, parent_id: null }, response: { operation, snapshot, replayed: false } };
}
async function setup(mutate, options = {}) {
  const calls = [], card = new Card();
  card.setConfig({});
  const hass = { user: { id: actor, is_admin: true }, connection: { connected: true }, states: {}, async callWS(payload) {
    calls.push(payload);
    if (payload.type.endsWith("/monitoring")) return selectedMonitoring();
    if (payload.type.endsWith("/action_services")) return actionServices();
    if (payload.type.endsWith("/validate_action")) return { valid: true, schema_checked: true };
    if (payload.type.endsWith("/inventory")) return inventory;
    if (payload.type.endsWith("/alerting")) return alerting();
    if (payload.type.endsWith("/operations")) return options.read ? options.read() : feed();
    if (payload.type.endsWith("/rule_notifications")) return { schema_version: 1, revision: 0, source_revision: 0, available: true, error: null, clock_floor: "1970-01-01T00:00:00+00:00", policies: [], closures: {}, audit: [] };
    return mutate ? mutate(payload) : nativeResult(payload);
  } };
  card.hass = hass; card.connectedCallback(); await tick();
  return { card, calls, hass };
}

test("M5 actual stable-ID button emits native response-only service and installs authoritative acknowledgement", async () => {
  const { card, calls } = await setup();
  try {
    // Acknowledgement controls moved into the L tab; open it before touching them.
    card.shadowRoot.querySelector("#monitor-tab-L").click();
    await tick();
    const button = card.shadowRoot.querySelector(`#ack-${incident}`);
    assert.ok(button, "the shipped persistent-alert list needs an acknowledgement button");
    assert.match(card.shadowRoot.innerHTML, /待確認/);
    button.click(); await tick();
    const writes = calls.filter(p => p.type === "call_service");
    assert.equal(writes.length, 1);
    assert.deepEqual(writes[0], { type: "call_service", domain: "uninus_device_monitor", service: "acknowledge_alert", service_data: { alert_id: incident, expected_revision: 0, request_id: writes[0].service_data.request_id }, return_response: true });
    assert.match(writes[0].service_data.request_id, /^[a-f0-9]{32}$/);
    assert.equal(card._operationsSnapshot.alerts[0].status, "acknowledged");
    assert.match(card.shadowRoot.innerHTML, /已確認（條件仍作用中）/);
    assert.match(card.shadowRoot.innerHTML, new RegExp(actor));
    assert.match(card.shadowRoot.innerHTML, /critical/);
  } finally { card.disconnectedCallback(); }
});

test("M5 operations feed validates complete bounded nested schema before copying or rendering", async () => {
  const corruptions = [
    s => { s.extra = {}; }, s => { s.revision = Number.MAX_SAFE_INTEGER; },
    s => { s.source_revision = -1; }, s => { s.available = false; s.error = "not_loaded"; s.alerts = []; },
    s => { s.alerts[0].id = '<img src=x onerror=alert(1)>'; },
    s => { s.alerts[0].name = { html: "injection" }; }, s => { s.alerts[0].entity_id = "sensor." + "x".repeat(256); },
    s => { s.alerts[0].extra = { target: "private" }; }, s => { s.alerts[0].reason = "arbitrary"; },
    s => { s.alerts[0].value = NaN; }, s => { s.alerts[0].opened_at = "not-a-time"; },
    s => { s.alerts[0].condition_status = "healthy"; }, s => { s.alerts[0].status = "acknowledged"; },
    s => { s.alerts.push(structuredClone(s.alerts[0])); }, s => { s.audit = [{}]; },
    s => { s.alerts = Array.from({ length: 501 }, () => structuredClone(s.alerts[0])); },
  ];
  for (const corrupt of corruptions) {
    const input = feed(); corrupt(input);
    const { card } = await setup(null, { read: () => input });
    try {
      assert.equal(card._operationsSnapshot, null, `rejected ${corrupt}`);
      assert.match(card._operationsError, /無法使用/);
      assert.ok(card._snapshot, "healthy inventory remains");
      assert.ok(card._alertSnapshot, "M4 rule data remains");
      assert.equal(card.shadowRoot.querySelector(`#ack-${incident}`), null);
    } finally { card.disconnectedCallback(); }
  }
  const input = feed(); input.alerts[0].name = '<img src=x onerror="alert(1)">';
  const { card } = await setup(null, { read: () => input });
  try {
    assert.notEqual(card._operationsSnapshot, input);
    input.alerts[0].status = "resolved";
    assert.equal(card._operationsSnapshot.alerts[0].status, "active");
  } finally { card.disconnectedCallback(); }
});

test("M5 native acknowledgement response must prove matching durable operation and current snapshot", async () => {
  const corruptions = [
    r => { r.response.operation.alert_id = "c".repeat(32); },
    r => { r.response.operation.actor_user_id = "c".repeat(32); },
    r => { r.response.operation.request_id = "c".repeat(32); },
    r => { r.response.operation.expected_revision = 5; },
    r => { r.response.snapshot.audit = []; }, r => { r.response.snapshot = feed(); },
    r => { r.response.snapshot.alerts[0].acknowledgement.extra = {}; },
    r => { r.response.snapshot.alerts[0].acknowledgement = null; },
    r => { r.response.replayed = "true"; }, r => { r.context.user_id = "c".repeat(32); },
    r => { delete r.context; }, r => { r.extra = "<script>"; },
  ];
  for (const corrupt of corruptions) {
    const { card, calls } = await setup(payload => { const result = nativeResult(payload); corrupt(result); return result; });
    try {
      await card._acknowledgeAlert(incident);
      assert.equal(card._operationsSnapshot, null, `reject ${corrupt}`);
      assert.match(card._operationsError, /未確認持久儲存/);
      assert.equal(calls.filter(p => p.type === "call_service").length, 1);
    } finally { card.disconnectedCallback(); }
  }
  const { card } = await setup(payload => {
    const r = nativeResult(payload); r.response.replayed = true;
    const next = { ...r.response.operation, request_id: "d".repeat(32), expected_revision: 1, revision: 2, outcome: "already_acknowledged" };
    r.response.snapshot.audit.push(next); r.response.snapshot.revision = 2;
    return r;
  });
  try {
    await card._acknowledgeAlert(incident);
    assert.equal(card._operationsSnapshot.revision, 2, "legitimate replay installs CURRENT snapshot, not original revision");
    assert.equal(card._operationsError, null);
  } finally { card.disconnectedCallback(); }
});

test("M5 lifecycle invalidates late read and mutation owners without releasing an unsettled write gate", async () => {
  for (const boundary of ["disconnect", "role", "user", "scope"]) {
    let settle;
    const { card, calls, hass } = await setup(payload => new Promise(resolve => { settle = () => resolve(nativeResult(payload)); }));
    card._newRule(); const draft = card._ruleDraft;
    const writing = card._acknowledgeAlert(incident);
    const oldOwner = card._operationsPending;
    assert.ok(oldOwner);
    if (boundary === "disconnect") { card.disconnectedCallback(); card.connectedCallback(); }
    if (boundary === "role") { card.hass = { ...hass, user: { id: actor, is_admin: false } }; }
    if (boundary === "user") { card.hass = { ...hass, user: { id: "c".repeat(32), is_admin: true } }; }
    if (boundary === "scope") card.setConfig({ area_ids: ["new-area"] });
    await tick();
    assert.notEqual(card._operationsPending, oldOwner, boundary);
    await card._acknowledgeAlert(incident);
    assert.equal(calls.filter(p => p.type === "call_service").length, 1, "old dispatched service must settle before another write");
    settle(); await writing; await tick();
    assert.notEqual(card._operationsSnapshot?.alerts[0]?.status, "acknowledged", boundary);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /已持久確認/);
    card.disconnectedCallback();
    assert.equal(card._operationsSnapshot, null);
    assert.equal(card._operationsTimer, null);
    assert.ok(boundary !== "scope" || card._ruleDraft === null || card._ruleDraft === draft);
  }
  let finishRead, delayed = false;
  const { card } = await setup(null, { read: () => delayed ? new Promise(resolve => { finishRead = () => resolve(feed()); }) : feed() });
  delayed = true;
  const reading = card._loadOperations();
  card.disconnectedCallback(); finishRead(); await reading;
  assert.equal(card._operationsSnapshot, null, "late read cannot restore privileged data");
  assert.equal(card._operationsTimer, null);
});

test("M5 source recovery is terminal even at equal revisions before a late acknowledgement response", async () => {
  let settle;
  const { card } = await setup(payload => new Promise(resolve => { settle = () => resolve(nativeResult(payload)); }));
  try {
    // Recovery labels render in the L tab's alerting section; open it before asserting markup.
    card.shadowRoot.querySelector("#monitor-tab-L").click();
    await tick();
    const writing = card._acknowledgeAlert(incident);
    const recovered = alerting(); recovered.alerts[0] = { ...sourceAlert(), status: "resolved", resolved_at: at, reason: "recovered" };
    card._acceptAlertSnapshot(recovered); card._render(true);
    settle(); await writing;
    assert.equal(card._operationsSnapshot.alerts[0].status, "resolved", "late ack cannot resurrect known source recovery");
    assert.match(card.shadowRoot.innerHTML, /已解除/);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /已確認（條件仍作用中）/);
    assert.equal(card.shadowRoot.querySelector(`#ack-${incident}`), null);
    const newer = alerting(); newer.revision = 2; card._acceptAlertSnapshot(newer);
    await card._loadOperations();
    assert.equal(card._operationsSnapshot, null, "operations feed predating known M4 rules revision is not actionable");
  } finally { card.disconnectedCallback(); }
});

test("M5 native errors map to safe notices, conflict reconciles reads only, permission denial purges without request storms", async () => {
  const wire = require("../docs/evidence/m5-task2-20261018/native-wire-contract.json");
  for (const [key, pattern] of [["conflict", /版本衝突/], ["invalid", /驗證失敗/], ["unavailable", /無法使用/], ["failed", /未確認持久儲存/], ["spoof", /格式錯誤/], ["response_required", /回應格式/], ["unauthorized", /權限/]]) {
    const { card, calls, hass } = await setup(() => { throw wire[key]; });
    try {
      card._newRule(); card._ruleDraft.name = "unsaved"; const draft = card._ruleDraft, revision = card._ruleRevision;
      await card._acknowledgeAlert(incident); await tick();
      assert.match(card._operationsError ?? card._alertError, pattern, key);
      assert.equal(calls.filter(p => p.type === "call_service").length, 1);
      if (key === "unauthorized") {
        assert.equal(card._operationsSnapshot, null); assert.equal(card._alertSnapshot, null); assert.equal(card._ruleDraft, null);
        const before = calls.length;
        for (let i = 0; i < 20; i++) card.hass = { ...hass };
        await tick(); assert.equal(calls.length, before, "same-user assignments cannot retry privileged reads after denial");
      } else {
        assert.equal(card._ruleDraft, draft); assert.equal(card._ruleRevision, revision);
        assert.ok(card._snapshot); assert.ok(card._alertSnapshot);
        if (key === "conflict") assert.ok(calls.filter(p => p.type.endsWith("/operations")).length >= 2);
      }
      assert.doesNotMatch(card.shadowRoot.innerHTML, /Validation error:|Unauthorized|private|<script>/);
    } finally { card.disconnectedCallback(); }
  }
});

test("M5 read polling is completion-based, coalesced, read-only, and stops on disconnect", async () => {
  const originalSet = global.setTimeout, originalClear = global.clearTimeout;
  const timers = new Set();
  global.setTimeout = (callback, delay) => { const t = { callback, delay, unref() {} }; timers.add(t); return t; };
  global.clearTimeout = timer => timers.delete(timer);
  let delayed = false, finish;
  let card;
  try {
    const state = await setup(null, { read: () => delayed ? new Promise(resolve => { finish = () => resolve(feed()); }) : feed() });
    card = state.card;
    assert.ok(card._operationsTimer, "operations requires an independent completion-based read poll");
    assert.equal(card._operationsTimer.delay, 30000);
    for (let i = 0; i < 20; i++) { card.hass = { ...state.hass }; card.setConfig({ default_view: i % 2 ? "B" : "A" }); }
    assert.equal(state.calls.filter(p => p.type.endsWith("/operations")).length, 1);
    delayed = true; const oldTimer = card._operationsTimer; oldTimer.callback();
    assert.equal(card._operationsTimer, null);
    await card._loadOperations();
    assert.equal(state.calls.filter(p => p.type.endsWith("/operations")).length, 2, "coalesced while read in flight");
    finish(); await tick(); assert.ok(card._operationsTimer);
    assert.equal(state.calls.filter(p => p.type === "call_service").length, 0);
    const staleTimer = card._operationsTimer; card.disconnectedCallback(); staleTimer.callback(); await tick();
    assert.equal(card._operationsTimer, null);
    assert.equal(state.calls.filter(p => p.type.endsWith("/operations")).length, 2);
  } finally { card?.disconnectedCallback(); global.setTimeout = originalSet; global.clearTimeout = originalClear; }
});

test("M5 operations refresh restores scroll through assigned slots and document scrolling element", async () => {
  let value = 36;
  const { card } = await setup(null, { read: () => { const s = feed(); s.alerts[0].value = value; return s; } });
  const scroller = { scrollTop: 300, scrollLeft: 7 }, page = { scrollTop: 200, scrollLeft: 0 };
  const previousDocumentScroller = global.document.scrollingElement;
  global.document.scrollingElement = page;
  card.assignedSlot = { parentNode: scroller };
  const root = card.shadowRoot, descriptor = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(root), "innerHTML");
  Object.defineProperty(root, "innerHTML", { get() { return descriptor.get.call(this); }, set(value) { descriptor.set.call(this, value); scroller.scrollTop = 0; scroller.scrollLeft = 0; page.scrollTop = 0; } });
  try {
    value = 37; await card._loadOperations();
    assert.equal(scroller.scrollTop, 300, "slotted composed ancestor scroll must survive DOM layout clamp");
    assert.equal(scroller.scrollLeft, 7);
    assert.equal(page.scrollTop, 200);
  } finally { card.disconnectedCallback(); global.document.scrollingElement = previousDocumentScroller; }
});

test("M5 rejects calendar-normalized timestamps instead of accepting invalid UTC dates", async () => {
  const { card } = await setup(null, { read: () => { const s = feed(); s.alerts[0].opened_at = "2026-02-31T00:00:00+00:00"; return s; } });
  try { assert.equal(card._operationsSnapshot, null); assert.match(card._operationsError, /無法使用/); }
  finally { card.disconnectedCallback(); }
});

test("M5 acknowledgement timeout and read reconciliation never release an unresolved native write", async () => {
  const originalSet = global.setTimeout, originalClear = global.clearTimeout;
  const timers = new Set();
  global.setTimeout = (callback, delay) => { const t = { callback, delay, unref() {} }; timers.add(t); return t; };
  global.clearTimeout = timer => timers.delete(timer);
  let settle, card;
  try {
    const state = await setup(payload => new Promise(resolve => { settle = () => resolve(nativeResult(payload)); })); card = state.card;
    const writing = card._acknowledgeAlert(incident); const owner = card._operationsPending;
    assert.ok(owner.timeout, "pending acknowledgement needs a bounded honest waiting notice");
    assert.equal(owner.timeout.delay, 10000);
    owner.timeout.callback();
    assert.match(card._operationsError, /逾時/);
    assert.equal(card._operationsFlight, owner);
    await card._loadOperations(); await card._acknowledgeAlert(incident);
    assert.equal(state.calls.filter(p => p.type === "call_service").length, 1);
    settle(); await writing;
    assert.equal(card._operationsFlight, null);
    assert.equal(card._operationsSnapshot.alerts[0].status, "acknowledged");
    assert.equal(owner.timeout, null);
  } finally { card?.disconnectedCallback(); global.setTimeout = originalSet; global.clearTimeout = originalClear; }
});

test("M5 HTTP-compatible crypto without randomUUID works and missing randomness never dispatches", async () => {
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, "crypto");
  try {
    Object.defineProperty(globalThis, "crypto", { configurable: true, value: { getRandomValues(bytes) { bytes.fill(17); return bytes; } } });
    let state = await setup();
    // The acknowledgement button moved into the L tab; open it before clicking it.
    state.card.shadowRoot.querySelector("#monitor-tab-L").click();
    await tick();
    try { await state.card.shadowRoot.querySelector(`#ack-${incident}`).click(); assert.equal(state.calls.find(p => p.type === "call_service").service_data.request_id, "11".repeat(16)); }
    finally { state.card.disconnectedCallback(); }
    Object.defineProperty(globalThis, "crypto", { configurable: true, value: undefined });
    state = await setup();
    try { await state.card._acknowledgeAlert(incident); assert.equal(state.calls.filter(p => p.type === "call_service").length, 0); assert.match(state.card._operationsError, /未送出/); }
    finally { state.card.disconnectedCallback(); }
  } finally { Object.defineProperty(globalThis, "crypto", descriptor); }
});

test("M5 exact 500 audit window accepts old original acknowledgement and source-evicted incidents", async () => {
  const s = feed(); s.revision = 501;
  s.alerts[0].status = "acknowledged";
  s.alerts[0].acknowledgement = { actor_user_id: actor, acknowledged_at: at, request_id: "f".repeat(32) };
  s.audit = Array.from({ length: 500 }, (_, offset) => ({ request_id: (offset + 2).toString(16).padStart(32, "0"), alert_id: incident, actor_user_id: actor, action: "acknowledge", expected_revision: offset + 1, revision: offset + 2, occurred_at: at, outcome: "already_acknowledged" }));
  const { card } = await setup(null, { read: () => s });
  try {
    assert.equal(card._operationsSnapshot.audit.length, 500);
    const evicted = structuredClone(s); evicted.alerts = [];
    assert.equal(card._validateOperations(evicted).alerts.length, 0);
    const tooMany = structuredClone(s); tooMany.audit.push(structuredClone(s.audit[0]));
    assert.throws(() => card._validateOperations(tooMany));
    for (const corrupt of [
      x => { x.audit[0].revision = 1; }, x => { x.audit[0].request_id = x.audit[1].request_id; },
      x => { x.audit[0].action = "resolve"; }, x => { x.audit[0].actor_user_id = "not-an-id"; },
      x => { x.alerts[0].acknowledgement.actor_user_id = {}; }, x => { x.alerts[0].acknowledgement.request_id = x.audit[0].request_id; },
      x => { x.audit[0].outcome = "acknowledged"; }, x => { x.audit[0].target = "injection"; },
    ]) { const invalid = structuredClone(s); corrupt(invalid); assert.throws(() => card._validateOperations(invalid), `${corrupt}`); }
  } finally { card.disconnectedCallback(); }
});

test("M5 exact 500 source alerts are bounded, literal-escaped and independently actionable", async () => {
  const s = feed(); s.alerts = Array.from({ length: 500 }, (_, index) => ({ ...s.alerts[0], id: index.toString(16).padStart(32, "0"), rule_id: `r${index}`, name: '<img src=x onerror="bad()">' }));
  const { card } = await setup(null, { read: () => s });
  try {
    // The 500-alert acknowledgement list renders in the L tab; open it before counting buttons.
    card.shadowRoot.querySelector("#monitor-tab-L").click();
    await tick();
    assert.equal(card._operationsSnapshot.alerts.length, 500);
    assert.equal(card.shadowRoot.querySelectorAll("button[data-ack-id]").length, 500);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /<img/);
    assert.match(card.shadowRoot.innerHTML, /&lt;img/);
    const overflow = structuredClone(s); overflow.alerts.push(structuredClone(s.alerts[0]));
    assert.throws(() => card._validateOperations(overflow));
  } finally { card.disconnectedCallback(); }
});

test("M5 repeated clicks are suppressed while a genuine native write is pending", async () => {
  let settle;
  const { card, calls } = await setup(payload => new Promise(resolve => { settle = () => resolve(nativeResult(payload)); }));
  try {
    // The acknowledgement button moved into the L tab; open it before clicking it.
    card.shadowRoot.querySelector("#monitor-tab-L").click();
    await tick();
    const button = card.shadowRoot.querySelector(`#ack-${incident}`), writing = button.click();
    button.click(); await card._acknowledgeAlert(incident);
    assert.equal(calls.filter(p => p.type === "call_service").length, 1);
    assert.equal(card._operationsSnapshot.alerts[0].status, "active", "no optimistic acknowledgement");
    await card._loadOperations(); assert.ok(card._operationsFlight);
    settle(); await writing;
    assert.equal(card._operationsSnapshot.alerts[0].status, "acknowledged");
  } finally { card.disconnectedCallback(); }
});

test("M5 operations loading waits for configuration when HA identity arrives first", async () => {
  const card = new Card(), calls = [];
  card.hass = { user: { id: actor, is_admin: true }, states: {}, async callWS(payload) { calls.push(payload); return payload.type.endsWith("/inventory") ? inventory : payload.type.endsWith("/alerting") ? alerting() : feed(); } };
  card._alertConnected = true;
  try {
    await assert.doesNotReject(() => card._loadOperations(), "no operations owner without a configured scope");
    assert.equal(calls.length, 0);
    card.connectedCallback(); card.setConfig({}); await tick();
    assert.equal(calls.filter(p => p.type.endsWith("/operations")).length, 1);
  } finally { card.disconnectedCallback(); }
});

test("M5 user replacement invalidates permission-filtered inventory and its late response", async () => {
  const card = new Card(), inventoryReads = [];
  card.setConfig({});
  const hass = { user: { id: actor, is_admin: true }, states: {}, callWS(payload) {
    if (payload.type.endsWith("/monitoring")) return Promise.resolve(selectedMonitoring());
    if (payload.type.endsWith("/inventory")) return new Promise(resolve => inventoryReads.push(resolve));
    return Promise.resolve(payload.type.endsWith("/alerting") ? alerting() : feed());
  } };
  card.hass = hass; card.connectedCallback(); await tick();
  card._snapshot = { ...inventory, private_marker: "prior user" };
  try {
    card.hass = { ...hass, user: { id: "c".repeat(32), is_admin: true } };
    assert.equal(card._snapshot, null, "identity switch must quarantine old permission-filtered data synchronously");
    await tick();
    assert.equal(inventoryReads.length, 2);
    inventoryReads[1]({ ...inventory, current_marker: "new user" }); await tick();
    inventoryReads[0]({ ...inventory, private_marker: "prior user" }); await tick();
    assert.equal(card._snapshot.current_marker, "new user"); assert.equal(card._snapshot.private_marker, undefined);
  } finally { card.disconnectedCallback(); }
});

test("M5 audit timestamp ordering preserves microseconds rather than truncating to JavaScript milliseconds", async () => {
  const r = nativeResult({ service_data: { request_id: "e".repeat(32) } });
  const s = r.response.snapshot;
  s.audit[0].occurred_at = "2026-10-18T00:00:00.000002+00:00";
  s.alerts[0].acknowledgement.acknowledged_at = s.audit[0].occurred_at;
  s.revision = 2;
  s.audit.push({ ...s.audit[0], request_id: "f".repeat(32), expected_revision: 1, revision: 2, outcome: "already_acknowledged", occurred_at: "2026-10-18T00:00:00.000001+00:00" });
  const { card } = await setup(null, { read: () => s });
  try { assert.equal(card._operationsSnapshot, null, "regressing microsecond audit clock must fail closed"); }
  finally { card.disconnectedCallback(); }
});

test("M5 viewers make zero privileged read or mutation requests", async () => {
  const calls = [], card = new Card(); card.setConfig({});
  const hass = { user: { id: actor, is_admin: false }, states: {}, async callWS(payload) {
    calls.push(payload);
    if (payload.type.endsWith("/monitoring")) return selectedMonitoring();
    return inventory;
  } };
  card.hass = hass; card.connectedCallback();
  try {
    for (let i = 0; i < 10; i++) { card.hass = { ...hass }; await card._loadOperations(); await card._acknowledgeAlert(incident); }
    await tick();
    assert.deepEqual(calls.map(p => p.type), ["uninus_device_monitor/monitoring", "uninus_device_monitor/inventory"]);
    assert.equal(card.shadowRoot.querySelectorAll("button[data-ack-id]").length, 0);
    assert.equal(card._operationsTimer, null);
  } finally { card.disconnectedCallback(); }
});

test("M5 native read denial purges privileged data and cancels both read pollers", async () => {
  const { card, calls, hass } = await setup(null, { read: () => { throw { code: "unauthorized", message: "<script>" }; } });
  try {
    assert.equal(card._operationsSnapshot, null); assert.equal(card._alertSnapshot, null);
    assert.equal(card._operationsTimer, null); assert.equal(card._alertTimer, null);
    assert.match(card.shadowRoot.innerHTML, /權限/);
    const before = calls.length;
    for (let i = 0; i < 10; i++) card.hass = { ...hass };
    await tick(); assert.equal(calls.length, before);
  } finally { card.disconnectedCallback(); }
});

test("M5 identity ownership is captured by value even when HA mutates its user object", async () => {
  const { card, hass } = await setup();
  try {
    card._snapshot = { ...inventory, private_marker: "prior identity" };
    hass.user.id = "c".repeat(32); card.hass = hass;
    assert.equal(card._snapshot, null, "mutable user reference cannot preserve an old permission-filtered snapshot");
    await tick(); assert.equal(card._snapshot.private_marker, undefined);
  } finally { card.disconnectedCallback(); }
});

test("M5 terminal source reconciliation cannot import undeclared M4 fields into validated operations", async () => {
  let settle;
  const { card } = await setup(payload => new Promise(resolve => { settle = () => resolve(nativeResult(payload)); }));
  try {
    const writing = card._acknowledgeAlert(incident), recovered = alerting();
    recovered.alerts[0] = { ...sourceAlert(), status: "resolved", resolved_at: at, reason: "recovered", undeclared: { html: "private" } };
    card._acceptAlertSnapshot(recovered);
    settle(); await writing;
    const alert = card._operationsSnapshot.alerts[0];
    assert.deepEqual(Object.keys(alert).sort(), Object.keys(feed().alerts[0]).sort());
    assert.equal(alert.status, "resolved"); assert.equal(alert.undeclared, undefined);
  } finally { card.disconnectedCallback(); }
});

test("M5 acknowledgement and audit UTC values respect the durable engine upper clock bound", async () => {
  const s = nativeResult({ service_data: { request_id: "e".repeat(32) } }).response.snapshot;
  s.audit[0].occurred_at = "9999-12-31T23:59:59.999999+00:00";
  s.alerts[0].acknowledgement.acknowledged_at = s.audit[0].occurred_at;
  const { card } = await setup(null, { read: () => s });
  try { assert.equal(card._operationsSnapshot, null, "operation clock cannot exceed 253402300799 UTC seconds"); }
  finally { card.disconnectedCallback(); }
});

// Synthetic callWS transport exercises the actual shipped card, not live authorization.
test("M5 M4 alerting denial revokes a pending acknowledgement across both admin feeds", async () => {
  let settle;
  const { card, calls, hass } = await setup(payload => new Promise(resolve => { settle = () => resolve(nativeResult(payload)); }));
  try {
    // The stale acknowledgement button lives in the L tab; open it before capturing it.
    card.shadowRoot.querySelector("#monitor-tab-L").click();
    await tick();
    card._newRule(); card._ruleDraft.name = "private unsaved draft";
    const staleButton = card.shadowRoot.querySelector(`#ack-${incident}`);
    const writing = staleButton.click(), owner = card._operationsPending;
    assert.ok(owner); assert.ok(card._alertTimer); assert.ok(card._operationsTimer);
    card.hass = { ...hass, callWS(payload) {
      if (payload.type.endsWith("/alerting")) return Promise.reject({ code: "unauthorized", message: "Unauthorized" });
      return hass.callWS(payload);
    } };
    await card._loadAlerting();
    assert.equal(card._operationsSnapshot, null, "M4 denial must purge the M5 privileged snapshot");
    assert.equal(card._alertSnapshot, null); assert.equal(card._ruleDraft, null); assert.equal(card._ruleRevision, null);
    assert.equal(card._operationsPending, null, "UI ownership must be invalidated");
    assert.equal(card._operationsFlight, owner, "native write remains unsettled, not canceled");
    assert.equal(owner.timeout, null);
    assert.equal(card._alertTimer, null); assert.equal(card._operationsTimer, null);
    await tick(); assert.ok(card._snapshot, "non-admin selected inventory remains usable after monitoring");
    assert.equal(card._canOperate(), false); assert.match(card.shadowRoot.innerHTML, /權限/);
    const before = calls.length;
    for (let i = 0; i < 20; i++) card.hass = { ...card._hass };
    await card._loadAlerting(); await card._loadOperations();
    staleButton.click(); await card._acknowledgeAlert(incident); await tick();
    assert.equal(calls.length, before, "same-user updates, manual reads and stale clicks cannot dispatch");
    settle(); await writing; await tick();
    assert.equal(card._operationsFlight, null); assert.equal(card._operationsPending, null);
    assert.equal(card._operationsSnapshot, null); assert.equal(card._alertSnapshot, null);
    assert.equal(card._alertTimer, null); assert.equal(card._operationsTimer, null);
    assert.match(card.shadowRoot.innerHTML, /權限/);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /已確認（條件仍作用中）|已持久確認/);
    assert.equal(calls.filter(p => p.type === "call_service").length, 1);
  } finally { settle?.(); card.disconnectedCallback(); }
});

test("M5 M4 denial without a write blocks new writes and quarantines late reads", async () => {
  for (const denial of [{ code: "unauthorized", message: "Unauthorized" }, { error: { code: "forbidden" } }, { code: "home_assistant_error", message: "Unauthorized" }]) {
    const { card, calls, hass } = await setup();
    let finishOperations, finishAlerting;
    try {
      // The stale acknowledgement button lives in the L tab; open it before capturing it.
      card.shadowRoot.querySelector("#monitor-tab-L").click();
      await tick();
      const staleButton = card.shadowRoot.querySelector(`#ack-${incident}`);
      card.hass = { ...hass, callWS(payload) {
        if (payload.type.endsWith("/operations")) return new Promise(resolve => { finishOperations = resolve; });
        if (payload.type.endsWith("/alerting")) return new Promise(resolve => { finishAlerting = resolve; });
        return hass.callWS(payload);
      } };
      const operationsRead = card._loadOperations(), oldAlertRead = card._loadAlerting();
      const completeOldAlert = finishAlerting;
      card.hass = { ...hass, callWS(payload) {
        if (payload.type.endsWith("/alerting")) return Promise.reject(denial);
        return hass.callWS(payload);
      } };
      await card._loadAlerting();
      assert.equal(card._canOperate(), false);
      const before = calls.length;
      completeOldAlert(alerting()); finishOperations(feed()); await oldAlertRead; await operationsRead;
      staleButton.click(); await card._acknowledgeAlert(incident);
      await card._loadAlerting(); await card._loadOperations();
      assert.equal(calls.length, before);
      assert.equal(calls.filter(p => p.type === "call_service").length, 0);
      assert.equal(card._operationsSnapshot, null); assert.equal(card._alertSnapshot, null);
      assert.equal(card._alertTimer, null); assert.equal(card._operationsTimer, null);
      assert.match(card.shadowRoot.innerHTML, /權限/);
    } finally { card.disconnectedCallback(); }
  }
});

test("M5 M4 generic transport errors retain operations access and existing M4 retry behavior", async () => {
  for (const failure of [new Error("network disconnected"), { code: "unknown_error", message: "Unauthorized" }]) {
    const { card, calls, hass } = await setup();
    try {
      const snapshot = card._operationsSnapshot;
      card._newRule();
      card.hass = { ...hass, callWS(payload) {
        if (payload.type.endsWith("/alerting")) return Promise.reject(failure);
        return hass.callWS(payload);
      } };
      await card._loadAlerting();
      assert.equal(card._operationsSnapshot, snapshot);
      assert.equal(card._canOperate(), true); assert.equal(card._deniedIdentity, null);
      assert.equal(card._alertSnapshot, null); assert.equal(card._ruleDraft, null, "existing M4 generic-failure behavior remains");
      assert.ok(card._alertTimer); assert.ok(card._operationsTimer);
      assert.match(card._alertError, /告警資料無法使用/);
      await card._acknowledgeAlert(incident);
      assert.equal(calls.filter(p => p.type === "call_service").length, 1);
    } finally { card.disconnectedCallback(); }
  }
});

test("M5 M4 denial recovery requires an authorization transition and retains the old unsettled write gate", async () => {
  for (const boundary of ["identity", "connection", "mutable-connection"]) {
    const completions = [];
    const { card, calls, hass } = await setup(payload => {
      const responseActor = card._hass.user.id;
      return new Promise(resolve => { completions.push(() => {
        const result = nativeResult(payload); result.context.user_id = responseActor;
        result.response.operation.actor_user_id = responseActor;
        result.response.snapshot.alerts[0].acknowledgement.actor_user_id = responseActor;
        resolve(result);
      }); });
    });
    try {
      const oldWriting = card._acknowledgeAlert(incident), oldOwner = card._operationsPending;
      card.hass = { ...hass, callWS(payload) {
        if (payload.type.endsWith("/alerting")) return Promise.reject({ code: "unauthorized", message: "Unauthorized" });
        return hass.callWS(payload);
      } };
      await card._loadAlerting();
      assert.equal(card._operationsPending, null);
      if (boundary === "identity") card.hass = { ...hass, user: { id: "c".repeat(32), is_admin: true } };
      else if (boundary === "connection") { card.hass = { ...hass, connected: false }; card.hass = { ...hass, connected: true }; }
      else {
        const reconnected = { ...hass, connection: { connected: false } };
        card.hass = reconnected;
        reconnected.connection.connected = true; card.hass = reconnected;
      }
      await tick();
      assert.ok(card._operationsSnapshot, `${boundary}: recovery requires a fresh operations snapshot`);
      assert.ok(card._alertSnapshot, `${boundary}: recovery requires fresh rules`);
      assert.equal(card._permissionNotice, null);
      const newReadOwner = card._operationOwner();
      await card._acknowledgeAlert(incident);
      assert.equal(calls.filter(p => p.type === "call_service").length, 1, "recovery cannot bypass the unsettled native gate");
      assert.equal(card._operationsFlight, oldOwner);
      completions[0](); await oldWriting;
      assert.equal(card._operationsSnapshot.alerts[0].status, "active", "old response cannot install acknowledgement under fresh ownership");
      assert.equal(card._ownsOperation(newReadOwner), true);
      const newWriting = card._acknowledgeAlert(incident), newOwner = card._operationsPending;
      assert.ok(newOwner); assert.notEqual(newOwner, oldOwner);
      await tick();
      assert.equal(card._operationsPending, newOwner); assert.equal(card._operationsFlight, newOwner);
      assert.equal(calls.filter(p => p.type === "call_service").length, 2);
      completions[1](); await newWriting;
      assert.equal(card._operationsSnapshot.alerts[0].status, "acknowledged");
    } finally { for (const finish of completions) finish(); card.disconnectedCallback(); }
  }
});

for (const command of ["save_rule", "delete_rule"]) {
  for (const code of ["unauthorized", "forbidden"]) {
    test(`M5 shared authority: M4 ${command} ${code} revokes pending native ownership`, async () => {
      let settle;
      const { card, calls, hass } = await setup(payload => new Promise(resolve => { settle = () => resolve(nativeResult(payload)); }));
      try {
        // The stale acknowledgement button lives in the L tab; open it before capturing it.
        card.shadowRoot.querySelector("#monitor-tab-L").click();
        await tick();
        card._newRule(); card._ruleDraft.name = "private unsaved draft";
        assert.ok(card._alertTimer); assert.ok(card._operationsTimer);
        let rejectMutation;
        card.hass = { ...hass, callWS(payload) {
          if (payload.type === `uninus_device_monitor/${command}`) { calls.push(payload); return new Promise((_resolve, reject) => { rejectMutation = reject; }); }
          return hass.callWS(payload);
        } };
        // Start M4 before the native flight: new M4 dispatch is gated while a native promise is unresolved.
        const mutation = card._mutateAlerting(command, command === "save_rule" ? { rule: { id: "temperature", action: null } } : { rule_id: "temperature" }, 0);
        const staleButton = card.shadowRoot.querySelector(`#ack-${incident}`);
        const writing = staleButton.click(), owner = card._operationsPending;
        assert.ok(owner); assert.ok(card._operationsTimer);
        rejectMutation({ code, message: "private denial" }); await mutation; await tick();
        assert.ok(calls.some(p => p.type === `uninus_device_monitor/${command}`));
        assert.equal(card._operationsSnapshot, null, "M4 mutation denial must purge M5 data");
        assert.equal(card._alertSnapshot, null); assert.equal(card._ruleDraft, null); assert.equal(card._ruleRevision, null);
        assert.equal(card._deniedIdentity, actor); assert.equal(card._canOperate(), false);
        assert.equal(card._operationsPending, null); assert.equal(card._operationsFlight, owner);
        assert.equal(owner.timeout, null); assert.equal(card._alertTimer, null); assert.equal(card._operationsTimer, null);
        assert.ok(card._snapshot, "M4 authorization loss is not inventory authorization loss");
        const before = calls.length;
        for (let i = 0; i < 20; i++) card.hass = { ...card._hass };
        staleButton.click(); await card._acknowledgeAlert(incident); await card._loadAlerting(); await card._loadOperations();
        assert.equal(calls.length, before);
        settle(); await writing; await tick();
        assert.equal(card._operationsFlight, null); assert.equal(card._operationsSnapshot, null); assert.equal(card._alertSnapshot, null);
        assert.equal(card._alertTimer, null); assert.equal(card._operationsTimer, null);
        assert.doesNotMatch(card.shadowRoot.innerHTML, /已持久確認|已確認（條件仍作用中）|private denial/);
        assert.equal(calls.filter(p => p.type === "call_service").length, 1);
      } finally { settle?.(); card.disconnectedCallback(); }
    });
    test(`M5 shared authority: M4 ${command} ${code} blocks a fresh native write`, async () => {
      const { card, calls, hass } = await setup();
      try {
        card.hass = { ...hass, callWS(payload) {
          if (payload.type === `uninus_device_monitor/${command}`) return Promise.reject({ code });
          return hass.callWS(payload);
        } };
        await card._mutateAlerting(command, command === "save_rule" ? { rule: { id: "temperature", action: null } } : { rule_id: "temperature" }, 0);
        await card._acknowledgeAlert(incident);
        assert.equal(calls.filter(p => p.type === "call_service").length, 0);
        assert.equal(card._deniedIdentity, actor);
      } finally { card.disconnectedCallback(); }
    });
  }
}

for (const code of ["unauthorized", "forbidden"]) {
  test(`M5 shared authority: inventory ${code} quarantines cached scope without legacy fallback or retry loop`, async () => {
    let settle, finishInventory, finishAlert;
    const { card, calls, hass } = await setup(payload => new Promise(resolve => { settle = () => resolve(nativeResult(payload)); }));
    try {
      card.setConfig({ entity_ids: ["sensor.private"] }); await tick();
      card._newRule(); card._ruleDraft.name = "private draft";
      const writing = card._acknowledgeAlert(incident), owner = card._operationsPending;
      assert.ok(owner, "inventory denial probe must own an actual pending native request");
      assert.equal(calls.filter(p => p.type === "call_service").length, 1);
      card._selectedDeviceId = "private-device";
      card.hass = { ...hass, states: { "sensor.private": { state: "private", attributes: { friendly_name: "cached administrator data" } } }, callWS(payload) {
        calls.push(payload);
        if (payload.type.endsWith("/inventory")) return new Promise(resolve => { finishInventory = resolve; });
        if (payload.type.endsWith("/alerting")) return new Promise(resolve => { finishAlert = resolve; });
        return hass.callWS(payload);
      } };
      card._queueRefresh(true); await tick(); const oldInventory = finishInventory;
      const oldAlert = card._loadAlerting();
      card._hass = { ...card._hass, callWS(payload) {
        calls.push(payload);
        if (payload.type.endsWith("/inventory")) return Promise.reject({ code, message: "private denial" });
        return hass.callWS(payload);
      } };
      card._queueRefresh(true); await tick();
      assert.equal(card._snapshot, null, "recognized inventory denial must not repopulate from cached hass.states");
      assert.equal(card._selectedDeviceId, null); assert.equal(card._loading, false);
      assert.equal(card._operationsSnapshot, null); assert.equal(card._alertSnapshot, null); assert.equal(card._ruleDraft, null);
      assert.equal(card._deniedIdentity, actor); assert.equal(card._operationsPending, null); assert.equal(card._operationsFlight, owner);
      assert.equal(card._alertTimer, null); assert.equal(card._operationsTimer, null);
      const before = calls.length;
      for (let i = 0; i < 20; i++) card.hass = { ...card._hass, states: { ...card._hass.states } };
      card.setConfig({ entity_ids: ["sensor.private"] }); card._queueRefresh(true);
      await card._loadInventory(card._generation); await card._loadOperations(); await card._acknowledgeAlert(incident);
      await tick(); assert.equal(calls.length, before, "same identity must not spin inventory retries either");
      oldInventory({ ...inventory, private_marker: "old scope" }); finishAlert(alerting()); await oldAlert;
      settle(); await writing; await tick();
      assert.equal(card._snapshot, null); assert.equal(card._operationsSnapshot, null); assert.equal(card._alertSnapshot, null);
      assert.equal(card._operationsFlight, null); assert.equal(card._alertTimer, null); assert.equal(card._operationsTimer, null);
      assert.doesNotMatch(card.shadowRoot.innerHTML, /cached administrator data|private denial|已持久確認/);
      card.hass = { ...hass, connected: false }; card.hass = { ...hass, connected: true }; await tick();
      assert.ok(card._snapshot); assert.ok(card._operationsSnapshot); assert.ok(card._alertSnapshot);
    } finally { settle?.(); card.disconnectedCallback(); }
  });
}

test("M5 shared authority: generic M4 mutation failures preserve independent operations and old editor reset intent", async () => {
  for (const command of ["save_rule", "delete_rule"]) for (const failure of [{ code: "validation_error" }, { code: "conflict" }, { code: "revision_conflict" }, { code: "storage_unavailable" }, new Error("transport"), { code: "unknown_error", message: "Unauthorized" }]) {
    const { card, hass } = await setup();
    try {
      card._newRule(); const inventoryBefore = card._snapshot, opsBefore = card._operationsSnapshot;
      card.hass = { ...hass, callWS(payload) { return payload.type.endsWith(`/${command}`) ? Promise.reject(failure) : hass.callWS(payload); } };
      await card._mutateAlerting(command, command === "save_rule" ? { rule: { id: "temperature", action: null } } : { rule_id: "temperature" }, 0);
      assert.equal(card._snapshot, inventoryBefore); assert.equal(card._operationsSnapshot, opsBefore);
      assert.equal(card._deniedIdentity, null); assert.equal(card._canOperate(), true);
      assert.ok(card._ruleDraft, "failed save keeps draft and original CAS"); assert.ok(card._alertSnapshot);
      assert.ok(card._alertTimer); assert.ok(card._operationsTimer);
    } finally { card.disconnectedCallback(); }
  }
});

test("M5 shared authority: old M4 mutation success cannot restore after operations denial", async () => {
  for (const command of ["save_rule", "delete_rule"]) {
    let finish;
    const { card, hass } = await setup();
    try {
      card._newRule();
      card.hass = { ...hass, callWS(payload) {
        if (payload.type.endsWith(`/${command}`)) return new Promise(resolve => { finish = resolve; });
        if (payload.type.endsWith("/operations")) return Promise.reject({ code: "forbidden" });
        return hass.callWS(payload);
      } };
      const mutation = card._mutateAlerting(command, command === "save_rule" ? { rule: { id: "temperature", action: null } } : { rule_id: "temperature" }, 0);
      await card._loadOperations();
      const response = alerting(); response.revision = 1; finish(response); await mutation;
      assert.equal(card._alertSnapshot, null); assert.equal(card._operationsSnapshot, null); assert.equal(card._ruleDraft, null);
      assert.equal(card._alertNotice, null); assert.equal(card._alertWriting, false);
      assert.equal(card._alertTimer, null); assert.equal(card._operationsTimer, null);
      assert.doesNotMatch(card.shadowRoot.innerHTML, /已持久儲存/);
    } finally { card.disconnectedCallback(); }
  }
});

test("M5 shared authority: ordinary permission-reduced selected inventory is usable and generic failures remain closed", async () => {
  const { card, hass } = await setup();
  try {
    card.hass = { ...hass, user: { id: actor, is_admin: false } }; await tick();
    card._queueRefresh(true); await tick();
    assert.ok(card._snapshot); assert.equal(card._snapshot.devices.length, 0); assert.equal(card._deniedIdentity, null);
    card.setConfig({ entity_ids: ["sensor.private"] }); await tick();
    card.hass = { ...card._hass, callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); return Promise.reject(new Error("transport")); } };
    card._queueRefresh(true); await tick();
    assert.equal(card._source, "inventory"); assert.equal(card._snapshot, null); assert.equal(card._deniedIdentity, null);
  } finally { card.disconnectedCallback(); }
});

const privateInventory = () => ({ ...inventory, devices: [{ device_id: "private", name: "ADMIN-ONLY-SENSITIVE-INVENTORY", manufacturer: null, model: null, sw_version: null, hw_version: null, area: null, integration_domains: [], disabled: false, entities: [], health: { level: "healthy", reasons: [] } }] });

for (const inflight of [false, true]) test(`ownership role demotion automatically quarantines ${inflight ? "inflight" : "loaded"} inventory with identical states`, async () => {
  const { card, hass } = await setup();
  // Device tiles render in the A matrix tab; open it so loaded inventory stays visible.
  card.shadowRoot.querySelector("#monitor-tab-A").click();
  await tick();
  let finishAdmin, finishViewer, reads = 0;
  const transport = hass.connection;
  const next = { ...hass, connection: transport, callWS(payload) {
    if (!payload.type.endsWith("/inventory")) return hass.callWS(payload);
    reads++;
    if (reads === 1) return inflight ? new Promise(resolve => { finishAdmin = resolve; }) : Promise.resolve(privateInventory());
    return new Promise(resolve => { finishViewer = resolve; });
  } };
  try {
    card.hass = next; card._queueRefresh(true); await tick();
    if (!inflight) { assert.match(card.shadowRoot.innerHTML, /ADMIN-ONLY-SENSITIVE/); card._selectedDeviceId = "private"; }
    const generation = card._generation;
    card.hass = { ...next, user: { id: actor, is_admin: false } };
    assert.equal(card._snapshot, null, "synchronously purge former administrator cache");
    assert.equal(card._selectedDeviceId, null);
    assert.ok(card._generation > generation, "automatic role transition invalidates inventory ownership");
    await tick();
    assert.equal(reads, 2, "fresh viewer inventory dispatched after monitoring without manual refresh");
    finishViewer(inventory); await tick();
    finishAdmin?.(privateInventory()); await tick();
    assert.deepEqual(card._snapshot, inventory);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /ADMIN-ONLY-SENSITIVE/);
  } finally { card.disconnectedCallback(); }
});

for (const freshSuccess of [false, true]) test(`ownership demotion fallback fails closed even after fresh success=${freshSuccess}`, async () => {
  const { card, hass } = await setup();
  try {
    card.setConfig({ entity_ids: ["sensor.private"] }); await tick();
    const states = { "sensor.private": { state: "private", attributes: { friendly_name: "FORMER-ADMIN-PRIVATE" } } };
    card.hass = { ...hass, states }; await tick();
    let fail = !freshSuccess;
    const viewer = { ...hass, states, user: { id: actor, is_admin: false }, callWS(payload) {
      if (payload.type.endsWith("/inventory")) return fail ? Promise.reject(new Error("transport")) : Promise.resolve(inventory);
      return hass.callWS(payload);
    } };
    card.hass = viewer; await tick();
    if (freshSuccess) { assert.deepEqual(card._snapshot, inventory); fail = true; card._queueRefresh(true); await tick(); }
    assert.notEqual(card._source, "legacy", "cached states do not gain current permission proof from inventory success");
    assert.equal(card._snapshot, null);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /FORMER-ADMIN-PRIVATE/);
    assert.ok(card._error, "honest unavailable state remains retryable");
  } finally { card.disconnectedCallback(); }
});

for (const boundary of ["transport", "offline", "scope", "detach"]) test(`ownership common context rejects every stale route after ${boundary}`, async () => {
  let settleWrite, finishInventory, finishAlert, finishOps, finishMutation;
  const { card, hass, calls } = await setup(payload => new Promise(resolve => { settleWrite = () => resolve(nativeResult(payload)); }));
  try {
    card._newRule();
    card.hass = { ...hass, callWS(payload) {
      if (payload.type.endsWith("/inventory")) return new Promise(resolve => { finishInventory = resolve; });
      if (payload.type.endsWith("/alerting")) return new Promise(resolve => { finishAlert = resolve; });
      if (payload.type.endsWith("/operations")) return new Promise(resolve => { finishOps = resolve; });
      if (payload.type.endsWith("/delete_rule")) return new Promise(resolve => { finishMutation = resolve; });
      return hass.callWS(payload);
    } };
    card._queueRefresh(true); await tick(); const oldInventory = finishInventory;
    const oldAlert = card._loadAlerting(), oldOps = card._loadOperations();
    const oldMutation = card._mutateAlerting("delete_rule", { rule_id: "temperature" }, 0);
    const writing = card._acknowledgeAlert(incident), pending = card._operationsPending;
    assert.ok(pending, "pending native request overlaps an already-dispatched M4 mutation");
    const oldAlertResult = finishAlert, oldOpsResult = finishOps;
    const generation = card._generation;
    if (boundary === "transport") card.hass = { ...hass, connection: { connected: true } };
    if (boundary === "offline") { hass.connection.connected = false; card.hass = hass; hass.connection.connected = true; card.hass = hass; }
    if (boundary === "scope") card.setConfig({ area_ids: ["new-scope"] });
    if (boundary === "detach") { card.disconnectedCallback(); card.connectedCallback(); }
    assert.ok(card._generation > generation, "common transition invalidates inventory generation");
    assert.equal(card._ruleDraft, null, "all privileged drafts share authority");
    assert.equal(card._operationsPending, null); assert.equal(card._operationsFlight, pending);
    // For scope/detach the current transport still uses deferred reads: resolve only fresh owners.
    if (boundary === "scope" || boundary === "detach") { await tick(); finishInventory(inventory); finishAlert(alerting()); finishOps(feed()); }
    await tick();
    await card._acknowledgeAlert(incident);
    assert.equal(calls.filter(p => p.type === "call_service").length, 1);
    oldInventory(privateInventory());
    const stale = alerting(); stale.alerts[0].name = "OLD-AUTHORITY-ALERT";
    oldAlertResult(stale); oldOpsResult(feed()); const mutation = alerting(); mutation.revision = 1; finishMutation(mutation);
    settleWrite(); await Promise.all([writing, oldAlert, oldOps, oldMutation]); await tick();
    assert.doesNotMatch(card.shadowRoot.innerHTML, /ADMIN-ONLY-SENSITIVE|OLD-AUTHORITY-ALERT|已持久儲存/);
    assert.notEqual(card._operationsSnapshot?.alerts[0]?.status, "acknowledged");
    assert.equal(card._operationsFlight, null);
  } finally { settleWrite?.(); card.disconnectedCallback(); }
});

test("ownership admin denial quarantines inventory but allows one fresh ordinary read", async () => {
  const { card, hass } = await setup(); let finish, reads = 0;
  try {
    card.hass = { ...hass, callWS(payload) {
      if (payload.type.endsWith("/inventory")) { reads++; return new Promise(resolve => { finish = resolve; }); }
      if (payload.type.endsWith("/operations")) return Promise.reject({ code: "forbidden" });
      return hass.callWS(payload);
    } };
    card._snapshot = privateInventory(); card._render(); card._selectedDeviceId = "private";
    card._queueRefresh(true); await tick(); const stale = finish;
    await card._loadOperations();
    assert.equal(card._snapshot, null); assert.equal(card._selectedDeviceId, null);
    assert.equal(reads, 2, "one bounded new capability-appropriate inventory read");
    finish(inventory); await tick(); stale(privateInventory()); await tick();
    assert.deepEqual(card._snapshot, inventory); assert.equal(card._inventoryDenied, false);
    assert.equal(card._operationsTimer, null); assert.equal(card._alertTimer, null);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /ADMIN-ONLY-SENSITIVE/);
  } finally { card.disconnectedCallback(); }
});

test("ownership semantic scope and stable hass updates retain native editor and do not storm", async () => {
  const { card, hass, calls } = await setup();
  try {
    card.setConfig({ area_ids: ["b", "a"] }); await tick(); card._newRule();
    const draft = card._ruleDraft, epoch = card._authorityEpoch, snapshot = card._snapshot;
    const before = calls.length, alertTimer = card._alertTimer, opsTimer = card._operationsTimer;
    for (let i = 0; i < 30; i++) { card.hass = { ...hass }; card.setConfig({ area_ids: ["a", "b", "a"] }); }
    await tick();
    assert.equal(card._authorityEpoch, epoch); assert.equal(card._ruleDraft, draft); assert.equal(card._snapshot, snapshot);
    assert.equal(calls.length, before); assert.equal(card._alertTimer, alertTimer); assert.equal(card._operationsTimer, opsTimer);
  } finally { card.disconnectedCallback(); }
});

test("ownership initial hass before config captures configured scope without a second transition", async () => {
  const card = new Card(); let reads = 0;
  const hass = { user: { id: actor, is_admin: false }, states: {}, connection: { connected: true }, callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); reads++; return Promise.resolve(inventory); } };
  try {
    card.hass = hass; card.setConfig({ area_ids: ["a"] }); await tick();
    const epoch = card._authorityEpoch; card.hass = { ...hass }; await tick();
    assert.equal(card._authorityEpoch, epoch); assert.equal(reads, 1);
  } finally { card.disconnectedCallback(); }
});

for (const change of ["promotion", "inplace-role", "different-user"]) test(`ownership automatic fresh snapshot verification ${change}`, async () => {
  const { card, hass, calls } = await setup();
  try {
    if (change === "promotion") { hass.user.is_admin = false; card.hass = hass; await tick(); }
    const before = calls.filter(p => p.type.endsWith("/inventory")).length, generation = card._generation;
    if (change === "promotion") hass.user.is_admin = true;
    if (change === "inplace-role") hass.user.is_admin = false;
    if (change === "different-user") hass.user.id = "e".repeat(32);
    card.hass = hass;
    assert.equal(card._snapshot, null); assert.ok(card._generation > generation);
    await tick(); assert.deepEqual(card._snapshot, inventory);
    assert.equal(calls.filter(p => p.type.endsWith("/inventory")).length, before + 1);
  } finally { card.disconnectedCallback(); }
});

test("ownership failed fresh inventory does not retry on identical hass assignments", async () => {
  const { card, hass } = await setup(); let reads = 0;
  try {
    const viewer = { ...hass, user: { id: actor, is_admin: false }, callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); reads++; return Promise.reject(new Error("offline inventory")); } };
    card.hass = viewer; await tick();
    for (let i = 0; i < 10; i++) { card.hass = { ...viewer }; await tick(); }
    assert.equal(reads, 1, "identical authority/state assignments must not form an automatic retry loop");
    card._queueRefresh(true); await tick(); assert.equal(reads, 2, "explicit retry remains usable");
  } finally { card.disconnectedCallback(); }
});

test("ownership a genuinely new scope replaces denied capability context", async () => {
  const { card, hass } = await setup();
  try {
    card._denyOperations("denied", true);
    card.setConfig({ area_ids: ["authorized-new-scope"] }); await tick();
    assert.deepEqual(card._snapshot, inventory); assert.equal(card._inventoryDenied, false);
    assert.equal(card._deniedIdentity, null); assert.ok(card._operationsSnapshot);
  } finally { card.disconnectedCallback(); }
});

const initialSafeStates = () => ({ "sensor.safe": { state: "21", attributes: { friendly_name: "INITIAL-SAFE-ENTITY" } } });
for (const failure of ["transport", "unknown_command"]) test(`initial binding hass-before-config fails closed without legacy fallback: ${failure}`, async () => {
  const card = new Card(); let reads = 0;
  const hass = { user: { id: actor, is_admin: false }, connection: { connected: true }, states: initialSafeStates(), callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring();
    reads++; return Promise.reject(failure === "transport" ? new Error("transport") : { code: "unknown_command" });
  } };
  try {
    card.hass = hass;
    card.setConfig({ entity_ids: ["sensor.safe"] }); await tick();
    assert.notEqual(card._source, "legacy", "selected scope is never replaced by cached states");
    assert.doesNotMatch(card.shadowRoot.innerHTML, /INITIAL-SAFE-ENTITY/);
    assert.equal(card._snapshot, null);
    const epoch = card._authorityEpoch;
    for (let i = 0; i < 10; i++) { card.hass = { ...hass }; card.setConfig({ entity_ids: ["sensor.safe"] }); }
    await tick(); assert.equal(reads, 1); assert.equal(card._authorityEpoch, epoch);
  } finally { card.disconnectedCallback(); }
});

for (const failure of ["transport", "unknown_command"]) test(`initial binding config-before-hass rejects cached-state fallback: ${failure}`, async () => {
  const card = new Card();
  try {
    card.setConfig({ entity_ids: ["sensor.safe"] });
    card.hass = { user: { id: actor, is_admin: false }, connection: { connected: true }, states: initialSafeStates(), callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring();
      return Promise.reject(failure === "transport" ? new Error("transport") : { code: "unknown_command" });
    } }; await tick();
    assert.notEqual(card._source, "legacy"); assert.equal(card._snapshot, null); assert.doesNotMatch(card.shadowRoot.innerHTML, /INITIAL-SAFE-ENTITY/);
  } finally { card.disconnectedCallback(); }
});

for (const boundary of ["role", "user", "transport", "connection", "connected", "prior-revocation"]) test(`initial binding cannot hide pre-config authority change: ${boundary}`, async () => {
  const card = new Card();
  const hass = { user: { id: actor, is_admin: true }, connection: { connected: true }, states: initialSafeStates(), callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); return Promise.reject(new Error("transport")); } };
  try {
    card.hass = hass;
    if (boundary === "role") hass.user.is_admin = false;
    if (boundary === "user") hass.user.id = "e".repeat(32);
    if (boundary === "transport") hass.connection = { connected: true };
    if (boundary === "connection") hass.connection.connected = false;
    if (boundary === "connected") hass.connected = false;
    if (boundary === "prior-revocation") { hass.user.is_admin = false; card.hass = hass; hass.user.is_admin = true; card.hass = hass; }
    card.setConfig({ entity_ids: ["sensor.safe"] }); await tick();
    assert.equal(card._legacyAuthoritySafe, false);
    assert.equal(card._snapshot, null); assert.notEqual(card._source, "legacy");
    assert.doesNotMatch(card.shadowRoot.innerHTML, /INITIAL-SAFE-ENTITY/);
  } finally { card.disconnectedCallback(); }
});

test("initial binding preserves prior denial latch and notice without retry or legacy revival", async () => {
  const card = new Card(); let reads = 0;
  const hass = { user: { id: actor, is_admin: true }, connection: { connected: true }, states: initialSafeStates(), callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); reads++; return Promise.reject(new Error("transport")); } };
  try {
    card.hass = hass;
    // Exercise the common denial transition used by genuine inventory auth errors.
    card._denyOperations("權限不足", true);
    card.setConfig({ entity_ids: ["sensor.safe"] }); await tick();
    assert.equal(card._legacyAuthoritySafe, false); assert.equal(card._deniedIdentity, actor);
    assert.equal(card._inventoryDenied, true); assert.equal(card._permissionNotice, "權限不足");
    assert.equal(card._canOperate(), false); assert.equal(card._snapshot, null);
    for (let i = 0; i < 10; i++) { card.hass = { ...hass }; card.setConfig({ entity_ids: ["sensor.safe"] }); }
    await tick(); assert.equal(reads, 0);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /INITIAL-SAFE-ENTITY/);
  } finally { card.disconnectedCallback(); }
});

for (const boundary of ["scope", "demotion", "promotion", "reconnect"]) test(`initial binding exception does not weaken later revocation: ${boundary}`, async () => {
  const card = new Card();
  const hass = { user: { id: actor, is_admin: boundary === "demotion" }, connection: { connected: true }, states: initialSafeStates(), callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); return Promise.reject(new Error("transport")); } };
  try {
    card.hass = hass; card.setConfig({ entity_ids: ["sensor.safe"] }); await tick();
    assert.notEqual(card._source, "legacy"); assert.equal(card._snapshot, null);
    if (boundary === "scope") card.setConfig({ entity_ids: ["sensor.safe"], area_ids: ["new-scope"] });
    if (boundary === "demotion" || boundary === "promotion") { hass.user.is_admin = !hass.user.is_admin; card.hass = hass; }
    if (boundary === "reconnect") { hass.connection.connected = false; card.hass = hass; hass.connection.connected = true; card.hass = hass; }
    await tick(); assert.equal(card._legacyAuthoritySafe, false); assert.equal(card._snapshot, null);
    assert.notEqual(card._source, "legacy"); assert.doesNotMatch(card.shadowRoot.innerHTML, /INITIAL-SAFE-ENTITY/);
  } finally { card.disconnectedCallback(); }
});

test("initial binding orders pre-config late privileged readers without accepting stale scope", async () => {
  const card = new Card(); let finishOld, alertReads = 0;
  const hass = { user: { id: actor, is_admin: true }, connection: { connected: true }, states: {}, callWS(payload) {
    if (payload.type.endsWith("/alerting") && ++alertReads === 1) return new Promise(resolve => { finishOld = resolve; });
    if (payload.type.endsWith("/alerting")) return Promise.resolve(alerting());
    if (payload.type.endsWith("/operations")) return Promise.resolve(feed());
    return Promise.resolve(inventory);
  } };
  try {
    card.hass = hass; card.connectedCallback();
    const epoch = card._authorityEpoch;
    card.setConfig({ entity_ids: ["sensor.safe"] }); await tick();
    assert.ok(card._authorityEpoch > epoch); assert.equal(card._legacyAuthoritySafe, true);
    const stale = alerting(); stale.alerts[0].name = "STALE-PRECONFIG-SCOPE"; finishOld(stale); await tick();
    assert.doesNotMatch(card.shadowRoot.innerHTML, /STALE-PRECONFIG-SCOPE/);
    assert.ok(card._alertSnapshot); assert.ok(card._operationsSnapshot);
  } finally { card.disconnectedCallback(); }
});

test("configuration readiness public pre-config denial has no unhandled production TypeError (Node, five envelopes)", () => {
  const { spawnSync } = require("node:child_process");
  const script = `
    const { Card } = require('./tests/card-harness.cjs').installHarness();
    const { runInitializationCases } = require('./tests/card.operations.initialization.cjs');
    const unhandled = [];
    process.on('unhandledRejection', error => unhandled.push(String(error.stack ?? error)));
    runInitializationCases({ create: () => new Card(), mount: card => card.connectedCallback(),
      unmount: card => card.disconnectedCallback(), turn: () => new Promise(r => setImmediate(r)), unhandled })
      .then(rows => { const output = { rows, unhandled }; if (process.env.M5_CONFIG_READINESS_NODE_OUTPUT) require('node:fs').writeFileSync(process.env.M5_CONFIG_READINESS_NODE_OUTPUT, JSON.stringify(output, null, 2)); console.log(JSON.stringify(output)); process.exitCode = rows.some(r => r.status !== 'PASS') || unhandled.length ? 1 : 0; })
      .catch(error => { console.error(error); process.exitCode = 2; });`;
  const run = spawnSync(process.execPath, ["-e", script], { cwd: require("node:path").resolve(__dirname, ".."), encoding: "utf8" });
  assert.equal(run.status, 0, `${run.stdout}\n${run.stderr}`);
  const output = JSON.parse(run.stdout);
  assert.equal(output.rows.length, 34);
  assert.deepEqual(output.unhandled, []);
});

test("configuration readiness public pre-config denial has no unhandled production TypeError (owned Chrome, five envelopes)", () => {
  const fs = require("node:fs"), path = require("node:path"), { spawnSync } = require("node:child_process");
  const configured = process.env.CHROME_PATH || process.env.BROWSER_PATH;
  const candidates = configured && process.env.BROWSER_PATH_ONLY === "1" ? [configured] : [configured,
    "C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe", "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium", "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"];
  const browser = candidates.filter(Boolean).find(p => fs.existsSync(p));
  assert.ok(browser, "owned Chrome is required for the initialization boundary");
  const scratch = process.env.TMPDIR || require("node:os").tmpdir();
  const profile = fs.mkdtempSync(path.join(scratch, "m5-t3-config-readiness-chrome-"));
  try {
    const url = require("node:url").pathToFileURL(path.join(__dirname, "card.operations.initialization.html")).href;
    const run = spawnSync(browser, ["--headless", "--disable-gpu", "--no-sandbox", "--allow-file-access-from-files",
      `--user-data-dir=${profile}`, "--virtual-time-budget=8000", "--timeout=10000", "--dump-dom", url],
      { encoding: "utf8", maxBuffer: 10 * 1024 * 1024, timeout: 30000 });
    assert.equal(run.status, 0, run.stderr);
    const encoded = run.stdout.match(/data-initialization="([A-Za-z0-9+/=]+)"/)?.[1];
    assert.ok(encoded, `initialization fixture failed: ${run.stdout.slice(-3000)}`);
    const output = JSON.parse(Buffer.from(encoded, "base64").toString("utf8"));
    if (process.env.M5_CONFIG_READINESS_OUTPUT) fs.writeFileSync(process.env.M5_CONFIG_READINESS_OUTPUT, JSON.stringify(output, null, 2));
    assert.equal(output.rows.length, 34);
    assert.deepEqual(output.rows.filter(row => row.status !== "PASS"), [], JSON.stringify(output, null, 2));
    assert.deepEqual(output.unhandled, []);
  } finally { fs.rmSync(profile, { recursive: true, force: true }); }
});

test("configuration readiness queue/direct/deferred stages retain one intent without config or timer storms (supplementary)", async () => {
  const originalSet = global.setTimeout, originalClear = global.clearTimeout;
  const timers = new Set(), card = new Card(), calls = [];
  global.setTimeout = (callback, delay) => { const timer = { callback, delay, unref() {} }; timers.add(timer); return timer; };
  global.clearTimeout = timer => timers.delete(timer);
  const hass = { user: { id: actor, is_admin: false }, connection: { connected: true }, states: {}, callWS(payload) { calls.push(payload); return Promise.resolve(inventory); } };
  try {
    card.hass = hass; card.connectedCallback();
    const generation = card._generation;
    for (let i = 0; i < 10; i++) { card._queueRefresh(i % 2 === 0); await card._loadInventory(card._generation); }
    assert.equal(calls.length, 0); assert.equal(timers.size, 0);
    assert.equal(card._generation, generation); assert.equal(card._activeGeneration, null);
    assert.equal(card._refreshNeeded, true); assert.equal(card._loading, false);
    card.setConfig({ refresh_debounce: 20 }); await tick();
    assert.equal(calls.length, 1); assert.equal(card._refreshNeeded, false);
    card._queueRefresh(false); const scheduled = card._refreshTimer, config = card._config;
    assert.equal(timers.size, 1);
    // Defensive stage probe: no public API removes config, but a delayed/direct
    // entry must enforce readiness itself rather than trust its caller's check.
    card._config = undefined; timers.delete(scheduled); scheduled.callback(); await tick();
    assert.equal(calls.length, 1); assert.equal(card._refreshTimer, null);
    assert.equal(card._activeGeneration, null); assert.equal(card._refreshNeeded, true); assert.equal(timers.size, 0);
    card._config = config; card._queueRefresh(true); await tick();
    assert.equal(calls.length, 2); assert.equal(card._refreshNeeded, false);
    scheduled.callback(); await tick(); assert.equal(calls.length, 2, "old generation timer cannot revive work");
    card.disconnectedCallback();
    await card._loadInventory(card._generation); card._queueRefresh(false);
    assert.equal(calls.length, 2); assert.equal(timers.size, 0);
    card.connectedCallback(); await tick(); assert.equal(calls.length, 3);
  } finally { card.disconnectedCallback(); global.setTimeout = originalSet; global.clearTimeout = originalClear; }
});

module.exports = { setup, feed, nativeResult, actor, incident, at, tick };
