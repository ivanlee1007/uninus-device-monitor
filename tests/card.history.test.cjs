"use strict";
// M5-B5 advanced history/export card contract tests. Driven through the same
// dependency-free harness as the shipped card gate; the real Core roundtrip
// is pinned separately in tests/ha_framework/test_history.py.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { test } = require("node:test");
const harness = require("./card-harness.cjs");
const { Card } = harness.installHarness();
const { selectedMonitoring, actionServices } = require("./card-selected-fixtures.cjs");

const historyActor = "c".repeat(32);
const historyAt = "2026-12-13T01:23:17.123456+00:00";
const sha256 = text => createHash("sha256").update(text, "utf8").digest("hex");
const tick = () => new Promise(resolve => setTimeout(resolve, 0));

const historyAlert = { kind: "alert", id: "d".repeat(32), rule_id: "temperature", entity_id: "sensor.temperature", name: "Temperature", severity: "warning", status: "resolved", opened_at: historyAt, updated_at: historyAt, resolved_at: historyAt, value: 36, reason: "recovered", action_status: "none" };
const historyAck = { kind: "acknowledge", request_id: "e".repeat(32), alert_id: "d".repeat(32), actor_user_id: historyActor, action: "acknowledge", expected_revision: 0, revision: 1, occurred_at: historyAt, outcome: "acknowledged" };
const historyPolicy = { kind: "policy", request_id: "f".repeat(32), actor_kind: "human", actor_user_id: historyActor, action: "set_suppression", target: { scope: "rule", target_id: "temperature" }, parameters: { duration_seconds: 3600 }, expected_revision: 0, revision: 1, occurred_at: historyAt, outcome: "set" };
const historySystem = { kind: "policy", request_id: null, actor_kind: "system", actor_user_id: null, action: "expire_suppression", target: { scope: "rule", target_id: "temperature" }, parameters: { policy_id: "d".repeat(32), expires_at: historyAt }, expected_revision: 1, revision: 2, occurred_at: historyAt, outcome: "expired" };
const historyFeed = (overrides = {}) => ({ schema_version: 1, available: true, error: null, filters: { start: null, end: null, rule_id: null, scope: null }, records: [historyAlert, historyAck, historyPolicy], next_cursor: null, total_matched: 3, ...overrides });

const csvHeader = "kind,record_id,name,rule_id,entity_id,severity,status,opened_at,updated_at,resolved_at,value,reason,action_status,request_id,alert_id,actor_kind,actor_user_id,action,target_scope,target_id,parameters,expected_revision,revision,occurred_at,outcome";
const historyJsonContent = JSON.stringify({ schema_version: 1, export: { format: "json", filters: { end: null, rule_id: null, scope: null, start: null }, record_count: 1, records: [historyAlert] } });
const historyCsvContent = csvHeader + "\nalert," + "d".repeat(32) + ",Temperature,temperature,sensor.temperature,warning,resolved," + historyAt + "," + historyAt + "," + historyAt + ",36,recovered,none,,,,,,,,,,,,\n";
const historyExport = (format = "json", overrides = {}) => {
  const content = format === "json" ? historyJsonContent : historyCsvContent;
  return { schema_version: 1, available: true, error: null, format, filename: `uninus-history-export.${format}`, content, encoding: "utf-8", sha256: sha256(content), byte_length: new TextEncoder().encode(content).length, record_count: 1, filters: { start: null, end: null, rule_id: null, scope: null }, ...overrides };
};

const inventory = () => ({ schema_version: 2, devices: [], orphan_entities: [], areas: [] });
const alertingFeed = () => ({ schema_version: 2, revision: 0, available: true, error: null, rules: [], alerts: [], action_mode: "registered_services", authorized_rule_ids: [] });
const operationsFeed = () => ({ schema_version: 1, revision: 0, source_revision: 0, available: true, error: null, alerts: [], audit: [] });
const ruleFeed = () => ({ schema_version: 1, revision: 0, source_revision: 0, available: true, error: null, clock_floor: "1970-01-01T00:00:00+00:00", policies: [], closures: {}, audit: [] });

