"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const { beforeEach, test } = require("node:test");

class FakeControl {
  constructor(attributes = {}) {
    this.dataset = attributes.dataset || {};
    this.value = attributes.value || "";
    this.checked = attributes.checked === true;
    this.listeners = new Map();
    this.isConnected = true;
    this.scrollTop = 0;
    this.selectionStart = 0;
    this.selectionEnd = 0;
    this.selectionDirection = "none";
  }
  addEventListener(type, listener) { this.listeners.set(type, listener); }
  click() { this.listeners.get("click")?.({ currentTarget: this, preventDefault() {} }); }
  dispatch(type) { this.listeners.get(type)?.({ currentTarget: this, preventDefault() {} }); }
  keydown(key) {
    let prevented = false;
    this.listeners.get("keydown")?.({
      key,
      currentTarget: this,
      preventDefault() { prevented = true; },
    });
    return prevented;
  }
  focus() { global.document.activeElement = this; }
  setSelectionRange(start, end, direction = "none") {
    this.selectionStart = start;
    this.selectionEnd = end;
    this.selectionDirection = direction;
  }
}

class FakeDialog extends FakeControl {
  constructor() { super(); this.open = false; this._innerHTML = ""; this.children = []; }
  set innerHTML(value) {
    this._innerHTML = value;
    this.children.forEach((child) => { child.isConnected = false; });
    this.children = [];
    if (value.includes('id="close-device-detail"')) {
      const close = new FakeControl();
      close.id = "close-device-detail";
      this.children.push(close);
    }
  }
  get innerHTML() { return this._innerHTML; }
  querySelector(selector) {
    if (selector.startsWith("#")) return this.children.find((item) => item.id === selector.slice(1)) || null;
    return null;
  }
  showModal() { this.open = true; }
  close() {
    this.open = false;
    const dispatchClose = () => this.listeners.get("close")?.({ currentTarget: this });
    if (this.deferCloseEvent) this.deferredCloseEvent = dispatchClose;
    else dispatchClose();
  }
  flushClose() {
    const dispatchClose = this.deferredCloseEvent;
    this.deferredCloseEvent = null;
    dispatchClose?.();
  }
}

class FakeShadowRoot {
  constructor() { this._innerHTML = ""; this.controls = []; }
  set innerHTML(value) {
    this.controls.forEach((control) => { control.isConnected = false; });
    this._innerHTML = value;
    this.controls = [...value.matchAll(/<button[^>]*data-view="([ABC])"[^>]*>/g)]
      .map((match) => new FakeControl({ dataset: { view: match[1] } }));
    for (const match of value.matchAll(/<button[^>]*data-device-id="([^"]+)"[^>]*>/g)) {
      const decodedDeviceId = match[1]
        .replaceAll("&quot;", '"').replaceAll("&#039;", "'")
        .replaceAll("&lt;", "<").replaceAll("&gt;", ">").replaceAll("&amp;", "&");
      const control = new FakeControl({ dataset: { deviceId: decodedDeviceId } });
      control.id = `device-${decodedDeviceId}`;
      this.controls.push(control);
    }
    if (value.includes('id="device-detail"')) {
      const dialog = new FakeDialog();
      dialog.id = "device-detail";
      this.controls.push(dialog);
    }
    for (const id of ["device-filter", "status-filter", "sort-order", "retry-inventory"]) {
      if (value.includes(`id="${id}"`)) {
        const control = new FakeControl();
        control.id = id;
        this.controls.push(control);
      }
    }
    const decode = text => text.replaceAll("&quot;", '"').replaceAll("&#039;", "'").replaceAll("&lt;", "<").replaceAll("&gt;", ">").replaceAll("&amp;", "&");
    // Model the form controls we exercise, not an HTML renderer. Browser tests
    // below remain the authority for parsing, validity and layout behavior.
    for (const match of value.matchAll(/<(input|select|button|form|textarea)\b([^>]*\bid="([^"]+)"[^>]*)>/g)) {
      const [, tag, attrs, id] = match;
      if (this.controls.some(control => control.id === id)) continue;
      const body = ["select", "textarea"].includes(tag) ? value.slice(match.index + match[0].length).split(`</${tag}>`)[0] : "";
      const selected = body.match(/<option\b[^>]*\bvalue="([^"]*)"[^>]*\bselected(?:\s|>)/)?.[1]
        ?? body.match(/<option\b[^>]*\bvalue="([^"]*)"/)?.[1];
      const control = new FakeControl({ value: decode(attrs.match(/\bvalue="([^"]*)"/)?.[1] ?? selected ?? (tag === "textarea" ? body : "")), checked: /\schecked(?:\s|$)/.test(attrs) });
      control.id = id;
      const field = attrs.match(/data-rule-field="([^"]+)"/)?.[1];
      if (field) control.dataset.ruleField = field;
      for (const [attribute, property] of [["data-rule-edit", "ruleEdit"], ["data-rule-delete", "ruleDelete"]]) {
        const index = attrs.match(new RegExp(`${attribute}="([^"]+)"`))?.[1];
        if (index !== undefined) control.dataset[property] = index;
      }
      this.controls.push(control);
    }
  }
  get innerHTML() { return this._innerHTML; }
  querySelectorAll(selector) {
    if (selector === "[data-rule-field]") return this.controls.filter(item => item.dataset.ruleField);
    if (selector === "button[data-rule-edit]") return this.controls.filter(item => item.dataset.ruleEdit !== undefined);
    if (selector === "button[data-rule-delete]") return this.controls.filter(item => item.dataset.ruleDelete !== undefined);
    if (selector === "button[data-view]") return this.controls.filter((item) => item.dataset.view);
    if (selector === "button[data-device-id]") return this.controls.filter((item) => item.dataset.deviceId);
    return [];
  }
  querySelector(selector) {
    if (selector.startsWith("#")) {
      return this.controls.find((item) => item.id === selector.slice(1))
        || this.controls.map((item) => item.querySelector?.(selector)).find(Boolean)
        || null;
    }
    const view = selector.match(/button\[data-view="([ABC])"\]/)?.[1];
    if (view) return this.controls.find((item) => item.dataset.view === view) || null;
    const deviceId = selector.match(/button\[data-device-id="([^"]+)"\]/)?.[1];
    return deviceId ? this.controls.find((item) => item.dataset.deviceId === deviceId) || null : null;
  }
}

