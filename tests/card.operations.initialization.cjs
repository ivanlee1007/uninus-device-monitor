"use strict";
// Shared actual-Card lifecycle scenarios: Node DOM transport / owned real Chrome.
async function runInitializationCases({ create, mount, unmount, turn, unhandled }) {
  const rows = [], actor = "a".repeat(32);
  const monitoring = () => ({schema_version:2,revision:1,available:true,error:null,confirmed:true,entities:[{key:"registry:fixture:safe",registry_id:"fixture:safe",entity_id:"sensor.safe",name:"Safe",device_id:null,source_domains:["mqtt"],missing:false,disabled:false,tombstoned:false}]});
  const inventory = () => ({ schema_version: 2, devices: [], orphan_entities: [], areas: [] });
  const check = (condition, message) => { if (!condition) throw new Error(message); };
  const denials = [
    { code: "unauthorized" }, { code: "forbidden" }, { error: { code: "forbidden" } },
    { code: "home_assistant_error", message: "Unauthorized" },
    { error: { code: "home_assistant_error", message: "Unauthorized" } },
  ];
  for (const denial of denials) {
    const card = create(), calls = [], start = unhandled.length;
    const hass = { user: { id: actor, is_admin: true }, connection: { connected: true },
      states: { "sensor.safe": { state: "1", attributes: { friendly_name: "NEVER-REVIVE" } } },
      callWS(payload) {
        calls.push({ ...payload, configured: Boolean(card._config) });
        if (payload.type.endsWith("/monitoring")) return Promise.resolve(monitoring());
        return payload.type.endsWith("/alerting") ? Promise.reject(denial)
          : payload.type.endsWith("/inventory") ? Promise.resolve(inventory()) : Promise.reject(new Error("transport"));
      } };
    const row = { name: `public pre-config denial ${JSON.stringify(denial)}` };
    try {
      card.hass = hass; mount(card); await turn();
      check(card._deniedIdentity === actor, "actual public alerting rejection must establish denial");
      const notice = card._permissionNotice;
      check(Boolean(notice) && card._legacyAuthoritySafe === false, "denial must quarantine cached states");
      check(!calls.some(p => p.type.endsWith("/inventory")), "inventory cannot dispatch before configuration");
      card.setConfig({ entity_ids: ["sensor.safe"] }); await turn();
      check(card._deniedIdentity === actor && card._permissionNotice === notice, "first scope must retain received denial");
      check(card._legacyAuthoritySafe === false && !card._canOperate(), "first scope cannot revive unsafe legacy or operations");
      check(JSON.stringify(card._snapshot) === JSON.stringify(inventory()), "ordinary permission-reduced inventory must load");
      check(calls.filter(p => p.type.endsWith("/alerting")).length === 1, "no privileged retry after denial");
      check(calls.filter(p => p.type.endsWith("/inventory")).length === 1, "exactly one replacement inventory after config");
      check(!calls.some(p => p.type.endsWith("/inventory") && !p.configured), "no inventory without config");
      const count = calls.length;
      for (let i = 0; i < 10; i++) { card.hass = { ...hass }; card.setConfig({ entity_ids: ["sensor.safe"] }); }
      await turn();
      check(calls.length === count && card._refreshTimer === null, "no request/timer storm");
      check(!card.shadowRoot.innerHTML.includes("NEVER-REVIVE"), "quarantined cached state cannot render");
      check(unhandled.length === start, `unhandled production rejection: ${unhandled.slice(start).join("\n")}`);
      row.status = "PASS";
    } catch (error) { row.status = "FAIL"; row.error = error.stack ?? String(error); }
    finally { unmount(card); }
    row.unhandled = unhandled.slice(start); row.calls = calls; rows.push(row);
  }
  // Supplementary initialization-order coverage, NOT additional RED evidence.
  const alerting = () => ({ schema_version: 2, revision: 0, available: true, error: null, rules: [], alerts: [], action_mode: "registered_services", authorized_rule_ids: [] });
  const operations = () => ({ schema_version: 1, revision: 0, source_revision: 0, available: true, error: null, alerts: [], audit: [] });
  async function scenario(name, body) {
    const card = create(), start = unhandled.length, row = { name, coverage: "supplementary (not RED)" };
    try { await body(card); await turn(); check(unhandled.length === start, `unhandled: ${unhandled.slice(start)}`); row.status = "PASS"; }
    catch (error) { row.status = "FAIL"; row.error = error.stack ?? String(error); }
    finally { unmount(card); }
    row.unhandled = unhandled.slice(start); rows.push(row);
  }
  for (const admin of [false, true]) for (const order of ["HCM", "HMC", "CHM", "CMH", "MHC", "MCH"]) {
    await scenario(`${admin ? "admin" : "viewer"} public order ${order}`, async card => {
      const calls = [], hass = { user: { id: actor, is_admin: admin }, connection: { connected: true }, states: {}, callWS(payload) {
        calls.push({ ...payload, configured: Boolean(card._config) });
        if (payload.type.endsWith("/monitoring")) return Promise.resolve(monitoring());
        return Promise.resolve(payload.type.endsWith("/inventory") ? inventory() : payload.type.endsWith("/alerting") ? alerting() : operations());
      } };
      for (const stage of order) {
        if (stage === "H") card.hass = hass;
        if (stage === "C") card.setConfig({});
        if (stage === "M") mount(card);
        await turn();
        check(!calls.some(p => p.type.endsWith("/inventory") && !p.configured), "inventory dispatched without config");
      }
      check(JSON.stringify(card._snapshot) === JSON.stringify(inventory()), "fresh ordinary inventory expected");
      check(card._legacyAuthoritySafe && card._deniedIdentity === null, "initial binding must not revoke safe initialization");
      check(card._canOperate() === admin, "configured role capability");
      if (!admin) check(calls.every(p => p.type.endsWith("/inventory") || p.type.endsWith("/monitoring")), "viewer privileged request");
      check(calls.filter(p => p.type.endsWith("/inventory")).length === 1, "bounded initial inventory read");
      const count = calls.length;
      for (let i = 0; i < 10; i++) { card.hass = { ...hass }; card.setConfig({}); }
      await turn(); check(calls.length === count && card._refreshTimer === null, "stable assignment storm");
    });
  }
  for (const denial of denials) for (const timing of ["during-first-config", "after-first-config", "stale-after-first-config"]) {
    await scenario(`${timing} ${JSON.stringify(denial)}`, async card => {
      const calls = [], rejects = [];
      const hass = { user: { id: actor, is_admin: true }, connection: { connected: true }, states: {}, callWS(payload) {
        calls.push({ ...payload, configured: Boolean(card._config) });
        if (payload.type.endsWith("/monitoring")) return Promise.resolve(monitoring());
        if (payload.type.endsWith("/alerting")) {
          if (timing === "during-first-config") return Promise.reject(denial);
          if (timing === "stale-after-first-config" && card._config) return Promise.resolve(alerting());
          return new Promise((_resolve, reject) => rejects.push(reject));
        }
        return Promise.resolve(payload.type.endsWith("/inventory") ? inventory() : operations());
      } };
      card.hass = hass; mount(card);
      // Rejecting a preconfig reader does not own the newly configured scope.
      card.setConfig({}); await turn();
      if (timing !== "during-first-config") { for (const reject of rejects) reject(denial); await turn(); }
      const denied = timing !== "stale-after-first-config";
      check((card._deniedIdentity === actor) === denied, "only a current-scope denial may latch");
      check(card._canOperate() === !denied && card._legacyAuthoritySafe === !denied, "denial capability/legacy state");
      check(JSON.stringify(card._snapshot) === JSON.stringify(inventory()), "fresh ordinary inventory after denial");
      check(!calls.some(p => p.type.endsWith("/inventory") && !p.configured), "preconfig inventory dispatch");
      check(calls.filter(p => p.type.endsWith("/inventory")).length === (denied && timing === "after-first-config" ? 2 : 1), "bounded post-config replacement read");
      if (denied) check(card._alertTimer === null && card._operationsTimer === null, "denial pollers must stop");
      const count = calls.length;
      for (let i = 0; i < 10; i++) { card.hass = { ...hass }; card.setConfig({}); }
      await turn(); check(calls.length === count, "post-denial assignment storm");
    });
  }
  for (const admin of [false, true]) await scenario(`preconfig disconnect/remount ${admin ? "admin" : "viewer"}`, async card => {
    const calls = [], hass = { user: { id: actor, is_admin: admin }, connection: { connected: true }, states: {}, callWS(payload) {
      calls.push({ ...payload, configured: Boolean(card._config) });
        if (payload.type.endsWith("/monitoring")) return Promise.resolve(monitoring());
      return Promise.resolve(payload.type.endsWith("/inventory") ? inventory() : payload.type.endsWith("/alerting") ? alerting() : operations());
    } };
    card.hass = hass; mount(card); await turn(); unmount(card);
    card.setConfig({}); await turn();
    check(!calls.some(p => p.type.endsWith("/inventory")), "detached config must not dispatch inventory");
    mount(card); await turn();
    check(calls.filter(p => p.type.endsWith("/inventory")).length === 1 && card._snapshot, "remount drains one pending inventory intent");
    check(!card._legacyAuthoritySafe, "detach quarantine cannot revive on initial binding");
  });
  return rows;
}
if (typeof module !== "undefined") module.exports = { runInitializationCases };