async function historyCard(options = {}, user = { id: historyActor, is_admin: true }) {
  const calls = [];
  const card = new Card();
  const hass = { user, connection: { connected: true }, states: {}, async callWS(payload) {
    calls.push(payload);
    if (payload.type.endsWith("/monitoring")) return selectedMonitoring();
    if (payload.type.endsWith("/action_services")) return actionServices();
    if (payload.type.endsWith("/validate_action")) return { valid: true, schema_checked: true };
    if (payload.type.endsWith("/inventory")) return inventory();
    if (payload.type.endsWith("/alerting")) return alertingFeed();
    if (payload.type.endsWith("/operations")) return operationsFeed();
    if (payload.type.endsWith("/rule_notifications")) return ruleFeed();
    if (options.ws) return options.ws(payload);
    throw new Error("Unexpected route " + payload.type);
  } };
  card.setConfig({}); card.hass = hass; card.connectedCallback(); await tick();
  return { card, calls, hass };
}

function downloadStubs() {
  const state = { blobs: [], revoked: [], anchors: [] };
  const originalURL = global.URL;
  const originalCreate = Object.getOwnPropertyDescriptor(global.document, "createElement");
  global.URL = {
    createObjectURL: blob => { state.blobs.push(blob); return `blob:fake-${state.blobs.length}`; },
    revokeObjectURL: url => state.revoked.push(url),
  };
  global.document.createElement = () => {
    const anchor = { href: "", download: "", clicks: 0, click() { this.clicks += 1; } };
    state.anchors.push(anchor);
    return anchor;
  };
  state.restore = () => {
    global.URL = originalURL;
    if (originalCreate) Object.defineProperty(global.document, "createElement", originalCreate);
    else delete global.document.createElement;
  };
  return state;
}

test("history feed validator enforces the strict wire contract", () => {
  const card = new Card();
  const valid = historyFeed();
  assert.deepEqual(card._validateHistory(structuredClone(valid)), valid);
  assert.notEqual(card._validateHistory(valid), valid, "validator returns an owned copy");
  const corrupt = [
    ["extra top key", s => { s.extra = 1; }],
    ["missing top key", s => { delete s.total_matched; }],
    ["unavailable with records", s => { s.available = false; s.error = "storage_unavailable"; }],
    ["unavailable error outside domain", s => { s.available = false; s.error = "mystery"; s.records = []; s.next_cursor = null; s.total_matched = 0; }],
    ["available with error", s => { s.error = "storage_invalid"; }],
    ["unknown record kind", s => { s.records[1].kind = "unknown"; }],
    ["alert extra key", s => { s.records[0].recovery_action_status = "none"; }],
    ["ack missing key", s => { delete s.records[1].actor_user_id; }],
    ["policy human without actor", s => { s.records[2].actor_user_id = null; }],
    ["policy system with request", s => { s.records[2] = { ...historySystem, request_id: "f".repeat(32) }; s.total_matched = 4; }],
    ["bad timestamp", s => { s.records[0].opened_at = "2026-12-13 01:23:17"; }],
    ["naive timestamp", s => { s.records[0].opened_at = "2026-12-13T01:23:17"; }],
    ["non-monotonic kinds", s => { s.records = [historyPolicy, historyAlert, historyAck]; }],
    ["cursor wrong type", s => { s.next_cursor = 5; }],
    ["total below page", s => { s.total_matched = 2; }],
    ["filters bad scope", s => { s.filters = { start: null, end: null, rule_id: null, scope: "entity" }; }],
    ["records over bound", s => { s.records = Array.from({ length: 501 }, (_, i) => ({ ...historyAlert, id: String(i).padEnd(32, "0") })); s.total_matched = 501; }],
  ];
  for (const [label, mutate] of corrupt) {
    const input = structuredClone(valid);
    mutate(input);
    assert.throws(() => card._validateHistory(input), /Invalid history feed/, label);
  }
  // System policy rows and cursor strings are valid shapes.
  assert.doesNotThrow(() => card._validateHistory(historyFeed({ records: [historyAlert, historyAck, historyPolicy, historySystem], total_matched: 4, next_cursor: "x".repeat(16) })));
});

