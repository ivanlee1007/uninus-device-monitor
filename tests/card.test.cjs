"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const { beforeEach, test } = require("node:test");

class FakeControl {
  constructor(attributes = {}) {
    this.dataset = attributes.dataset || {};
    this.value = attributes.value || "";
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
  }
  get innerHTML() { return this._innerHTML; }
  querySelectorAll(selector) {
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
