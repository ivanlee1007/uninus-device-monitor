"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const { beforeEach, test } = require("node:test");

const { Card, storage } = require("./card-harness.cjs").installHarness();
const { selectedIds, selectedMonitoring, selectedKey, actionServices } = require("./card-selected-fixtures.cjs");

beforeEach(() => {
  storage.clear();
  global.document.activeElement = null;
  global.lastResizeObserver = null;
});

function entity(overrides = {}) {
  return {
    entity_id: "sensor.default",
    name: "Default",
    domain: "sensor",
    platform: null,
    state: "on",
    unit_of_measurement: null,
    last_changed: "2026-09-07T01:02:03Z",
    last_updated: "2026-09-07T01:02:07Z",
    safe_attributes: {},
    projection: { safe_attribute_count: 0, attributes_omitted: false },
    availability: "available",
    disabled: false,
    area: null,
    health: { level: "healthy", reasons: [] },
    ...overrides,
  };
}

function device(overrides = {}) {
  return {
    device_id: "dev-default",
    name: "Default device",
    manufacturer: null,
    model: null,
    sw_version: null,
    hw_version: null,
    area: null,
    integration_domains: [],
    disabled: false,
    entities: [],
    health: { level: "unknown", reasons: [{ entity_id: null, code: "no_entities", rule_id: "device.no_entities" }] },
    ...overrides,
  };
}

const snapshot = {
  schema_version: 2,
  counts: { devices: 3, entities: 4, orphan_entities: 1 },
  areas: [
    { area_id: "lab", name: "Lab <North>" },
    { area_id: "office", name: "Office" },
  ],
  devices: [
    device({
      device_id: "dev-a",
      name: "Gateway <script>alert(1)</script>",
      manufacturer: "UNiNUS",
      model: "Gateway 1",
      sw_version: "3.65.8",
      hw_version: "2.2",
      integration_domains: ["mqtt", "zha"],
      area: { area_id: "lab", name: "Lab <North>" },
      entities: [entity({
        entity_id: "sensor.gateway",
        name: "Gateway",
        platform: "mqtt",
        state: "21",
        unit_of_measurement: "°C",
        safe_attributes: { friendly_name: "Gateway", unit_of_measurement: "°C" },
        projection: { safe_attribute_count: 2, attributes_omitted: true },
      })],
      health: { level: "healthy", reasons: [] },
    }),
    device({
      device_id: "dev-b",
      name: "Pump",
      manufacturer: "UNiNUS",
      model: "P-1",
      area: { area_id: "office", name: "Office" },
      integration_domains: ["modbus"],
      entities: [entity({
        entity_id: "switch.pump",
        name: "Pump",
        domain: "switch",
        platform: "modbus",
        state: "unavailable",
        availability: "unavailable",
        health: { level: "unavailable", reasons: [{ code: "state_unavailable", rule_id: "entity.state_unavailable" }] },
      })],
      health: { level: "unavailable", reasons: [{ entity_id: "switch.pump", code: "state_unavailable", rule_id: "entity.state_unavailable" }] },
    }),
    device({
      device_id: "dev-c",
      name: "Weather",
      entities: [
        entity({ entity_id: "sensor.weather", name: "Weather", state: "unknown", availability: "unavailable", health: { level: "unknown", reasons: [{ code: "state_unknown", rule_id: "entity.state_unknown" }] } }),
        entity({ entity_id: "sensor.missing", name: "Missing", state: null, availability: "missing", health: { level: "unknown", reasons: [{ code: "state_missing", rule_id: "entity.state_missing" }] } }),
      ],
      health: { level: "unknown", reasons: [
        { entity_id: "sensor.missing", code: "state_missing", rule_id: "entity.state_missing" },
        { entity_id: "sensor.weather", code: "state_unknown", rule_id: "entity.state_unknown" },
      ] },
    }),
  ],
  orphan_entities: [entity({ entity_id: "sensor.orphan", name: "Orphan", state: null, availability: "missing", health: { level: "unknown", reasons: [{ code: "state_missing", rule_id: "entity.state_missing" }] } })],
};

const alertSnapshot = (overrides = {}) => ({ schema_version: 2, revision: 0, available: true, error: null, rules: [], alerts: [], action_mode: "registered_services", authorized_rule_ids: [], ...overrides });

async function adminCard(handler = async () => alertSnapshot()) {
  const calls = [];
  const card = new Card();
  // The alerting console (#alerting, rule editor, ack/close) moved from the
  // always-rendered shell tail into the L tab; admin fixtures start there.
  card.setConfig({ default_view: "L" });
  card.hass = { user: { id: "admin", is_admin: true }, states: {}, async callWS(payload) {
    calls.push(payload);
    if (payload.type.endsWith("/monitoring")) return selectedMonitoring();
    if (payload.type.endsWith("/action_services")) return actionServices();
    if (payload.type.endsWith("/validate_action")) return { valid: true, schema_checked: true };
    return payload.type === "uninus_device_monitor/inventory" ? snapshot : handler(payload);
  } };
  card.connectedCallback();
  await waitForAsyncWork();
  await card._loadActionServices();
  return { card, calls };
}

test("M4 rejects malformed rule snapshots using the backend configuration bounds", () => {
  const invalid = [
    { rules: [persistedRule({ extra: true })] },
    { rules: [persistedRule(), persistedRule()] },
    { rules: [persistedRule({ name: "{{ template }}" })] },
    { rules: [persistedRule({ name: "  " })] },
    { rules: [persistedRule({ name: "line\nfeed" })] },
    { rules: [persistedRule({ entity_id: `sensor.${"a".repeat(249)}` })] },
    { rules: [persistedRule({ action: { service: "persistent_notification.create", target: {}, data: { message: "{% unsafe %}" } } })] },
    { rules: [persistedRule({ action: { service: "persistent_notification.create", target: {}, data: { message: "{{ invalid }}" } } })] },
    { rules: Array.from({ length: 101 }, (_, index) => persistedRule({ id: `rule_${index}` })) },
    { rules: [persistedRule({ notify_on_recovery: "yes" })] },
    { rules: [persistedRule({ notify_on_recovery: 1 })] },
    { alerts: [{ id: "a1", rule_id: "r1", entity_id: "sensor.temp", name: "Recovered", severity: "warning", status: "resolved", opened_at: "2026-12-13T00:00:00Z", updated_at: "2026-12-13T00:00:01Z", resolved_at: "2026-12-13T00:00:02Z", value: 20, reason: "recovered", action_status: "succeeded", recovery_action_status: "bogus" }] },
  ];
  for (const fields of invalid) {
    const card = new Card();
    const original = alertSnapshot();
    card._acceptAlertSnapshot(original);
    assert.throws(() => card._acceptAlertSnapshot(alertSnapshot(fields)), /Invalid alerting snapshot/);
    assert.equal(card._alertSnapshot, original, "Invalid snapshots cannot replace authoritative state");
  }
  const card = new Card();
  assert.doesNotThrow(() => card._acceptAlertSnapshot(alertSnapshot({
    rules: [persistedRule({ entity_id: `sensor.${"a".repeat(248)}`, name: "🌱".repeat(120) })],
  })));
  // Legacy pre-B2 shapes stay readable: rules without notify_on_recovery and
  // alerts without recovery_action_status must not fail the card closed.
  const legacyRule = persistedRule();
  delete legacyRule.notify_on_recovery;
  const legacyAlert = { id: "a1", rule_id: "r1", entity_id: "sensor.temp", name: "Recovered", severity: "warning", status: "resolved", opened_at: "2026-12-13T00:00:00Z", updated_at: "2026-12-13T00:00:01Z", resolved_at: "2026-12-13T00:00:02Z", value: 20, reason: "recovered", action_status: "succeeded" };
  assert.doesNotThrow(() => card._acceptAlertSnapshot(alertSnapshot({ rules: [legacyRule], alerts: [legacyAlert] })));
});

test("M5-B2 recovery opt-in round-trips through draft, save payload and rule display", async () => {
  let persisted = alertSnapshot({ revision: 7 });
  const { card, calls } = await adminCard(async payload => {
    if (payload.rule) persisted = alertSnapshot({ revision: 8, rules: [{ ...payload.rule }] });
    return persisted;
  });
  card.shadowRoot.querySelector("#new-rule")?.click();
  enterRule(card, { id: "rec-high", name: "Recovery opt-in", entity_id: "sensor.temp", threshold: "35", duration_seconds: "0", cooldown_seconds: "0", action_opt_in: true, message: "notice", notify_on_recovery: true });
  assert.equal(card.shadowRoot.querySelector("#rule-notify_on_recovery").checked, true);
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  await waitForAsyncWork();
  const saved = calls.find(call => call.rule).rule;
  assert.equal(saved.notify_on_recovery, true);
  assert.match(card.shadowRoot.innerHTML, /已持久儲存/);
  assert.match(card.shadowRoot.innerHTML, /恢復通知：開啟/);
  card._editRule(0);
  assert.equal(card._ruleDraft.notify_on_recovery, true, "Editing reads the persisted opt-in back");
  assert.equal(card.shadowRoot.querySelector("#rule-notify_on_recovery").checked, true);
  card.disconnectedCallback();
});

test("M5-B2 recovery notification outcome renders and validates like action_status", async () => {
  const alert = { id: "a1", rule_id: "r1", entity_id: "sensor.temp", name: "Recovered", severity: "warning", status: "resolved", opened_at: "2026-12-13T00:00:00Z", updated_at: "2026-12-13T00:00:01Z", resolved_at: "2026-12-13T00:00:02Z", value: 20, reason: "recovered", action_status: "succeeded", recovery_action_status: "succeeded" };
  const { card } = await adminCard(async () => alertSnapshot({ rules: [persistedRule({ notify_on_recovery: true })], alerts: [alert] }));
  assert.match(card.shadowRoot.innerHTML, /恢復通知：開啟/);
  assert.match(card.shadowRoot.innerHTML, /恢復通知結果\s*succeeded/);
  card.disconnectedCallback();
  const guard = new Card();
  guard._acceptAlertSnapshot(alertSnapshot());
  assert.throws(
    () => guard._acceptAlertSnapshot(alertSnapshot({ alerts: [{ ...alert, recovery_action_status: "bogus" }] })),
    /Invalid alerting snapshot/
  );
  assert.doesNotThrow(() => guard._acceptAlertSnapshot(alertSnapshot({ alerts: [{ ...alert, recovery_action_status: "suppressed" }] })));
});

test("M4 admin connection reads durable alerts independently and clears on permission loss/disconnect", async () => {
  const { card, calls } = await adminCard(async () => alertSnapshot({ alerts: [{ id: "a1", rule_id: "r1", entity_id: "sensor.temp", name: "<img src=x>", severity: "warning", status: "active", opened_at: "2026-10-18T00:00:00Z", updated_at: "2026-10-18T00:00:01Z", resolved_at: null, value: 36, reason: "source_unavailable", action_status: "interrupted" }] }));
  assert.equal(calls.filter(call => call.type.endsWith("/alerting")).length, 1);
  assert.match(card.shadowRoot.innerHTML, /持久告警/);
  assert.match(card.shadowRoot.innerHTML, /&lt;img src=x&gt;/);
  assert.match(card.shadowRoot.innerHTML, /source_unavailable/);
  assert.match(card.shadowRoot.innerHTML, /interrupted/);
  assert.ok(card._snapshot, "inventory stays available");
  card.hass = { ...card._hass, user: { id: "viewer", is_admin: false } };
  assert.equal(card._alertSnapshot, null);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /&lt;img src=x&gt;/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /id="alerting"/);
  card.disconnectedCallback();
  assert.equal(card._alertTimer, null);
});

function enterRule(card, values) {
  for (const [field, value] of Object.entries(values)) {
    if (field === "entity_id") {
      const control = card.shadowRoot.querySelector("#rule-monitored_key");
      assert.ok(control, "selected identity picker is mounted");
      control.value = selectedKey(value); control.dispatch("change");
      continue;
    }
    if (field === "message" || field === "title") {
      const control = card.shadowRoot.querySelector("#rule-action-data");
      assert.ok(control, "registered action data editor is mounted");
      const data = JSON.parse(control.value || "{}"); data[field] = value;
      control.value = JSON.stringify(data); control.dispatch("input");
      continue;
    }
    const control = card.shadowRoot.querySelector(`#rule-${field}`);
    assert.ok(control, `missing rule field ${field}`);
    if (typeof value === "boolean") control.checked = value;
    else control.value = String(value);
    control.dispatch("input");
    control.dispatch("change");
  }
}

test("M4 create sends full normalized disabled rule and displays authoritative persisted response", async () => {
  let persisted = alertSnapshot({ revision: 7 });
  const { card, calls } = await adminCard(async payload => {
    if (payload.type.endsWith("/save_rule")) persisted = alertSnapshot({ revision: 8, rules: [{ ...payload.rule }] });
    return persisted;
  });
  card.shadowRoot.querySelector("#new-rule")?.click();
  assert.ok(card.shadowRoot.querySelector("#rule-form"), "create opens rule editor");
  assert.equal(card.shadowRoot.querySelector("#rule-enabled").checked, false);
  assert.equal(card.shadowRoot.querySelector("#rule-action_opt_in").checked, false);
  assert.equal(card.shadowRoot.querySelector("#rule-notify_on_recovery").checked, false);
  enterRule(card, { id: "temp-high", name: "High temperature", entity_id: "sensor.temp", threshold: "35.5", duration_seconds: "60", cooldown_seconds: "300" });
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  await waitForAsyncWork();
  assert.deepEqual(calls.find(call => call.type.endsWith("/save_rule")), {
    type: "uninus_device_monitor/save_rule", expected_revision: 7,
    rule: { monitored_key: selectedKey("sensor.temp"), id: "temp-high", name: "High temperature", entity_id: "sensor.temp", enabled: false, operator: "above", threshold: 35.5, minimum: null, maximum: null, duration_seconds: 60, cooldown_seconds: 300, severity: "warning", action: null, notify_on_recovery: false },
  });
  assert.equal(card._alertSnapshot.revision, 8);
  assert.match(card.shadowRoot.innerHTML, /High temperature/);
  assert.match(card.shadowRoot.innerHTML, /已持久儲存/);
  assert.equal(calls.filter(call => call.type.endsWith("/alerting")).length, 2, "read back after mutation");
  card.disconnectedCallback();
});

test("M4 range and below normalize numeric fields and explicit notification-only action opt-in", async () => {
  let persisted = alertSnapshot();
  const { card, calls } = await adminCard(async payload => {
    if (payload.rule) persisted = alertSnapshot({ revision: persisted.revision + 1, rules: [payload.rule] });
    return persisted;
  });
  for (const operator of ["range", "below"]) {
    card.shadowRoot.querySelector("#new-rule").click();
    enterRule(card, { id: "r1", name: "Range rule", entity_id: "sensor.temp", operator, duration_seconds: "0", cooldown_seconds: "604800", severity: "critical", enabled: true, action_opt_in: true });
    assert.match(card.shadowRoot.innerHTML, /註冊 HA 服務動作/);
    enterRule(card, { ...(operator === "range" ? { minimum: "-2.5", maximum: "0" } : { threshold: "0" }), message: "<b>Plain text</b>", title: "Title" });
    card.shadowRoot.querySelector("#rule-form").dispatch("submit");
    await waitForAsyncWork();
    const saved = calls.filter(call => call.rule).at(-1).rule;
    assert.deepEqual(saved, { monitored_key: selectedKey("sensor.temp"), id: "r1", name: "Range rule", entity_id: "sensor.temp", enabled: true, operator, threshold: operator === "range" ? null : 0, minimum: operator === "range" ? -2.5 : null, maximum: operator === "range" ? 0 : null, duration_seconds: 0, cooldown_seconds: 604800, severity: "critical", action: { service: "persistent_notification.create", target: {}, data: { message: "<b>Plain text</b>", title: "Title" } }, notify_on_recovery: false });
  }
  card.disconnectedCallback();
});