test("history export validator enforces strict contract, hash shape and byte length", () => {
  const card = new Card();
  for (const format of ["json", "csv"]) {
    const valid = historyExport(format);
    assert.deepEqual(card._validateExport(structuredClone(valid)), valid);
    assert.notEqual(card._validateExport(valid), valid, "validator returns an owned copy");
    const corrupt = [
      ["extra key", s => { s.extra = 1; }],
      ["bad format", s => { s.format = "xml"; s.filename = "uninus-history-export.xml"; }],
      ["bad hash", s => { s.sha256 = "0".repeat(63); }],
      ["hash not lowercase hex", s => { s.sha256 = sha256(s.content).toUpperCase(); }],
      ["byte length mismatch", s => { s.byte_length = s.byte_length + 1; }],
      ["filename mismatch", s => { s.filename = "export.csv"; }],
      ["encoding mismatch", s => { s.encoding = "utf-16"; }],
      ["content not string", s => { s.content = 5; }],
      ["unavailable with content", s => { s.available = false; s.error = "storage_unavailable"; }],
      ["unavailable missing empties", s => { s.available = false; s.error = "not_loaded"; s.filename = null; s.content = ""; s.sha256 = null; s.byte_length = 0; s.record_count = 1; }],
      ["record count over bound", s => { s.record_count = 1501; }],
      ["json payload inconsistent", s => { if (s.format === "json") s.content = JSON.stringify({ schema_version: 1, export: { record_count: 7 } }); }],
      ["csv rows inconsistent", s => { if (s.format === "csv") s.content = "kind\nalert\n"; }],
    ];
    for (const [label, mutate] of corrupt) {
      const input = structuredClone(valid);
      mutate(input);
      if (label === "csv rows inconsistent" && format === "json") continue;
      if (label === "json payload inconsistent" && format === "csv") continue;
      assert.throws(() => card._validateExport(input), /Invalid history export/, label);
    }
  }
  assert.doesNotThrow(() => card._validateExport(historyExport("json", { available: false, error: "not_loaded", filename: null, content: "", sha256: null, byte_length: 0, record_count: 0 })));
});

test("history panel queries the wire, renders escaped records and paginates with an opaque cursor", async () => {
  let page = 0;
  const { card, calls } = await historyCard({ ws: async payload => {
    if (payload.type.endsWith("/history")) {
      page += 1;
      return page === 1
        ? historyFeed({ records: [historyAlert, historyAck], next_cursor: "opaque-cursor-1", total_matched: 3 })
        : historyFeed({ records: [historyPolicy], next_cursor: null, total_matched: 3 });
    }
    throw new Error("Unexpected route " + payload.type);
  } });
  try {
    // History/export moved into the H tab; open it before touching its controls.
    card.shadowRoot.querySelector("#monitor-tab-H").click();
    await tick();
    assert.match(card.shadowRoot.innerHTML, /id="history-toggle"/);
    await card.shadowRoot.querySelector("#history-toggle").click();
    await tick(); await tick();
    // Opening the panel reads the first page immediately.
    const first = calls.find(p => p.type === "uninus_device_monitor/history");
    assert.ok(first, "opening the panel triggers the first read");
    assert.deepEqual(Object.keys(first).sort(), ["limit", "type"]);
    assert.equal(first.limit, 100);
    assert.equal(card._historyResult.total_matched, 3);
    assert.match(card.shadowRoot.innerHTML, /id="history-query"/);
    assert.match(card.shadowRoot.innerHTML, /Temperature/);
    assert.match(card.shadowRoot.innerHTML, /確認/);
    const next = card.shadowRoot.querySelector("#history-next");
    assert.ok(next, "next-page button appears with a cursor");
    await next.click();
    await tick(); await tick();
    const second = calls.filter(p => p.type === "uninus_device_monitor/history")[1];
    assert.equal(second.cursor, "opaque-cursor-1");
    assert.equal(second.limit, 100);
    assert.equal(card._historyResult.next_cursor, null);
    assert.equal(card.shadowRoot.querySelector("#history-next"), null, "exhausted walk hides next page");
    // Filters are read from the controls and echoed into the wire payload.
    card.shadowRoot.querySelector("#history-start").value = "2026-12-13T00:00:00+00:00";
    card.shadowRoot.querySelector("#history-rule").value = "temperature";
    card.shadowRoot.querySelector("#history-scope").value = "rule";
    page = 0;
    await card.shadowRoot.querySelector("#history-query").click();
    await tick(); await tick();
    const filtered = calls.filter(p => p.type === "uninus_device_monitor/history").at(-1);
    assert.deepEqual(filtered, { type: "uninus_device_monitor/history", limit: 100, start: "2026-12-13T00:00:00+00:00", rule_id: "temperature", scope: "rule" }, "a new query resets the cursor");
  } finally { card.disconnectedCallback(); }
});

