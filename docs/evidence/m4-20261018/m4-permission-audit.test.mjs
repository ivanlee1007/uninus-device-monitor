import test from 'node:test';
import assert from 'node:assert/strict';
import { auditPermissions } from './m4-permission-audit.mjs';
const uid = '6eff1120f10c4a08abf7dba6861c08c4';
const user = {id:uid,name:'c003',is_admin:false,is_owner:false};
function fixture(identity=user, mode='deny') {
  const calls=[];
  return {calls, async callWS(command) {
    calls.push(command);
    if (command.type==='auth/current_user') return identity;
    if (command.type==='uninus_device_monitor/inventory') {
      if(mode==='no_inventory') throw {code:'unauthorized'};
      return {schema_version:2,devices:[]};
    }
    if(mode==='allow') return {rules:[{secret:'must-not-print'}]};
    throw {code:mode==='wrong_error'?'invalid_format':'unauthorized'};
  }};
}
test('three genuine unauthorized errors plus readable inventory are required',async()=>{
  const h=fixture();const r=await auditPermissions(h,uid);
  assert.equal(r.passed,true);assert.equal(r.checks.length,3);
  assert.equal(h.calls[2].rule.enabled,false);assert.equal(h.calls[2].rule.action,null);
});
for(const [label,identity,expected] of [
  ['admin',{...user,is_admin:true},uid],['owner',{...user,is_owner:true},uid],
  ['wrong user',{...user,id:'other'},uid],['missing expected identity',user,''],
])test(label+' cannot execute mutation probes',async()=>{
  const h=fixture(identity);const r=await auditPermissions(h,expected);
  assert.equal(r.passed,false);assert.equal(h.calls.length,1);
});
test('unexpected success fails without printing protected data',async()=>{
  const r=await auditPermissions(fixture(user,'allow'),uid);
  assert.equal(r.passed,false);assert.ok(!JSON.stringify(r).includes('must-not-print'));
});
test('validation errors cannot masquerade as permission denial',async()=>{
  assert.equal((await auditPermissions(fixture(user,'wrong_error'),uid)).passed,false);
});
test('denied inventory does not pass normal nonadmin access gate',async()=>{
  assert.equal((await auditPermissions(fixture(user,'no_inventory'),uid)).passed,false);
});
