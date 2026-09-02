"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");

class FakeHTMLElement {
  attachShadow(options) {
    assert.deepEqual(options, { mode: "open" });
    this.shadowRoot = {
      innerHTML: "",
      querySelectorAll() { return []; },
    };
    return this.shadowRoot;
  }
}

global.HTMLElement = FakeHTMLElement;
global.window = { customCards: [] };
global.customElements = {
  registry: new Map(),
  get(name) { return this.registry.get(name); },
  define(name, klass) { this.registry.set(name, klass); },
};

require(path.resolve(__dirname, "../custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js"));

const Card = customElements.get("uninus-device-monitor-card");
assert.ok(Card, "custom element must be registered");
const card = new Card();
assert.ok(card.shadowRoot, "card must render into a shadow root so styles cannot leak into Lovelace");
card.setConfig({ entity_ids: [], default_view: "B" });
assert.match(card.shadowRoot.innerHTML, /aria-pressed="true">B<\/button>/);
assert.equal(window.customCards.length, 1);
console.log("card contract tests passed");
