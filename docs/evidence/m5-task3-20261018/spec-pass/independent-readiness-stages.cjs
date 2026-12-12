const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {Card}=require('C:/Users/ivanl/.hermes/cache/scratch/device-monitor-m4-live/tests/card-harness.cjs').installHarness();
const turn=()=>new Promise(r=>setImmediate(r)), results=[], empty={schema_version:2,devices:[],orphan_entities:[],areas:[]};
async function probe(name,body){try{await body();results.push({name,status:'PASS'})}catch(e){results.push({name,status:'FAIL',error:e.stack})}}
(async()=>{
 const set=global.setTimeout,clear=global.clearTimeout;const timers=new Set();global.setTimeout=(callback,delay)=>{const t={callback,delay,unref(){}};timers.add(t);return t};global.clearTimeout=t=>timers.delete(t);
 try{
 for(const ready of ['none','hass-only','config-only'])await probe(`queue and direct: ${ready}`,async()=>{
  const c=new Card(),calls=[];const h={user:{id:'a'.repeat(32),is_admin:false},connection:{connected:true},states:{},callWS(p){calls.push(p);return Promise.resolve(empty)}};
  try{if(ready==='hass-only')c.hass=h;if(ready==='config-only')c.setConfig({});c.connectedCallback();const gen=c._generation,epoch=c._authorityEpoch;
   for(let i=0;i<20;i++){c._queueRefresh(i%2===0);await c._loadInventory(c._generation)}
   assert.equal(calls.length,0);assert.equal(timers.size,0);assert.equal(c._generation,gen);assert.equal(c._authorityEpoch,epoch);assert.equal(c._loading,false);assert.equal(c._activeGeneration,null);assert.equal(c._refreshNeeded,true);
   if(ready==='config-only')c.hass=h;else {if(ready==='none')c.hass=h;c.setConfig({})}await turn();assert.equal(calls.length,1);assert.deepEqual(c._snapshot,empty);assert.equal(c._refreshNeeded,false);
   c._refreshNeeded=false;await c._loadInventory(c._generation-1);assert.equal(c._refreshNeeded,false);assert.equal(calls.length,1);
  }finally{c.disconnectedCallback()}
 });
 for(const boundary of ['scope','transport','observed-reconnect','detach'])await probe(`captured deferred callback after ${boundary}`,async()=>{
  const c=new Card(),calls=[],h={user:{id:'a'.repeat(32),is_admin:false},connection:{connected:true},states:{},callWS(p){calls.push(p);return Promise.resolve(empty)}};
  try{c.setConfig({refresh_debounce:20});c.hass=h;c.connectedCallback();await turn();c._queueRefresh(false);const old=c._refreshTimer;assert.ok(old);assert.equal(timers.size,1);
   if(boundary==='scope')c.setConfig({area_ids:['new-scope'],refresh_debounce:20});
   if(boundary==='transport'){h.connection={connected:true};c.hass=h}
   if(boundary==='observed-reconnect'){h.connection.connected=false;c.hass=h;assert.equal(calls.length,1);h.connection.connected=true;c.hass=h}
   if(boundary==='detach'){c.disconnectedCallback();old.callback();await turn();assert.equal(calls.length,1);assert.equal(timers.size,0);c.connectedCallback()}
   await turn();assert.equal(calls.length,2);const gen=c._generation;old.callback();old.callback();await turn();assert.equal(calls.length,2);assert.equal(c._generation,gen);assert.equal(c._refreshTimer,null);assert.equal(timers.size,0);assert.deepEqual(c._snapshot,empty);
  }finally{c.disconnectedCallback()}
 });
 }finally{global.setTimeout=set;global.clearTimeout=clear}
 const out={total:results.length,passed:results.filter(r=>r.status==='PASS').length,failed:results.filter(r=>r.status==='FAIL').length,skipped:0,results};fs.writeFileSync(path.join(__dirname,'independent-readiness-stages.json'),JSON.stringify(out,null,2));console.log(JSON.stringify(out,null,2));process.exitCode=out.failed?1:0;
})().catch(e=>{console.error(e);process.exitCode=2});
