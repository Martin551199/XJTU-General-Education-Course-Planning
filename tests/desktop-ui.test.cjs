const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const S=require('../dist/client/sync-core.js');
const base=JSON.parse(fs.readFileSync(require('node:path').join(__dirname,'../dist/client/data/catalog.json'),'utf8'));
function ui(ready=true,options={}){
  const nodes=new Map(),listeners={},calls=[],applied=[],messages=[];let opens=0;
  const element=id=>{if(!nodes.has(id))nodes.set(id,{textContent:'',hidden:true,disabled:false});return nodes.get(id);};
  const popup={closed:false,document:{body:{}},location:{href:'about:blank'},close(){this.closed=true;},focus(){},postMessage(x){messages.push(x);}};
  const app={bundled:base,current:()=>base,apply:x=>applied.push(x),showCatalog(){},reset(){}};
  const window={PlannerApp:app,SyncCore:S,xjtuSyncHelper(){},open:()=>{opens+=1;return popup;},addEventListener:(kind,fn)=>{listeners[kind]=fn;}};
  vm.runInNewContext(fs.readFileSync(require('node:path').join(__dirname,'../dist/client/sync-ui.js'),'utf8'),{window,document:{getElementById:element},navigator:{userAgent:options.userAgent||'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'},location:{origin:options.origin||'http://127.0.0.1:8766',protocol:(options.origin||'http://127.0.0.1:8766').split(':')[0]+':',hash:''},crypto:require('node:crypto').webcrypto,URLSearchParams,AbortSignal,setTimeout:()=>1,clearTimeout(){},fetch:async(path)=>{calls.push(path);return {ok:ready,json:async()=>({ready})};}});
  return {element,popup,calls,applied,messages,get opens(){return opens;},receive:x=>listeners.message(x)};
}
test('local sync starts the companion before navigating the new window',async()=>{
 const h=ui();await h.element('sync-open').onclick();assert.deepEqual(h.calls,['/api/sync-start']);assert.match(h.popup.location.href,/^http:\/\/127.0.0.1:8768\/sync.html#/);assert.equal(h.popup.closed,false);
});
test('unavailable companion closes placeholder instead of opening a connection-refused page',async()=>{
 const h=ui(false);await h.element('sync-open').onclick();assert.equal(h.popup.closed,true);assert.equal(h.popup.location.href,'about:blank');assert.equal(h.element('desktop-setup').open,true);assert.match(h.element('sync-status').textContent,/未能启动/);
});
test('mobile browsers show transfer tools without trying the Windows companion',async()=>{
 const h=ui(true,{origin:'https://xjtu-general-course-planner.example',userAgent:'Mozilla/5.0 (Linux; Android 16) MicroMessenger'});
 await h.element('sync-open').onclick();
 assert.equal(h.opens,0);assert.deepEqual(h.calls,[]);assert.equal(h.element('sync-transfer').hidden,false);assert.match(h.element('sync-status').textContent,/手机/);
});
test('desktop results require matching origin, window and nonce before automatic application',async()=>{
 const h=ui();await h.element('sync-open').onclick();const nonce=new URLSearchParams(h.popup.location.href.split('#')[1]).get('nonce');
 const payload={format:S.FORMAT,version:1,source:S.SOURCE,complete:true,scope:base.meta.scope,startedAt:new Date().toISOString(),capturedAt:new Date().toISOString(),total:1,pages:1,courses:[{...base.courses[0],enrolled:1,capacity:100,detailFresh:false,sourcePage:1}]};
 const data={type:'xjtu-desktop-result',nonce,payload},event={origin:'http://127.0.0.1:8768',source:h.popup,data};
 h.receive({...event,origin:'https://evil.example'});h.receive({...event,source:{}});h.receive({...event,data:{...data,nonce:'wrong'}});assert.equal(h.applied.length,0);
 h.receive(event);assert.equal(h.applied.length,1);assert.equal(h.messages.at(-1).applied,true);h.receive(event);assert.equal(h.applied.length,1);
});