test("M4 invalid rule input is rejected locally with no write and no false success", async () => {
  const { card, calls } = await adminCard();
  const invalids = [
    { id: "Bad ID" }, { id: "r".repeat(65) }, { name: "" }, { name: "n".repeat(121) }, { name: "{{template}}" }, { entity_id: "Sensor.temp" }, { entity_id: "sensor.x".padEnd(256, "x") },
    { action_opt_in: true, message: "{{states.secret}}" }, { action_opt_in: true, message: "{% template %}" }, { action_opt_in: true, message: "{#invalid#}" },
    { threshold: "" }, { threshold: "   " }, { threshold: "Infinity" }, { threshold: "NaN" }, { duration_seconds: "-1" }, { duration_seconds: "1.5" }, { duration_seconds: "86401" }, { cooldown_seconds: "604801" }, { cooldown_seconds: "" },
    { operator: "range", minimum: "1", maximum: "1" }, { operator: "range", minimum: "2", maximum: "1" }, { operator: "range", minimum: "", maximum: "3" },
    { operator: "invalid" }, { severity: "invalid" }, { action_opt_in: true, message: "m".repeat(16385) }, { action_opt_in: true, message: "ok", title: "t".repeat(16385) },
  ];
  for (const invalid of invalids) {
    card.shadowRoot.querySelector("#new-rule").click();
    enterRule(card, { id: "r1", name: "Test", entity_id: "sensor.temp", threshold: "0", ...invalid });
    card.shadowRoot.querySelector("#rule-form").dispatch("submit");
    await waitForAsyncWork();
    assert.equal(calls.filter(call => call.rule).length, 0, JSON.stringify(invalid));
    assert.match(card.shadowRoot.innerHTML, /驗證失敗|請選擇目前監控/);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /已持久儲存/);
  }
  card.disconnectedCallback();
});

test("M4 action absent from registered service catalog cannot be submitted", async () => {
  const { card, calls } = await adminCard(async () => alertSnapshot());
  card.shadowRoot.querySelector("#new-rule").click();
  enterRule(card, { id: "r1", name: "Test", entity_id: "sensor.temp", threshold: "0", action_opt_in: true, message: "notice" });
  card._actionServices = []; // Registered service disappeared before Save.
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  await waitForAsyncWork();
  assert.equal(calls.filter(call => call.rule).length, 0);
  assert.match(card.shadowRoot.innerHTML, /驗證失敗|請選擇目前監控/);
  card.disconnectedCallback();
});

const persistedRule = (overrides = {}) => ({ id: "r1", name: "Stored rule", entity_id: "sensor.temp", monitored_key: selectedKey("sensor.temp"), enabled: false, operator: "range", threshold: null, minimum: 10, maximum: 20, duration_seconds: 60, cooldown_seconds: 300, severity: "warning", action: { service: "persistent_notification.create", target: {}, data: { message: "Stored message", title: "Stored title" } }, notify_on_recovery: false, ...overrides });

test("M4 changed rule cannot be confirmed by an equal configuration revision", async () => {
  const { card } = await adminCard(async payload => alertSnapshot({ revision: 3, rules: [payload.rule ?? persistedRule()] }));
  card._editRule(0);
  enterRule(card, { name: "Changed configuration" });
  await card._saveRule();
  assert.ok(card._ruleDraft, "failed Save retains the original draft");
  assert.doesNotMatch(card._alertNotice ?? "", /已持久儲存/);
  assert.doesNotMatch(card._alertNotice ?? "", /已持久儲存/);
  card.disconnectedCallback();
});

test("M4 unchanged save accepts equal revision only for the full canonical persisted rule", async t => {
  for (const bump of [0, 1]) {
    for (const change of [null, { name: "Wrong" }, { enabled: true }, { entity_id: "sensor.other" }, { operator: "above", threshold: 5, minimum: null, maximum: null }, { minimum: 9 }, { maximum: 21 }, { duration_seconds: 1 }, { cooldown_seconds: 1 }, { severity: "critical" }, { action: null }, { action: { service: "persistent_notification.create", target: {}, data: { message: "Wrong", title: "Stored title" } } }, { action: { service: "persistent_notification.create", target: {}, data: { message: "Stored message", title: "Wrong" } } }, { notify_on_recovery: true }, { unexpected: true }]) {
      await t.test(`${bump}:${JSON.stringify(change)}`, async () => {
        const initial = alertSnapshot({ revision: 3, rules: [persistedRule()] });
        const { card } = await adminCard(async payload => payload.rule ? alertSnapshot({ revision: 3 + bump, rules: [persistedRule(change ?? {})] }) : initial);
        card._editRule(0);
        await card._saveRule();
        if (change) {
          assert.ok(card._ruleDraft, "failed Save retains the original draft");
          assert.doesNotMatch(card._alertNotice ?? "", /已持久儲存/);
          assert.doesNotMatch(card.shadowRoot.innerHTML, /已持久儲存/);
        } else assert.match(card.shadowRoot.innerHTML, /已持久儲存/);
        card.disconnectedCallback();
      });
    }
  }
});

test("M4 edit reads persisted fields and delete requires explicit confirmation with revision", async () => {
  let persisted = alertSnapshot({ revision: 3, rules: [persistedRule()] });
  const { card, calls } = await adminCard(async payload => {
    if (payload.rule) persisted = alertSnapshot({ revision: 4, rules: [payload.rule] });
    if (payload.rule_id) persisted = alertSnapshot({ revision: 5 });
    return persisted;
  });
  card.shadowRoot.querySelectorAll("button[data-rule-edit]")[0]?.click();
  assert.ok(card.shadowRoot.querySelector("#rule-form"), "edit opens persisted rule");
  assert.equal(card.shadowRoot.querySelector("#rule-minimum").value, "10");
  assert.deepEqual(JSON.parse(card.shadowRoot.querySelector("#rule-action-data").value), { message: "Stored message", title: "Stored title" });
  enterRule(card, { maximum: "25", action_opt_in: false });
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  await waitForAsyncWork();
  assert.deepEqual(calls.find(call => call.rule), { type: "uninus_device_monitor/save_rule", expected_revision: 3, rule: persistedRule({ maximum: 25, action: null }) });
  card.shadowRoot.querySelectorAll("button[data-rule-delete]")[0].click();
  assert.equal(calls.filter(call => call.rule_id).length, 0, "delete needs confirmation");
  card.shadowRoot.querySelector("#cancel-delete").click();
  assert.equal(calls.filter(call => call.rule_id).length, 0);
  card.shadowRoot.querySelectorAll("button[data-rule-delete]")[0].click();
  card.shadowRoot.querySelector("#confirm-delete").click();
  await waitForAsyncWork();
  assert.deepEqual(calls.find(call => call.rule_id), { type: "uninus_device_monitor/delete_rule", expected_revision: 4, rule_id: "r1" });
  assert.equal(card._alertSnapshot.revision, 5);
  assert.deepEqual(card._alertSnapshot.rules, []);
  card.disconnectedCallback();
});

test("M4 conflicts never report success or expose server internals; editor revision stays frozen across polls", async () => {
  let current = alertSnapshot({ revision: 2, rules: [persistedRule()] });
  const { card, calls } = await adminCard(async payload => {
    if (payload.rule) throw { code: "conflict", message: "SECRET server internals <script>" };
    return current;
  });
  card.shadowRoot.querySelectorAll("button[data-rule-edit]")[0].click();
  enterRule(card, { name: "Unsaved draft" });
  const input = card.shadowRoot.querySelector("#rule-name");
  input.focus(); input.setSelectionRange(2, 5);
  current = alertSnapshot({ revision: 3, rules: [persistedRule({ name: "Other administrator" })] });
  await card._loadAlerting();
  assert.equal(card.shadowRoot.querySelector("#rule-name").value, "Unsaved draft");
  assert.equal(document.activeElement.id, "rule-name");
  assert.equal(document.activeElement.selectionStart, 2);
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  await waitForAsyncWork();
  assert.equal(calls.find(call => call.rule).expected_revision, 2);
  assert.match(card.shadowRoot.innerHTML, /版本衝突/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /已持久儲存|SECRET/);
  assert.ok(card._ruleDraft, "failed Save retains the original draft");
  assert.doesNotMatch(card._alertNotice ?? "", /已持久儲存/);
  assert.ok(card._snapshot, "inventory survives failed write");
  card.disconnectedCallback();
});

test("M4 user changes and disconnect erase drafts, pending writes and late administrative responses", async () => {
  let resolveWrite;
  const { card } = await adminCard(payload => payload.rule ? new Promise(resolve => { resolveWrite = resolve; }) : Promise.resolve(alertSnapshot({ rules: [persistedRule()] })));
  card.shadowRoot.querySelectorAll("button[data-rule-edit]")[0].click();
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  assert.equal(card._alertWriting, true);
  await waitForAsyncWork();
  assert.equal(typeof resolveWrite, "function", "mutation entered after action validation");
  card.hass = { ...card._hass, user: { id: "other-admin", is_admin: true } };
  assert.equal(card._ruleDraft, null, "user change clears old editor");
  assert.equal(card._alertWriting, false, "new user cannot inherit pending state");
  await waitForAsyncWork();
  resolveWrite(alertSnapshot({ revision: 99, rules: [persistedRule({ name: "Previous-user-secret" })] }));
  await waitForAsyncWork();
  assert.doesNotMatch(card.shadowRoot.innerHTML, /Previous-user-secret|已持久儲存/);
  card.shadowRoot.querySelectorAll("button[data-rule-edit]")[0].click();
  card.disconnectedCallback();
  assert.equal(card._ruleDraft, null);
  assert.equal(card._alertSnapshot, null);
  assert.equal(card._alertTimer, null);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /Stored rule|Stored message|id="alerting"/);
});

test("M4 unavailable, malformed and rejected reads clear administrative data without breaking inventory", async () => {
  let current = alertSnapshot({ rules: [persistedRule()] });
  const { card } = await adminCard(async () => { if (current instanceof Error) throw current; return current; });
  for (const invalid of [alertSnapshot({ available: false, error: "SECRET" }), alertSnapshot({ rules: [{}] }), alertSnapshot({ alerts: [{ status: "bogus" }] }), alertSnapshot({ rules: [persistedRule({ action: { service: "switch.turn_on", target: null, data: {} } })] }), alertSnapshot({ rules: [persistedRule({ name: "x".repeat(121) })] }), new Error("SECRET")]) {
    current = alertSnapshot({ rules: [persistedRule()] });
    await card._loadAlerting();
    card.shadowRoot.querySelectorAll("button[data-rule-edit]")[0].click();
    current = invalid;
    await card._loadAlerting();
    assert.equal(card._alertSnapshot, null, "invalid snapshot must not look healthy");
    assert.equal(card._ruleDraft, null, "read failure clears administrative editor");
    assert.equal(card._editingRuleId, null, "read failure clears stored rule identity");
    assert.equal(card._ruleRevision, null, "read failure clears editor revision");
    assert.match(card.shadowRoot.innerHTML, /告警資料無法使用/);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /SECRET|Stored rule|Stored message|已持久儲存/);
    assert.equal(card._snapshot.devices.length, 3);
  }
  card.disconnectedCallback();
});

test("M4 stale reads cannot overwrite a completed write; duplicate submit is suppressed", async () => {
  let readCount = 0; let resolveOldRead; let resolveWrite;
  let persisted = alertSnapshot({ revision: 9, rules: [persistedRule()] });
  const { card, calls } = await adminCard(payload => {
    if (payload.rule) return new Promise(resolve => { resolveWrite = () => { persisted = alertSnapshot({ revision: 10, rules: [payload.rule] }); resolve(persisted); }; });
    if (++readCount === 2) return new Promise(resolve => { resolveOldRead = resolve; });
    return Promise.resolve(persisted);
  });
  card.shadowRoot.querySelectorAll("button[data-rule-edit]")[0].click();
  enterRule(card, { name: "New durable name" });
  const oldRead = card._loadAlerting();
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  await card._loadAlerting();
  assert.equal(calls.filter(call => call.rule).length, 1);
  assert.equal(readCount, 2, "no poll during a write");
  resolveWrite(); await waitForAsyncWork();
  resolveOldRead(alertSnapshot({ revision: 9, rules: [persistedRule({ name: "Stale name" })] }));
  await oldRead;
  assert.equal(card._alertSnapshot.revision, 10);
  assert.equal(card._alertSnapshot.rules[0].name, "New durable name");
  persisted = alertSnapshot({ revision: 8, rules: [persistedRule({ name: "Even older" })] });
  await card._loadAlerting();
  assert.equal(card._alertSnapshot.revision, 10, "even a later requested read cannot regress durable revision");
  card.disconnectedCallback();
});

test("M4 rejected or non-persisted mutations never show success or retry the write", async () => {
  for (const reply of [new Error("SECRET"), { code: "unauthorized", message: "SECRET" }, alertSnapshot({ available: false, error: "SECRET" }), alertSnapshot({ revision: 1, rules: [persistedRule()] }), alertSnapshot({ revision: 2 }), { schema_version: 999 }]) {
    const { card, calls } = await adminCard(async payload => {
      if (!payload.rule) return alertSnapshot({ revision: 1, rules: [persistedRule()] });
      if (reply instanceof Error || reply.code) throw reply;
      return reply;
    });
    card.shadowRoot.querySelectorAll("button[data-rule-edit]")[0].click();
    enterRule(card, { name: "Changed" });
    card.shadowRoot.querySelector("#rule-form").dispatch("submit");
    await waitForAsyncWork();
    if (reply.code === "unauthorized") { assert.equal(card._ruleDraft, null); assert.equal(card._alertSnapshot, null); }
    else assert.ok(card._ruleDraft, "failed Save retains the original draft");
    assert.doesNotMatch(card._alertNotice ?? "", /已持久儲存/);
    assert.equal(card._alertWriting, false);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /已持久儲存|SECRET/);
    assert.match(card.shadowRoot.innerHTML, /儲存失敗|權限不足/);
    assert.equal(calls.filter(call => call.rule).length, 1);
    card.disconnectedCallback();
  }
});

test("M4 backend validation errors are explicit and contain no raw diagnostic text", async () => {
  const { card } = await adminCard(async payload => {
    if (payload.rule) throw { code: "validation_error", message: "SECRET raw validator details" };
    return alertSnapshot({ rules: [persistedRule()] });
  });
  card.shadowRoot.querySelectorAll("button[data-rule-edit]")[0].click();
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  await waitForAsyncWork();
  assert.match(card.shadowRoot.innerHTML, /伺服器驗證失敗/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /SECRET|已持久儲存/);
  card.disconnectedCallback();
});

test("M4 polls once per 30-second completion and cancels on disconnect; nonadmins issue no alerting request", async t => {
  const realSetTimeout = global.setTimeout; const realClearTimeout = global.clearTimeout;
  const timers = new Map();
  global.setTimeout = (callback, delay, ...args) => {
    if (delay !== 30000) return realSetTimeout(callback, delay, ...args);
    const token = { unref() {} };
    timers.set(token, () => { timers.delete(token); callback(...args); });
    return token;
  };
  global.clearTimeout = token => { if (!timers.delete(token)) realClearTimeout(token); };
  t.after(() => { global.setTimeout = realSetTimeout; global.clearTimeout = realClearTimeout; });
  const { card, calls } = await adminCard();
  t.after(() => card.disconnectedCallback());
  assert.equal(timers.size, 1);
  card.connectedCallback();
  card.hass = { ...card._hass };
  assert.equal(calls.filter(call => call.type.endsWith("/alerting")).length, 1);
  const poll = timers.values().next().value;
  poll(); await waitForAsyncWork();
  assert.equal(timers.size, 1);
  assert.equal(calls.filter(call => call.type.endsWith("/alerting")).length, 2);
  card.disconnectedCallback();
  assert.equal(timers.size, 0);
  poll(); await waitForAsyncWork();
  assert.equal(calls.filter(call => call.type.endsWith("/alerting")).length, 2);
  card.hass = { ...card._hass, user: { id: "viewer", is_admin: false } };
  card.connectedCallback();
  assert.equal(timers.size, 0);
  assert.equal(calls.filter(call => call.type.endsWith("/alerting")).length, 2);
  // A different user must not inherit the old permission-filtered inventory.
  // Ordinary inventory remains functional after its fresh authorized read.
  assert.equal(card._snapshot, null);
  await waitForAsyncWork();
  assert.ok(card._snapshot);
  card.hass = { ...card._hass, user: { id: "admin", is_admin: true }, connected: false };
  assert.equal(timers.size, 0);
  card.hass = { ...card._hass, connected: true };
  await waitForAsyncWork();
  assert.equal(calls.filter(call => call.type.endsWith("/alerting")).length, 3);
  assert.equal(timers.size, 1);
});

