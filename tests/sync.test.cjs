const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const S=require('../dist/client/sync-core.js'),P=require('../dist/client/engine.js'),helper=require('../dist/client/school-helper.js');
const base=JSON.parse(fs.readFileSync(require('node:path').join(__dirname,'../dist/client/data/catalog.json'),'utf8'));
function packet(){return {format:S.FORMAT,version:1,source:S.SOURCE,scope:base.meta.scope,startedAt:base.meta.capturedAt,capturedAt:new Date(Date.parse(base.meta.capturedAt)+60*1000).toISOString(),pages:1,total:1,complete:true,courses:[{...base.courses.find(c=>c.enrolled!==null&&!c.full),sourcePage:1,detailFresh:false}]};}
test('sync replaces changed capacity and schedules, adds/removes courses and recomputes reviews',()=>{
  const p=packet();p.courses[0].capacity=500;p.courses[0].enrolled=12;p.courses[0].scheduleText=['9-16周 星期一 1-2节 主楼'];
  const result=S.merge(p,base);assert.equal(result.courses.length,1);assert.equal(result.courses[0].remaining,488);assert.equal(result.meta.classes,1);assert.equal(result.courses[0].scheduleText[0],p.courses[0].scheduleText[0]);
  assert.equal(result.courses[0].reviewScore,base.courses.find(c=>c.id===p.courses[0].id).reviewScore);assert.equal(S.diff(base.courses,result.courses).removed,base.courses.length-1);assert.equal(S.diff(base.courses,result.courses).changed,1);
});
test('sync rejects incomplete, duplicate, malformed and foreign-origin datasets',()=>{
  for(const mutate of [p=>p.complete=false,p=>p.total=2,p=>{p.total=2;p.courses.push(p.courses[0]);},p=>p.source='https://example.org',p=>p.courses[0].capacity=-1,p=>p.courses[0].credits=null,p=>p.courses[0].scheduleText='wrong',p=>p.capturedAt='not a date']){const p=packet();mutate(p);assert.throws(()=>S.validate(p));}
});
test('allowlist strips credentials, student identity and personal selection fields',()=>{
  const p=packet();p.token='secret';Object.assign(p.courses[0],{selected:true,siteConflict:true,studentCode:'private',cookie:'secret',conflictDesc:'private class'});
  const value=JSON.stringify(S.validate(p));for(const bad of ['secret','private','selected','siteConflict','studentCode','cookie','conflictDesc'])assert.ok(!value.includes(bad),bad);
});
test('fresh details override historical metadata; unavailable details are explicitly dated',()=>{
  const p=packet();const old=S.merge(p,base).courses[0];assert.equal(old.detailStatus,'历史参考，详情未刷新');assert.equal(old.detailCapturedAt,base.meta.capturedAt);
  Object.assign(p.courses[0],{detailFresh:true,department:'管理学院',exam:'论文',detailText:'课程号:测试\n开课单位:管理学院'});const fresh=S.merge(p,base).courses[0];assert.equal(fresh.exam,'论文');assert.equal(fresh.detailStatus,'本次同步');assert.ok(fresh.coreGroups.includes('经管类'));
});
test('full vs unknown enrollment remain distinguishable after sync',()=>{
  const p=packet();p.courses[0].enrolled=null;p.courses[0].full=true;assert.equal(S.merge(p,base).courses[0].remaining,0);p.courses[0].full=false;assert.equal(S.merge(p,base).courses[0].remaining,null);
});
test('updated schedule affects planner exclusion immediately',()=>{
  const p=packet();p.courses[0].scheduleText=['1-16周 星期一 1-2节 A'];const c=P.prepare(S.merge(p,base).courses[0]);assert.ok(P.eligible(c,{completed:[],retained:[],busy:['1-1-1']},[c]).includes('与没空时段冲突'));
});
function harness(mode='ok',desktop=false,detailCache=null){
  const nodes=new Map(),posted=[],calls=[],detailFetches=[],timers=new Set();
  function element(tag){return {tag,style:{},children:[],textContent:'',hidden:false,append(...xs){this.children.push(...xs);},remove(){},click(){this.onclick?.();}};}
  nodes.set('publicBody',element('div'));nodes.set('publicSpan',{innerText:base.meta.scope+' 切换'});
  const document={getElementById:id=>nodes.get(id),createElement:element,body:{append(el){nodes.set(el.id,el);}}};
  const records=Array.from({length:11},(_,i)=>({courseNumber:'CORE900'+String(i).padStart(3,'0'),courseIndex:'01',courseName:'测试课'+i,teacherName:'教师',publicCourseTypeName:'基础通识类核心课',courseSection:'科学探索与技术创新',credit:2,classCapacity:100,numberOfFirstVolunteer:20,teachingPlace:'1-5周(单),7-8周 星期二 7-8节 A,1-5周(单),7-8周 星期四 9-10节 B',hours:32,isFull:'0',token:'must-not-export',studentCode:'must-not-export',isChoose:'1',conflictDesc:'must-not-export'}));
  let aborted=false;
  const window={queryPublicCourse(param){const q=JSON.parse(param.querySetting),page=+q.pageNumber;calls.push(q);let r={code:'1',totalCount:mode==='changed'&&page===1?12:11,dataList:records.slice(page*10,page*10+10)};if(mode==='duplicate'&&page===1)r.dataList=[records[0]];if(mode==='auth')r={code:'302'};return {done(fn){queueMicrotask(()=>fn(r));return this;},fail(){return this;},abort(){aborted=true;}};},buildQueryTCParam(){return {querySetting:JSON.stringify({data:{teachingClassType:'XGXK',studentCode:'must-not-export',checkCapacity:'1',queryContent:'filter'},pageSize:'10',pageNumber:'7'})};},open(){if(desktop&&mode==='rendered'){const win={closed:false,document:{body:{innerText:''}},close(){this.closed=true;}};win.location={origin:S.SOURCE,set href(value){win.document.body.innerText='课程号:'+new URL(value).searchParams.get('courseNum')+'\n开课单位:管理学院\n考试类型:论文';}};return win;}if(desktop)throw Error('Desktop mode must not open receiver windows');return {closed:false,postMessage(m,origin){posted.push({m,origin});}};},addEventListener(){},removeEventListener(){}};
  if(detailCache!==null)window.__xjtuPlannerDetailCache=detailCache;
  class DOMParser{parseFromString(s){return {body:{textContent:s.replace(/<[^>]*>/g,'')},querySelectorAll(){return [];}};}}
  const context={window,document,location:{origin:S.SOURCE,pathname:'/xsxkapp/sys/xsxkapp/*default/grablessons.do'},alert:t=>{throw Error(t);},DOMParser,crypto:require('node:crypto').webcrypto,AbortController,URL,Blob,fetch:async url=>{detailFetches.push(url);return {ok:mode!=='rendered',text:async()=>'<div>课程号:CORE900000\n开课单位:机械工程学院\n考试类型:开卷</div>'};},setTimeout(fn,ms){const t=setTimeout(fn,ms<=300?0:ms);timers.add(t);return t;},clearTimeout, setInterval(fn,ms){const t=setInterval(fn,ms);timers.add(t);return t;},clearInterval,queueMicrotask,console};
  window.__xjtuPlannerEmit=m=>posted.push({m:{...m,type:'xjtu-sync-'+m.type},origin:'local'});
  vm.runInNewContext('('+helper.toString()+')("https://planner.example",'+desktop+')',context);
  const panel=nodes.get('xjtu-planner-sync-panel');return {run:()=>panel.children[2].onclick(),status:()=>panel.children[1].textContent,calls,detailFetches,posted,cleanup:()=>{for(const t of timers){clearTimeout(t);clearInterval(t);}},aborted:()=>aborted};
}
test('official helper walks all backend pages, clears filters and exports only course data',async()=>{
  const h=harness();try{await h.run();const r=h.posted.find(x=>x.m.type==='xjtu-sync-result');assert.ok(r,h.status());assert.equal(r.origin,'https://planner.example');assert.equal(r.m.payload.total,11);assert.equal(r.m.payload.pages,2);assert.equal(h.calls[0].pageSize,'100');assert.equal(h.calls[0].data.queryContent,'');assert.equal(h.calls[0].data.checkCapacity,'');assert.equal(h.calls[1].pageNumber,'1');assert.ok(!JSON.stringify(r.m).includes('must-not-export'));const c=r.m.payload.courses[0];assert.equal(c.scheduleText.length,2);assert.equal(c.scheduleText[0],'1-5周(单),7-8周 星期二 7-8节 A');assert.ok(c.detailFresh);assert.equal(c.department,'机械工程学院');assert.equal(S.validate(JSON.parse(JSON.stringify(r.m.payload))).total,11);}finally{h.cleanup();}
});