class FakeHTMLElement {
  attachShadow(options) {
    assert.deepEqual(options, { mode: "open" });
    this.shadowRoot = new FakeShadowRoot();
    return this.shadowRoot;
  }
}

const storage = new Map();
global.HTMLElement = FakeHTMLElement;
global.document = { activeElement: null };
global.window = {
  customCards: [],
  localStorage: {
    getItem(key) { return storage.get(key) ?? null; },
    setItem(key, value) { storage.set(key, String(value)); },
  },
};
global.customElements = {
  registry: new Map(),
  get(name) { return this.registry.get(name); },
  define(name, klass) { this.registry.set(name, klass); },
};

global.ResizeObserver = class {
  constructor(callback) { this.callback = callback; global.lastResizeObserver = this; }
  observe(target) { this.target = target; }
  disconnect() { this.disconnected = true; }
};

require(path.resolve(__dirname, "../custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js"));
const Card = customElements.get("uninus-device-monitor-card");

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

const alertSnapshot = (overrides = {}) => ({ schema_version: 1, revision: 0, available: true, error: null, rules: [], alerts: [], allowed_actions: ["persistent_notification.create"], ...overrides });

async function adminCard(handler = async () => alertSnapshot()) {
  const calls = [];
  const card = new Card();
  card.setConfig({});
  card.hass = { user: { id: "admin", is_admin: true }, states: {}, async callWS(payload) {
    calls.push(payload);
    return payload.type === "uninus_device_monitor/inventory" ? snapshot : handler(payload);
  } };
  card.connectedCallback();
  await waitForAsyncWork();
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
    { rules: [persistedRule({ action: { service: "persistent_notification.create", data: { message: "{% unsafe %}" } } })] },
    { rules: [persistedRule({ action: { service: "persistent_notification.create", data: { message: "https://example.test" } } })] },
    { rules: Array.from({ length: 101 }, (_, index) => persistedRule({ id: `rule_${index}` })) },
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
  enterRule(card, { id: "temp-high", name: "High temperature", entity_id: "sensor.temp", threshold: "35.5", duration_seconds: "60", cooldown_seconds: "300" });
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  await waitForAsyncWork();
  assert.deepEqual(calls.find(call => call.type.endsWith("/save_rule")), {
    type: "uninus_device_monitor/save_rule", expected_revision: 7,
    rule: { id: "temp-high", name: "High temperature", entity_id: "sensor.temp", enabled: false, operator: "above", threshold: 35.5, minimum: null, maximum: null, duration_seconds: 60, cooldown_seconds: 300, severity: "warning", action: null },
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
    assert.match(card.shadowRoot.innerHTML, /僅 persistent_notification.create；不控制設備/);
    enterRule(card, { ...(operator === "range" ? { minimum: "-2.5", maximum: "0" } : { threshold: "0" }), message: "<b>Plain text</b>", title: "Title" });
    card.shadowRoot.querySelector("#rule-form").dispatch("submit");
    await waitForAsyncWork();
    const saved = calls.filter(call => call.rule).at(-1).rule;
    assert.deepEqual(saved, { id: "r1", name: "Range rule", entity_id: "sensor.temp", enabled: true, operator, threshold: operator === "range" ? null : 0, minimum: operator === "range" ? -2.5 : null, maximum: operator === "range" ? 0 : null, duration_seconds: 0, cooldown_seconds: 604800, severity: "critical", action: { service: "persistent_notification.create", data: { message: "<b>Plain text</b>", title: "Title" } } });
  }
  card.disconnectedCallback();
});

