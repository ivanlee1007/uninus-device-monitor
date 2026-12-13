"use strict";
// Owned synthetic DOM/JSON-lines transport, never live HA or a browser profile.
const { Card } = require("./card-harness.cjs").installHarness();
const readline = require("node:readline");
const cards = new Map(), pending = new Map();
let rpc = 0;
const emit = value => process.stdout.write(JSON.stringify(value) + "\n");
const tick = () => new Promise(resolve => setImmediate(resolve));
function state(card) {
  return { snapshot: card._ruleNotificationsSnapshot ?? null,
    error: card._ruleNotificationsError ?? card._permissionNotice ?? null,
    pending: !!card._operationsPending, gate: !!card._operationsFlight,
    privileged: card._canOperate(), markup: card.shadowRoot.innerHTML };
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
    let button = card.shadowRoot.querySelector(`#rule-notifications-${message.rule}`);
    if (!button) {
      card._selectView("L");
      button = card.shadowRoot.querySelector(`#rule-notifications-${message.rule}`);
    }
    if (!button) throw new Error("Actual shipped rule notification button missing");
    await button.click(); return state(card);
  }
  if (message.action === "read") { await card._loadRuleNotifications(); return state(card); }
  if (message.action === "reload") { await card._loadAlerting(); await card._loadRuleNotifications(); return state(card); }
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
