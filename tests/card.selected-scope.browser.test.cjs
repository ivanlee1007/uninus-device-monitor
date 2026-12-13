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
    assert.deepEqual(result.escape,{closed:true,focus:result.start.invoker,writes:0});
    await evaluate(`fixture.start(${width})`);
    // Do not refill/refocus after input: every character must reach the same
    // connected native search inside the same open top-layer dialog.
    await evaluate(`(()=>{const c=fixture.card,q=s=>c.shadowRoot.querySelector(s);fixture.typing={input:q('#monitoring-search'),dialog:q('#monitoring-editor'),events:[],blurs:[]};fixture.typing.input.addEventListener('blur',e=>fixture.typing.blurs.push({trusted:e.isTrusted,related:e.relatedTarget?.id??null}));c.shadowRoot.addEventListener('input',e=>{if(e.target.id==='monitoring-search')fixture.typing.events.push({trusted:e.isTrusted,value:e.target.value});},true);fixture.typing.input.focus();})()`);
    const typingState=()=>evaluate(`(()=>{const c=fixture.card,q=s=>c.shadowRoot.querySelector(s),n=q('#monitoring-search');return {sameInput:n===fixture.typing.input,sameDialog:q('#monitoring-editor')===fixture.typing.dialog,open:q('#monitoring-editor').open,focus:c.shadowRoot.activeElement===n,value:n.value,caret:n.selectionStart,rows:q('.catalog-list').children.length,bulk:q('#select-source').textContent,events:fixture.typing.events,blurs:fixture.typing.blurs};})()`);
    result.typing=[];
    for(const [index,char] of [...'sensor'].entries()){
      await cdp.send('Input.dispatchKeyEvent',{type:'keyDown',key:char,code:'Key'+char.toUpperCase(),text:char,unmodifiedText:char,windowsVirtualKeyCode:char.toUpperCase().charCodeAt(0)});
      await cdp.send('Input.dispatchKeyEvent',{type:'keyUp',key:char,code:'Key'+char.toUpperCase(),windowsVirtualKeyCode:char.toUpperCase().charCodeAt(0)});
      if(index===2){await evaluate(`fixture.card.hass={...fixture.hass,states:{'sensor.typing':{state:'4'}}}`);await wait(30);}
      await wait(40); // Include native modal focus fixup after the input handler.
      const state=await typingState();result.typing.push(state);
      assert.deepEqual(state.blurs,[],`trusted character ${index+1} must not blur the native search`);
      assert.equal(state.focus,true,`trusted character ${index+1} must retain search focus`);
      assert.equal(state.sameInput,true);assert.equal(state.sameDialog,true);assert.equal(state.open,true);
      assert.equal(state.value,'sensor'.slice(0,index+1));assert.equal(state.caret,index+1);assert.equal(state.rows,1);
      assert.equal(state.events.length,index+1);assert.equal(state.events.at(-1).trusted,true);
    }
    await cdp.send('Input.insertText',{text:'z'});result.noMatch=await typingState();assert.equal(result.noMatch.rows,0);assert.match(result.noMatch.bulk,/0/);
    for(const type of ['keyDown','keyUp'])await cdp.send('Input.dispatchKeyEvent',{type,key:'Backspace',code:'Backspace',windowsVirtualKeyCode:8});
    assert.equal((await typingState()).value,'sensor');assert.equal((await typingState()).rows,1);
    // A middle-caret insertion must not jump to the end on a filtered rerender.
    for(const type of ['keyDown','keyUp'])await cdp.send('Input.dispatchKeyEvent',{type,key:'ArrowLeft',code:'ArrowLeft',windowsVirtualKeyCode:37});
    await cdp.send('Input.insertText',{text:'X'});result.middle=await typingState();assert.equal(result.middle.value,'sensoXr');assert.equal(result.middle.caret,6);assert.equal(result.middle.focus,true);assert.equal(result.middle.sameInput,true);assert.equal(result.middle.rows,0);
    await evaluate(`fixture.card.shadowRoot.querySelector('#cancel-monitoring').click()`);
    assert.deepEqual(await evaluate(`({closed:fixture.card._monitoringDraft===null,writes:fixture.calls.filter(p=>p.type.endsWith('/save_monitoring')).length})`),{closed:true,writes:0});
    await evaluate(`fixture.start(${width})`);
    result.filters=await evaluate(`(()=>{const c=fixture.card,q=s=>c.shadowRoot.querySelector(s),dialog=q('#monitoring-editor'),source=q('#monitoring-source'),list=q('.catalog-list');source.focus();source.value='unknown';source.dispatchEvent(new Event('change',{bubbles:true}));const empty=list.children.length;source.value='mqtt';source.dispatchEvent(new Event('change',{bubbles:true}));const checkbox=q('#monitoring-row-0');checkbox.focus();checkbox.click();const selected=checkbox.checked&&c._monitoringDraft.keys.size===1&&c.shadowRoot.activeElement===checkbox&&q('#monitoring-row-0')===checkbox;q('#clear-source').click();const cleared=!checkbox.checked&&c._monitoringDraft.keys.size===0;q('#select-source').click();return {empty,rows:list.children.length,selected,cleared,count:dialog.querySelector('[role="status"]').textContent,sameSource:q('#monitoring-source')===source,sameDialog:q('#monitoring-editor')===dialog,sameList:q('.catalog-list')===list};})()`);
    assert.deepEqual({...result.filters,count:undefined},{empty:0,rows:1,selected:true,cleared:true,count:undefined,sameSource:true,sameDialog:true,sameList:true});assert.match(result.filters.count,/1/);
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
    assert.deepEqual(result.calls.filter(p=>p.type.endsWith('/save_monitoring')),[{type:'uninus_device_monitor/save_monitoring',expected_revision:0,entity_keys:['registry:opaque'],catalog_id:'browser-cat'}]);
    await evaluate(`fixture.start(${width})`);
    await evaluate(`fixture.card.shadowRoot.querySelector('#monitoring-search').focus()`);
    await cdp.send('Input.insertText',{text:'private search'});
    result.denial=await evaluate(`(async()=>{const c=fixture.card,stale=c.shadowRoot.querySelector('#monitoring-search'),draft=c._monitoringDraft,ws=c._hass.callWS;c._hass.callWS=async p=>{if(p.type==='uninus_device_monitor/alerting')throw {code:'unauthorized'};return ws(p);};await c._loadAlerting();await fixture.tick();stale.dispatchEvent(new Event('input',{bubbles:true}));c._render(true);return {draftPurged:c._monitoringDraft===null,editorPurged:!c.shadowRoot.querySelector('#monitoring-editor'),oldDisconnected:!stale.isConnected,focusPurged:c.shadowRoot.activeElement!==stale,privatePurged:c._actionServices===null&&c._alertSnapshot===null,notResurrected:c._monitoringDraft!==draft,writes:fixture.calls.filter(p=>p.type.endsWith('/save_monitoring')).length};})()`);
    assert.deepEqual(result.denial,{draftPurged:true,editorPurged:true,oldDisconnected:true,focusPurged:true,privatePurged:true,notResurrected:true,writes:1});
    result.status='PASS';
  }catch(error){result.status='FAIL';result.error=String(error);throw error;}
  finally{
    fs.writeFileSync(path.join(out,'result.json'),JSON.stringify(result,null,2));fs.writeFileSync(path.join(out,'chrome.stderr.log'),stderr);
    if(cdp){try{await cdp.send('Browser.close');}catch{}cdp.close();}child.kill();await wait(200);try{fs.rmSync(profile,{recursive:true,force:true});}catch{}
    console.log('UI_PROOF',out);
  }
});
