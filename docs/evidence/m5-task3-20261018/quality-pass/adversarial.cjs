"use strict";
const assert=require('node:assert/strict');
const {Card}=require(process.env.REVIEW_REPO+'/tests/card-harness.cjs').installHarness();
const at='2026-10-18T00:00:00+00:00', actor='a'.repeat(32), incident='b'.repeat(32);
const source=()=>({id:incident,rule_id:'r1',entity_id:'sensor.temp',name:'Temperature',severity:'critical',status:'active',opened_at:at,updated_at:at,resolved_at:null,value:36,reason:'condition_met',action_status:'none'});
const feed=()=>({schema_version:1,revision:0,source_revision:0,available:true,error:null,alerts:[{...source(),condition_status:'active',acknowledgement:null}],audit:[]});
const rows=[];
for(const [field,value] of [['id',incident+'\n'],['rule_id','r1\n'],['entity_id','sensor.temp\n']]){
 const card=new Card(), input=feed();input.alerts[0][field]=value;
 let accepted=false;try{card._validateOperations(input);accepted=true;}catch{}
 rows.push({case:'strict '+field+' rejects trailing LF',accepted,expectedAccepted:false});
}
(async()=>{
 const card=new Card(), calls=[];const invalid=feed();invalid.alerts[0].id+='\n';
 card.setConfig({});card.hass={user:{id:actor,is_admin:true},connection:{connected:true},states:{},async callWS(p){calls.push(p);if(p.type.endsWith('/inventory'))return {schema_version:2,devices:[],orphan_entities:[],areas:[]};if(p.type.endsWith('/alerting'))return {schema_version:1,revision:0,available:true,error:null,rules:[],alerts:[source()],allowed_actions:[]};if(p.type.endsWith('/operations'))return invalid;throw {code:'invalid_format'};}};
 card.connectedCallback();await new Promise(r=>setImmediate(r));
 const installed=!!card._operationsSnapshot;await card._acknowledgeAlert(incident+'\n');
 rows.push({case:'malformed incident accepted by actual read and dispatched native mutation',installed,writes:calls.filter(p=>p.type==='call_service').map(p=>({alert_id_length:p.service_data.alert_id.length,hasLF:p.service_data.alert_id.endsWith('\n')}))});
 card.disconnectedCallback();console.log(JSON.stringify(rows,null,2));
})().catch(e=>{console.error(e);process.exitCode=1});