test("M4 invalid rule input is rejected locally with no write and no false success", async () => {
  const { card, calls } = await adminCard();
  const invalids = [
    { id: "Bad ID" }, { id: "r".repeat(65) }, { name: "" }, { name: "n".repeat(121) }, { name: "{{template}}" }, { entity_id: "Sensor.temp" }, { entity_id: "sensor.x".padEnd(256, "x") },
    { action_opt_in: true, message: "{{states.secret}}" }, { action_opt_in: true, message: "{% template %}" }, { action_opt_in: true, message: "https://remote.invalid" }, { action_opt_in: true, message: "line\ncontrol" },
    { threshold: "" }, { threshold: "   " }, { threshold: "Infinity" }, { threshold: "NaN" }, { duration_seconds: "-1" }, { duration_seconds: "1.5" }, { duration_seconds: "86401" }, { cooldown_seconds: "604801" }, { cooldown_seconds: "" },
    { operator: "range", minimum: "1", maximum: "1" }, { operator: "range", minimum: "2", maximum: "1" }, { operator: "range", minimum: "", maximum: "3" },
    { operator: "invalid" }, { severity: "invalid" }, { action_opt_in: true, message: "" }, { action_opt_in: true, message: "m".repeat(1001) }, { action_opt_in: true, message: "ok", title: "t".repeat(121) },
  ];
  for (const invalid of invalids) {
    card.shadowRoot.querySelector("#new-rule").click();
    enterRule(card, { id: "r1", name: "Test", entity_id: "sensor.temp", threshold: "0", ...invalid });
    card.shadowRoot.querySelector("#rule-form").dispatch("submit");
    await waitForAsyncWork();
    assert.equal(calls.filter(call => call.rule).length, 0, JSON.stringify(invalid));
    assert.match(card.shadowRoot.innerHTML, /驗證失敗/);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /已持久儲存/);
  }
  card.disconnectedCallback();
});

test("M4 action denied by returned allowlist cannot be submitted", async () => {
  const { card, calls } = await adminCard(async () => alertSnapshot({ allowed_actions: [] }));
  card.shadowRoot.querySelector("#new-rule").click();
  enterRule(card, { id: "r1", name: "Test", entity_id: "sensor.temp", threshold: "0", action_opt_in: true, message: "notice" });
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  await waitForAsyncWork();
  assert.equal(calls.filter(call => call.rule).length, 0);
  assert.match(card.shadowRoot.innerHTML, /驗證失敗/);
  card.disconnectedCallback();
});

const persistedRule = (overrides = {}) => ({ id: "r1", name: "Stored rule", entity_id: "sensor.temp", enabled: false, operator: "range", threshold: null, minimum: 10, maximum: 20, duration_seconds: 60, cooldown_seconds: 300, severity: "warning", action: { service: "persistent_notification.create", data: { message: "Stored message", title: "Stored title" } }, ...overrides });

test("M4 changed rule cannot be confirmed by an equal configuration revision", async () => {
  const { card } = await adminCard(async payload => alertSnapshot({ revision: 3, rules: [payload.rule ?? persistedRule()] }));
  card._editRule(0);
  enterRule(card, { name: "Changed configuration" });
  await card._saveRule();
  assert.equal(card._alertSnapshot, null);
  assert.equal(card._alertNotice, null);
  card.disconnectedCallback();
});

