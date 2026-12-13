"use strict";
// Native HA entity picker (ha-selector) integration contract:
// when the HA frontend registers <ha-selector>, the monitoring dialog embeds
// it as the primary multi-entity picker (native search/grouping/multi-select);
// when it is absent (standalone harness, older frontend) the checkbox catalog
// list remains as fallback. Save/CAS semantics are unchanged either way.
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { Card } = require('./card-harness.cjs').installHarness();
const flush = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };
const row = (key, entity_id, source_domains = ['mqtt'], extra = {}) => ({ key, registry_id: key, entity_id, name: entity_id, device_id: null, source_domains, missing: false, disabled: false, tombstoned: false, ...extra });
const scope = (entities = [], revision = 0, confirmed = false) => ({ schema_version: 2, revision, available: true, error: null, confirmed, entities });
const emptyInventory = () => ({ schema_version: 2, counts: { devices: 0, entities: 0, orphan_entities: 0 }, areas: [], devices: [], orphan_entities: [] });
function setup(route, monitoring = () => scope()) {
  const calls = []; const card = new Card(); card.setConfig({ refresh_debounce: 0 }); card.connectedCallback();
  card.hass = { user: { id: 'a'.repeat(32), is_admin: true }, states: {}, connection: {}, callWS: async p => { calls.push(p); if (p.type.endsWith('/monitoring')) return monitoring(); if (p.type.endsWith('/alerting')) return { schema_version: 2, revision: 0, rules: [], alerts: [], available: true, error: null, action_mode: 'registered_services', authorized_rule_ids: [] }; if (p.type.endsWith('/operations') || p.type.endsWith('/rule_notifications')) throw { code: 'unknown_command' }; return route(p); } };
  return { card, calls };
}
function setupHass(route, monitoring = () => scope()) {
  const calls = []; const card = new Card(); card.setConfig({ refresh_debounce: 0 }); card.connectedCallback();
  const hass = { user: { id: 'a'.repeat(32), is_admin: true }, states: {}, connection: {}, callWS: async p => { calls.push(p); if (p.type.endsWith('/monitoring')) return monitoring(); if (p.type.endsWith('/alerting')) return { schema_version: 2, revision: 0, rules: [], alerts: [], available: true, error: null, action_mode: 'registered_services', authorized_rule_ids: [] }; if (p.type.endsWith('/operations') || p.type.endsWith('/rule_notifications')) throw { code: 'unknown_command' }; return route(p); } };
  card.hass = hass;
  return { card, calls, hass };
}
const catalogRoute = rows => p => {
  if (p.type.endsWith('/monitoring_catalog')) return { catalog_id: 'cat', rows, total: rows.length, next_cursor: null, complete: true };
  if (p.type.endsWith('/inventory')) return emptyInventory();
  throw Error('unexpected route');
};
const withNativeSelector = () => { customElements.define('ha-selector', class NativeSelectorStub {}); return () => customElements.registry.delete('ha-selector'); };
async function openDialog(card) {
  card.shadowRoot.querySelector('#empty-manage-monitoring').click(); await flush();
  return card.shadowRoot.querySelector('#monitoring-native-picker');
}

test('native ha-selector replaces the catalog list and receives hass/selector/value', async () => {
  const restore = withNativeSelector();
  const { card, hass } = setupHass(catalogRoute([row('r:a', 'sensor.a'), row('r:b', 'sensor.b')]));
  await flush();
  const host = await openDialog(card);
  assert.ok(host, 'native picker host rendered');
  assert.doesNotMatch(card.shadowRoot.innerHTML, /catalog-list/);
  const sel = host.children[0];
  assert.ok(sel, 'ha-selector embedded in host');
  assert.equal(sel.tagName, 'ha-selector');
  assert.equal(sel.hass, hass);
  assert.deepEqual(sel.selector, { entity: { multiple: true, filter: [{ integration: 'mqtt' }] } });
  assert.deepEqual(sel.value, []);
  restore(); card.disconnectedCallback();
});

test('selector value-changed drives draft keys and the save payload', async () => {
  const restore = withNativeSelector();
  let saved = scope([], 0, false);
  const { card, calls } = setup(p => {
    if (p.type.endsWith('/monitoring_catalog')) return { catalog_id: 'cat', rows: [row('r:a', 'sensor.a'), row('r:b', 'sensor.b')], total: 2, next_cursor: null, complete: true };
    if (p.type.endsWith('/save_monitoring')) { saved = scope([row('r:b', 'sensor.b')], 1, true); return saved; }
    if (p.type.endsWith('/inventory')) return emptyInventory();
    throw Error('unexpected route');
  }, () => saved);
  await flush();
  const host = await openDialog(card);
  const sel = host.children[0];
  sel.dispatchEvent({ type: 'value-changed', detail: { value: ['sensor.b'] }, currentTarget: sel });
  assert.deepEqual([...card._monitoringDraft.keys], ['r:b']);
  assert.deepEqual(sel.value, ['sensor.b'], 'selector value mirrors selection after re-render');
  await card.shadowRoot.querySelector('#save-monitoring').click(); await flush();
  assert.deepEqual(calls.filter(p => p.type.endsWith('/save_monitoring')),
    [{ type: 'uninus_device_monitor/save_monitoring', expected_revision: 0, entity_keys: ['r:b'], catalog_id: 'cat' }]);
  restore(); card.disconnectedCallback();
});

