"use strict";
const assert=require('node:assert/strict'),fs=require('node:fs');
const {Card}=require('C:/Users/ivanl/.hermes/cache/scratch/device-monitor-m4-live/tests/card-harness.cjs').installHarness();
const tick=()=>new Promise(r=>setImmediate(r));
const actor='a'.repeat(32), empty=()=>({schema_version:2,devices:[],orphan_entities:[],areas:[]});
const unhandled=[];process.on('unhandledRejection',e=>unhandled.push(String(e.stack??e)));
const results=[];
async function probe(name,body){const from=unhandled.length;try{await body();await tick();assert.equal(unhandled.length,from,unhandled.slice(from).join('\n'));results.push({name,status:'PASS'});}catch(e){results.push({name,status:'FAIL',error:e.stack});}}
(async()=>{
 for(const error of [{code:'unauthorized'},{code:'forbidden'},{error:{code:'forbidden'}},{code:'home_assistant_error',message:'Unauthorized'},{error:{code:'home_assistant_error',message:'Unauthorized'}}])await probe('public pre-config alerting denial '+JSON.stringify(error),async()=>{
  const card=new Card(),calls=[];const hass={user:{id:actor,is_admin:true},connection:{connected:true},states:{'sensor.safe':{state:'1',attributes:{friendly_name:'NEVER-REVIVE'}}},callWS(p){calls.push(p);return p.type.endsWith('/alerting')?Promise.reject(error):p.type.endsWith('/inventory')?Promise.resolve(empty()):Promise.reject(new Error('transport'));}};
  try{card.hass=hass;card.connectedCallback();await tick();assert.equal(card._deniedIdentity,actor);const notice=card._permissionNotice;assert.ok(notice);assert.equal(card._legacyAuthoritySafe,false);card.setConfig({entity_ids:['sensor.safe']});await tick();assert.equal(card._deniedIdentity,actor);assert.equal(card._permissionNotice,notice);assert.equal(card._legacyAuthoritySafe,false);assert.equal(card._canOperate(),false);assert.deepEqual(card._snapshot,empty());assert.equal(calls.filter(p=>p.type.endsWith('/alerting')).length,1);assert.equal(calls.filter(p=>p.type.endsWith('/inventory')).length,1);const n=calls.length;for(let i=0;i<10;i++){card.hass={...hass};card.setConfig({entity_ids:['sensor.safe']});}await tick();assert.equal(calls.length,n);assert.doesNotMatch(card.shadowRoot.innerHTML,/NEVER-REVIVE/);}finally{card.disconnectedCallback();}
 });
 const summary={total:results.length,passed:results.filter(r=>r.status==='PASS').length,failed:results.filter(r=>r.status==='FAIL').length,skipped:0};const output={summary,results,unhandled};fs.writeFileSync('C:/Users/ivanl/.hermes/cache/scratch/m5-t3-spec-readiness-review-saq9s_wi/original-adjacent-results.json',JSON.stringify(output,null,2));console.log(JSON.stringify(output,null,2));process.exitCode=summary.failed?1:0;
})().catch(e=>{console.error(e);process.exitCode=2;});