test("M4 late read after disconnect and permission failure cannot repopulate administrative data", async () => {
  let resolveRead;
  const { card } = await adminCard(async () => new Promise(resolve => { resolveRead = resolve; }));
  card.disconnectedCallback();
  resolveRead(alertSnapshot({ rules: [persistedRule()] }));
  await waitForAsyncWork();
  assert.equal(card._alertSnapshot, null);
  assert.equal(card._alertTimer, null);
  card.connectedCallback();
  resolveRead(alertSnapshot({ rules: [persistedRule()] }));
  await waitForAsyncWork();
  assert.equal(card._alertSnapshot.rules.length, 1);
  card._hass.callWS = async () => { throw { code: "unauthorized", message: "SECRET" }; };
  await card._loadAlerting();
  assert.equal(card._alertSnapshot, null);
  assert.equal(card._ruleDraft, null);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /Stored rule|SECRET/);
  card.disconnectedCallback();
});

test("M4 durable active and resolved records show stable identity separately from inventory health", async () => {
  const active = { id: "stable-record-one", rule_id: "rule-one", entity_id: "sensor.temp", name: "Durable active", severity: "critical", status: "active", opened_at: "2026-10-18T00:00:00Z", updated_at: "2026-10-18T00:00:01Z", resolved_at: null, value: null, reason: "source_unavailable", action_status: "interrupted" };
  const resolved = { ...active, id: "stable-record-two", name: "Durable resolved", status: "resolved", resolved_at: "2026-10-18T00:02:00Z", value: 20, reason: "recovered", action_status: "suppressed" };
  const { card } = await adminCard(async () => alertSnapshot({ alerts: [active, resolved] }));
  const html = card.shadowRoot.innerHTML;
  const inventoryHtml = html.slice(html.indexOf('<main id="monitor-view"'), html.indexOf('<section id="alerting"'));
  assert.doesNotMatch(inventoryHtml, /Durable active|Durable resolved/);
  assert.match(html, /作用中持久告警/); assert.match(html, /已解除持久告警/);
  for (const text of ["stable-record-one", "stable-record-two", "rule-one", "source_unavailable", "interrupted", "suppressed", "recovered", "2026-10-18T00:02:00Z"]) assert.ok(html.includes(text), `missing durable public field ${text}`);
  card.disconnectedCallback();
});

test("M4 a mutation response older than known persisted state cannot claim success", async () => {
  let readRevision = 3;
  const { card } = await adminCard(async payload => payload.rule
    ? alertSnapshot({ revision: 4, rules: [payload.rule] })
    : alertSnapshot({ revision: readRevision, rules: [persistedRule()] }));
  card.shadowRoot.querySelectorAll("button[data-rule-edit]")[0].click();
  readRevision = 5;
  await card._loadAlerting();
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  await waitForAsyncWork();
  assert.doesNotMatch(card.shadowRoot.innerHTML, /已持久儲存/);
  assert.ok(card._ruleDraft, "failed Save retains the original draft");
  assert.doesNotMatch(card._alertNotice ?? "", /已持久儲存/);
  card.disconnectedCallback();
});

test("M4 failed writes retain bounded read-only polling without automatic mutation retries", async () => {
  const { card, calls } = await adminCard(async payload => {
    if (payload.rule) throw new Error("write failed");
    return alertSnapshot({ rules: [persistedRule()] });
  });
  card.shadowRoot.querySelectorAll("button[data-rule-edit]")[0].click();
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  await waitForAsyncWork();
  assert.notEqual(card._alertTimer, null, "failed mutation must not permanently stop connected polling");
  assert.equal(calls.filter(call => call.rule).length, 1);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /已持久儲存/);
  card.disconnectedCallback();
  assert.equal(card._alertTimer, null);
});

function waitForAsyncWork() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

function makeHass(result = snapshot) {
  const calls = [];
  return {
    states: {},
    calls,
    async callWS(payload) { calls.push(payload); return payload.type.endsWith("/monitoring") ? selectedMonitoring() : result; },
  };
}

test("validates refresh_debounce as a finite delay from 0 through 5000 milliseconds", () => {
  for (const invalid of [-1, 5001, Infinity, NaN, "150"]) {
    const card = new Card();
    assert.throws(() => card.setConfig({ refresh_debounce: invalid }), /refresh_debounce/);
  }
  for (const valid of [0, 5000]) {
    const card = new Card();
    assert.doesNotThrow(() => card.setConfig({ refresh_debounce: valid }));
    assert.equal(card._config.refresh_debounce, valid);
  }
});

test("registers the card and loads one filtered backend snapshot using default-view aliases", async () => {
  assert.ok(Card);
  assert.equal(window.customCards.length, 1);
  const card = new Card();
  card.setConfig({
    default_view: "zone",
    device_ids: ["dev-a"],
    area_ids: ["lab"],
    label_ids: ["critical"],
  });
  const hass = makeHass();
  card.hass = hass;
  assert.match(card.shadowRoot.innerHTML, /載入|Loading/i);
  await waitForAsyncWork();
  assert.deepEqual(hass.calls, [{ type: "uninus_device_monitor/monitoring" }, {
    type: "uninus_device_monitor/inventory",
    device_ids: ["dev-a"],
    area_ids: ["lab"],
    label_ids: ["critical"],
  }]);
  assert.match(card.shadowRoot.innerHTML, /aria-selected="true"[^>]*>.*區域泳道|data-view="B"[^>]*aria-selected="true"/s);
  assert.match(card.shadowRoot.innerHTML, /Lab &lt;North&gt;/);
});

test("A matrix, B zone lanes, and L alerts console share counts and textual health", async () => {
  const card = new Card();
  card.setConfig({ default_view: "matrix" });
  card.hass = makeHass();
  await waitForAsyncWork();

  const summary = /<b>1<\/b> 健康[\s\S]*<b>1<\/b> 無法使用[\s\S]*<b>1<\/b> 未知[\s\S]*<b>0<\/b> 已停用/;
  assert.match(card.shadowRoot.innerHTML, summary);
  assert.match(card.shadowRoot.innerHTML, /色彩矩陣/);
  assert.match(card.shadowRoot.innerHTML, /status-shape/);

  card.shadowRoot.querySelector('button[data-view="B"]').click();
  assert.match(card.shadowRoot.innerHTML, summary);
  assert.match(card.shadowRoot.innerHTML, /區域泳道/);
  assert.match(card.shadowRoot.innerHTML, /未分區/);

  // The old C command console is now the L alerts tab; its heading copy changed too.
  card.shadowRoot.querySelector('button[data-view="L"]').click();
  assert.match(card.shadowRoot.innerHTML, summary);
  assert.match(card.shadowRoot.innerHTML, /告警 · 即時設備健康/);
  assert.ok(card.shadowRoot.innerHTML.indexOf("Pump") < card.shadowRoot.innerHTML.indexOf("Gateway"));
});

test("device tiles are semantic buttons that open and close one accessible dialog with focus restoration", async () => {
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = makeHass();
  await waitForAsyncWork();

  const origin = card.shadowRoot.querySelector('button[data-device-id="dev-a"]');
  assert.ok(origin, "matrix device must be a button with stable device_id");
  origin.focus();
  origin.click();
  const dialog = card.shadowRoot.querySelector("#device-detail");
  assert.equal(dialog.open, true);
  assert.equal(card._selectedDeviceId, "dev-a");
  assert.match(dialog.innerHTML, /aria-labelledby="device-detail-title"/);
  assert.match(dialog.innerHTML, /Gateway &lt;script&gt;alert\(1\)&lt;\/script&gt;/);

  dialog.querySelector("#close-device-detail").click();
  assert.equal(card._selectedDeviceId, null);
  assert.equal(global.document.activeElement, origin);

  origin.click();
  const reopened = card.shadowRoot.querySelector("#device-detail");
  reopened.open = false; // Native Escape closes the dialog before dispatching close.
  reopened.dispatch("close");
  assert.equal(card._selectedDeviceId, null);
  assert.equal(global.document.activeElement, origin);
});

test("a queued native close event cannot clear an immediately reopened device detail", async () => {
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = makeHass();
  await waitForAsyncWork();

  for (const reopenedDeviceId of ["dev-a", "dev-b"]) {
    const firstOrigin = card._findDeviceButton("dev-a");
    firstOrigin.click();
    const dialog = card.shadowRoot.querySelector("#device-detail");
    dialog.deferCloseEvent = true;
    dialog.close();

    card._findDeviceButton(reopenedDeviceId).click();
    const expectedContent = dialog.innerHTML;
    dialog.flushClose();

    assert.equal(dialog.open, true);
    assert.equal(card._selectedDeviceId, reopenedDeviceId);
    assert.equal(card._renderedDialogContent, expectedContent);
    assert.ok(expectedContent.length > 0);

    dialog.deferCloseEvent = false;
    dialog.close();
  }
});

test("a deferred native close stays closed across an immediate resize or refresh rerender", async () => {
  for (const trigger of ["resize", "refresh"]) {
    const card = new Card();
    card.setConfig({ default_view: "A" });
    card.connectedCallback();
    card.hass = makeHass();
    await waitForAsyncWork();

    const origin = card._findDeviceButton("dev-a");
    origin.focus();
    origin.click();
    const oldDialog = card.shadowRoot.querySelector("#device-detail");
    oldDialog.deferCloseEvent = true;
    oldDialog.close();

    if (trigger === "resize") global.lastResizeObserver.callback([{ contentRect: { width: 420 } }]);
    else card._queueRefresh(true);

    await waitForAsyncWork();
    const replacementOrigin = card._findDeviceButton("dev-a");
    assert.equal(card.shadowRoot.querySelector("#device-detail").open, false, `${trigger} reopened the closed dialog`);
    assert.equal(card._selectedDeviceId, null, `${trigger} retained the selection`);
    assert.equal(card._originatingDeviceButton, null, `${trigger} retained the origin`);
    assert.equal(card._renderedDialogContent, null, `${trigger} retained cached detail content`);
    assert.equal(global.document.activeElement, replacementOrigin, `${trigger} did not restore focus`);

    oldDialog.flushClose();
    await waitForAsyncWork();
    assert.equal(card.shadowRoot.querySelector("#device-detail").open, false, `${trigger} delayed close reopened the dialog`);
    assert.equal(card._selectedDeviceId, null, `${trigger} delayed close restored the selection`);

    replacementOrigin.click();
    assert.equal(card.shadowRoot.querySelector("#device-detail").open, true, `${trigger} could not reopen later`);
    assert.equal(card._selectedDeviceId, "dev-a");
    card.shadowRoot.querySelector("#device-detail").close();
    card.disconnectedCallback();
  }
});

test("A/B/L device buttons keep identical selected detail open across rerenders", async () => {
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = makeHass();
  await waitForAsyncWork();

  let expected = null;
  for (const view of ["A", "B", "L"]) {
    card.shadowRoot.querySelector(`button[data-view="${view}"]`).click();
    const origin = card.shadowRoot.querySelectorAll("button[data-device-id]")
      .find((button) => button.dataset.deviceId === "dev-a");
    origin.click();
    const dialog = card.shadowRoot.querySelector("#device-detail");
    assert.equal(dialog.open, true, `${view} must open the detail`);
    assert.equal(card._selectedDeviceId, "dev-a");
    expected ??= dialog.innerHTML;
    assert.equal(dialog.innerHTML, expected, `${view} must show identical stable device context`);

    card._render();
    const replacement = card.shadowRoot.querySelector("#device-detail");
    assert.equal(replacement.open, true, `${view} rerender must preserve the open dialog`);
    assert.equal(replacement.innerHTML, expected);
  }
});

test("authoritative refresh updates an open detail and clears it when the device disappears", async () => {
  const responses = [
    snapshot,
    { ...snapshot, devices: snapshot.devices.map((item) => item.device_id === "dev-a" ? { ...item, name: "Gateway refreshed" } : item) },
    { ...snapshot, devices: snapshot.devices.filter((item) => item.device_id !== "dev-a"), counts: { devices: 2, entities: 3, orphan_entities: 1 } },
  ];
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = { states: {}, async callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); return responses.shift(); } };
  await waitForAsyncWork();
  card._findDeviceButton("dev-a").click();

  card._queueRefresh(true);
  await waitForAsyncWork();
  assert.equal(card._selectedDeviceId, "dev-a");
  assert.equal(card.shadowRoot.querySelector("#device-detail").open, true);
  assert.match(card.shadowRoot.querySelector("#device-detail").innerHTML, /Gateway refreshed/);

  card._queueRefresh(true);
  await waitForAsyncWork();
  assert.equal(card._selectedDeviceId, null);
  assert.equal(card.shadowRoot.querySelector("#device-detail").open, false);
  assert.match(card.shadowRoot.innerHTML, /role="status"[^>]*>Selected device is no longer available\./);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /Gateway refreshed/);
});

test("a successful retry clears a stale device-removal notice", async () => {
  const responses = [
    snapshot,
    { ...snapshot, devices: snapshot.devices.filter((item) => item.device_id !== "dev-a") },
    snapshot,
  ];
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = { states: {}, async callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); return responses.shift(); } };
  await waitForAsyncWork();
  card._findDeviceButton("dev-a").click();

  card._queueRefresh(true);
  await waitForAsyncWork();
  assert.match(card.shadowRoot.innerHTML, /Selected device is no longer available\./);

  card._queueRefresh(true);
  await waitForAsyncWork();
  assert.doesNotMatch(card.shadowRoot.innerHTML, /Selected device is no longer available\./);
});

test("refreshed snapshot updates an open dialog while preserving close focus and scroll", async () => {
  const responses = [
    snapshot,
    { ...snapshot, devices: snapshot.devices.map((item) => item.device_id === "dev-a" ? { ...item, name: "Fresh focused gateway" } : item) },
  ];
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = { states: {}, async callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); return responses.shift(); } };
  await waitForAsyncWork();
  card._findDeviceButton("dev-a").click();
  const originalDialog = card.shadowRoot.querySelector("#device-detail");
  originalDialog.scrollTop = 73;
  originalDialog.querySelector("#close-device-detail").focus();

  card._queueRefresh(true);
  await waitForAsyncWork();

  const refreshedDialog = card.shadowRoot.querySelector("#device-detail");
  assert.equal(refreshedDialog.open, true);
  assert.match(refreshedDialog.innerHTML, /Fresh focused gateway/);
  assert.equal(refreshedDialog.scrollTop, 73);
  assert.equal(global.document.activeElement, refreshedDialog.querySelector("#close-device-detail"));
});

