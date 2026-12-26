const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const S=require('../dist/client/sync-core.js');
const base=JSON.parse(fs.readFileSync(path.join(__dirname,'../dist/client/data/catalog.json'),'utf8'));

function packet(capturedAt=new Date(Date.parse(base.meta.capturedAt)+60*1000).toISOString()){
  const startedAt=new Date(Date.parse(capturedAt)-10*60*1000).toISOString();
  return {format:S.FORMAT,version:1,source:S.SOURCE,scope:base.meta.scope,startedAt,capturedAt,pages:1,total:1,complete:true,courses:[{...base.courses[0],sourcePage:1,detailFresh:false}]};
}

function harness({origin='https://planner.example',userAgent='Mozilla/5.0 (Linux; Android 16)',payload=packet(),current=base,responseStatus=200}={}){
  const nodes=new Map(),calls=[],applied=[];let legacy=0,shown=0,inserted;
  const button={textContent:'旧同步',disabled:false,onclick:()=>{legacy+=1;}};
  const status={textContent:''},summary={textContent:''},paragraphs=[{textContent:''},{textContent:''}];
  const setup={querySelector:()=>summary,querySelectorAll:()=>paragraphs};
  const fallback={before(node){inserted=node;}},transfer={hidden:false};
  for(const [id,value] of [['sync-open',button],['sync-status',status],['desktop-setup',setup],['sync-fallback',fallback],['sync-transfer',transfer]])nodes.set(id,value);
  const document={getElementById:id=>nodes.get(id),createElement:()=>({hidden:false,type:'',id:'',className:'',textContent:'',onclick:null})};
  const app={bundled:base,current:()=>current,apply:value=>applied.push(value),showCatalog:()=>{shown+=1;}};
  const window={PlannerApp:app,SyncCore:S};
  const fetch=async(url,options)=>{calls.push({url,options});return {ok:responseStatus===200,status:responseStatus,json:async()=>payload};};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../dist/client/sync-ui-cloud.js'),'utf8'),{window,document,navigator:{userAgent},location:{origin},fetch,AbortSignal,Date,console});
  return {button,status,summary,paragraphs,transfer,applied,calls,get legacy(){return legacy;},get shown(){return shown;},get inserted(){return inserted;}};
}

test('public mobile sync downloads, validates and applies the shared snapshot without a local helper',async()=>{
  const h=harness();await h.button.onclick();
  assert.equal(h.legacy,0);assert.equal(h.calls.length,1);assert.equal(h.calls[0].url,'/api/sync/latest');assert.equal(h.applied.length,1);assert.equal(h.shown,1);assert.equal(h.transfer.hidden,true);assert.equal(h.inserted.hidden,true);assert.match(h.status.textContent,/同步完成/);
});

test('local planner keeps its direct official helper path',async()=>{
  const h=harness({origin:'http://127.0.0.1:8766',userAgent:'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'});await h.button.onclick();
  assert.equal(h.legacy,1);assert.equal(h.calls.length,0);assert.equal(h.applied.length,0);
});

test('a shared snapshot older than the browser copy never downgrades course data',async()=>{
  const h=harness({payload:packet('2026-09-08T10:10:00Z')});await h.button.onclick();
  assert.equal(h.applied.length,0);assert.match(h.status.textContent,/已保留现有数据/);
});

test('cloud service errors leave the current courses unchanged',async()=>{
  const h=harness({responseStatus:503});await h.button.onclick();
  assert.equal(h.applied.length,0);assert.match(h.status.textContent,/暂时不可用/);assert.equal(h.button.disabled,false);
});
