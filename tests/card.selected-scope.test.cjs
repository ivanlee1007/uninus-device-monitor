"use strict";
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { Card } = require('./card-harness.cjs').installHarness();
const flush = async () => { for (let i=0;i<12;i++) await Promise.resolve(); };
const row = (key, entity_id, source_domains=['mqtt']) => ({key,registry_id:key,entity_id,name:entity_id,device_id:null,source_domains,missing:false,disabled:false,tombstoned:false});
const scope = (entities=[], revision=0, confirmed=false) => ({schema_version:2,revision,available:true,error:null,confirmed,entities});
const invWithDevice = () => ({schema_version:2,counts:{devices:1,entities:0,orphan_entities:0},areas:[],devices:[{device_id:'dev-1',name:'Device 1',manufacturer:null,model:null,sw_version:null,hw_version:null,area:null,integration_domains:[],disabled:false,entities:[],health:{level:'unknown',reasons:[]}}],orphan_entities:[]});
function setup(route, admin=true, monitoring=()=>scope()) {
  const calls=[]; const card=new Card(); card.setConfig({refresh_debounce:0}); card.connectedCallback();
  card.hass={user:{id:'a'.repeat(32),is_admin:admin},states:{'sensor.private':{state:'23',attributes:{}}},connection:{},callWS:async p=>{calls.push(p); if(p.type.endsWith('/monitoring')) return monitoring(); if(p.type.endsWith('/alerting')) return {schema_version:2,revision:0,rules:[],alerts:[],available:true,error:null,action_mode:'registered_services',authorized_rule_ids:[]}; if(p.type.endsWith('/operations')||p.type.endsWith('/rule_notifications')) throw {code:'unknown_command'}; return route(p);}};
  return {card,calls};
}
test('empty scope reads monitoring first, never inventory or cached states; explicit admin manage only', async()=>{
  const {card,calls}=setup(()=>{throw Error('unexpected route');}); await flush();
  assert.deepEqual(calls.filter(p=>p.type.endsWith('/inventory')),[]);
  assert.ok(calls.some(p=>p.type.endsWith('/monitoring')));
  assert.match(card.shadowRoot.innerHTML,/尚未選擇|選擇監控/);
  assert.ok(card.shadowRoot.querySelector('#empty-manage-monitoring'));
  assert.equal(calls.some(p=>p.type.endsWith('/monitoring_catalog')),false);
  card.disconnectedCallback();
});
test('explicit catalog completes pages before MQTT bulk, manual edits and Cancel make no writes', async()=>{
  let finish; const {card,calls}=setup(p=>{
    if(p.type.endsWith('/monitoring_catalog')) return p.cursor ? new Promise(r=>finish=r) : {catalog_id:'opaque',rows:[row('r:a','sensor.a')],total:3,next_cursor:'next',complete:false};
    throw Error('unexpected route');
  }); await flush();
  card.shadowRoot.querySelector('#empty-manage-monitoring').click(); await flush();
  assert.equal(calls.filter(p=>p.type.endsWith('/monitoring_catalog')).length,2);
  assert.match(card.shadowRoot.innerHTML, /id="select-source"[^>]*disabled/);
  finish({catalog_id:'opaque',rows:[row('r:b','switch.b'),row('state:opaque','sensor.manual',[])],total:3,next_cursor:null,complete:true}); await flush();
  card.shadowRoot.querySelector('#select-source').click();
  assert.deepEqual([...card._monitoringDraft.keys].sort(),['r:a','r:b']);
  card._toggleMonitoringKey('state:opaque',true);
  card._toggleMonitoringKey('r:b',false);
  assert.deepEqual([...card._monitoringDraft.keys].sort(),['r:a','state:opaque']);
  assert.match(card.shadowRoot.innerHTML,/穩定識別|身分/);
  card.shadowRoot.querySelector('#cancel-monitoring').click(); await flush();
  assert.equal(card._monitoringDraft,null);
  assert.deepEqual(calls.filter(p=>p.type.endsWith('/save_monitoring')),[]);
  card.disconnectedCallback();
});
test('scope Save uses original CAS, confirms canonical response, reopen retains keys; conflict preserves draft', async()=>{
  let saved=scope(), reject=false; const a=row('registry:opaque','sensor.a');
  const {card,calls}=setup(p=>{
    if(p.type.endsWith('/monitoring_catalog')) return {catalog_id:'cat',rows:[a],total:1,next_cursor:null,complete:true};
    if(p.type.endsWith('/save_monitoring')) { if(reject) throw {code:'conflict'}; saved=scope([{...a,name:'Canonical name'}],1,true); return saved; }
    if(p.type.endsWith('/inventory')) return {schema_version:2,counts:{devices:0,entities:0,orphan_entities:0},areas:[],devices:[],orphan_entities:[]};
    throw Error('unexpected route');
  },true,()=>saved); await flush();
  card.shadowRoot.querySelector('#empty-manage-monitoring').click(); await flush();
  card.shadowRoot.querySelector('#select-source').click();
  try { await card.shadowRoot.querySelector('#save-monitoring').click(); } catch(e) { /* inspect observable dispatch below */ } await flush();
  assert.deepEqual(calls.filter(p=>p.type.endsWith('/save_monitoring')),[{type:'uninus_device_monitor/save_monitoring',expected_revision:0,entity_keys:['registry:opaque'],catalog_id:'cat'}]);
  assert.equal(card._monitoringDraft,null); assert.equal(card._monitoring.entities[0].name,'Canonical name');
  card.shadowRoot.querySelector('#monitor-tab-M').click(); await flush();
  card.shadowRoot.querySelector('#manage-monitoring').click(); await flush();
  assert.deepEqual([...card._monitoringDraft.keys],['registry:opaque']);
  const original=card._monitoringDraft; saved=scope(saved.entities,4,true); card._queueRefresh(true); await flush();
  reject=true; await card.shadowRoot.querySelector('#save-monitoring').click(); await flush();
  assert.equal(card._monitoringDraft,original); assert.equal(original.revision,1);
  assert.equal(calls.filter(p=>p.type.endsWith('/save_monitoring')).at(-1).expected_revision,1);
  assert.match(card.shadowRoot.innerHTML,/衝突/);
  card.disconnectedCallback();
});
test('Source2 rules bind only current selected opaque identity and Save retains monitored_key', async()=>{
  const a=row('opaque/key:a','sensor.a'); let stored=[];
  const {card,calls}=setup(p=>{
    if(p.type.endsWith('/inventory')) return invWithDevice();
    if(p.type.endsWith('/action_services')) return {services:[]};
    if(p.type.endsWith('/save_rule')) { stored=[p.rule]; return {schema_version:2,revision:1,rules:stored,alerts:[],available:true,error:null,action_mode:'registered_services',authorized_rule_ids:[]}; }
    throw Error('unexpected route');
  },true,()=>scope([a],1,true)); await flush();
  assert.ok(card._alertSnapshot, 'Source2 accepted rather than discarded as malformed');
  card.shadowRoot.querySelector('#monitor-tab-L').click(); await flush();
  card.shadowRoot.querySelector('#new-rule').click(); await flush();
  assert.match(card._ruleEditor(),/<select id="rule-monitored_key"/);
  assert.match(card._ruleEditor(),/opaque\/key:a/);
  assert.doesNotMatch(card._ruleEditor(),/sensor.private|data-rule-field="entity_id"/);
  Object.assign(card._ruleDraft,{id:'test',name:'Selected',monitored_key:a.key,entity_id:a.entity_id,threshold:'10'});
  await card._saveRule(); await flush();
  const sent=calls.find(p=>p.type.endsWith('/save_rule'));
  assert.equal(sent.rule.monitored_key,a.key); assert.equal(sent.rule.entity_id,'sensor.a');
  assert.equal(sent.expected_revision,0); assert.equal(sent.rule.action,null);
  card.disconnectedCallback();
});
test('registered service actions validate without execution, roundtrip target/data and reopen JSON fallback', async()=>{
  const a=row('opaque:a','sensor.a'); let revision=0, rules=[];
  const services=['persistent_notification.create','script.turn_on','notify.mobile_app_test'].map(service=>({service,name:service,description:'Registered service',fields:{},target:{},schema_checked:service!=='script.turn_on',supports_response:'none'}));
  const {card,calls}=setup(p=>{
    if(p.type.endsWith('/inventory')) return invWithDevice();
    if(p.type.endsWith('/action_services')) return {services};
    if(p.type.endsWith('/validate_action')) return {valid:true,schema_checked:false};
    if(p.type.endsWith('/save_rule')) { rules=[p.rule]; return {schema_version:2,revision:++revision,rules,alerts:[],available:true,error:null,action_mode:'registered_services',authorized_rule_ids:[p.rule.id]}; }
    throw Error('unexpected route '+p.type);
  },true,()=>scope([a],1,true)); await flush();
  card.shadowRoot.querySelector('#monitor-tab-L').click(); await flush();
  card.shadowRoot.querySelector('#new-rule').click(); await flush();
  assert.equal(calls.filter(p=>p.type.endsWith('/action_services')).length,1);
  for(const [service,target,data] of [['persistent_notification.create',{}, {message:'https://example.org/status',title:'Notice'}],['script.turn_on',{area_id:['lab'],floor_id:['floor']},{variables:{url:'https://example.org'}}],['notify.mobile_app_test',{}, {message:'Static notification'}]]) {
    if(!card._ruleDraft) card._editRule(0);
    Object.assign(card._ruleDraft,{id:'action',name:'Action',monitored_key:a.key,entity_id:a.entity_id,threshold:10,action_opt_in:true,service,target_json:JSON.stringify(target),data_json:JSON.stringify(data)});
    card._render();
    assert.match(card.shadowRoot.innerHTML,/rule-action-target/);
    assert.match(card.shadowRoot.innerHTML,/設備|實際/);
    await card._saveRule(); await flush();
    const sent=calls.filter(p=>p.type.endsWith('/save_rule')).at(-1);
    assert.deepEqual(sent.rule.action,{service,target,data});
    assert.deepEqual(calls.filter(p=>p.type.endsWith('/validate_action')).at(-1),{type:'uninus_device_monitor/validate_action',action:{service,target,data}});
    card._editRule(0);
    assert.equal(card._ruleDraft.service,service);
    assert.deepEqual(JSON.parse(card._ruleDraft.target_json),target);
    assert.deepEqual(JSON.parse(card._ruleDraft.data_json),data);
    assert.ok(card._alertSnapshot.authorized_rule_ids.includes('action'));
  }
  assert.equal(calls.some(p=>p.type==='call_service'),false);
  assert.doesNotMatch(card.shadowRoot.innerHTML,/>Test<|>Run<|測試執行/);
  card.disconnectedCallback();
});
test('entity-derived service names with leading digits load and save', async()=>{
  const a=row('opaque:a','sensor.a'); let revision=0, rules=[];
  const services=[{service:'script.1627266428150',name:'Numeric script',description:'Registered service',fields:{},target:{},schema_checked:false,supports_response:'none'}];
  const {card,calls}=setup(p=>{
    if(p.type.endsWith('/inventory')) return invWithDevice();
    if(p.type.endsWith('/action_services')) return {services};
    if(p.type.endsWith('/validate_action')) return {valid:true,schema_checked:false};
    if(p.type.endsWith('/save_rule')) { rules=[p.rule]; return {schema_version:2,revision:++revision,rules,alerts:[],available:true,error:null,action_mode:'registered_services',authorized_rule_ids:[p.rule.id]}; }
    throw Error('unexpected route '+p.type);
  },true,()=>scope([a],1,true)); await flush();
  card.shadowRoot.querySelector('#monitor-tab-L').click(); await flush();
  card.shadowRoot.querySelector('#new-rule').click(); await flush();
  assert.ok(card._actionServices,'catalog containing leading-digit service must load');
  assert.equal(card._actionServices[0].service,'script.1627266428150');
  Object.assign(card._ruleDraft,{id:'numeric',name:'Numeric',monitored_key:a.key,entity_id:a.entity_id,threshold:10,action_opt_in:true,service:'script.1627266428150',target_json:'{}',data_json:JSON.stringify({message:'x'})});
  card._render();
  await card._saveRule(); await flush();
  const sent=calls.filter(p=>p.type.endsWith('/save_rule')).at(-1);
  assert.deepEqual(sent.rule.action,{service:'script.1627266428150',target:{},data:{message:'x'}});
  card.disconnectedCallback();
});
test('rule conflict preserves original draft and CAS; empty scope is setup not websocket error', async()=>{
  const {card,calls}=setup(p=>{
    if(p.type.endsWith('/inventory')) return invWithDevice();
    if(p.type.endsWith('/action_services')) return {services:[]};
    if(p.type.endsWith('/save_rule')) throw {code:'conflict',message:'SECRET INTERNAL'};
    throw Error('unexpected');
  },true,()=>scope([row('opaque','sensor.a')],1,true)); await flush();
  card.shadowRoot.querySelector('#monitor-tab-L').click(); await flush();
  card._newRule(); await flush();Object.assign(card._ruleDraft,{id:'conflict',name:'Kept',threshold:'10',monitored_key:'opaque'});
  const draft=card._ruleDraft;await card._saveRule();await flush();
  assert.equal(card._ruleDraft,draft);assert.equal(card._ruleRevision,0);
  assert.match(card.shadowRoot.innerHTML,/衝突/);assert.doesNotMatch(card.shadowRoot.innerHTML,/SECRET/);
  assert.equal(calls.filter(p=>p.type.endsWith('/save_rule')).length,1);
  card.disconnectedCallback();
  const empty=setup(()=>{throw Error('unexpected');});await flush();
  assert.doesNotMatch(empty.card._content([]),/WebSocket error|Inventory unavailable|載入設備/);empty.card.disconnectedCallback();
});
for(const boundary of ['cancel','role','transport','scope','disconnect']) test(`catalog late response cannot restore after ${boundary}`,async()=>{
  let finish;const {card,calls}=setup(p=>p.type.endsWith('/monitoring_catalog')?new Promise(r=>finish=r):Promise.reject(Error('unexpected')));await flush();
  card.shadowRoot.querySelector('#empty-manage-monitoring').click();await flush();
  const old=card._monitoringDraft;
  if(boundary==='cancel')card.shadowRoot.querySelector('#cancel-monitoring').click();
  if(boundary==='role')card.hass={...card._hass,user:{id:'a'.repeat(32),is_admin:false}};
  if(boundary==='transport')card.hass={...card._hass,connection:{}};
  if(boundary==='scope')card.setConfig({area_ids:['new']});
  if(boundary==='disconnect')card.disconnectedCallback();
  finish({catalog_id:'late',rows:[row('late','sensor.secret')],total:1,next_cursor:null,complete:true});await flush();
  assert.notEqual(card._monitoringDraft,old);assert.doesNotMatch(card.shadowRoot.innerHTML,/sensor.secret/);
  assert.equal(calls.some(p=>p.type.endsWith('/save_monitoring')),false);card.disconnectedCallback();
});
for(const kind of ['duplicate','wrong-total','incomplete','over-cap','extra-field'])test(`catalog ${kind} fails closed before source bulk`,async()=>{
  const r=row('a','sensor.a');let page={catalog_id:'cat',rows:[r],total:1,next_cursor:null,complete:true};
  if(kind==='duplicate'){page.rows=[r,r];page.total=2;}if(kind==='wrong-total')page.total=2;
  if(kind==='incomplete')page.complete=false;if(kind==='over-cap')page.total=5001;if(kind==='extra-field')page.rows[0]={...r,source_domain:'mqtt'};
  const {card}=setup(p=>p.type.endsWith('/monitoring_catalog')?page:Promise.reject(Error('unexpected')));await flush();card.shadowRoot.querySelector('#empty-manage-monitoring').click();await flush();
  assert.equal(card._monitoringDraft.complete,false);assert.match(card.shadowRoot.innerHTML,/id="select-source"[^>]*disabled/);assert.equal(card._monitoringDraft.keys.size,0);card.disconnectedCallback();
});
test('nonadmin reads no administrative catalog, services, alerting or mutations; unsupported monitoring never falls back',async()=>{
  const {card,calls}=setup(()=>{throw Error('unexpected');},false);await flush();
  assert.deepEqual(calls,[{type:'uninus_device_monitor/monitoring'}]);assert.equal(card.shadowRoot.querySelector('#manage-monitoring'),null);assert.equal(card.shadowRoot.querySelector('#empty-manage-monitoring'),null);card.disconnectedCallback();
  const unsupported=setup(()=>{throw Error('unexpected');},true,()=>{throw {code:'unknown_command'};});unsupported.card.setConfig({entity_ids:['sensor.private']});await flush();
  assert.equal(unsupported.calls.some(p=>p.type.endsWith('/inventory')),false);assert.equal(unsupported.card._snapshot,null);assert.equal(unsupported.card._source,'inventory');unsupported.card.disconnectedCallback();
});
test('new-route denial purges common authority and late service metadata cannot leak across role change',async()=>{
  let finish;const {card,calls}=setup(p=>{
    if(p.type.endsWith('/action_services'))return new Promise(r=>finish=r);
    if(p.type.endsWith('/monitoring_catalog'))throw {code:'unauthorized'};
    if(p.type.endsWith('/inventory'))return {schema_version:2,devices:[],orphan_entities:[],areas:[]};
    throw Error('unexpected');
  },true,()=>scope([row('a','sensor.a')],1,true));await flush();card._newRule();await flush();
  card.shadowRoot.querySelector('#monitor-tab-M').click();await flush();
  card.shadowRoot.querySelector('#manage-monitoring').click();await flush();
  assert.equal(card._ruleDraft,null);assert.equal(card._monitoringDraft,null);assert.equal(card._canAlert(),false);assert.equal(card._operationsTimer,null);
  finish({services:[]});await flush();assert.equal(card._actionServices,null);
  const before=calls.length;card.hass={...card._hass};await flush();assert.equal(calls.length,before);card.disconnectedCallback();
});
test('unresolved scope write stays gated across role loss and late canonical save cannot restore UI',async()=>{
  let finish;const {card,calls}=setup(p=>{
    if(p.type.endsWith('/monitoring_catalog'))return {catalog_id:'cat',rows:[row('a','sensor.a')],total:1,next_cursor:null,complete:true};
    if(p.type.endsWith('/save_monitoring'))return new Promise(r=>finish=r);throw Error('unexpected');
  });await flush();card.shadowRoot.querySelector('#empty-manage-monitoring').click();await flush();card.shadowRoot.querySelector('#select-source').click();
  const writing=card._saveMonitoring();await flush();const old=card._scopeFlight;assert.ok(old);
  card.hass={...card._hass,user:{id:'a'.repeat(32),is_admin:false}};await flush();assert.equal(card._scopeFlight,old);assert.equal(card._monitoringDraft,null);
  card.hass={...card._hass,user:{id:'a'.repeat(32),is_admin:true}};await flush();await card._openMonitoring();assert.equal(card._monitoringDraft,null);
  finish(scope([row('a','sensor.a')],1,true));await writing;await flush();assert.equal(card._scopeFlight,null);assert.equal(card._monitoringDraft,null);assert.equal(card._monitoring.confirmed,false);assert.equal(calls.filter(p=>p.type.endsWith('/save_monitoring')).length,1);card.disconnectedCallback();
});
test('action static JSON permits URLs, rejects null target, collisions, template, depth, nodes and nonfinite',()=>{
  const card=new Card();assert.deepEqual(card._checkedAction({service:'script.turn_on',data:{url:'https://example.org'}}),{service:'script.turn_on',target:{},data:{url:'https://example.org'}});
  for(const value of [{service:'script.turn_on',target:null,data:{}},{service:'script.turn_on',target:{entity_id:'sensor.a'},data:{entity_id:'sensor.b'}},{service:'script.turn_on',data:{message:'{{x}}'}},{service:'script.turn_on',data:{a:Infinity}},{service:'script.turn_on',data:{values:Array(513).fill(1)}},{service:'script.turn_on',data:{text:'x'.repeat(16384)}},{service:'script.turn_on',data:{a:{b:{c:{d:{e:{f:{g:{h:{i:1}}}}}}}}}}])assert.throws(()=>card._checkedAction(value));
});
test('Source2 unselected rules are visibly suspended, Source1 is read-only, and new suspension reasons keep ack records readable',async()=>{
  const {card}=setup(p=>{if(p.type.endsWith('/inventory'))return invWithDevice();throw Error('unexpected');},true,()=>scope([{...row('old:key','sensor.old'),missing:true}],1,true));await flush();
  card.shadowRoot.querySelector('#monitor-tab-L').click();await flush();
  const rule={id:'old',name:'Old target',entity_id:'sensor.old',monitored_key:'old:key',enabled:true,operator:'above',threshold:1,minimum:null,maximum:null,duration_seconds:0,cooldown_seconds:0,severity:'warning',action:null};
  card._acceptAlertSnapshot({schema_version:2,revision:1,rules:[rule],alerts:[],available:true,error:null,action_mode:'registered_services',authorized_rule_ids:[]});card._render();
  assert.match(card.shadowRoot.innerHTML,/暫停.*未監控|來源.*暫停/);
  assert.match(card.shadowRoot.innerHTML,/id="new-rule"[^>]*disabled/);
  const at='2026-10-20T00:00:00+00:00';
  for(const reason of ['not_monitored','source_identity_changed'])assert.doesNotThrow(()=>card._validateOperations({schema_version:1,revision:0,source_revision:1,available:true,error:null,alerts:[{id:'b'.repeat(32),rule_id:'old',entity_id:'sensor.old',name:'Old',severity:'warning',status:'active',opened_at:at,updated_at:at,resolved_at:null,value:2,reason,action_status:'suppressed',condition_status:'active',acknowledgement:null}],audit:[]}));
  card.disconnectedCallback();
});
test('new authority starts fresh service discovery without waiting on stale read; metadata templates are descriptions only',async()=>{
  let finish, n=0;const {card,calls}=setup(p=>{
    if(p.type.endsWith('/action_services')){if(++n===1)return new Promise(r=>finish=r);return {services:[{service:'script.turn_on',name:'Script',description:'Example {{ example }}',fields:{example:{description:'{% description only %}'}},target:{},schema_checked:false,supports_response:'optional'}]};}
    if(p.type.endsWith('/inventory'))return {schema_version:2,devices:[],orphan_entities:[],areas:[]};throw Error('unexpected');
  },true,()=>scope([row('a','sensor.a')],1,true));await flush();card._newRule();await flush();
  card.hass={...card._hass,user:{id:'a'.repeat(32),is_admin:false}};card.hass={...card._hass,user:{id:'a'.repeat(32),is_admin:true}};await flush();card._newRule();await flush();
  assert.equal(calls.filter(p=>p.type.endsWith('/action_services')).length,2);
  assert.equal(card._actionServices[0].service,'script.turn_on');
  finish({services:[]});await flush();assert.equal(card._actionServices[0].service,'script.turn_on');card.disconnectedCallback();
});
test('monitoring unsupported message requires new backend and never exposes raw server diagnostics',async()=>{
  const {card}=setup(()=>{throw Error('unexpected');},true,()=>{throw {code:'unknown_command',message:'SECRET traceback'};});await flush();
  assert.match(card.shadowRoot.innerHTML,/新版後端|monitoring v2/);assert.doesNotMatch(card.shadowRoot.innerHTML,/SECRET|\[object Object\]/);card.disconnectedCallback();
});
module.exports={row,scope,setup,flush};