test("history export verifies the server sha256 and downloads only verified bytes", async () => {
  const stubs = downloadStubs();
  const { card, calls } = await historyCard({ ws: async payload => {
    if (payload.type.endsWith("/export")) return historyExport(payload.format);
    if (payload.type.endsWith("/history")) return historyFeed();
    throw new Error("Unexpected route " + payload.type);
  } });
  try {
    card.shadowRoot.querySelector("#monitor-tab-H").click();
    await tick();
    await card.shadowRoot.querySelector("#history-toggle").click();
    await tick();
    await card.shadowRoot.querySelector("#history-export").click();
    await tick(); await tick(); await tick();
    const exportCall = calls.find(p => p.type === "uninus_device_monitor/export");
    assert.deepEqual(Object.keys(exportCall).sort(), ["format", "type"]);
    assert.equal(exportCall.format, "json");
    assert.ok(card._historyExport, "verified export is stored");
    assert.equal(card._historyExport.verified, true, "node WebCrypto verifies the server hash");
    assert.match(card.shadowRoot.innerHTML, /用戶端已驗證/);
    assert.match(card.shadowRoot.innerHTML, /sha256/);
    const download = card.shadowRoot.querySelector("#history-download");
    assert.ok(download, "download button appears after verification");
    await download.click();
    await tick();
    assert.equal(stubs.blobs.length, 1);
    assert.equal(stubs.blobs[0].type, "application/json");
    assert.equal(await stubs.blobs[0].text(), historyJsonContent);
    assert.equal(stubs.anchors[0].download, "uninus-history-export.json");
    assert.equal(stubs.anchors[0].clicks, 1);
    assert.equal(stubs.anchors[0].href, "blob:fake-1");
    assert.deepEqual(stubs.revoked, ["blob:fake-1"]);
    // CSV switch flows through the same verified path.
    card.shadowRoot.querySelector("#history-format").value = "csv";
    await card.shadowRoot.querySelector("#history-export").click();
    await tick(); await tick(); await tick();
    assert.equal(card._historyExport.format, "csv");
    assert.equal(card._historyExport.verified, true);
    await card.shadowRoot.querySelector("#history-download").click();
    await tick();
    assert.equal(stubs.blobs.length, 2);
    assert.equal(stubs.blobs[1].type, "text/csv;charset=utf-8");
    assert.equal(await stubs.blobs[1].text(), historyCsvContent);
    assert.equal(stubs.anchors[1].download, "uninus-history-export.csv");
  } finally { stubs.restore(); card.disconnectedCallback(); }
});

test("history export hash mismatch fails closed without any download", async () => {
  const stubs = downloadStubs();
  const { card } = await historyCard({ ws: async payload => {
    if (payload.type.endsWith("/export")) return historyExport("json", { sha256: "0".repeat(64) });
    if (payload.type.endsWith("/history")) return historyFeed();
    throw new Error("Unexpected route " + payload.type);
  } });
  try {
    card.shadowRoot.querySelector("#monitor-tab-H").click();
    await tick();
    await card.shadowRoot.querySelector("#history-toggle").click();
    await tick();
    await card.shadowRoot.querySelector("#history-export").click();
    await tick(); await tick(); await tick();
    assert.equal(card._historyExport, null, "unverified export never becomes downloadable");
    assert.match(card._historyExportError, /校驗失敗/);
    assert.equal(card.shadowRoot.querySelector("#history-download"), null);
    assert.equal(stubs.blobs.length, 0);
    assert.equal(stubs.anchors.length, 0);
  } finally { stubs.restore(); card.disconnectedCallback(); }
});

test("history export without WebCrypto marks the result unverified but still offers the server hash", async () => {
  const stubs = downloadStubs();
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, "crypto");
  Object.defineProperty(globalThis, "crypto", { value: { getRandomValues: () => { throw new Error("unused"); } }, configurable: true, writable: true });
  const { card } = await historyCard({ ws: async payload => {
    if (payload.type.endsWith("/export")) return historyExport("json");
    if (payload.type.endsWith("/history")) return historyFeed();
    throw new Error("Unexpected route " + payload.type);
  } });
  try {
    card.shadowRoot.querySelector("#monitor-tab-H").click();
    await tick();
    await card.shadowRoot.querySelector("#history-toggle").click();
    await tick();
    await card.shadowRoot.querySelector("#history-export").click();
    await tick(); await tick(); await tick();
    assert.ok(card._historyExport, "export remains available without client verification");
    assert.equal(card._historyExport.verified, false);
    assert.match(card.shadowRoot.innerHTML, /未用戶端校驗/);
    assert.ok(card.shadowRoot.querySelector("#history-download"));
    await card.shadowRoot.querySelector("#history-download").click();
    await tick();
    assert.equal(stubs.blobs.length, 1);
    assert.equal(await stubs.blobs[0].text(), historyJsonContent);
  } finally {
    Object.defineProperty(globalThis, "crypto", descriptor);
    stubs.restore();
    card.disconnectedCallback();
  }
});

