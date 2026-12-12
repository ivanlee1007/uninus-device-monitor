import os,sys,json,hashlib,subprocess,re
from pathlib import Path
root=Path(__file__).parent
repo=root/'exact-index'
node='C:/Users/ivanl/.hermes/cache/scratch/selected-node20-compat-mgjo80x5/node.exe'
chrome='C:/Users/ivanl/AppData/Local/ms-playwright/chromium-1248/chrome-win64/chrome.exe'
gates=[('contracts',[node,'--test','--test-reporter=tap','tests/card.test.cjs','tests/card.selected-scope.test.cjs'],192),('browser',[node,'--experimental-websocket','--test','--test-reporter=tap','tests/card.geometry.test.cjs','tests/card.selected-scope.browser.test.cjs'],5)]
for pin in ['2026.9.1','2026.10.2']:
 gates.append(('native-'+pin,['uv','run','--no-project','--offline','--python','3.14','--with','homeassistant=='+pin,'python','-m','unittest','-v','test_selected_scope_card_wire','test_rule_notifications_card_wire','test_card_operations_bridge'],23))
results={}
for name,cmd,count in gates:
 out=root/name;out.mkdir();tmp=out/'tmp';tmp.mkdir();env=os.environ.copy()
 for k in ['CARD_SCOPE_PROOF_DIR','CARD_BRIDGE_CAPTURE','RULE_CARD_CAPTURE','SELECTED_WIRE_CAPTURE']:env.pop(k,None)
 env.update(NODE=node,CHROME_PATH=chrome,REQUIRE_BROWSER='1',BROWSER_PATH_ONLY='1',TMPDIR=str(tmp),TEMP=str(tmp),TMP=str(tmp),PYTHONNOUSERSITE='1',PYTHONPATH=os.pathsep.join(map(str,[repo,repo/'tests',repo/'tests/ha_framework'])))
 before={'command':cmd,'cwd':str(repo),'env':{k:env.get(k) for k in ['NODE','CHROME_PATH','REQUIRE_BROWSER','TMPDIR','TEMP','TMP','PYTHONPATH','CARD_SCOPE_PROOF_DIR','CARD_BRIDGE_CAPTURE','RULE_CARD_CAPTURE','SELECTED_WIRE_CAPTURE']},'index_map_sha256':hashlib.sha256((root/'index-map.json').read_bytes()).hexdigest()}
 (out/'before.json').write_text(json.dumps(before,indent=2))
 with (out/'raw.log').open('wb') as log:
  proc=subprocess.Popen(cmd,cwd=repo,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
  try:rc=proc.wait(timeout=300)
  except subprocess.TimeoutExpired:
   subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F']);rc=124
 text=(out/'raw.log').read_text(errors='replace');ok=False
 if name.startswith('native'):
  ok=bool(re.search(r'Ran '+str(count)+r' tests',text) and re.search(r'^OK\s*$',text,re.M))
 else:
  ok=all(re.search(r'^# '+k+' '+str(v)+r'\s*$',text,re.M) for k,v in [('tests',count),('pass',count),('fail',0),('cancelled',0),('skipped',0)])
 result={**before,'rc':rc,'expected_tests':count,'summary_verified':ok,'raw_sha256':hashlib.sha256((out/'raw.log').read_bytes()).hexdigest()};(out/'result.json').write_text(json.dumps(result,indent=2));results[name]=result;(root/'gate-results.json').write_text(json.dumps(results,indent=2));print(name,rc,count,ok,flush=True)
 if rc or not ok:sys.exit(rc or 1)