test("scope change and disconnect synchronously clear selected detail without leaking its data", async () => {
  const card = new Card();
  card.setConfig({ device_ids: ["dev-a"], default_view: "A" });
  card.hass = makeHass();
  await waitForAsyncWork();
  card._findDeviceButton("dev-a").click();
  assert.equal(card.shadowRoot.querySelector("#device-detail").open, true);

  card.setConfig({ device_ids: ["dev-b"], default_view: "A" });
  assert.equal(card._selectedDeviceId, null);
  assert.equal(card.shadowRoot.querySelector("#device-detail").open, false);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /Gateway &lt;script/);
  assert.match(card.shadowRoot.innerHTML, /role="status"[^>]*>Selected device is no longer available\./);

  const disconnected = new Card();
  disconnected.setConfig({ default_view: "A" });
  disconnected.hass = makeHass();
  await waitForAsyncWork();
  disconnected._findDeviceButton("dev-a").click();
  const disconnectedDialog = disconnected.shadowRoot.querySelector("#device-detail");
  assert.match(disconnectedDialog.innerHTML, /Gateway &lt;script/);
  disconnectedDialog.deferCloseEvent = true;

  disconnected.disconnectedCallback();

  assert.equal(disconnected._selectedDeviceId, null);
  assert.equal(disconnectedDialog.open, false);
  assert.equal(disconnectedDialog.innerHTML, "");
  assert.doesNotMatch(disconnectedDialog.innerHTML, /Gateway &lt;script/);

  disconnected.connectedCallback();
  await waitForAsyncWork();
  const reconnectOrigin = disconnected._findDeviceButton("dev-a");
  reconnectOrigin.click();
  const reconnectDialog = disconnected.shadowRoot.querySelector("#device-detail");
  const reconnectClose = reconnectDialog.querySelector("#close-device-detail");
  reconnectClose.focus();
  disconnectedDialog.flushClose();
  assert.equal(disconnected._selectedDeviceId, "dev-a");
  assert.equal(reconnectDialog.open, true);
  assert.equal(global.document.activeElement, reconnectClose);

  reconnectDialog.deferCloseEvent = false;
  reconnectDialog.close();
  assert.equal(global.document.activeElement, reconnectOrigin);
});

test("schema-v2 health is authoritative and degraded participates in summary, filtering, and status sort", async () => {
  const contradictory = device({
    device_id: "dev-degraded",
    name: "A degraded",
    entities: [entity({ state: "on", availability: "available", health: { level: "healthy", reasons: [] } })],
    health: { level: "degraded", reasons: [{ entity_id: "sensor.default", code: "warning", rule_id: "entity.warning" }] },
  });
  const healthy = device({
    device_id: "dev-healthy",
    name: "Z healthy",
    entities: [entity({ entity_id: "sensor.healthy" })],
    health: { level: "healthy", reasons: [] },
  });
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = makeHass({ ...snapshot, devices: [healthy, contradictory], orphan_entities: [], counts: { devices: 2, entities: 2, orphan_entities: 0 } });
  await waitForAsyncWork();

  assert.match(card.shadowRoot.innerHTML, /<b>1<\/b> 降級/);
  assert.match(card.shadowRoot.innerHTML, /data-status="degraded"/);
  // View A sorts by name by default; pick the status-priority sort so the
  // ordering assertion still verifies status-sorted rendering, as view C did.
  const sortOrder = card.shadowRoot.querySelector("#sort-order");
  sortOrder.value = "status";
  sortOrder.dispatch("change");
  assert.ok(card.shadowRoot.innerHTML.indexOf("A degraded") < card.shadowRoot.innerHTML.indexOf("Z healthy"));
  const filter = card.shadowRoot.querySelector("#status-filter");
  filter.value = "degraded";
  filter.dispatch("change");
  assert.match(card.shadowRoot.innerHTML, /A degraded/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /Z healthy/);
});

test("malformed consumed schema-v2 fields, oversized strings, and inconsistent projections fail closed", async () => {
  const baseDevice = snapshot.devices[0];
  const baseEntity = baseDevice.entities[0];
  const malformed = [
    { ...snapshot, devices: [{ ...baseDevice, health: { level: "healthy", reasons: [{ entity_id: null, code: "x", rule_id: "y", provenance: 7 }] } }] },
    { ...snapshot, devices: [{ ...baseDevice, health: { level: "bogus", reasons: [] } }] },
    { ...snapshot, devices: [{ ...baseDevice, entities: [{ ...baseEntity, health: { level: "healthy", reasons: [null] } }] }] },
    { ...snapshot, devices: [{ ...baseDevice, entities: [{ ...baseEntity, state: "x".repeat(1025) }] }] },
    { ...snapshot, devices: [{ ...baseDevice, entities: [{ ...baseEntity, safe_attributes: { friendly_name: "x".repeat(257) }, projection: { safe_attribute_count: 1, attributes_omitted: false } }] }] },
    { ...snapshot, devices: [{ ...baseDevice, entities: [{ ...baseEntity, projection: { safe_attribute_count: 99, attributes_omitted: false } }] }] },
    { ...snapshot, devices: [{ ...baseDevice, integration_domains: [null] }] },
    { ...snapshot, devices: [{ ...baseDevice, entities: [{ ...baseEntity, unit_of_measurement: {} }] }] },
  ];
  for (const response of malformed) {
    const card = new Card();
    card.setConfig({});
    card.hass = makeHass(response);
    await waitForAsyncWork();
    assert.match(card.shadowRoot.innerHTML, /所選監控設備快照無法讀取/);
  }
});

test("safe attributes accept only the backend allowlist and never render an injected key", async () => {
  const baseDevice = snapshot.devices[0];
  const baseEntity = baseDevice.entities[0];
  const allowed = {
    friendly_name: "Gateway",
    device_class: "temperature",
    state_class: "measurement",
    unit_of_measurement: "°C",
    icon: "mdi:thermometer",
  };
  const allowedSnapshot = {
    ...snapshot,
    devices: [{
      ...baseDevice,
      entities: [{
        ...baseEntity,
        safe_attributes: allowed,
        projection: { safe_attribute_count: 5, attributes_omitted: false },
      }],
    }],
    orphan_entities: [],
  };
  const allowedCard = new Card();
  allowedCard.setConfig({ default_view: "A" });
  allowedCard.hass = makeHass(allowedSnapshot);
  await waitForAsyncWork();
  allowedCard._findDeviceButton("dev-a").click();
  const detail = allowedCard.shadowRoot.querySelector("#device-detail").innerHTML;
  for (const [key, value] of Object.entries(allowed)) {
    assert.ok(detail.includes(key));
    assert.ok(detail.includes(value));
  }

  const rejectedCard = new Card();
  rejectedCard.setConfig({});
  rejectedCard.hass = makeHass({
    ...allowedSnapshot,
    devices: [{
      ...baseDevice,
      entities: [{
        ...baseEntity,
        safe_attributes: { ...allowed, access_token: "must-not-render" },
        projection: { safe_attribute_count: 6, attributes_omitted: false },
      }],
    }],
  });
  await waitForAsyncWork();
  assert.match(rejectedCard.shadowRoot.innerHTML, /所選監控設備快照無法讀取/);
  assert.doesNotMatch(rejectedCard.shadowRoot.innerHTML, /access_token|must-not-render/);
});

test("device and entity health reasons render in deterministic key order", async () => {
  const reasonDevice = device({
    device_id: "reason-device",
    name: "Reason device",
    entities: [entity({
      health: { level: "degraded", reasons: [
        { code: "z-code", rule_id: "a-rule", provenance: "z-source" },
        { code: "a-code", rule_id: "z-rule", provenance: null },
      ] },
    })],
    health: { level: "degraded", reasons: [
      { entity_id: "sensor.z", code: "a-code", rule_id: "a-rule" },
      { entity_id: "sensor.a", code: "z-code", rule_id: "z-rule" },
    ] },
  });
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = makeHass({ ...snapshot, devices: [reasonDevice], orphan_entities: [], counts: { devices: 1, entities: 1, orphan_entities: 0 } });
  await waitForAsyncWork();
  card._findDeviceButton("reason-device").click();
  const html = card.shadowRoot.querySelector("#device-detail").innerHTML;
  const deviceReasons = html.slice(html.indexOf("Device health"), html.indexOf("Entities ("));
  assert.ok(deviceReasons.indexOf("sensor.a") < deviceReasons.indexOf("sensor.z"));
  const entityReasons = html.slice(html.indexOf("Entity health reasons"));
  assert.ok(entityReasons.indexOf("a-code") < entityReasons.indexOf("z-code"));
});

test("device detail renders complete deterministic safe schema-v2 content and escapes every backend field", async () => {
  const unsafe = '<img src=x onerror="alert(1)">';
  const detailedDevice = device({
    device_id: `dev-${unsafe}`,
    name: `Name ${unsafe}`,
    manufacturer: `Maker ${unsafe}`,
    model: null,
    hw_version: `HW ${unsafe}`,
    sw_version: null,
    area: { area_id: `area-${unsafe}`, name: `Area ${unsafe}` },
    integration_domains: [`zha-${unsafe}`, "mqtt"],
    health: { level: "degraded", reasons: [{ entity_id: `sensor.z-${unsafe}`, code: `code-${unsafe}`, rule_id: `rule-${unsafe}`, provenance: `source-${unsafe}` }] },
    entities: [
      entity({
        entity_id: `sensor.z-${unsafe}`,
        name: `Zulu ${unsafe}`,
        platform: `mqtt-${unsafe}`,
        state: `state-${unsafe}`,
        unit_of_measurement: `unit-${unsafe}`,
        last_changed: `changed-${unsafe}`,
        last_updated: `updated-${unsafe}`,
        safe_attributes: {
          friendly_name: `value-${unsafe}`,
          device_class: 0,
          state_class: false,
          unit_of_measurement: null,
          icon: `mdi:${unsafe}`,
        },
        projection: { safe_attribute_count: 5, attributes_omitted: true },
        health: { level: "degraded", reasons: [{ code: `entity-code-${unsafe}`, rule_id: `entity-rule-${unsafe}`, provenance: `entity-source-${unsafe}` }] },
      }),
      entity({ entity_id: "binary_sensor.a", name: "Alpha", domain: "binary_sensor", platform: null, state: null, unit_of_measurement: null, last_changed: null, last_updated: null, availability: "disabled", disabled: true, health: { level: "disabled", reasons: [{ code: "entity_disabled", rule_id: "entity.disabled" }] } }),
    ],
  });
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = makeHass({ ...snapshot, devices: [detailedDevice], orphan_entities: [], counts: { devices: 1, entities: 2, orphan_entities: 0 } });
  await waitForAsyncWork();
  card.shadowRoot.querySelectorAll("button[data-device-id]")[0].click();
  const html = card.shadowRoot.querySelector("#device-detail").innerHTML;

  assert.doesNotMatch(html, /<img/);
  assert.match(html, /Manufacturer[\s\S]*Maker &lt;img/);
  assert.match(html, /Model[\s\S]*Not provided/);
  assert.match(html, /Hardware[\s\S]*HW &lt;img/);
  assert.match(html, /Software[\s\S]*Not provided/);
  assert.ok(html.indexOf("mqtt") < html.indexOf("zha-&lt;img"), "integration domains must be sorted");
  assert.match(html, /degraded[\s\S]*code-&lt;img[\s\S]*rule-&lt;img[\s\S]*source-&lt;img/);
  const entitySection = html.slice(html.indexOf('<section class="entity-section">'));
  assert.ok(entitySection.indexOf("binary_sensor.a") < entitySection.indexOf("sensor.z-&lt;img"), "entities must be sorted by entity_id");
  assert.match(html, /Disabled[\s\S]*Unavailable[\s\S]*Not provided/);
  assert.match(html, /friendly_name[\s\S]*value-&lt;img/);
  const attributes = entitySection.slice(entitySection.indexOf("Safe attributes", entitySection.indexOf("sensor.z-&lt;img")));
  assert.ok(attributes.indexOf("device_class") < attributes.indexOf("friendly_name"));
  assert.ok(attributes.indexOf("friendly_name") < attributes.indexOf("icon"));
  assert.ok(attributes.indexOf("icon") < attributes.indexOf("state_class"));
  assert.ok(attributes.indexOf("state_class") < attributes.indexOf("unit_of_measurement"), "allowlisted attributes must be sorted by key");
  assert.match(attributes, /device_class[\s\S]*0[\s\S]*friendly_name[\s\S]*value-&lt;img[\s\S]*icon[\s\S]*mdi:&lt;img[\s\S]*state_class[\s\S]*false[\s\S]*unit_of_measurement[\s\S]*null/);
  assert.match(html, /attributes omitted/i);
});

test("escapes backend strings and presents empty and websocket-error states without cached-state fallback", async () => {
  const unsafeCard = new Card();
  unsafeCard.setConfig({ default_view: "A" });
  unsafeCard.hass = makeHass();
  await waitForAsyncWork();
  assert.doesNotMatch(unsafeCard.shadowRoot.innerHTML, /<script>alert/);
  assert.match(unsafeCard.shadowRoot.innerHTML, /&lt;script&gt;alert/);

  const emptyCard = new Card();
  emptyCard.setConfig({});
  emptyCard.hass = makeHass({ ...snapshot, devices: [], orphan_entities: [], counts: { devices: 0, entities: 0, orphan_entities: 0 } });
  await waitForAsyncWork();
  assert.match(emptyCard.shadowRoot.innerHTML, /沒有符合條件的設備|No matching devices/);

  const errorCard = new Card();
  errorCard.setConfig({ entity_ids: ["sensor.legacy"] });
  errorCard.hass = {
    states: {
      "sensor.legacy": { state: "unknown", attributes: { friendly_name: "Legacy <sensor>" } },
    },
    async callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); throw new Error("permission denied <unsafe>"); },
  };
  await waitForAsyncWork();
  assert.match(errorCard.shadowRoot.innerHTML, /WebSocket/);
  assert.doesNotMatch(errorCard.shadowRoot.innerHTML, /相容模式|Legacy &lt;sensor&gt;/i);
    assert.equal(errorCard._snapshot, null, "selected scope never falls back to cached states");
  assert.doesNotMatch(errorCard.shadowRoot.innerHTML, /<unsafe>/);
});

test("malformed nested inventory shapes become WebSocket errors instead of render failures", async () => {
  const malformed = [
    { ...snapshot, devices: [null] },
    { ...snapshot, devices: [{ ...snapshot.devices[0], entities: {} }] },
    { ...snapshot, devices: [{ ...snapshot.devices[0], disabled: "yes" }] },
    { ...snapshot, devices: [{ ...snapshot.devices[0], area: { area_id: 7, name: "Lab" } }] },
    { ...snapshot, orphan_entities: [null] },
    { ...snapshot, areas: [null] },
  ];
  for (const response of malformed) {
    const card = new Card();
    card.setConfig({});
    card.hass = makeHass(response);
    await waitForAsyncWork();
    assert.match(card.shadowRoot.innerHTML, /WebSocket error/);
    assert.match(card.shadowRoot.innerHTML, /所選監控設備快照無法讀取/);
  }
});

test("alerts view renders orphan entities even when no devices match", async () => {
  const card = new Card();
  // Orphan rendering without devices lives behind the L tab now; the alias
  // still exercises default_view validation.
  card.setConfig({ default_view: "alerts" });
  card.hass = makeHass({
    ...snapshot,
    devices: [],
    orphan_entities: [snapshot.orphan_entities[0]],
    counts: { devices: 0, entities: 1, orphan_entities: 1 },
  });
  await waitForAsyncWork();

  assert.match(card.shadowRoot.innerHTML, /告警 · 即時設備健康/);
  assert.match(card.shadowRoot.innerHTML, /未歸屬 Entity \(1\)/);
  assert.match(card.shadowRoot.innerHTML, /sensor\.orphan/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /沒有符合條件的設備/);
});

test("alerts view orphan rows show backend health projection, not a hardcoded unknown", async () => {
  const card = new Card();
  card.setConfig({ default_view: "alerts" });
  card.hass = makeHass({
    ...snapshot,
    devices: [],
    orphan_entities: [
      entity({
        entity_id: "sensor.orphan_bad",
        name: "Bad",
        state: null,
        availability: "unavailable",
        health: {
          level: "unavailable",
          reasons: [
            { code: "state_missing", rule_id: "entity.state_missing" },
            { code: "entity_unavailable", rule_id: "entity.unavailable" },
            { code: "third_code", rule_id: "entity.third" },
            { code: "fourth_code", rule_id: "entity.fourth" },
          ],
        },
      }),
      entity({
        entity_id: "sensor.orphan_ok",
        name: "Ok",
        state: "21",
        availability: "available",
        health: { level: "healthy", reasons: [] },
      }),
    ],
    counts: { devices: 0, entities: 2, orphan_entities: 2 },
  });
  await waitForAsyncWork();

  const html = card.shadowRoot.innerHTML;
  assert.match(html, /sensor\.orphan_bad<\/code> — 無法使用 · state_missing、entity_unavailable、third_code…/);
  assert.match(html, /sensor\.orphan_ok<\/code> — 健康/);
  assert.doesNotMatch(html, /orphan_bad<\/code> — 未知/);
});