test("history validation and denial errors fail closed with safe notices", async () => {
  const stubs = downloadStubs();
  let mode = "validation";
  const { card, calls } = await historyCard({ ws: async payload => {
    if (payload.type.endsWith("/history")) {
      if (mode === "validation") throw { code: "validation_error", message: "Invalid history query" };
      throw { code: "unauthorized", message: "Administrator required" };
    }
    if (payload.type.endsWith("/export")) throw { code: "validation_error", message: "Invalid export request" };
    throw new Error("Unexpected route " + payload.type);
  } });
  try {
    card.shadowRoot.querySelector("#monitor-tab-H").click();
    await tick();
    await card.shadowRoot.querySelector("#history-toggle").click();
    await tick();
    await card.shadowRoot.querySelector("#history-query").click();
    await tick(); await tick();
    assert.match(card._historyError, /格式無效/);
    assert.equal(card._historyResult, null);
    assert.equal(card._historyRead, null, "read owner releases after failure");
    await card.shadowRoot.querySelector("#history-export").click();
    await tick(); await tick(); await tick();
    assert.match(card._historyExportError, /格式無效/);
    assert.equal(card._historyExport, null);
    assert.equal(stubs.blobs.length, 0);
    // A denial revokes the whole privileged surface, history included.
    mode = "denied";
    await card.shadowRoot.querySelector("#history-query").click();
    await tick(); await tick();
    assert.equal(card._historyResult, null);
    assert.equal(card._historyRead, null);
    assert.match(card._permissionNotice ?? "", /權限/);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /id="history-toggle"/);
    assert.equal(calls.filter(p => p.type === "call_service").length, 0, "denial never triggers a write");
  } finally { stubs.restore(); card.disconnectedCallback(); }
});

test("unavailable history renders a fail-closed notice instead of an empty success", async () => {
  const { card } = await historyCard({ ws: async payload => {
    if (payload.type.endsWith("/history")) return historyFeed({ available: false, error: "storage_unavailable", records: [], next_cursor: null, total_matched: 0 });
    throw new Error("Unexpected route " + payload.type);
  } });
  try {
    card.shadowRoot.querySelector("#monitor-tab-H").click();
    await tick();
    await card.shadowRoot.querySelector("#history-toggle").click();
    await tick();
    await card.shadowRoot.querySelector("#history-query").click();
    await tick(); await tick();
    assert.equal(card._historyResult.available, false);
    assert.match(card.shadowRoot.innerHTML, /storage_unavailable/);
    assert.match(card.shadowRoot.innerHTML, /歷史資料無法使用/);
    assert.equal(card.shadowRoot.querySelector("#history-next"), null);
    assert.ok(card.shadowRoot.querySelector("#history-export"), "export stays independently reachable");
  } finally { card.disconnectedCallback(); }
});

test("non-admin never sees the history entry and permission loss clears it", async () => {
  const viewer = await historyCard({}, { id: "viewer", is_admin: false });
  try {
    // The history surface now lives in the H tab; a non-admin must still see
    // nothing there, so prove absence inside the tab instead of the default view.
    viewer.card.shadowRoot.querySelector("#monitor-tab-H").click();
    await tick();
    assert.equal(viewer.card._view, "H", "viewer can reach the history tab");
    assert.doesNotMatch(viewer.card.shadowRoot.innerHTML, /id="history-toggle"/);
    assert.doesNotMatch(viewer.card.shadowRoot.innerHTML, /id="history-query"/);
    assert.equal(viewer.calls.filter(p => p.type.endsWith("/history") || p.type.endsWith("/export")).length, 0);
  } finally { viewer.card.disconnectedCallback(); }
  const { card, hass } = await historyCard({ ws: async payload => {
    if (payload.type.endsWith("/history")) return historyFeed();
    throw new Error("Unexpected route " + payload.type);
  } });
  try {
    card.shadowRoot.querySelector("#monitor-tab-H").click();
    await tick();
    await card.shadowRoot.querySelector("#history-toggle").click();
    await tick();
    await card.shadowRoot.querySelector("#history-query").click();
    await tick(); await tick();
    assert.ok(card._historyResult, "admin query succeeded before the switch");
    card.hass = { ...hass, user: { id: "viewer", is_admin: false } };
    assert.equal(card._historyResult, null, "permission loss clears history state");
    assert.equal(card._historyOpen, false);
    assert.equal(card._historyExport, null);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /id="history-toggle"/);
  } finally { card.disconnectedCallback(); }
});