test('source select re-filters the native selector and reuses the same element', async () => {
  const restore = withNativeSelector();
  const { card } = setup(catalogRoute([row('r:a', 'sensor.a'), row('r:b', 'switch.b')]));
  await flush();
  const host = await openDialog(card);
  const sel = host.children[0];
  const source = card.shadowRoot.querySelector('#monitoring-source');
  source.value = 'mqtt'; source.dispatch('change'); await flush();
  const host2 = card.shadowRoot.querySelector('#monitoring-native-picker');
  assert.equal(host2.children[0], sel, 'native selector element reused across renders');
  assert.deepEqual(sel.selector, { entity: { multiple: true, filter: [{ integration: 'mqtt' }] } });
  restore(); card.disconnectedCallback();
});

test('without ha-selector the checkbox catalog list remains as fallback', async () => {
  const { card } = setup(catalogRoute([row('r:a', 'sensor.a')]));
  await flush();
  card.shadowRoot.querySelector('#empty-manage-monitoring').click(); await flush();
  assert.match(card.shadowRoot.innerHTML, /catalog-list/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /monitoring-native-picker/);
  card.disconnectedCallback();
});

test('bridge attaches when the frontend picker chain appears late', async () => {
  const restore = withNativeSelector();
  const { card } = setup(catalogRoute([row('r:a', 'sensor.a')]));
  await flush();
  const host = await openDialog(card);
  const sel = host.children[0];
  // Picker chain absent at bind time; appears later (async frontend render).
  setTimeout(() => {
    const pickerStub = { listeners: new Map(), value: [],
      addEventListener(t, f) { this.listeners.set(t, f); },
      dispatch(t, e) { this.listeners.get(t)?.(e); } };
    const entityStub = { shadowRoot: { querySelector: s => (s === 'ha-entities-picker' ? pickerStub : null) } };
    sel.shadowRoot = { querySelector: s => (s === 'ha-selector-entity' ? entityStub : null) };
    sel._pickerStub = pickerStub;
  }, 50);
  await new Promise(r => setTimeout(r, 700));
  const stub = sel._pickerStub;
  assert.ok(stub.listeners.has('value-changed'), 'retry attached the bridge');
  stub.dispatch('value-changed', { detail: { value: ['sensor.a'] } });
  assert.deepEqual([...card._monitoringDraft.keys], ['r:a']);
  restore(); card.disconnectedCallback();
});

test('picker-level value-changed bridge reaches the draft when the internal chain stalls', async () => {
  const restore = withNativeSelector();
  const { card } = setup(catalogRoute([row('r:a', 'sensor.a'), row('r:b', 'sensor.b')]));
  await flush();
  const host = await openDialog(card);
  const sel = host.children[0];
  // Simulate the HA frontend internal chain so the card can bridge the picker.
  const pickerStub = { listeners: new Map(), value: [],
    addEventListener(type, fn) { this.listeners.set(type, fn); },
    dispatch(type, event) { this.listeners.get(type)?.(event); } };
  const entityStub = { shadowRoot: { querySelector: s => (s === 'ha-entities-picker' ? pickerStub : null) } };
  sel.shadowRoot = { querySelector: s => (s === 'ha-selector-entity' ? entityStub : null) };
  // _render memoizes identical markup; call the installer directly the way the
  // dialog-open render does (the internal chain exists in the live DOM by then).
  card._installMonitoringHandlers(); await flush();
  pickerStub.dispatch('value-changed', { detail: { value: ['sensor.b'] } });
  assert.deepEqual([...card._monitoringDraft.keys], ['r:b'], 'bridge applies picker selections');
  // detail-as-array and bare-value fallbacks
  pickerStub.dispatch('value-changed', { detail: ['sensor.a', 'sensor.b'] });
  assert.deepEqual([...card._monitoringDraft.keys].sort(), ['r:a', 'r:b']);
  pickerStub.value = ['sensor.a'];
  pickerStub.dispatch('value-changed', {});
  assert.deepEqual([...card._monitoringDraft.keys], ['r:a'], 'bare picker.value fallback applies');
  restore(); card.disconnectedCallback();
});

test('selector changes preserve missing rows the native catalog cannot show', async () => {
  const restore = withNativeSelector();
  const { card } = setup(catalogRoute([row('r:a', 'sensor.a'), row('r:x', 'sensor.x', ['mqtt'], { missing: true })]));
  await flush();
  const host = await openDialog(card);
  card._toggleMonitoringKey('r:a', true);
  card._toggleMonitoringKey('r:x', true);
  await flush();
  const sel = card.shadowRoot.querySelector('#monitoring-native-picker').children[0];
  assert.deepEqual(sel.value, ['sensor.a', 'sensor.x']);
  sel.dispatchEvent({ type: 'value-changed', detail: { value: ['sensor.a'] }, currentTarget: sel });
  assert.deepEqual([...card._monitoringDraft.keys].sort(), ['r:a', 'r:x'], 'in-catalog rows follow the picker; missing rows are retained');
  sel.dispatchEvent({ type: 'value-changed', detail: { value: [] }, currentTarget: sel });
  assert.deepEqual([...card._monitoringDraft.keys].sort(), ['r:x'], 'missing row survives selector clearing');
  restore(); card.disconnectedCallback();
});