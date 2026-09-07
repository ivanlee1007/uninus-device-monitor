"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const { beforeEach, test } = require("node:test");

class FakeControl {
  constructor(attributes = {}) {
    this.dataset = attributes.dataset || {};
    this.value = attributes.value || "";
    this.listeners = new Map();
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
}

class FakeShadowRoot {
  constructor() { this._innerHTML = ""; this.controls = []; }
  set innerHTML(value) {
    this._innerHTML = value;
    this.controls = [...value.matchAll(/<button[^>]*data-view="([ABC])"[^>]*>/g)]
      .map((match) => new FakeControl({ dataset: { view: match[1] } }));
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
    return [];
  }
  querySelector(selector) {
    if (selector.startsWith("#")) return this.controls.find((item) => item.id === selector.slice(1)) || null;
    const view = selector.match(/button\[data-view="([ABC])"\]/)?.[1];
    return view ? this.controls.find((item) => item.dataset.view === view) || null : null;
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

const snapshot = {
  schema_version: 1,
  counts: { devices: 3, entities: 4, orphan_entities: 1 },
  areas: [
    { area_id: "lab", name: "Lab <North>" },
    { area_id: "office", name: "Office" },
  ],
  devices: [
    {
      device_id: "dev-a",
      name: "Gateway <script>alert(1)</script>",
      area: { area_id: "lab", name: "Lab <North>" },
      entities: [
        { entity_id: "sensor.gateway", name: "Gateway", state: "21", availability: "available", disabled: false },
      ],
    },
    {
      device_id: "dev-b",
      name: "Pump",
      area: { area_id: "office", name: "Office" },
      entities: [
        { entity_id: "switch.pump", name: "Pump", state: "unavailable", availability: "unavailable", disabled: false },
      ],
    },
    {
      device_id: "dev-c",
      name: "Weather",
      area: null,
      entities: [
        { entity_id: "sensor.weather", name: "Weather", state: "unknown", availability: "unavailable", disabled: false },
        { entity_id: "sensor.missing", name: "Missing", state: null, availability: "missing", disabled: false },
      ],
    },
  ],
  orphan_entities: [
    { entity_id: "sensor.orphan", name: "Orphan", state: null, availability: "missing", area: null },
  ],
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

test("uses card ResizeObserver and renders 50 devices within the local benchmark", async () => {
  const devices = Array.from({ length: 50 }, (_, index) => ({
    device_id: `device-${index}`,
    name: `Device ${index}`,
    area: { area_id: `area-${index % 5}`, name: `Area ${index % 5}` },
    entities: [{ entity_id: `sensor.device_${index}`, state: "on", availability: "available", disabled: false }],
  }));
  const largeSnapshot = {
    schema_version: 1,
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