test("an initial websocket failure without a selected device does not fabricate a removal notice", async () => {
  const card = new Card();
  card.setConfig({});
  card.hass = {
    states: {},
    async callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); throw new Error("inventory offline"); },
  };

  await waitForAsyncWork();

  assert.match(card.shadowRoot.innerHTML, /WebSocket error/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /Selected device is no longer available\./);
});

test("a websocket failure dismisses an actually selected device with the removal notice", async () => {
  let fail = false;
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = {
    states: {},
    async callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring();
      if (fail) throw new Error("inventory offline");
      return snapshot;
    },
  };
  await waitForAsyncWork();
  card._findDeviceButton("dev-a").click();
  fail = true;

  card._queueRefresh(true);
  await waitForAsyncWork();

  assert.equal(card._selectedDeviceId, null);
  assert.equal(card.shadowRoot.querySelector("#device-detail").open, false);
  assert.match(card.shadowRoot.innerHTML, /Selected device is no longer available\./);
});

test("presents and retries a standalone websocket error without legacy fallback", async () => {
  let calls = 0;
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = {
    states: {},
    async callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring();
      calls += 1;
      if (calls === 1) throw new Error("inventory offline <unsafe>");
      return snapshot;
    },
  };
  await waitForAsyncWork();

  assert.match(card.shadowRoot.innerHTML, /WebSocket error/);
  assert.match(card.shadowRoot.innerHTML, /所選監控設備快照無法讀取/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /相容模式|legacy fallback/i);

  card.shadowRoot.querySelector("#retry-inventory").click();
  assert.match(card.shadowRoot.innerHTML, /載入設備快照/);
  await waitForAsyncWork();
  assert.equal(calls, 2);
  assert.match(card.shadowRoot.innerHTML, /Gateway &lt;script/);
});

test("setConfig quarantines a loaded snapshot whenever inventory or legacy scope changes", async () => {
  for (const field of ["device_ids", "area_ids", "label_ids", "entity_ids"]) {
    const pending = [];
    const card = new Card();
    card.setConfig({ [field]: ["old-scope"], default_view: "A" });
    card.hass = {
      states: {},
      callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); return new Promise((resolve) => pending.push({ payload, resolve })); },
    };
    await waitForAsyncWork();
    pending[0].resolve({ ...snapshot, devices: [{ ...snapshot.devices[0], name: "OLD SNAPSHOT" }] });
    await waitForAsyncWork();
    assert.match(card.shadowRoot.innerHTML, /OLD SNAPSHOT/);

    card.setConfig({ [field]: ["new-scope"], default_view: "A" });
    assert.match(card.shadowRoot.innerHTML, /載入設備快照|Loading/);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /OLD SNAPSHOT/, `${field} leaked the old scope`);
    await waitForAsyncWork();
    assert.equal(pending.length, 2);
  }
});

test("setConfig preserves a loaded snapshot when scope is unchanged", async () => {
  const pending = [];
  const card = new Card();
  card.setConfig({ device_ids: ["dev-a"], default_view: "A" });
  card.hass = {
    states: {},
    callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); return new Promise((resolve) => pending.push(resolve)); },
  };
  await waitForAsyncWork();
  pending[0]({ ...snapshot, devices: [{ ...snapshot.devices[0], name: "CURRENT SNAPSHOT" }] });
  await waitForAsyncWork();

  card.setConfig({ device_ids: ["dev-a"], default_view: "B" });
  assert.match(card.shadowRoot.innerHTML, /CURRENT SNAPSHOT/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /載入設備快照|Loading/);
  assert.equal(pending.length, 1, "same semantic scope needs no replacement request");
});

test("disconnect cancels a debounced refresh and reconnect schedules one replacement", async () => {
  const calls = [];
  const hass = {
    states: { version: 1 },
    async callWS(payload) {
    if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); calls.push(payload); return snapshot; },
  };
  const card = new Card();
  card.setConfig({ refresh_debounce: 20 });
  card.hass = hass;
  await waitForAsyncWork();
  assert.equal(calls.length, 1);

  card.hass = { ...hass, states: { version: 2 } };
  card.disconnectedCallback();
  await new Promise((resolve) => setTimeout(resolve, 30));
  assert.equal(calls.length, 1, "disconnect must cancel the debounce timer");

  card.connectedCallback();
  await waitForAsyncWork();
  assert.equal(calls.length, 2, "reconnect must recover the cancelled refresh");
});

test("disconnect invalidates an in-flight response and reconnect starts one non-duplicate replacement", async () => {
  const pending = [];
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = {
    states: {},
    callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring(); return new Promise((resolve) => pending.push(resolve)); },
  };
  await waitForAsyncWork();
  assert.equal(pending.length, 1);

  card.disconnectedCallback();
  await waitForAsyncWork();
  pending[0]({ ...snapshot, devices: [{ ...snapshot.devices[0], name: "STALE AFTER DISCONNECT" }] });
  await waitForAsyncWork();
  assert.doesNotMatch(card.shadowRoot.innerHTML, /STALE AFTER DISCONNECT/);

  card.connectedCallback();
  card.connectedCallback();
  await waitForAsyncWork();
  assert.equal(pending.length, 2, "repeated connect callbacks must not duplicate recovery");
  pending[1]({ ...snapshot, devices: [{ ...snapshot.devices[0], name: "FRESH AFTER RECONNECT" }] });
  await waitForAsyncWork();
  assert.match(card.shadowRoot.innerHTML, /FRESH AFTER RECONNECT/);
});

test("reconnect refreshes an invalid snapshot but does not duplicate an already active request", async () => {
  let calls = 0;
  const pending = [];
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = {
    states: {},
    callWS(payload) { if (payload.type.endsWith("/monitoring")) return selectedMonitoring();
      calls += 1;
      if (calls === 1) return Promise.reject(new Error("offline"));
      return new Promise((resolve) => pending.push(resolve));
    },
  };
  await waitForAsyncWork();
  assert.match(card.shadowRoot.innerHTML, /WebSocket error/);

  card.disconnectedCallback();
  card.connectedCallback();
  card.connectedCallback();
  await waitForAsyncWork();
  assert.equal(calls, 2);
  pending[0](snapshot);
  await waitForAsyncWork();
  assert.match(card.shadowRoot.innerHTML, /Gateway &lt;script/);
});

test("same-state hass assignment does not rebuild visible controls", async () => {
  const card = new Card();
  card.setConfig({ default_view: "A" });
  const hass = makeHass();
  card.hass = hass;
  await waitForAsyncWork();
  const search = card.shadowRoot.querySelector("#device-filter");
  search.focus();

  card.hass = { ...hass, states: hass.states };

  assert.equal(card.shadowRoot.querySelector("#device-filter"), search);
  assert.equal(search.isConnected, true);
  assert.equal(global.document.activeElement, search);
});

test("debounces HA state changes and ignores stale websocket responses", async () => {
  const pending = [];
  const hassOne = {
    states: { "sensor.gateway": { state: "old" } },
    callWS(payload) {
        if (payload.type.endsWith("/monitoring")) return selectedMonitoring();
          return new Promise((resolve) => pending.push({ payload, resolve }));
        },
  };
  const card = new Card();
  card.setConfig({ refresh_debounce: 10, default_view: "A" });
  card.hass = hassOne;
  await waitForAsyncWork();
  assert.equal(pending.length, 1);

  card.hass = { ...hassOne, states: { "sensor.gateway": { state: "new-1" } } };
  card.hass = { ...hassOne, states: { "sensor.gateway": { state: "new-2" } } };
  assert.equal(pending.length, 1, "state bursts must not start a request per hass assignment");
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(pending.length, 2);

  pending[0].resolve({ ...snapshot, devices: [{ ...snapshot.devices[0], name: "STALE DEVICE" }] });
  await waitForAsyncWork();
  assert.doesNotMatch(card.shadowRoot.innerHTML, /STALE DEVICE/);
  pending[1].resolve({ ...snapshot, devices: [{ ...snapshot.devices[0], name: "FRESH DEVICE" }] });
  await waitForAsyncWork();
  assert.match(card.shadowRoot.innerHTML, /FRESH DEVICE/);
});

test("filters and sorts the shared device set through rendered controls", async () => {
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = makeHass();
  await waitForAsyncWork();

  const search = card.shadowRoot.querySelector("#device-filter");
  search.focus();
  search.value = "pump";
  search.dispatch("input");
  assert.match(card.shadowRoot.innerHTML, /Pump/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /Gateway &lt;script/);
  assert.match(card.shadowRoot.innerHTML, /<b>1<\/b> 設備/);
  assert.equal(global.document.activeElement, card.shadowRoot.querySelector("#device-filter"));

  const clearSearch = card.shadowRoot.querySelector("#device-filter");
  clearSearch.value = "";
  clearSearch.dispatch("input");
  const sort = card.shadowRoot.querySelector("#sort-order");
  sort.value = "status";
  sort.dispatch("change");
  assert.match(card.shadowRoot.innerHTML, /<option value="status" selected>/);
  assert.ok(card.shadowRoot.innerHTML.indexOf("Pump") < card.shadowRoot.innerHTML.indexOf("Gateway &lt;script"));

  const status = card.shadowRoot.querySelector("#status-filter");
  status.value = "unknown";
  status.dispatch("change");
  assert.match(card.shadowRoot.innerHTML, /<option value="unknown" selected>/);
  assert.match(card.shadowRoot.innerHTML, /Weather/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /<strong>Pump<\/strong>/);
});

test("persists view choice and implements ARIA keyboard navigation", async () => {
  const card = new Card();
  card.setConfig({ default_view: "A", storage_key: "keyboard" });
  card.hass = makeHass();
  await waitForAsyncWork();

  const first = card.shadowRoot.querySelector('button[data-view="A"]');
  assert.equal(first.keydown("ArrowRight"), true);
  assert.match(card.shadowRoot.innerHTML, /data-view="B" aria-selected="true"/);
  assert.match(card.shadowRoot.innerHTML, /id="monitor-tab-B"[^>]*data-view="B"/);
  assert.match(card.shadowRoot.innerHTML, /<main id="monitor-view" role="tabpanel" aria-labelledby="monitor-tab-B"/);
  assert.equal(global.document.activeElement.dataset.view, "B");
  assert.equal(card.shadowRoot.querySelector('button[data-view="B"]').keydown("End"), true);
  // End now lands on the last tab (H · 歷史／匯出); the C console is retired.
  assert.match(card.shadowRoot.innerHTML, /data-view="H" aria-selected="true"/);
  assert.equal(storage.get("uninus-device-monitor:view:keyboard"), "H");

  const restored = new Card();
  restored.setConfig({ default_view: "matrix", storage_key: "keyboard" });
  assert.match(restored.shadowRoot.innerHTML, /data-view="H" aria-selected="true"/);

  const fixed = new Card();
  storage.set("uninus-device-monitor:view:fixed", "A");
  fixed.setConfig({ default_view: "command", allow_view_switch: false, storage_key: "fixed" });
  assert.equal(fixed._view, "C", "a fixed view must ignore the persisted selection");
  assert.doesNotMatch(fixed.shadowRoot.innerHTML, /role="tablist"/);
  assert.doesNotMatch(fixed.shadowRoot.innerHTML, /role="tabpanel"/);
});

test("supports every arrow, Home, End, Enter, and Space tab key path", () => {
  const card = new Card();
  card.setConfig({ default_view: "A", storage_key: "all-keys" });

  const useKey = (view, key, expected) => {
    const control = card.shadowRoot.querySelector(`button[data-view="${view}"]`);
    assert.equal(control.keydown(key), true, `${key} must be handled`);
    assert.match(card.shadowRoot.innerHTML, new RegExp(`data-view="${expected}" aria-selected="true"`));
    assert.equal(global.document.activeElement.dataset.view, expected);
  };

  // 6-tab cycle O->A->B->L->M->H keeps the old key coverage (ArrowLeft,
  // ArrowDown, ArrowUp, Home, ArrowRight, End, Enter, Space) plus both
  // wrap directions; Home lands on O and End on H.
  useKey("A", "ArrowLeft", "O");
  useKey("O", "ArrowLeft", "H");
  useKey("H", "ArrowDown", "O");
  useKey("O", "ArrowUp", "H");
  useKey("H", "Home", "O");
  useKey("O", "ArrowRight", "A");
  useKey("A", "End", "H");
  useKey("H", "Enter", "H");
  useKey("H", " ", "H");
  assert.equal(storage.get("uninus-device-monitor:view:all-keys"), "H");
});

test("input-driven search render preserves an exact mid-string selection", async () => {
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = makeHass();
  await waitForAsyncWork();

  const search = card.shadowRoot.querySelector("#device-filter");
  search.value = "gateway";
  search.focus();
  search.setSelectionRange(2, 5, "backward");
  search.dispatch("input");

  const replacement = card.shadowRoot.querySelector("#device-filter");
  assert.equal(global.document.activeElement, replacement);
  assert.deepEqual(
    [replacement.selectionStart, replacement.selectionEnd, replacement.selectionDirection],
    [2, 5, "backward"],
  );
});

test("resize rebuild preserves search selection, sort/device/dialog focus, dialog scroll, and close origin", async () => {
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.connectedCallback();
  card.hass = makeHass();
  await waitForAsyncWork();

  let search = card.shadowRoot.querySelector("#device-filter");
  search.value = "pump";
  search.focus();
  search.dispatch("input");
  search = card.shadowRoot.querySelector("#device-filter");
  search.setSelectionRange(1, 3, "backward");
  global.lastResizeObserver.callback([{ contentRect: { width: 420 } }]);
  search = card.shadowRoot.querySelector("#device-filter");
  assert.equal(global.document.activeElement, search);
  assert.deepEqual([search.selectionStart, search.selectionEnd, search.selectionDirection], [1, 3, "backward"]);

  search.value = "";
  search.dispatch("input");
  let sort = card.shadowRoot.querySelector("#sort-order");
  sort.value = "status";
  sort.dispatch("change");
  sort = card.shadowRoot.querySelector("#sort-order");
  global.lastResizeObserver.callback([{ contentRect: { width: 700 } }]);
  assert.equal(global.document.activeElement, card.shadowRoot.querySelector("#sort-order"));

  let deviceButton = card._findDeviceButton("dev-a");
  deviceButton.focus();
  global.lastResizeObserver.callback([{ contentRect: { width: 420 } }]);
  deviceButton = card._findDeviceButton("dev-a");
  assert.equal(global.document.activeElement, deviceButton);
  deviceButton.click();
  let dialog = card.shadowRoot.querySelector("#device-detail");
  dialog.scrollTop = 91;
  dialog.querySelector("#close-device-detail").focus();
  global.lastResizeObserver.callback([{ contentRect: { width: 700 } }]);
  dialog = card.shadowRoot.querySelector("#device-detail");
  assert.equal(dialog.open, true);
  assert.equal(dialog.scrollTop, 91);
  assert.equal(global.document.activeElement, dialog.querySelector("#close-device-detail"));

  dialog.close();
  assert.equal(global.document.activeElement, card._findDeviceButton("dev-a"));
  card.disconnectedCallback();
});

