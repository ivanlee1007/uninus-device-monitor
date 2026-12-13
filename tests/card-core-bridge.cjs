"use strict";
// Synthetic local DOM/auth transport. All operator payloads and native results
// cross JSON-lines unchanged; this is NOT a live HA/browser/device test.
const { Card } = require("./card-harness.cjs").installHarness();
const readline = require("node:readline");
const cards = new Map(), pending = new Map();
let rpc = 0;
const emit = value => process.stdout.write(JSON.stringify(value) + "\n");
const tick = () => new Promise(resolve => setImmediate(resolve));
function state(card) {
  return { snapshot: card._operationsSnapshot, error: card._operationsError ?? card._alertError,
    pending: !!card._operationsPending, gate: !!card._operationsFlight,
    acknowledged: card.shadowRoot.innerHTML.includes("已確認（條件仍作用中）"),
    resolved: card.shadowRoot.innerHTML.includes("已解除"),
    privileged: !!card._alertSnapshot, draft: card._ruleDraft,
    markup: card.shadowRoot.innerHTML.match(/<section id="alerting"[\s\S]*?<\/section>/)?.[0] ?? "" };
}
async function command(message) {
  if (message.action === "init") {
    const card = new Card(); cards.set(message.card, card); card.setConfig({ default_view: "L" });
    card.hass = { user: { id: message.user, is_admin: true }, states: {}, callWS(payload) {
      if (payload.type === "uninus_device_monitor/inventory") return Promise.resolve({ schema_version: 2, devices: [], orphan_entities: [], areas: [] });
      const id = ++rpc;
      return new Promise((resolve, reject) => { pending.set(id, { resolve, reject }); emit({ rpc: id, card: message.card, payload }); });
    } };
    card.connectedCallback();
    while (pending.size) await tick(); await tick();
    return state(card);
  }
  const card = cards.get(message.card);
  if (message.action === "click") {
    let button = card.shadowRoot.querySelector(`#ack-${message.incident}`);
    if (!button) {
      card._selectView("L");
      button = card.shadowRoot.querySelector(`#ack-${message.incident}`);
    }
    if (!button) throw new Error("Actual shipped button missing");
    await button.click(); return state(card);
  }
  if (message.action === "draft") { card._newRule(); card._ruleDraft.name = "unsaved bridge draft"; return state(card); }
  if (message.action === "read") { await card._loadOperations(); return state(card); }
  if (message.action === "state") return state(card);
  if (message.action === "disconnect") { card.disconnectedCallback(); return state(card); }
  throw new Error("Unknown local harness action");
}
readline.createInterface({ input: process.stdin }).on("line", line => {
  const message = JSON.parse(line);
  if (Object.hasOwn(message, "rpc")) {
    const promise = pending.get(message.rpc); pending.delete(message.rpc);
    if (message.wire.success) promise.resolve(message.wire.result);
    else promise.reject(message.wire.error);
    return;
  }
  command(message).then(result => emit({ reply: message.id, result }), error => emit({ reply: message.id, error: String(error) }));
});