test("M4 unchanged save accepts equal revision only for the full canonical persisted rule", async t => {
  for (const bump of [0, 1]) {
    for (const change of [null, { name: "Wrong" }, { enabled: true }, { entity_id: "sensor.other" }, { operator: "above", threshold: 5, minimum: null, maximum: null }, { minimum: 9 }, { maximum: 21 }, { duration_seconds: 1 }, { cooldown_seconds: 1 }, { severity: "critical" }, { action: null }, { action: { service: "persistent_notification.create", data: { message: "Wrong", title: "Stored title" } } }, { action: { service: "persistent_notification.create", data: { message: "Stored message", title: "Wrong" } } }, { unexpected: true }]) {
      await t.test(`${bump}:${JSON.stringify(change)}`, async () => {
        const initial = alertSnapshot({ revision: 3, rules: [persistedRule()] });
        const { card } = await adminCard(async payload => payload.rule ? alertSnapshot({ revision: 3 + bump, rules: [persistedRule(change ?? {})] }) : initial);
        card._editRule(0);
        await card._saveRule();
        if (change) {
          assert.equal(card._alertSnapshot, null);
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
  assert.equal(card.shadowRoot.querySelector("#rule-message").value, "Stored message");
  assert.equal(card.shadowRoot.querySelector("#rule-title").value, "Stored title");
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
  assert.equal(card._alertSnapshot, null);
  assert.ok(card._snapshot, "inventory survives failed write");
  card.disconnectedCallback();
});

test("M4 user changes and disconnect erase drafts, pending writes and late administrative responses", async () => {
  let resolveWrite;
  const { card } = await adminCard(payload => payload.rule ? new Promise(resolve => { resolveWrite = resolve; }) : Promise.resolve(alertSnapshot({ rules: [persistedRule()] })));
  card.shadowRoot.querySelectorAll("button[data-rule-edit]")[0].click();
  card.shadowRoot.querySelector("#rule-form").dispatch("submit");
  assert.equal(card._alertWriting, true);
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
  for (const invalid of [alertSnapshot({ available: false, error: "SECRET" }), alertSnapshot({ rules: [{}] }), alertSnapshot({ alerts: [{ status: "bogus" }] }), alertSnapshot({ rules: [persistedRule({ action: { service: "switch.turn_on", data: {} } })] }), alertSnapshot({ rules: [persistedRule({ name: "x".repeat(121) })] }), new Error("SECRET")]) {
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
    assert.equal(card._alertSnapshot, null);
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
  assert.equal(card._alertSnapshot, null);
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
    async callWS(payload) { calls.push(payload); return result; },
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
  assert.deepEqual(hass.calls, [{
    type: "uninus_device_monitor/inventory",
    device_ids: ["dev-a"],
    area_ids: ["lab"],
    label_ids: ["critical"],
  }]);
  assert.match(card.shadowRoot.innerHTML, /aria-selected="true"[^>]*>.*區域泳道|data-view="B"[^>]*aria-selected="true"/s);
  assert.match(card.shadowRoot.innerHTML, /Lab &lt;North&gt;/);
});

test("A matrix, B zone lanes, and C command console share counts and textual health", async () => {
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

  card.shadowRoot.querySelector('button[data-view="C"]').click();
  assert.match(card.shadowRoot.innerHTML, summary);
  assert.match(card.shadowRoot.innerHTML, /告警指揮台/);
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

test("A/B/C device buttons keep identical selected detail open across rerenders", async () => {
  const card = new Card();
  card.setConfig({ default_view: "A" });
  card.hass = makeHass();
  await waitForAsyncWork();

  let expected = null;
  for (const view of ["A", "B", "C"]) {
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
  card.setConfig({});
  card.hass = { states: {}, async callWS() { return responses.shift(); } };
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
  card.setConfig({});
  card.hass = { states: {}, async callWS() { return responses.shift(); } };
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
  card.setConfig({});
  card.hass = { states: {}, async callWS() { return responses.shift(); } };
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
  card.setConfig({ device_ids: ["dev-a"] });
  card.hass = makeHass();
  await waitForAsyncWork();
  card._findDeviceButton("dev-a").click();
  assert.equal(card.shadowRoot.querySelector("#device-detail").open, true);

  card.setConfig({ device_ids: ["dev-b"] });
  assert.equal(card._selectedDeviceId, null);
  assert.equal(card.shadowRoot.querySelector("#device-detail").open, false);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /Gateway &lt;script/);
  assert.match(card.shadowRoot.innerHTML, /role="status"[^>]*>Selected device is no longer available\./);

  const disconnected = new Card();
  disconnected.setConfig({});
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
  const reconnectOrigin = disconnected._findDeviceButton("dev-a");
  reconnectOrigin.click();
  const reconnectClose = disconnectedDialog.querySelector("#close-device-detail");
  reconnectClose.focus();
  disconnectedDialog.flushClose();
  assert.equal(disconnected._selectedDeviceId, "dev-a");
  assert.equal(disconnectedDialog.open, true);
  assert.equal(global.document.activeElement, reconnectClose);

  disconnectedDialog.deferCloseEvent = false;
  disconnectedDialog.close();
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
  card.setConfig({ default_view: "C" });
  card.hass = makeHass({ ...snapshot, devices: [healthy, contradictory], orphan_entities: [], counts: { devices: 2, entities: 2, orphan_entities: 0 } });
  await waitForAsyncWork();

  assert.match(card.shadowRoot.innerHTML, /<b>1<\/b> 降級/);
  assert.match(card.shadowRoot.innerHTML, /data-status="degraded"/);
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
    assert.match(card.shadowRoot.innerHTML, /Unsupported inventory snapshot schema/);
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
  allowedCard.setConfig({});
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
  assert.match(rejectedCard.shadowRoot.innerHTML, /Unsupported inventory snapshot schema/);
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
  card.setConfig({});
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
  card.setConfig({});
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

test("escapes backend strings and presents empty, websocket-error, and honest legacy fallback states", async () => {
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
    async callWS() { throw new Error("permission denied <unsafe>"); },
  };
  await waitForAsyncWork();
  assert.match(errorCard.shadowRoot.innerHTML, /WebSocket/);
  assert.match(errorCard.shadowRoot.innerHTML, /相容模式|fallback/i);
  assert.match(errorCard.shadowRoot.innerHTML, /Legacy &lt;sensor&gt;/);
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
    assert.match(card.shadowRoot.innerHTML, /Unsupported inventory snapshot schema/);
  }
});

test("command view renders orphan entities even when no devices match", async () => {
  const card = new Card();
  card.setConfig({ default_view: "command" });
  card.hass = makeHass({
    ...snapshot,
    devices: [],
    orphan_entities: [snapshot.orphan_entities[0]],
    counts: { devices: 0, entities: 1, orphan_entities: 1 },
  });
  await waitForAsyncWork();

  assert.match(card.shadowRoot.innerHTML, /告警指揮台/);
  assert.match(card.shadowRoot.innerHTML, /未歸屬 Entity \(1\)/);
  assert.match(card.shadowRoot.innerHTML, /sensor\.orphan/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /沒有符合條件的設備/);
});

test("an initial websocket failure without a selected device does not fabricate a removal notice", async () => {
  const card = new Card();
  card.setConfig({});
  card.hass = {
    states: {},
    async callWS() { throw new Error("inventory offline"); },
  };

  await waitForAsyncWork();

  assert.match(card.shadowRoot.innerHTML, /WebSocket error/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /Selected device is no longer available\./);
});

test("a websocket failure dismisses an actually selected device with the removal notice", async () => {
  let fail = false;
  const card = new Card();
  card.setConfig({});
  card.hass = {
    states: {},
    async callWS() {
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
  card.setConfig({});
  card.hass = {
    states: {},
    async callWS() {
      calls += 1;
      if (calls === 1) throw new Error("inventory offline <unsafe>");
      return snapshot;
    },
  };
  await waitForAsyncWork();

  assert.match(card.shadowRoot.innerHTML, /WebSocket error/);
  assert.match(card.shadowRoot.innerHTML, /inventory offline &lt;unsafe&gt;/);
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
    card.setConfig({ [field]: ["old-scope"] });
    card.hass = {
      states: {},
      callWS(payload) { return new Promise((resolve) => pending.push({ payload, resolve })); },
    };
    pending[0].resolve({ ...snapshot, devices: [{ ...snapshot.devices[0], name: "OLD SNAPSHOT" }] });
    await waitForAsyncWork();
    assert.match(card.shadowRoot.innerHTML, /OLD SNAPSHOT/);

    card.setConfig({ [field]: ["new-scope"] });
    assert.match(card.shadowRoot.innerHTML, /載入設備快照|Loading/);
    assert.doesNotMatch(card.shadowRoot.innerHTML, /OLD SNAPSHOT/, `${field} leaked the old scope`);
    assert.equal(pending.length, 2);
  }
});

test("setConfig preserves a loaded snapshot when scope is unchanged", async () => {
  const pending = [];
  const card = new Card();
  card.setConfig({ device_ids: ["dev-a"], default_view: "A" });
  card.hass = {
    states: {},
    callWS() { return new Promise((resolve) => pending.push(resolve)); },
  };
  pending[0]({ ...snapshot, devices: [{ ...snapshot.devices[0], name: "CURRENT SNAPSHOT" }] });
  await waitForAsyncWork();

  card.setConfig({ device_ids: ["dev-a"], default_view: "B" });
  assert.match(card.shadowRoot.innerHTML, /CURRENT SNAPSHOT/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /載入設備快照|Loading/);
  assert.equal(pending.length, 2);
});

test("disconnect cancels a debounced refresh and reconnect schedules one replacement", async () => {
  const calls = [];
  const hass = {
    states: { version: 1 },
    async callWS(payload) { calls.push(payload); return snapshot; },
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
  card.setConfig({});
  card.hass = {
    states: {},
    callWS() { return new Promise((resolve) => pending.push(resolve)); },
  };
  assert.equal(pending.length, 1);

  card.disconnectedCallback();
  pending[0]({ ...snapshot, devices: [{ ...snapshot.devices[0], name: "STALE AFTER DISCONNECT" }] });
  await waitForAsyncWork();
  assert.doesNotMatch(card.shadowRoot.innerHTML, /STALE AFTER DISCONNECT/);

  card.connectedCallback();
  card.connectedCallback();
  assert.equal(pending.length, 2, "repeated connect callbacks must not duplicate recovery");
  pending[1]({ ...snapshot, devices: [{ ...snapshot.devices[0], name: "FRESH AFTER RECONNECT" }] });
  await waitForAsyncWork();
  assert.match(card.shadowRoot.innerHTML, /FRESH AFTER RECONNECT/);
});

test("reconnect refreshes an invalid snapshot but does not duplicate an already active request", async () => {
  let calls = 0;
  const pending = [];
  const card = new Card();
  card.setConfig({});
  card.hass = {
    states: {},
    callWS() {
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
  assert.equal(calls, 2);
  pending[0](snapshot);
  await waitForAsyncWork();
  assert.match(card.shadowRoot.innerHTML, /Gateway &lt;script/);
});

test("same-state hass assignment does not rebuild visible controls", async () => {
  const card = new Card();
  card.setConfig({});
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
      return new Promise((resolve) => pending.push({ payload, resolve }));
    },
  };
  const card = new Card();
  card.setConfig({ refresh_debounce: 10 });
  card.hass = hassOne;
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
  assert.match(card.shadowRoot.innerHTML, /data-view="C" aria-selected="true"/);
  assert.equal(storage.get("uninus-device-monitor:view:keyboard"), "C");

  const restored = new Card();
  restored.setConfig({ default_view: "matrix", storage_key: "keyboard" });
  assert.match(restored.shadowRoot.innerHTML, /data-view="C" aria-selected="true"/);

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

  useKey("A", "ArrowLeft", "C");
  useKey("C", "ArrowDown", "A");
  useKey("A", "ArrowUp", "C");
  useKey("C", "Home", "A");
  useKey("A", "ArrowRight", "B");
  useKey("B", "End", "C");
  useKey("C", "Enter", "C");
  useKey("C", " ", "C");
  assert.equal(storage.get("uninus-device-monitor:view:all-keys"), "C");
});

test("input-driven search render preserves an exact mid-string selection", async () => {
  const card = new Card();
  card.setConfig({});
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
  card.setConfig({});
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
  assert.equal(card.shadowRoot.querySelector("#rule-message").value, "😀".repeat(1000));
  assert.equal(card._alertText("😀".repeat(121), 120), "😀".repeat(120));
  assert.doesNotMatch(card._ruleEditor(), /maxlength=/, "UTF-16 native maxlength must not override codepoint validation");
  for (const [field, max] of [["name", 120], ["message", 1000], ["title", 120]]) {
    const draft = { ...card._ruleDraft, [field]: "😀".repeat(max) };
    assert.doesNotThrow(() => card._validateRuleDraft(draft));
    draft[field] += "😀";
    assert.throws(() => card._validateRuleDraft(draft));
  }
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
  assert.deepEqual(enabledPayload.rule.action, { service: "persistent_notification.create", data: { message: "溫度 <notice>", title: "Safe notification" } });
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