test('desktop sync reuses cached details and skips per-course detail requests',async()=>{
 const cache=Object.fromEntries(Array.from({length:11},(_,i)=>['CORE900'+String(i).padStart(3,'0'),{department:'缓存学院',exam:'考查',detailText:'历史详情'}]));
 const h=harness('ok',true,cache);
 try{await new Promise((resolve,reject)=>{let ticks=0;const timer=setInterval(()=>{if(h.posted.some(x=>['xjtu-sync-result','xjtu-sync-error'].includes(x.m.type))){clearInterval(timer);resolve();}else if(++ticks>200){clearInterval(timer);reject(Error('No automatic completion'));}},10);});
 const result=h.posted.find(x=>x.m.type==='xjtu-sync-result');assert.ok(result,h.status());assert.equal(h.detailFetches.length,0);assert.ok(result.m.payload.courses.every(c=>!c.detailFresh&&c.department==='缓存学院'));
 }finally{h.cleanup();}
});
test('helper refuses changed totals, repeated pages and expired login without exporting partial data',async()=>{
  for(const mode of ['changed','duplicate','auth']){const h=harness(mode);try{await h.run();assert.ok(h.posted.some(x=>x.m.type==='xjtu-sync-error'));assert.ok(!h.posted.some(x=>x.m.type==='xjtu-sync-result'));}finally{h.cleanup();}}
});
test('bookmark URL round-trips to executable JavaScript without losing comment newlines',()=>{
  const url='javascript:'+encodeURIComponent('('+helper.toString()+')('+JSON.stringify('https://planner.example')+');void 0');
  assert.ok(url.length<64000);assert.doesNotThrow(()=>new vm.Script(decodeURIComponent(url.slice(11))));
});
test('unknown capacity, unknown modules and times outside the planner grid never yield automatic wishes',()=>{
  const c=P.prepare({...packet().courses[0],remaining:null,reviewScore:null});assert.ok(P.eligible(c,{completed:[],retained:[]},[c]).includes('课程余量待确认'));
  c.module='未定义模块';assert.ok(P.eligible(c,{completed:[],retained:[]},[c]).includes('课程模块待确认'));
  const late=P.prepare({...c,remaining:20,scheduleText:['17-18周 星期一 13-14节 A']});assert.ok(P.eligible(late,{completed:[],retained:[]},[late]).includes('超出当前课表可安排范围'));
});

