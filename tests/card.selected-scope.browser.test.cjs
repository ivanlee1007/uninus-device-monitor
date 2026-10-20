'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),{spawn}=require('node:child_process'),{pathToFileURL}=require('node:url'),crypto=require('node:crypto');
const wait=ms=>new Promise(r=>setTimeout(r,ms));
function connect(url){return new Promise((resolve,reject)=>{const ws=new WebSocket(url),pending=new Map();let id=0;ws.onopen=()=>resolve({send(method,params={}){return new Promise((yes,no)=>{pending.set(++id,{yes,no});ws.send(JSON.stringify({id,method,params}));});},close(){ws.close();}});ws.onerror=reject;ws.onmessage=e=>{const m=JSON.parse(e.data),p=pending.get(m.id);if(p){pending.delete(m.id);m.error?p.no(Error(JSON.stringify(m.error))):p.yes(m.result);}};});}
for(const width of [430,1920]) test(`synthetic native HA event-contract shipped Card ${width}px keyboard, focus, save/reopen and no overflow`,{timeout:60000},async()=>{
  assert.equal(process.env.REQUIRE_BROWSER,'1','required browser mode must be explicit');
  assert.equal(process.env.BROWSER_PATH_ONLY,'1');
  const browser=process.env.CHROME_PATH;assert.ok(browser&&fs.existsSync(browser),'configured Chrome required');
  const base=process.env.CARD_SCOPE_PROOF_DIR||path.join(process.env.TMPDIR,'card-scope-browser-'+Date.now());
  const out=path.join(base,String(width));fs.mkdirSync(out,{recursive:true});
  const files=['custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js','tests/card.selected-scope.browser.test.cjs','tests/card.selected-scope.browser.html'];
  const hashes={};for(const file of files){const b=fs.readFileSync(path.resolve(__dirname,'..',file));fs.writeFileSync(path.join(out,path.basename(file)),b);hashes[file]=crypto.createHash('sha256').update(b).digest('hex');}
  fs.writeFileSync(path.join(out,'before.json'),JSON.stringify({date:new Date().toISOString(),node:process.version,hashes,command:process.argv},null,2));
  const profile=fs.mkdtempSync(path.join(process.env.TMPDIR,'card-selected-chrome-'));
  const child=spawn(browser,['--headless','--disable-gpu','--no-sandbox','--allow-file-access-from-files','--remote-debugging-port=0',`--user-data-dir=${profile}`,`--window-size=${Math.max(width+100,520)},1100`,'about:blank'],{stdio:['ignore','pipe','pipe']});
  let stderr='';child.stderr.on('data',b=>stderr+=b.toString());let cdp;const result={width};
  try{
    const active=path.join(profile,'DevToolsActivePort');for(let i=0;i<200&&!fs.existsSync(active);i++)await wait(50);assert.ok(fs.existsSync(active),stderr);
    const port=Number(fs.readFileSync(active,'utf8').split('\n')[0]);
    const targets=await fetch(`http://127.0.0.1:${port}/json/list`).then(r=>r.json());cdp=await connect(targets.find(p=>p.type==='page').webSocketDebuggerUrl);
    await cdp.send('Page.enable');await cdp.send('Runtime.enable');
    const evaluate=async expression=>{const r=await cdp.send('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value;};
    await cdp.send('Page.navigate',{url:pathToFileURL(path.resolve(__dirname,'card.selected-scope.browser.html')).href});
    for(let i=0;i<100;i++){if(await evaluate('!!window.fixture?.start'))break;await wait(50);}
    result.start=await evaluate(`fixture.start(${width})`);assert.equal(result.start.modal,true);
    // Real Chrome keyboard Escape cancels without a write and restores invoker.
    await cdp.send('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});await cdp.send('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});await wait(40);
    result.escape=await evaluate(`({closed:fixture.card._monitoringDraft===null,focus:fixture.card.shadowRoot.activeElement?.id,writes:fixture.calls.filter(p=>p.type.endsWith('/save_monitoring')).length})`);
    assert.deepEqual(result.escape,{closed:true,focus:'manage-monitoring',writes:0});
    await evaluate(`fixture.start(${width})`);
    result.catalogFocus=await evaluate('fixture.catalogRefresh()');assert.deepEqual(result.catalogFocus,{sameSearch:true,sameDialog:true,focus:true,value:'sensor',selection:1,geometry:{dialog:0,list:0}});
    result.selected=await evaluate('fixture.select()');
    assert.equal(result.selected.native,true);assert.equal(result.selected.fallback,false);
    assert.equal(result.selected.value,'persistent_notification.create','native service picker binds default value');
    result.chosen=await evaluate('fixture.choose()');assert.equal(result.chosen.service,'script.turn_on','native service selection updates draft');
    result.invalid=await evaluate('fixture.invalidNative()');assert.deepEqual(result.invalid,{writes:0,draftRetained:true});
    result.focus=await evaluate('fixture.refresh()');assert.deepEqual(result.focus,{sameForm:true,sameControl:true,focus:true,draft:{entity_id:['script.new_target']},nativeHass:true});
    result.geometry=await evaluate('fixture.geometry()');assert.equal(result.geometry.width,width);assert.deepEqual(result.geometry.overflow,[]);assert.equal(result.geometry.document,0);
    // Real keyboard Tab must leave the native target and reach data, not lose focus.
    await cdp.send('Input.dispatchKeyEvent',{type:'keyDown',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});await cdp.send('Input.dispatchKeyEvent',{type:'keyUp',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});
    result.tab=await evaluate("fixture.card.shadowRoot.activeElement?.tagName");assert.equal(result.tab,'TEXTAREA');
    const shot=await cdp.send('Page.captureScreenshot',{format:'png',captureBeyondViewport:true});fs.writeFileSync(path.join(out,'native-form.png'),Buffer.from(shot.data,'base64'));
    result.saved=await evaluate('fixture.save()');assert.deepEqual(result.saved.saved.action,{service:'script.turn_on',target:{entity_id:['script.new_target']},data:{variables:{url:'https://example.org'}}});
    assert.deepEqual(result.saved.reopen,{action:'script.turn_on',target:{entity_id:['script.new_target']},data:{variables:{url:'https://example.org'}}});assert.equal(result.saved.staleIgnored,true);assert.deepEqual(result.saved.errors,[]);
    result.calls=await evaluate('fixture.calls');assert.equal(result.calls.some(p=>p.type==='call_service'),false);
    result.status='PASS';
  }catch(error){result.status='FAIL';result.error=String(error);throw error;}
  finally{
    fs.writeFileSync(path.join(out,'result.json'),JSON.stringify(result,null,2));fs.writeFileSync(path.join(out,'chrome.stderr.log'),stderr);
    if(cdp){try{await cdp.send('Browser.close');}catch{}cdp.close();}child.kill();await wait(200);try{fs.rmSync(profile,{recursive:true,force:true});}catch{}
    console.log('UI_PROOF',out);
  }
});