test("uses card ResizeObserver and renders 50 devices within the local benchmark", async () => {
  const devices = Array.from({ length: 50 }, (_, index) => device({
    device_id: `device-${index}`,
    name: `Device ${index}`,
    area: { area_id: `area-${index % 5}`, name: `Area ${index % 5}` },
    entities: [entity({ entity_id: `sensor.device_${index}`, name: `Device ${index}` })],
    health: { level: "healthy", reasons: [] },
  }));
  const largeSnapshot = {
    schema_version: 2,
    devices,
    orphan_entities: [],
    areas: [],
    counts: { devices: 50, entities: 50, orphan_entities: 0 },
  };
  const card = new Card();
  card.setConfig({});
  card.connectedCallback();
  global.lastResizeObserver.callback([{ contentRect: { width: 420 } }]);
  await waitForAsyncWork();
  assert.match(card.shadowRoot.innerHTML, /class="shell compact"/);
  assert.match(card.shadowRoot.innerHTML, /overflow-x:hidden/);
  assert.match(card.shadowRoot.innerHTML, /minmax\(min\(220px,100%\),1fr\)/);

  const started = performance.now();
  card.hass = makeHass(largeSnapshot);
  await waitForAsyncWork();
  const elapsed = performance.now() - started;
  assert.match(card.shadowRoot.innerHTML, /<b>50<\/b> 設備/);
  assert.ok(elapsed < 500, `50-device render took ${elapsed.toFixed(1)}ms`);
  card.disconnectedCallback();
  assert.equal(global.lastResizeObserver.disconnected, true);
});

// Real Python model + real card handlers; only HA transport/storage/dispatch are
// simulated. PYTHON is an executable path, not a shell command or flags.
function pythonAlertingContract(input) {
  // Explicit selected fixture storage, validated afresh by the real pure engine.
  if (!input.document) input = { ...input, document: { schema_version: 2, revision: 0, rules: [], alerts: [], cooldowns: {}, monitoring: { confirmed: true, entities: selectedIds.map(entity_id => ({key:selectedKey(entity_id),registry_id:`fixture:${entity_id}`,entity_id,tombstoned:false})) }, action_owners: {} } };
  const { spawnSync } = require("node:child_process");
  const result = spawnSync(process.env.PYTHON || "python", [path.join(__dirname, "export_alerting_contract.py")], {
    input: JSON.stringify(input), encoding: "utf8", timeout: 15000,
    env: { ...process.env, PYTHONIOENCODING: "utf-8" },
  });
  assert.ifError(result.error);
  assert.equal(result.status, 0, `Python AlertEngine contract failed:\n${result.stderr}`);
  return JSON.parse(result.stdout);
}

test("M4 actual engine telemetry does not conflict with frozen editor configuration revision", async t => {
  let wire = pythonAlertingContract({ save: { type: "uninus_device_monitor/save_rule", expected_revision: 0, rule: persistedRule({ enabled: true, duration_seconds: 0 }) } });
  const transact = operation => { wire = pythonAlertingContract({ document: wire.document, ...operation }); return wire.snapshot; };
  const { card, calls } = await adminCard(async payload => payload.rule ? transact({ save: payload }) : transact({}));
  t.after(() => card.disconnectedCallback());
  card._editRule(0);
  const revision = card._ruleRevision;
  for (const [value, time, status] of [["30", 100, "active"], ["15", 101, "resolved"]]) {
    transact({ evaluate: { value, time } });
    await card._loadAlerting();
    assert.equal(card._alertSnapshot.revision, revision, "open/resolve/action results must not advance config revision");
    assert.equal(card._alertSnapshot.alerts[0].status, status);
    assert.equal(card._ruleRevision, revision);
  }
  await card._saveRule();
  assert.match(card.shadowRoot.innerHTML, /已持久儲存/);
  assert.equal(card._alertSnapshot.revision, revision, "unchanged save is idempotent");
  card._editRule(0);
  enterRule(card, { name: "After telemetry" });
  await card._saveRule();
  assert.match(card.shadowRoot.innerHTML, /已持久儲存/);
  assert.equal(card._alertSnapshot.revision, revision + 1);
  assert.deepEqual(calls.filter(call => call.rule).map(call => call.expected_revision), [revision, revision]);
});

test("M4 Unicode codepoint limits roundtrip through actual Python engine", async t => {
  let wire = pythonAlertingContract({});
  const { card, calls } = await adminCard(async payload => {
    wire = pythonAlertingContract({ document: wire.document, ...(payload.rule ? { save: payload } : {}) });
    return wire.snapshot;
  });
  t.after(() => card.disconnectedCallback());
  card._newRule();
  enterRule(card, { id: "unicode", name: "😀".repeat(61), entity_id: "sensor.temp", threshold: "-5", action_opt_in: true });
  enterRule(card, { message: "😀".repeat(1000), title: "😀".repeat(120) });
  await card._saveRule();
  assert.equal(calls.filter(call => call.rule).length, 1, "61 emoji must be accepted as 61 codepoints");
  assert.deepEqual(card._alertSnapshot.rules[0], wire.document.rules[0]);
  card._editRule(0);
  assert.equal(card.shadowRoot.querySelector("#rule-name").value, "😀".repeat(61));
  assert.equal(JSON.parse(card.shadowRoot.querySelector("#rule-action-data").value).message, "😀".repeat(1000));
  assert.equal(card._alertText("😀".repeat(121), 120), "😀".repeat(120));
  assert.doesNotMatch(card._ruleEditor(), /maxlength=/, "UTF-16 native maxlength must not override codepoint validation");
  const draft = { ...card._ruleDraft, name: "😀".repeat(120) };
  assert.doesNotThrow(() => card._validateRuleDraft(draft));
  draft.name += "😀";
  assert.throws(() => card._validateRuleDraft(draft));
  draft.name = "Unicode action";
  draft.data_json = JSON.stringify({ message: "😀".repeat(1000), title: "😀".repeat(120) });
  assert.doesNotThrow(() => card._validateRuleDraft(draft), "registered JSON actions preserve Unicode values");
  draft.data_json = JSON.stringify({ message: "😀".repeat(4096) });
  assert.throws(() => card._validateRuleDraft(draft), "registered action UTF-8 payload exceeds 16KiB");
});

test("M4 actual Python AlertEngine accepts card submissions and renders persisted range alert lifecycle", async t => {
  let wire = pythonAlertingContract({});
  const dispatched = [];
  const transact = operation => {
    wire = pythonAlertingContract({ document: wire.document, ...operation });
    dispatched.push(...wire.dispatched);
    return wire.snapshot;
  };
  const { card, calls } = await adminCard(async payload => {
    if (payload.type.endsWith("/save_rule")) return transact({ save: payload });
    assert.equal(payload.type, "uninus_device_monitor/alerting");
    return transact({}); // Independent read through a newly loaded real engine.
  });
  t.after(() => card.disconnectedCallback());
  assert.deepEqual(card._alertSnapshot, wire.snapshot);
  assert.equal(wire.snapshot.available, true);
  card.shadowRoot.querySelector("#new-rule").click();
  enterRule(card, { id: "wire-range", name: "溫度 <range>", entity_id: "sensor.temp", operator: "range", minimum: "-2.5", maximum: "0", duration_seconds: "0", cooldown_seconds: "604800", severity: "critical" });
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  await waitForAsyncWork();
  assert.equal(calls.filter(call => call.rule).length, 1);
  assert.equal(calls.find(call => call.rule).expected_revision, 0);
  assert.deepEqual(wire.document.rules[0], calls.find(call => call.rule).rule);
  assert.equal(wire.document.rules[0].enabled, false);
  assert.equal(wire.document.rules[0].action, null);
  assert.match(card.shadowRoot.innerHTML, /已持久儲存/);
  transact({ evaluate: { value: "-3", time: 100 } });
  assert.deepEqual(wire.snapshot.alerts, [], "disabled saved rule cannot alert");

  card.shadowRoot.querySelectorAll("button[data-rule-edit]")[0].click();
  assert.equal(card.shadowRoot.querySelector("#rule-minimum").value, "-2.5");
  assert.equal(card.shadowRoot.querySelector("#rule-maximum").value, "0");
  enterRule(card, { enabled: true, action_opt_in: true });
  enterRule(card, { message: "溫度 <notice>", title: "Safe notification" });
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  await waitForAsyncWork();
  const enabledPayload = calls.filter(call => call.rule).at(-1);
  assert.equal(enabledPayload.expected_revision, 1);
  assert.deepEqual(wire.document.rules[0], enabledPayload.rule);
  assert.deepEqual(enabledPayload.rule.action, { service: "persistent_notification.create", target: {}, data: { message: "溫度 <notice>", title: "Safe notification" } });
  assert.equal(card._alertSnapshot.revision, 2);

  for (const value of ["-2.5", "0"]) {
    transact({ evaluate: { value, time: 101 } });
    await card._loadAlerting();
    assert.deepEqual(card._alertSnapshot.alerts, [], `inclusive range boundary ${value} is healthy`);
  }
  transact({ evaluate: { value: "-2.5001", time: 102 } });
  await card._loadAlerting();
  const active = card._alertSnapshot.alerts[0];
  assert.equal(active.status, "active");
  assert.equal(active.reason, "condition_met");
  assert.equal(active.value, -2.5001);
  assert.equal(active.action_status, "succeeded");
  assert.match(active.id, /^[a-f0-9]{32}$/);
  assert.equal(active.rule_id, enabledPayload.rule.id);
  assert.equal(active.entity_id, enabledPayload.rule.entity_id);
  assert.equal(active.severity, "critical");
  assert.equal(active.resolved_at, null);
  assert.equal(dispatched.length, 1);
  assert.deepEqual(dispatched[0], enabledPayload.rule.action);
  assert.deepEqual(wire.document.alerts[0], active);
  assert.match(card.shadowRoot.innerHTML, /溫度 &lt;range&gt;/);
  assert.ok(card.shadowRoot.innerHTML.includes(active.id));
  assert.match(card.shadowRoot.innerHTML, /condition_met|作用中持久告警/);
  const activeSnapshot = wire.snapshot;
  transact({ restart: true });
  assert.deepEqual(wire.snapshot, activeSnapshot, "restart preserves active identity and public fields");
  await card._loadAlerting();
  assert.deepEqual(card._alertSnapshot, activeSnapshot);
  assert.equal(dispatched.length, 1, "restart/readback cannot replay notification");

  transact({ evaluate: { value: "0", time: 103 } });
  await card._loadAlerting();
  const recovered = card._alertSnapshot.alerts[0];
  assert.equal(recovered.id, active.id);
  assert.equal(recovered.opened_at, active.opened_at);
  assert.equal(recovered.status, "resolved");
  assert.equal(recovered.reason, "recovered");
  assert.equal(recovered.value, 0);
  assert.equal(recovered.resolved_at, recovered.updated_at);
  assert.notEqual(recovered.resolved_at, null);
  assert.match(card.shadowRoot.innerHTML, /已解除持久告警/);
  assert.ok(card.shadowRoot.innerHTML.includes(recovered.resolved_at));
  const recoveredSnapshot = wire.snapshot;
  transact({ restart: true });
  await card._loadAlerting();
  assert.deepEqual(card._alertSnapshot, recoveredSnapshot);
  assert.deepEqual(wire.document.alerts[0], recovered);

  transact({ evaluate: { value: "0.0001", time: 104 } });
  await card._loadAlerting();
  const upperBreach = card._alertSnapshot.alerts.find(alert => alert.status === "active");
  assert.ok(upperBreach, "value strictly above the upper bound creates a new alert");
  assert.notEqual(upperBreach.id, active.id);
  assert.equal(upperBreach.action_status, "suppressed");
  assert.equal(dispatched.length, 1, "persisted cooldown suppresses a second simulated dispatch");
  assert.equal(calls.filter(call => call.rule).length, 2, "only actual form submits mutate rules");
});

// Rule-only prototype fixtures mirror the registered native wire shape. The
// actual Core roundtrip is separately exercised in test_rule_notifications_card_wire.py.
const ruleActor = "a".repeat(32), ruleIncident = "b".repeat(32);
const ruleAt = "2026-10-20T00:00:00.000001+00:00";
const rulePolicyFeed = () => ({ schema_version: 1, revision: 0, source_revision: 1,
  available: true, error: null, clock_floor: "1970-01-01T00:00:00+00:00", default_duration_seconds: 3600,
  policies: [], closures: {}, audit: [] });
function rulePolicyResult(payload, prior = rulePolicyFeed()) {
  const next = structuredClone(prior), data = payload.service_data;
  const paused = payload.service === "pause_rule_notifications";
  const operation = { request_id: data.request_id, actor_kind: "human", actor_user_id: ruleActor,
    action: paused ? "set_suppression" : "clear_suppression", target: { scope: "rule", target_id: data.rule_id },
    parameters: paused ? { duration_seconds: 3600, ttl_source: "default" } : {}, expected_revision: data.expected_revision,
    revision: data.expected_revision + 1, occurred_at: ruleAt, outcome: paused ? "set" : "cleared" };
  next.revision = operation.revision; next.clock_floor = ruleAt; next.audit.push(operation);
  next.policies = paused ? [{ policy_id: data.request_id, scope: "rule", target_id: data.rule_id,
    actor_user_id: ruleActor, created_at: ruleAt, expires_at: "2026-10-20T01:00:00.000001+00:00", request_id: data.request_id }] : [];
  return { context: { id: "synthetic-rule-context", parent_id: null, user_id: ruleActor },
    response: { operation, snapshot: next, replayed: false } };
}
async function prototypeRuleCard(options = {}) {
  const card = new Card(), calls = [];
  const source = { id: ruleIncident, rule_id: "temperature", entity_id: "sensor.temperature", name: "Temperature",
    severity: "warning", status: "active", opened_at: ruleAt, updated_at: ruleAt, resolved_at: null,
    value: 36, reason: "condition_met", action_status: "succeeded" };
  let stored = rulePolicyFeed();
  const hass = { user: { id: ruleActor, is_admin: true }, connection: { connected: true }, states: {}, async callWS(payload) {
    calls.push(payload);
    if (payload.type.endsWith("/monitoring")) return selectedMonitoring();
    if (payload.type.endsWith("/inventory")) return snapshot;
    if (payload.type.endsWith("/alerting")) return alertSnapshot({ revision: 1, rules: [persistedRule({ id: "temperature" })], alerts: [source] });
    if (payload.type.endsWith("/operations")) return { schema_version: 1, revision: 0, source_revision: 1,
      available: true, error: null, alerts: [{ ...source, condition_status: "active", acknowledgement: null }], audit: [] };
    if (payload.type.endsWith("/rule_notifications")) return options.read ? options.read() : structuredClone(stored);
    if (options.write) return options.write(payload);
    const result = rulePolicyResult(payload, stored); stored = result.response.snapshot; return result;
  } };
  // Rule controls live in the L tab alerting section; the fixture starts there.
  card.setConfig({ default_view: "L" }); card.hass = hass; card.connectedCallback(); await waitForAsyncWork();
  return { card, calls, hass };
}

test("rule prototype actual buttons use fixed four-key CAS wire and authoritative pause/cancel state", async () => {
  const { card, calls } = await prototypeRuleCard();
  try {
    await card.shadowRoot.querySelector("#rule-notifications-temperature").click();
    let writes = calls.filter(p => p.type === "call_service");
    assert.equal(writes.length, 1);
    assert.equal(writes[0].service, "pause_rule_notifications");
    assert.deepEqual(Object.keys(writes[0].service_data).sort(), ["expected_revision", "expected_source_revision", "request_id", "rule_id"]);
    assert.equal(writes[0].service_data.expected_source_revision, 1);
    assert.equal(writes[0].service_data.expected_revision, 0);
    assert.match(writes[0].service_data.request_id, /^[a-f0-9]{32}$/);
    assert.match(card.shadowRoot.innerHTML, /此規則通知暫停已到期（至 2026-10-20T01:00:00\.000001\+00:00）；請重讀確認/);
    assert.match(card.shadowRoot.innerHTML, /未來新告警的通知，已送出的通知不會撤回/);
    // The refactor rewrote this scope note into a help-tip and changed 既有→既存.
    assert.match(card.shadowRoot.innerHTML, /既存作用中告警不會重複通知/);
    await card.shadowRoot.querySelector("#rule-notifications-temperature").click();
    writes = calls.filter(p => p.type === "call_service");
    assert.equal(writes[1].service, "resume_rule_notifications");
    assert.equal(writes[1].service_data.expected_revision, 1);
    assert.notEqual(writes[0].service_data.request_id, writes[1].service_data.request_id);
    assert.equal(card._ruleNotificationsSnapshot.policies.length, 0);
    assert.match(card.shadowRoot.innerHTML, /此規則通知未暫停/);
    assert.equal(card._operationsSnapshot.alerts[0].status, "active", "pause/cancel never acknowledges or resolves");
    await card._changeRuleNotifications("other-rule");
    assert.equal(calls.filter(p => p.type === "call_service").length, 2, "no off-scope target or extra feature action");
  } finally { card.disconnectedCallback(); }
});

