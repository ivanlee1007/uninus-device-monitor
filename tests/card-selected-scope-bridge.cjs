"use strict";
// Synthetic DOM and JSON-lines transport only; all HA results come from Core.
const { Card } = require("./card-harness.cjs").installHarness();
const readline = require("node:readline");
const cards = new Map(), pending = new Map();
let serial = 0;
const emit = value => process.stdout.write(JSON.stringify(value) + "\n");
const tick = () => new Promise(resolve => setTimeout(resolve, 2));
async function settle() {
  const deadline = Date.now() + 12000;
  for (let stable = 0; stable < 4;) {
    await tick();
    stable = pending.size ? 0 : stable + 1;
    if (Date.now() > deadline) throw Error("Bounded Card IPC settle timed out");
  }
}
function state(card) {
  const draft = card._monitoringDraft;
  return { monitoring: card._monitoring, inventory: card._snapshot,
    scopeDraft: draft ? { keys: [...draft.keys], revision: draft.revision,
      rows: draft.rows, complete: draft.complete, catalog_id: draft.catalogId } : null,
    ruleDraft: card._ruleDraft, ruleRevision: card._ruleRevision,
    alerting: card._alertSnapshot, services: card._actionServices,
    scopeError: card._monitoringError, alertError: card._alertError,
    notice: card._alertNotice, permission: card._permissionNotice,
    privileged: card._canAlert(), markup: card.shadowRoot.innerHTML };
}
const MOVED_VIEWS = {
  "manage-monitoring": "M", "monitoring-editor": "M", "monitoring-search": "M",
  "select-source": "M", "clear-source": "M", "save-monitoring": "M", "cancel-monitoring": "M",
  "monitoring-row": "M",
  "new-rule": "L", "rule-form": "L", "rule-name": "L", "rule-threshold": "L",
  "history-toggle": "H", "history-query": "H", "history-next": "H",
  "history-export": "H", "history-download": "H",
};
function control(card, id) {
  let element = card.shadowRoot.querySelector(`#${id}`);
  if (!element) {
    const view = MOVED_VIEWS[id]
      ?? (id.startsWith("monitoring-") ? "M"
        : id.startsWith("rule-") || id.startsWith("ack-") || id.startsWith("close-") ? "L"
        : id.startsWith("history-") ? "H"
        : undefined);
    if (view) {
      card._selectView(view);
      element = card.shadowRoot.querySelector(`#${id}`);
      if (!element && id === "manage-monitoring") {
        element = card.shadowRoot.querySelector("#empty-manage-monitoring");
      }
    }
  }
  if (!element) throw Error(`Shipped control missing: ${id}`);
  return element;
}
function field(card, id, value, event = "change") {
  const element = control(card, id);
  if (typeof value === "boolean") element.checked = value;
  else element.value = value;
  element.dispatch(event);
}
async function command(message) {
  if (message.action === "init") {
    const card = new Card(); cards.set(message.card, card);
    card.setConfig({refresh_debounce: 0, default_view: "M"});
    card.hass = { user: message.user, connection: {}, states: message.states || {}, callWS(payload) {
      const rpc = ++serial;
      return new Promise((resolve, reject) => {
        pending.set(rpc, {resolve, reject}); emit({rpc, card: message.card, payload});
      });
    }};
    card.connectedCallback(); await settle(); return state(card);
  }
  const card = cards.get(message.card);
  if (!card) throw Error("Unknown Card");
  if (message.action === "click") await control(card, message.control).click();
  else if (message.action === "source") field(card, "monitoring-source", message.source);
  else if (message.action === "toggle") {
    const index = card._monitoringDraft.rows.findIndex(row => row.key === message.key);
    if (index < 0) throw Error("Unknown opaque catalog key");
    field(card, `monitoring-row-${index}`, message.selected);
  }
  else if (message.action === "rule-fields") {
    for (const [key, value] of Object.entries(message.fields)) field(card, ({target_json: "rule-action-target", data_json: "rule-action-data"})[key] || `rule-${key}`, value, "input");
  }
  else if (message.action === "submit-rule") control(card, "rule-form").dispatch("submit");
  else if (message.action === "edit-rule") {
    const button = card.shadowRoot.querySelectorAll("button[data-rule-edit]")[message.index];
    if (!button) throw Error("Shipped edit rule control missing");
    await button.click();
  }
  else if (message.action === "start-new") { control(card, "new-rule").click(); await tick(); return state(card); }
  else if (message.action === "start-open") {
    await control(card, "manage-monitoring").click();
    const deadline = Date.now() + 12000;
    while (!card._monitoringDraft?.complete) {
      await tick(); if (Date.now() > deadline) throw Error("Catalog did not complete");
    }
    return state(card);
  }
  else if (message.action === "start-save") {
    await control(card, "save-monitoring").click(); await tick(); return state(card);
  }
  else if (message.action === "disconnect") card.disconnectedCallback();
  else if (message.action !== "state") throw Error("Unknown harness command");
  await settle(); return state(card);
}
const input = readline.createInterface({ input: process.stdin });
input.on("line", line => {
  const message = JSON.parse(line);
  if (Object.hasOwn(message, "rpc")) {
    const promise = pending.get(message.rpc);
    if (!promise) throw Error("Unknown RPC reply");
    pending.delete(message.rpc);
    if (message.wire.success) promise.resolve(message.wire.result);
    else promise.reject(message.wire.error);
    return;
  }
  command(message).then(result => emit({reply: message.id, result}), error => emit({reply: message.id, error: String(error)}));
});
input.on("close", () => { for (const card of cards.values()) card.disconnectedCallback(); });
