"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
class FakeControl {
  constructor(attributes = {}) {
    this.dataset = attributes.dataset || {};
    this.value = attributes.value || "";
    this.checked = attributes.checked === true;
    this.listeners = new Map();
    this.isConnected = true;
    this.children = [];
    this.parentNode = null;
    this.scrollTop = 0;
    this.selectionStart = 0;
    this.selectionEnd = 0;
    this.selectionDirection = "none";
  }
  addEventListener(type, listener) { this.listeners.set(type, listener); }
  appendChild(child) {
    if (child.parentNode && child.parentNode !== this) child.parentNode.children = child.parentNode.children.filter((item) => item !== child);
    this.children.push(child);
    child.parentNode = this;
    child.isConnected = true;
    return child;
  }
  dispatchEvent(event) { this.listeners.get(event?.type)?.(event); return true; }
  click() { return this.listeners.get("click")?.({ currentTarget: this, preventDefault() {} }); }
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
    for (const match of value.matchAll(/<dialog\b[^>]*id="([^"]+)"[^>]*>/g)) {
      const dialog = new FakeDialog();
      dialog.id = match[1];
      this.controls.push(dialog);
    }
    for (const id of ["device-filter", "status-filter", "sort-order", "retry-inventory", "monitoring-native-picker"]) {
      if (value.includes(`id="${id}"`)) {
        const control = new FakeControl();
        control.id = id;
        this.controls.push(control);
      }
    }
    const decode = text => text.replaceAll("&quot;", '"').replaceAll("&#039;", "'").replaceAll("&lt;", "<").replaceAll("&gt;", ">").replaceAll("&amp;", "&");
    // Model the form controls we exercise, not an HTML renderer. Browser tests
    // below remain the authority for parsing, validity and layout behavior.
    for (const match of value.matchAll(/<(input|select|button|form|textarea)\b([^>]*\sid="([^"]+)"[^>]*)>/g)) {
      const [, tag, attrs, id] = match;
      if (this.controls.some(control => control.id === id)) continue;
      const body = ["select", "textarea"].includes(tag) ? value.slice(match.index + match[0].length).split(`</${tag}>`)[0] : "";
      const selected = body.match(/<option\b[^>]*\bvalue="([^"]*)"[^>]*\bselected(?:\s|>)/)?.[1]
        ?? body.match(/<option\b[^>]*\bvalue="([^"]*)"/)?.[1];
      const control = new FakeControl({ value: decode(attrs.match(/\bvalue="([^"]*)"/)?.[1] ?? selected ?? (tag === "textarea" ? body : "")), checked: /\schecked(?:\s|$)/.test(attrs) });
      control.id = id;
      const field = attrs.match(/data-rule-field="([^"]+)"/)?.[1];
      if (field) control.dataset.ruleField = field;
      // The 6-tab bar renders id="monitor-tab-<X>" buttons carrying data-view;
      // propagate it so the card's querySelectorAll("button[data-view]") wiring
      // (click + keyboard nav) attaches to the real tab controls.
      const viewAttr = attrs.match(/\bdata-view="([^"]+)"/)?.[1];
      if (viewAttr) control.dataset.view = viewAttr;
      for (const [attribute, property] of [["data-rule-edit", "ruleEdit"], ["data-rule-delete", "ruleDelete"], ["data-ack-id", "ackId"], ["data-close-id", "closeId"]]) {
        const index = attrs.match(new RegExp(`${attribute}="([^"]+)"`))?.[1];
        if (index !== undefined) control.dataset[property] = index;
      }
      this.controls.push(control);
    }
  }
  get innerHTML() { return this._innerHTML; }
  querySelectorAll(selector) {
    if (selector === "button[data-ack-id]") return this.controls.filter(item => item.dataset.ackId);
    if (selector === "button[data-close-id]") return this.controls.filter(item => item.dataset.closeId);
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
    const view = selector.match(/button\[data-view="([A-Z])"\]/)?.[1];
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

let harness;
function installHarness() {
  if (harness) return harness;
  const storage = new Map();
  global.HTMLElement = FakeHTMLElement;
  global.document = {
    activeElement: null,
    createElement(tag) {
      const element = new FakeControl();
      element.tagName = tag;
      return element;
    },
  };
  global.requestAnimationFrame = callback => setTimeout(callback, 0);
  global.cancelAnimationFrame = clearTimeout;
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
  harness = { Card: customElements.get("uninus-device-monitor-card"), storage, FakeControl };
  return harness;
}

// Importing this helper registers no tests and mutates no browser globals.
module.exports = { installHarness, FakeControl };