test('desktop helper starts without extra clicks and returns a complete dataset through the local binding',async()=>{
 const h=harness('ok',true);
 try{await new Promise((resolve,reject)=>{let ticks=0;const timer=setInterval(()=>{if(h.posted.some(x=>['xjtu-sync-result','xjtu-sync-error'].includes(x.m.type))){clearInterval(timer);resolve();}else if(++ticks>200){clearInterval(timer);reject(Error('No automatic completion'));}},10);});
 const result=h.posted.find(x=>x.m.type==='xjtu-sync-result');assert.ok(result,h.status());assert.equal(result.origin,'local');assert.equal(S.validate(JSON.parse(JSON.stringify(result.m.payload))).total,11);
 }finally{h.cleanup();}
});

test('desktop detail fallback reads rendered official course text after a navigation',async()=>{
 const h=harness('rendered',true);
 try{await new Promise((resolve,reject)=>{let ticks=0;const timer=setInterval(()=>{if(h.posted.some(x=>['xjtu-sync-result','xjtu-sync-error'].includes(x.m.type))){clearInterval(timer);resolve();}else if(++ticks>200){clearInterval(timer);reject(Error('No completion'));}},10);});
 const result=h.posted.find(x=>x.m.type==='xjtu-sync-result');assert.ok(result,h.status());assert.ok(result.m.payload.courses.every(c=>c.detailFresh&&c.department==='管理学院'&&c.exam==='论文'));
 }finally{h.cleanup();}
});