test("fresh zero-rule policy read preserves readiness, authority and pending guards", async () => {
  const card = new Card(), calls = [];
  const hass = { user: { id: ruleActor, is_admin: true }, connection: { connected: true }, states: {}, async callWS(payload) {
    calls.push(payload);
    if (payload.type.endsWith("/monitoring")) return selectedMonitoring();
    if (payload.type.endsWith("/inventory")) return snapshot;
    if (payload.type.endsWith("/alerting")) return alertSnapshot({ revision: 1, rules: [], alerts: [] });
    if (payload.type.endsWith("/operations")) return { schema_version: 1, revision: 0, source_revision: 1, available: true, error: null, alerts: [], audit: [] };
    if (payload.type.endsWith("/rule_notifications")) return rulePolicyFeed();
    throw new Error("Unexpected route");
  } };
  try {
    await card._loadRuleNotifications();
    card.hass = hass; await card._loadRuleNotifications();
    assert.equal(calls.length, 0, "no config or mount means no privileged reads");
    card.setConfig({}); card.connectedCallback(); await waitForAsyncWork();
    assert.equal(card._alertSnapshot.rules.length, 0);
    assert.deepEqual(card._ruleNotificationsSnapshot, rulePolicyFeed(), "empty rules must not hide a fresh feed");
    const reads = () => calls.filter(p => p.type.endsWith("/rule_notifications")).length;
    const before = reads();
    card._operationsFlight = { rule: "deleted-rule" };
    await card._loadRuleNotifications(); assert.equal(reads(), before);
    card._operationsFlight = null;
    const alert = card._alertSnapshot; card._alertSnapshot = null;
    await card._loadRuleNotifications(); assert.equal(reads(), before);
    card._alertSnapshot = alert;
    hass.user.is_admin = false; card.hass = hass; await waitForAsyncWork();
    await card._loadRuleNotifications(); assert.equal(reads(), before);
    card.disconnectedCallback(); await card._loadRuleNotifications(); assert.equal(reads(), before);
  } finally { card.disconnectedCallback(); }
});

test("rule prototype generic/unsupported reads stay feature-local and leave acknowledgement usable", async () => {
  const { card, calls } = await prototypeRuleCard({ read: () => { throw { code: "unknown_command", message: "<img onerror=private()>" }; } });
  try {
    assert.equal(card._ruleNotificationsSnapshot, null);
    assert.match(card._ruleNotificationsError, /無法使用/);
    assert.ok(card._operationsSnapshot);
    assert.ok(card._alertSnapshot);
    assert.ok(card._snapshot);
    assert.match(card.shadowRoot.innerHTML, /id="rule-notifications-temperature"[^>]*disabled/);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /private\(\)|<img/);
    const before = calls.length;
    for (let i = 0; i < 8; i++) { card.setConfig({ default_view: "L" }); card.hass = { ...card._hass }; }
    await waitForAsyncWork();
    assert.equal(calls.length, before, "no immediate generic-error retry storm");
    await card.shadowRoot.querySelector(`#ack-${ruleIncident}`).click();
    assert.equal(calls.filter(p => p.service === "acknowledge_alert").length, 1);
  } finally { card.disconnectedCallback(); }
});

test("rule prototype late policy denial and success cannot cross authority scope or demotion", async () => {
  let rejectRead, resolveRead;
  const { card, calls, hass } = await prototypeRuleCard({ read: () => new Promise((resolve, reject) => { resolveRead = resolve; rejectRead = reject; }) });
  try {
    const obsoleteReject = rejectRead;
    card.setConfig({ entity_ids: ["sensor.temperature"], default_view: "L" });
    await waitForAsyncWork();
    obsoleteReject({ code: "forbidden" }); await waitForAsyncWork();
    assert.equal(card._canOperate(), true, "old-scope denial cannot revoke current authority");
    resolveRead(rulePolicyFeed()); await waitForAsyncWork();
    assert.ok(card._ruleNotificationsSnapshot);
    const reading = card._loadRuleNotifications(), staleResolve = resolveRead;
    hass.user.is_admin = false; card.hass = hass;
    staleResolve(rulePolicyFeed()); await reading;
    assert.equal(card._ruleNotificationsSnapshot, null);
    assert.equal(card._operationsSnapshot, null);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /rule-notifications-temperature/);
    assert.equal(calls.filter(p => p.type === "call_service").length, 0);
  } finally { card.disconnectedCallback(); }
});

test("rule prototype current read denial revokes sibling writers and does not auto-retry", async () => {
  let denied = false;
  const { card, calls } = await prototypeRuleCard({ read: () => { if (denied) throw { error: { code: "forbidden" } }; return rulePolicyFeed(); } });
  try {
    denied = true; await card._loadRuleNotifications();
    assert.equal(card._ruleNotificationsSnapshot, null);
    assert.equal(card._operationsSnapshot, null);
    assert.equal(card._alertSnapshot, null);
    assert.equal(card._canOperate(), false);
    assert.equal(card._operationsTimer, null);
    assert.equal(card._alertTimer, null);
    const count = calls.filter(p => !p.type.endsWith("/inventory")).length;
    await card._loadRuleNotifications(); await card._acknowledgeAlert(ruleIncident); await card._changeRuleNotifications("temperature");
    card.setConfig({}); card.hass = { ...card._hass }; await waitForAsyncWork();
    assert.equal(calls.filter(p => !p.type.endsWith("/inventory")).length, count);
  } finally { card.disconnectedCallback(); }
});

test("rule prototype pending native promise gates pause and acknowledgement across timeout and disconnect", async () => {
  const originalSet = global.setTimeout, originalClear = global.clearTimeout;
  let settle;
  const state = await prototypeRuleCard({ write: payload => new Promise(resolve => { settle = () => resolve(rulePolicyResult(payload)); }) });
  const { card, calls } = state;
  try {
    global.setTimeout = (callback, delay) => ({ callback, delay, unref() {} });
    global.clearTimeout = () => {};
    const writing = card.shadowRoot.querySelector("#rule-notifications-temperature").click();
    const owner = card._operationsFlight;
    assert.equal(owner.timeout.delay, 10000);
    assert.equal(card._ruleNotificationsSnapshot.policies.length, 0, "no optimistic paused state");
    owner.timeout.callback();
    assert.match(card._ruleNotificationsError, /逾時/);
    await card._changeRuleNotifications("temperature"); await card._acknowledgeAlert(ruleIncident);
    assert.equal(calls.filter(p => p.type === "call_service").length, 1);
    card.disconnectedCallback();
    assert.equal(owner.timeout, null);
    assert.equal(card._operationsFlight, owner);
    global.setTimeout = originalSet; global.clearTimeout = originalClear;
    card.connectedCallback(); await waitForAsyncWork();
    await card._changeRuleNotifications("temperature"); await card._acknowledgeAlert(ruleIncident);
    assert.equal(calls.filter(p => p.type === "call_service").length, 1);
    settle(); await writing;
    assert.equal(card._operationsFlight, null);
    assert.equal(card._ruleNotificationsSnapshot, null, "obsolete success cannot repopulate after reconnect");
    await card._loadRuleNotifications();
    assert.ok(card._ruleNotificationsSnapshot, "fresh read enables new explicit intent");
  } finally { global.setTimeout = originalSet; global.clearTimeout = originalClear; card.disconnectedCallback(); }
});

test("rule prototype validates bounded exact records, calendar UTC and microsecond ordering before rendering", () => {
  const card = new Card(), payload = { service: "pause_rule_notifications", service_data: { rule_id: "temperature", expected_revision: 0, request_id: "c".repeat(32) } };
  const valid = rulePolicyResult(payload).response.snapshot;
  for (const corrupt of [
    s => { s.extra = true; }, s => { s.revision = true; }, s => { s.source_revision = -1; },
    s => { s.available = false; s.error = "storage_unavailable"; }, s => { s.clock_floor = "2026-02-30T00:00:00+00:00"; },
    s => { s.policies[0].target_id = '<img src=x>'; }, s => { s.policies[0].scope = "device"; },
    s => { s.policies[0].expires_at = "2026-10-20T00:00:00.000000+00:00"; },
    s => { s.policies[0].expires_at = "2026-10-20T01:00:00.000002+00:00"; },
    s => { s.policies.push(structuredClone(s.policies[0])); }, s => { s.audit[0].actor_user_id = "unknown"; },
    s => { s.audit[0].parameters.duration_seconds = "3600"; }, s => { s.audit[0].action = "<script>"; },
    s => { s.audit[0].target.extra = true; }, s => { s.audit[0].occurred_at = "2026-10-20T00:00:00.000002+00:00"; },
    s => { s.audit[0].expected_revision = false; }, s => { s.audit = []; },
    s => { delete s.default_duration_seconds; }, s => { s.default_duration_seconds = "3600"; },
    s => { s.default_duration_seconds = 59; }, s => { s.audit[0].parameters.ttl_source = "bogus"; },
    s => { s.audit[0].parameters.ttl_source = 5; }, s => { s.audit[0].parameters.extra = 1; },
    s => { delete s.audit[0].parameters.duration_seconds; },
  ]) {
    const input = structuredClone(valid); corrupt(input);
    assert.throws(() => card._validateRuleNotifications(input), /Invalid rule notifications snapshot/, String(corrupt));
  }
  assert.deepEqual(card._validateRuleNotifications(valid), valid);
  assert.notEqual(card._validateRuleNotifications(valid), valid);
  // A pre-B1 ledger row (duration only, no ttl_source) stays valid on read.
  const legacy = structuredClone(valid);
  delete legacy.audit[0].parameters.ttl_source;
  assert.deepEqual(card._validateRuleNotifications(legacy), legacy);
});

test("rule prototype remaining time renders from cached expiry and marks elapsed honestly", async () => {
  const { card } = await prototypeRuleCard();
  try {
    const iso = (date) => date.toISOString().replace("Z", "+00:00");
    // Single instant: two separate Date reads can straddle a millisecond
    // boundary, which makes created/expires differ in fractional seconds and
    // trips the validator's fraction-equality check (CI-only flake).
    const now = new Date();
    const created = iso(now);
    const expires = iso(new Date(now.getTime() + 3600 * 1000));
    const request = "d".repeat(32);
    const feed = { ...structuredClone(rulePolicyFeed()), revision: 1, clock_floor: created,
      policies: [{ policy_id: request, scope: "rule", target_id: "temperature", actor_user_id: ruleActor,
        created_at: created, expires_at: expires, request_id: request }],
      audit: [{ request_id: request, actor_kind: "human", actor_user_id: ruleActor, action: "set_suppression",
        target: { scope: "rule", target_id: "temperature" },
        parameters: { duration_seconds: 3600, ttl_source: "default" },
        expected_revision: 0, revision: 1, occurred_at: created, outcome: "set" }] };
    card._acceptRuleNotifications(feed);
    card._render(true);
    assert.match(card.shadowRoot.innerHTML, /此規則通知已暫停，剩餘 .+（至/);
    assert.ok(card.shadowRoot.innerHTML.includes(expires));
    // Once the cached expiry has passed, the display must not claim an active pause.
    card._ruleNotificationsSnapshot.policies[0].expires_at = iso(new Date(Date.now() - 1000));
    card._render(true);
    assert.match(card.shadowRoot.innerHTML, /暫停已到期/);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /已暫停，剩餘/);
  } finally { card.disconnectedCallback(); }
});

test("rule prototype pause duration formatter is deterministic across the TTL bounds", () => {
  const card = new Card();
  assert.equal(card._formatPauseDuration(60), "1 分");
  assert.equal(card._formatPauseDuration(90), "1 分 30 秒");
  assert.equal(card._formatPauseDuration(1800), "30 分");
  assert.equal(card._formatPauseDuration(3600), "1 小時");
  assert.equal(card._formatPauseDuration(5400), "1 小時 30 分");
  assert.equal(card._formatPauseDuration(86400), "1 天");
  assert.equal(card._formatPauseDuration(90000), "1 天 1 小時");
  assert.equal(card._formatPauseDuration(604800), "7 天");
  card.disconnectedCallback();
});

test("rule prototype recent history shows only newest five actor/time/results without extra writes", async () => {
  const { card, calls } = await prototypeRuleCard();
  try {
    for (let i = 0; i < 7; i++) await card.shadowRoot.querySelector("#rule-notifications-temperature").click();
    const current = structuredClone(card._ruleNotificationsSnapshot);
    current.audit.forEach((row, index) => { row.occurred_at = `2026-10-20T00:00:0${index}.000001+00:00`; });
    current.clock_floor = current.audit.at(-1).occurred_at;
    card._acceptRuleNotifications(current); card._render(true);
    const history = card._ruleNotificationsHistory();
    assert.equal((history.match(/<li>/g) ?? []).length, 5);
    assert.equal((history.match(new RegExp(ruleActor, "g")) ?? []).length, 5);
    assert.ok(history.indexOf(current.audit[6].occurred_at) < history.indexOf(current.audit[2].occurred_at));
    assert.ok(!history.includes(current.audit[0].occurred_at));
    assert.ok(!history.includes(current.audit[1].occurred_at));
    assert.match(history, /已暫停/); assert.match(history, /已取消/);
    assert.equal(calls.filter(p => p.type === "call_service").length, 7);
    assert.doesNotMatch(history, /export|dashboard|手動解除/);
  } finally { card.disconnectedCallback(); }
});

// M5-B4: device/incident independent scope. The card keeps its rule-only
// toggle but must accept and honestly label every ledger scope, with the
// sparse sibling linkage recorded in the audit parameters only.
const b4Policy = (scope, target, pid) => ({ policy_id: pid, scope, target_id: target,
  actor_user_id: ruleActor, created_at: ruleAt, expires_at: "2026-10-20T01:00:00.000001+00:00", request_id: pid });
const b4Valid = () => rulePolicyResult({ service: "pause_rule_notifications",
  service_data: { rule_id: "temperature", expected_revision: 0, request_id: "c".repeat(32) } }).response.snapshot;

test("rule prototype B4 validates device/incident scopes and sparse sibling linkage", () => {
  const card = new Card();
  const devId = "d".repeat(32), incId = "e".repeat(32), hexRule = "f".repeat(32);
  // Acceptance: device + incident policies coexist with the rule policy, and
  // uniqueness is scope-qualified so a hex rule id cannot collide a device id.
  const accepted = b4Valid();
  accepted.policies.push(b4Policy("device", devId, devId), b4Policy("incident", incId, incId),
    b4Policy("rule", hexRule, hexRule), b4Policy("device", hexRule, "0".repeat(32)));
  assert.deepEqual(card._validateRuleNotifications(accepted), accepted);
  // Acceptance: the sparse sibling flag rides the audit parameters only.
  const linked = b4Valid();
  linked.audit[0].parameters = { duration_seconds: 3600, include_siblings: true };
  assert.deepEqual(card._validateRuleNotifications(linked), linked);
  // Merged B1+B4: the TTL source and the sibling linkage coexist on one row.
  const linkedTtl = b4Valid();
  linkedTtl.audit[0].parameters = { duration_seconds: 3600, include_siblings: true, ttl_source: "service" };
  assert.deepEqual(card._validateRuleNotifications(linkedTtl), linkedTtl);
  // Acceptance: audit targets carry every scope with the matching id shape.
  const scoped = b4Valid();
  scoped.audit[0].target = { scope: "device", target_id: devId };
  assert.deepEqual(card._validateRuleNotifications(scoped), scoped);
  for (const corrupt of [
    s => { s.policies[0].scope = "global"; },
    s => { s.policies.push(b4Policy("device", "temperature", devId)); },
    s => { s.policies.push(b4Policy("device", devId.toUpperCase(), devId)); },
    s => { s.policies.push(b4Policy("incident", "e".repeat(31), incId)); },
    s => { s.audit[0].parameters = { duration_seconds: 3600, include_siblings: false }; },
    s => { s.audit[0].parameters = { duration_seconds: 3600, include_siblings: 1 }; },
    s => { s.audit[0].parameters = { duration_seconds: 3600, include_siblings: "true" }; },
    s => { s.audit[0].parameters = { duration_seconds: 3600, include_siblings: true, ttl_source: "bogus" }; },
    s => { s.audit[0].target = { scope: "device", target_id: "temperature" }; },
    s => { s.audit[0].target = { scope: "incident", target_id: "e".repeat(31) }; },
  ]) {
    const input = b4Valid(); corrupt(input);
    assert.throws(() => card._validateRuleNotifications(input), /Invalid rule notifications snapshot/, String(corrupt));
  }
});

