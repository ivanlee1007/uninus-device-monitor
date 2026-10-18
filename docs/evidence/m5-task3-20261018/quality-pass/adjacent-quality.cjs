"use strict";
const assert=require('node:assert/strict');const {Card}=require(process.env.REVIEW_REPO+'/tests/card-harness.cjs').installHarness();
const actor='a'.repeat(32),incident='b'.repeat(32),at='2026-10-18T00:00:00+00:00';
const source=()=>({id:incident,rule_id:'r1',entity_id:'sensor.temp',name:'Temperature',severity:'critical',status:'active',opened_at:at,updated_at:at,resolved_at:null,value:36,reason:'condition_met',action_status:'none'});
const feed=()=>({schema_version:1,revision:0,source_revision:0,available:true,error:null,alerts:[{...source(),condition_status:'active',acknowledgement:null}],audit:[]});
const inv={schema_version:2,devices:[],orphan_entities:[],areas:[]};const tick=()=>new Promise(r=>setImmediate(r));
async function setup(){const card=new Card(),calls=[];card.setConfig({});const hass={user:{id:actor,is_admin:true},connection:{connected:true},states:{},async callWS(p){calls.push(p);return p.type.endsWith('/inventory')?inv:p.type.endsWith('/alerting')?{schema_version:1,revision:0,available:true,error:null,rules:[],alerts:[source()],allowed_actions:[]}:feed()}};card.hass=hass;card.connectedCallback();await tick();return{card,calls,hass};}
const rows=[];async function check(name,body){try{await body();rows.push({name,pass:true})}catch(e){rows.push({name,pass:false,error:String(e.stack)})}}
(async()=>{
for(const boundary of ['scope','role','user','connection'])for(const outcome of ['resolve','reject'])await check(`old operations read ${outcome} after ${boundary}`,async()=>{
 const {card,hass}=await setup();let resolve,reject,first=true;
 try{card.hass={...hass,callWS:p=>p.type.endsWith('/operations')&&first?new Promise((a,b)=>{first=false;resolve=a;reject=b}):hass.callWS(p)};const reading=card._loadOperations();
 if(boundary==='scope')card.setConfig({device_ids:['fresh']});if(boundary==='role')card.hass={...hass,user:{id:actor,is_admin:false}};if(boundary==='user')card.hass={...hass,user:{id:'c'.repeat(32),is_admin:true}};if(boundary==='connection')card.hass={...hass,connection:{connected:true}};
 await tick();const snapshot=card._operationsSnapshot,notice=card._permissionNotice,timer=card._operationsTimer;
 if(outcome==='resolve'){const stale=feed();stale.alerts[0].name='STALE';resolve(stale)}else reject({code:'unauthorized'});
 await reading;assert.equal(card._operationsSnapshot,snapshot);assert.equal(card._permissionNotice,notice);assert.equal(card._operationsTimer,timer);assert(!card.shadowRoot.innerHTML.includes('STALE'));
 }finally{card.disconnectedCallback()}
});
for(const field of ['id','rule_id','entity_id'])for(const suffix of ['\n','\r','\r\n','\u2028'])await check(`strict ${field} suffix ${JSON.stringify(suffix)}`,async()=>{const card=new Card(),s=feed();s.alerts[0][field]+=suffix;assert.throws(()=>card._validateOperations(s))});
for(const field of ['actor_user_id','request_id'])await check(`ack ${field} trailing LF`,async()=>{const card=new Card(),s=feed();s.alerts[0].status='acknowledged';s.alerts[0].acknowledgement={actor_user_id:actor,acknowledged_at:at,request_id:'c'.repeat(32)};s.alerts[0].acknowledgement[field]+='\n';assert.throws(()=>card._validateOperations(s))});
console.log(JSON.stringify(rows,null,2));process.exitCode=rows.some(r=>!r.pass)?1:0;
})().catch(e=>{console.error(e);process.exitCode=2});