test("rule prototype B4 display stays rule-scoped and labels device history honestly", async () => {
  const { card } = await prototypeRuleCard();
  try {
    await card.shadowRoot.querySelector("#rule-notifications-temperature").click();
    const feed = structuredClone(card._ruleNotificationsSnapshot);
    feed.audit[0].parameters = { duration_seconds: 3600, include_siblings: true };
    feed.revision = 2;
    feed.audit.push({ request_id: "d".repeat(32), actor_kind: "human", actor_user_id: ruleActor,
      action: "set_suppression", target: { scope: "device", target_id: "d".repeat(32) },
      parameters: { duration_seconds: 3600 }, expected_revision: 1, revision: 2,
      occurred_at: ruleAt, outcome: "set" });
    feed.policies.push(b4Policy("device", "d".repeat(32), "d".repeat(32)));
    card._acceptRuleNotifications(feed);
    card.shadowRoot.querySelector("#monitor-tab-L").click();
    card._render(true);
    assert.match(card.shadowRoot.innerHTML, /此規則通知已暫停至 2026-10-20T01:00:00\.000001\+00:00（含同設備 sibling）/);
    const history = card._ruleNotificationsHistory();
    assert.match(history, /d{32}・裝置範圍 · 暫停此規則通知/);
    assert.match(history, /temperature · 暫停此規則通知・含同設備/);
    // A rule whose id coincides with a device id is not paused by it.
    const content = card._ruleNotificationsContent({ id: "d".repeat(32) });
    assert.match(content, /未暫停/);
    assert.doesNotMatch(content, /已暫停至/);
  } finally { card.disconnectedCallback(); }
});

test("rule prototype reuses existing completion poll and retains healthy buttons during background read", async () => {
  let resolveRead, deferred = false;
  const { card, calls } = await prototypeRuleCard({ read: () => deferred ? new Promise(resolve => { resolveRead = resolve; }) : rulePolicyFeed() });
  const originalSet = global.setTimeout, originalClear = global.clearTimeout;
  try {
    const button = card.shadowRoot.querySelector("#rule-notifications-temperature");
    deferred = true;
    const reading = card._loadRuleNotifications();
    assert.equal(card.shadowRoot.querySelector("#rule-notifications-temperature"), button);
    assert.doesNotMatch(card._ruleNotificationsContent({ id: "temperature" }), /disabled/);
    await card._loadRuleNotifications();
    assert.equal(calls.filter(p => p.type.endsWith("/rule_notifications")).length, 2, "coalesce background reads");
    resolveRead(rulePolicyFeed()); await reading;
    deferred = false;
    global.setTimeout = (callback, delay) => ({ callback, delay, unref() {} }); global.clearTimeout = () => {};
    card._scheduleOperationsPoll();
    const timer = card._operationsTimer;
    assert.equal(timer.delay, 30000);
    timer.callback(); await new Promise(resolve => setImmediate(resolve));
    assert.equal(calls.filter(p => p.type.endsWith("/rule_notifications")).length, 3);
    assert.equal(card._ruleNotificationsTimer, undefined, "no extra recurring policy timer");
  } finally { global.setTimeout = originalSet; global.clearTimeout = originalClear; card.disconnectedCallback(); }
});

// M5-B3 manual close fixtures: closures + close_alert audit rows are part of
// the policy feed wire; the card must validate them exactly and fail closed.
function closePolicyFeed() {
  const next = rulePolicyFeed();
  next.revision = 1;
  next.clock_floor = ruleAt;
  next.audit.push({
    request_id: "a".repeat(32), actor_kind: "human", actor_user_id: ruleActor,
    action: "close_alert", target: { scope: "incident", target_id: ruleIncident },
    parameters: { confirm_condition_active: true, reason: "Investigated" },
    expected_revision: 0, revision: 1, occurred_at: ruleAt, outcome: "closed",
  });
  next.closures = {
    [ruleIncident]: {
      actor_user_id: ruleActor, closed_at: ruleAt,
      request_id: "a".repeat(32), reason: "Investigated",
    },
  };
  return next;
}
function closePolicyResult(payload, prior = rulePolicyFeed()) {
  const next = structuredClone(prior), data = payload.service_data;
  const operation = {
    request_id: data.request_id, actor_kind: "human", actor_user_id: ruleActor,
    action: "close_alert", target: { scope: "incident", target_id: data.alert_id },
    parameters: { confirm_condition_active: data.confirm_condition_active, reason: data.reason },
    expected_revision: data.expected_revision, revision: data.expected_revision + 1,
    occurred_at: ruleAt, outcome: "closed",
  };
  next.revision = operation.revision;
  next.clock_floor = ruleAt;
  next.audit.push(operation);
  next.closures = {
    ...(next.closures ?? {}),
    [data.alert_id]: {
      actor_user_id: ruleActor, closed_at: ruleAt,
      request_id: data.request_id, reason: data.reason,
    },
  };
  return {
    context: { id: "synthetic-close-context", parent_id: null, user_id: ruleActor },
    response: { operation, snapshot: next, replayed: false },
  };
}

test("close validator accepts exact closures and close_alert audit rows, rejects malformed ones", () => {
  const card = new Card();
  const valid = closePolicyFeed();
  assert.deepEqual(card._validateRuleNotifications(valid), valid);
  assert.notEqual(card._validateRuleNotifications(valid), valid, "validator copies, never aliases");
  assert.deepEqual(card._validateRuleNotifications(rulePolicyFeed()), rulePolicyFeed(), "empty closures remain valid");
  for (const corrupt of [
    s => { s.closures = []; },
    s => { s.closures = null; },
    s => { s.closures["G".repeat(32)] = structuredClone(s.closures[ruleIncident]); },
    s => { s.closures[ruleIncident].extra = true; },
    s => { delete s.closures[ruleIncident].reason; },
    s => { s.closures[ruleIncident].actor_user_id = "unknown"; },
    s => { s.closures[ruleIncident].request_id = "a".repeat(31); },
    s => { s.closures[ruleIncident].closed_at = "2026-02-30T00:00:00+00:00"; },
    s => { s.closures[ruleIncident].reason = ""; },
    s => { s.closures[ruleIncident].reason = "   "; },
    s => { s.closures[ruleIncident].reason = "x".repeat(241); },
    s => { s.closures[ruleIncident].reason = "bad\u200b"; },
    s => { s.closures[ruleIncident].reason = "bad\u0000"; },
    s => {
      s.closures["c".repeat(32)] = { ...structuredClone(s.closures[ruleIncident]), request_id: "a".repeat(32) };
    },
    s => { s.audit[0].action = "close_alert"; s.audit[0].parameters.confirm_condition_active = false; },
    s => { s.audit[0].parameters.confirm_condition_active = 1; },
    s => { delete s.audit[0].parameters.reason; },
    s => { s.audit[0].parameters.reason = "y".repeat(241); },
    s => { s.audit[0].parameters.extra = true; },
    s => { s.audit[0].target.scope = "rule"; },
    s => { s.audit[0].target.target_id = "not-an-incident"; },
    s => { s.audit[0].outcome = "closedd"; },
    s => { s.audit[0].action = "reopen_alert"; },
    s => { s.audit[0].actor_kind = "system"; },
  ]) {
    const input = structuredClone(valid);
    corrupt(input);
    assert.throws(() => card._validateRuleNotifications(input), /Invalid rule notifications snapshot/, String(corrupt));
  }
  // A 240-code-point reason is exactly valid; surrogate pairs count as code points.
  const wide = structuredClone(valid);
  wide.closures[ruleIncident].reason = "\u{1d49c}".repeat(240);
  wide.audit[0].parameters.reason = wide.closures[ruleIncident].reason;
  assert.deepEqual(card._validateRuleNotifications(wide), wide);
});

test("close button appears only for eligible incidents and respects policy feed readiness", async () => {
  const closed = await prototypeRuleCard({ read: () => closePolicyFeed() });
  try {
    assert.equal(closed.card.shadowRoot.querySelector(`#close-${ruleIncident}`), null,
      "a closed incident offers no close button");
    assert.match(closed.card.shadowRoot.innerHTML, /已手動結案/);
    assert.ok(closed.card.shadowRoot.innerHTML.includes("Investigated"));
    assert.doesNotMatch(closed.card._operationAlertContent({ id: ruleIncident }), /data-close-id/);
  } finally { closed.card.disconnectedCallback(); }

  const eligible = await prototypeRuleCard();
  try {
    const button = eligible.card.shadowRoot.querySelector(`#close-${ruleIncident}`);
    assert.ok(button, "active condition-met incident offers manual close");
    assert.match(eligible.card.shadowRoot.innerHTML, new RegExp(`data-close-id="${ruleIncident}"[^>]*>手動結案`));
    assert.equal(button.disabled ?? false, false, "close button is actionable");
  } finally { eligible.card.disconnectedCallback(); }

  const stale = await prototypeRuleCard({ read: () => ({ ...rulePolicyFeed(), source_revision: 0 }) });
  try {
    assert.equal(stale.card._ruleNotificationsSnapshot, null, "stale policy feed is rejected");
    assert.equal(stale.card.shadowRoot.querySelector(`#close-${ruleIncident}`), null,
      "no close button without a fresh policy feed");
  } finally { stale.card.disconnectedCallback(); }

  const unavailable = await prototypeRuleCard({ read: () => { throw { code: "unknown_command" }; } });
  try {
    assert.equal(unavailable.card.shadowRoot.querySelector(`#close-${ruleIncident}`), null,
      "no close button when the policy feed failed");
    assert.ok(unavailable.card._operationsSnapshot, "acknowledgement feature stays usable");
    await unavailable.card.shadowRoot.querySelector(`#ack-${ruleIncident}`).click();
    assert.equal(unavailable.calls.filter(p => p.service === "acknowledge_alert").length, 1);
  } finally { unavailable.card.disconnectedCallback(); }
});

test("close flow sends the exact five-key wire, confirms the durable receipt and shows closed state", async () => {
  const { card, calls } = await prototypeRuleCard({
    write: payload => (payload.service === "close_alert" ? closePolicyResult(payload) : rulePolicyResult(payload)),
  });
  try {
    await card.shadowRoot.querySelector(`#close-${ruleIncident}`).click();
    const input = card.shadowRoot.querySelector("#close-reason");
    assert.ok(input, "close opens a reason input");
    input.value = "Field verified <img src=x onerror=private()>";
    card.shadowRoot.querySelector("#confirm-close").click();
    await waitForAsyncWork();
    const writes = calls.filter(p => p.type === "call_service");
    assert.equal(writes.length, 1);
    assert.equal(writes[0].service, "close_alert");
    assert.deepEqual(
      Object.keys(writes[0].service_data).sort(),
      ["alert_id", "confirm_condition_active", "expected_revision", "reason", "request_id"],
    );
    assert.equal(writes[0].service_data.alert_id, ruleIncident);
    assert.equal(writes[0].service_data.confirm_condition_active, true);
    assert.equal(writes[0].service_data.expected_revision, 0);
    assert.equal(writes[0].service_data.reason, "Field verified <img src=x onerror=private()>");
    assert.match(writes[0].service_data.request_id, /^[a-f0-9]{32}$/);
    const closure = card._ruleNotificationsSnapshot.closures[ruleIncident];
    assert.equal(closure.actor_user_id, ruleActor);
    assert.equal(closure.reason, "Field verified <img src=x onerror=private()>");
    assert.equal(card._operationsFlight, null);
    assert.equal(card._operationsError, null);
    assert.equal(card.shadowRoot.querySelector(`#close-${ruleIncident}`), null,
      "closed incident offers no second close");
    assert.match(card.shadowRoot.innerHTML, /已手動結案/);
    // The reason is data: rendered escaped, never as live markup. Escaping does
    // not remove ordinary characters, so assert on the raw-tag form, not substrings.
    assert.doesNotMatch(card.shadowRoot.innerHTML, /<img/);
    assert.ok(card.shadowRoot.innerHTML.includes("&lt;img src=x onerror=private()&gt;"),
      "reason renders escaped, not executable");
    assert.match(card._ruleNotificationsHistory(), /手動結案/);
    assert.match(card._ruleNotificationsHistory(), /已結案/);
    assert.equal(card._operationsSnapshot.alerts[0].status, "active",
      "close never resolves or acknowledges the condition record");
  } finally { card.disconnectedCallback(); }
});

test("close flow rejects blank reasons, conflicts and unconfirmed receipts without auto-retry", async () => {
  let mode = "conflict";
  const { card, calls } = await prototypeRuleCard({
    write: payload => {
      if (payload.service !== "close_alert") return rulePolicyResult(payload);
      if (mode === "conflict") throw { error: { code: "service_validation_error", message: "Operation revision conflict", translation_domain: "uninus_device_monitor", translation_key: "operation_conflict" } };
      if (mode === "tampered") {
        const result = closePolicyResult(payload);
        result.response.operation.actor_user_id = "f".repeat(32);
        return result;
      }
      throw new Error("unexpected write");
    },
  });
  try {
    await card.shadowRoot.querySelector(`#close-${ruleIncident}`).click();
    card.shadowRoot.querySelector("#close-reason").value = "   ";
    card.shadowRoot.querySelector("#confirm-close").click();
    await waitForAsyncWork();
    assert.equal(calls.filter(p => p.type === "call_service").length, 0, "blank reason never sends");
    assert.match(card._operationsError, /原因/);
    assert.ok(card.shadowRoot.querySelector("#close-reason"), "input stays for correction");

    card.shadowRoot.querySelector("#close-reason").value = "Investigated";
    card.shadowRoot.querySelector("#confirm-close").click();
    await waitForAsyncWork();
    assert.equal(calls.filter(p => p.type === "call_service").length, 1);
    assert.match(card._operationsError, /版本衝突/);
    assert.equal(card.shadowRoot.querySelector("#close-reason"), null,
      "conflict clears the close candidate");
    assert.ok(card._ruleNotificationsSnapshot, "conflict reloads a fresh policy feed");
    assert.deepEqual(card._ruleNotificationsSnapshot.closures, {},
      "conflict leaves no optimistic closure state");

    mode = "tampered";
    await card.shadowRoot.querySelector(`#close-${ruleIncident}`).click();
    card.shadowRoot.querySelector("#close-reason").value = "Investigated";
    card.shadowRoot.querySelector("#confirm-close").click();
    await waitForAsyncWork();
    assert.equal(calls.filter(p => p.type === "call_service").length, 2);
    assert.match(card._operationsError, /未確認/);
    assert.equal(card._ruleNotificationsSnapshot, null,
      "unconfirmed receipt fails the policy feed closed");
  } finally { card.disconnectedCallback(); }
});

// Keep M5 included in the existing dependency-free Card contract gate.
require("./card.operations.test.cjs");
require("./card.history.test.cjs");
