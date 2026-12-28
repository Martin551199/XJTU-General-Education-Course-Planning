const test=require('node:test'), assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const P=require('../dist/client/engine.js');
const DATA=JSON.parse(fs.readFileSync(path.join(__dirname,'../dist/client/data/catalog.json'),'utf8'));
const cs=DATA.courses.map(P.prepare);
const state=()=>({cohort:2026,target:2,completed:[],busy:[],retained:[],respectSiteConflict:true,avoidNegative:true,allowPractice:false});
const c=(name,module,type='elective')=>({code:name,name,module,type,credits:2,coreGroups:type==='core'?['创新类']:[],entrepreneurship:false});
test('all 379 classes, 268 courses, 4 pages and 65 core course departments are present',()=>{
  assert.equal(cs.length,379);assert.equal(new Set(cs.map(x=>x.id)).size,379);assert.equal(new Set(cs.map(x=>x.code)).size,268);
  assert.equal(DATA.meta.pages,4);assert.equal(DATA.meta.coreDetailCount,65);
  assert.deepEqual([...new Set(cs.map(x=>x.sourcePage))].sort((a,b)=>a-b),Array.from({length:4},(_,i)=>i+1));assert.ok(cs.filter(x=>x.type==='core').every(x=>x.department));
  assert.equal(cs.filter(x=>x.timeUnknown).length,0);
});
test('parses split weeks, odd/even ranges and alternate period notation',()=>{
  assert.deepEqual(P.weeks('1-5周(单),7-8周'),[1,3,5,7,8]);
  assert.deepEqual(P.weeks('9-10周,12-16周(双)'),[9,10,12,14,16]);
  const x=P.parseSession('1-2周,4-8周(双) 星期日 第5节-第8节 东2-330');
  assert.deepEqual(x.weeks,[1,2,4,6,8]);assert.equal(x.day,7);assert.equal(x.start,5);assert.equal(x.end,8);
  assert.equal(P.parseSession('时间待定'),null);
});
test('overlap requires the same weeks, days and periods including endpoint',()=>{
  const a=P.parseSession('1-8周 星期一 9-10节 A'),b=P.parseSession('9-16周 星期一 9-10节 B');
  assert.equal(P.overlaps(a,b),false);
  assert.equal(P.overlaps(a,P.parseSession('8-16周 星期一 10-11节 B')),true);
  assert.equal(P.overlaps(a,P.parseSession('1-8周 星期一 11-12节 B')),false);
  assert.equal(P.overlaps(P.parseSession('1-7周(单) 星期一 9-10节 A'),P.parseSession('2-8周(双) 星期一 9-10节 B')),false);
});
test('past courses deduplicate by name or code and module cap is checked',()=>{
  const a=c('A',P.MODULES[0]),b=c('B',P.MODULES[0]),z=c('C',P.MODULES[0]);
  assert.equal(P.audit([a,{...a,code:'OTHER'},b,z]).violations.length,1);
  assert.equal(P.audit([a,{...a,code:'OTHER'}]).elective,2);
});
test('core category overlap never double counts a single course',()=>{
  const a={...c('A',P.MODULES[4],'core'),coreGroups:['经管类','创新类']};
  let r=P.audit([a]);assert.equal(Object.values(r.groups).reduce((s,v)=>s+v,0),2);
  const b={...c('B',P.MODULES[0],'core')},d={...c('D',P.MODULES[2],'core'),coreGroups:['艺术类']};
  r=P.audit([a,b,d]);assert.deepEqual(r.groups,{'经管类':2,'艺术类':2,'创新类':2});assert.equal(r.complete,false);
  assert.ok(!r.items.some(i=>i.key==='energy'||i.label.includes('能源互联网')));
});
test('external innovation credits do not become general course credits',()=>{
  const a={...c('电子系统创新设计与实践','', 'external'),entrepreneurship:true};
  const r=P.audit([a]);assert.equal(r.entrepreneurship,2);assert.equal(r.core+r.elective,0);
  assert.ok(!P.audit([a],2023).items.some(i=>i.key==='entrepreneurship'));
});
test('full and unknown enrollment remain distinct from exact counts',()=>{
  const full=cs.find(c=>c.full)||{full:true,enrolled:null,capacity:120,remaining:0};assert.equal(full.enrolled,null);assert.equal(full.remaining,0);assert.equal(P.pressure(full).label,'已满');
  assert.ok(cs.some(c=>c.enrolled===0&&c.remaining>0));
  assert.equal(P.pressure({full:false,enrolled:90,capacity:100,remaining:10}).label,'较难');
  assert.equal(P.pressure({full:false,enrolled:10,capacity:100,remaining:90}).label,'较宽松');
});
test('practice without full schedule is excluded unless explicitly allowed',()=>{
  const practice=cs.find(c=>c.extraPractice);assert.ok(practice);
  const s=state();assert.ok(P.eligible(practice,s,cs).includes('另有未排定实践'));
  s.allowPractice=true;assert.ok(!P.eligible(practice,s,cs).includes('另有未排定实践'));
});
test('generated plans satisfy capacity, uniqueness, time, module and wish limits',()=>{
  for(const overrides of [{},{respectSiteConflict:false},{retained:[cs.find(c=>!P.eligible(c,state(),cs).length).id]},{completed:[c('往年艺术一',P.MODULES[2]),c('往年艺术二',P.MODULES[2])]}]){
    const s={...state(),...overrides},r=P.generate(s,cs);assert.ok(r.plans.length>=2);
    const fixed=cs.filter(c=>s.retained.includes(c.id));const keys=new Set();
    for(const p of r.plans){assert.ok(p.courses.length+fixed.length<=2);assert.ok(!keys.has(p.key));keys.add(p.key);
      for(const x of p.courses){assert.ok(!P.eligible(x,s,cs).length);assert.ok(x.remaining>0);assert.ok(!fixed.some(f=>P.conflict(x,f)));}
      if(p.courses.length===2){assert.ok(!P.conflict(...p.courses));assert.ok(!P.same(...p.courses));}
      assert.ok(!P.audit([...s.completed,...fixed,...p.courses]).violations.length);
    }
  }
});
test('blocking every semester slot yields no falsely feasible plan',()=>{
  const s=state();s.respectSiteConflict=false;for(let w=1;w<=16;w++)for(let d=1;d<=7;d++)for(let p=1;p<=12;p++)s.busy.push(`${w}-${d}-${p}`);
  assert.equal(P.generate(s,cs).plans.length,0);
});
test('one retained course with total target one produces no extra wishes',()=>{
  const s=state();s.target=1;s.retained=[cs.find(c=>!P.eligible(c,state(),cs).length).id];
  const r=P.generate(s,cs);assert.equal(r.plans.length,0);assert.equal(r.reason,'target_reached');
});
test('two retained courses respect 1-core + 2-elective semester cap when target is three',()=>{
  // 1 core + 1 elective retained -> only elective recommendations remain.
  const retained=['GNED107510[03]','CORE100204[01]'];
  const fixed=cs.filter(x=>retained.includes(x.id));assert.equal(fixed.length,2);
  const atCap=P.generate({...state(),retained,target:2},cs);
  assert.equal(atCap.plans.length,0);assert.equal(atCap.reason,'target_reached');
  const s={...state(),retained,target:3},r=P.generate(s,cs);
  assert.ok(r.plans.length>=2);
  const otherCore=cs.find(x=>x.type==='core'&&!retained.includes(x.id));
  assert.ok(P.eligible(otherCore,s,cs).includes('本学期核心课已达 1 门上限'));
  for(const p of r.plans){
    assert.equal(p.courses.length,1);
    assert.equal(p.courses[0].type,'elective');
    assert.ok(!P.eligible(p.courses[0],s,cs).length);
    assert.ok(!fixed.some(f=>P.conflict(p.courses[0],f)||P.same(p.courses[0],f)));
    assert.ok(!P.audit([...fixed,...p.courses]).violations.length);
  }
  // 2 electives retained -> only core recommendations remain.
  const twoElectives=[cs.find(x=>x.id==='GNED107510[03]')];
  twoElectives.push(cs.find(x=>x.type==='elective'&&!P.same(x,twoElectives[0])&&!P.conflict(x,twoElectives[0])&&!P.eligible(x,state(),cs).length));
  const s2={...state(),retained:twoElectives.map(x=>x.id),target:3};
  const r2=P.generate(s2,cs);
  assert.ok(r2.plans.length>=2);
  const otherElec=cs.find(x=>x.type==='elective'&&!s2.retained.includes(x.id));
  assert.ok(P.eligible(otherElec,s2,cs).includes('本学期选修课已达 2 门上限'));
  for(const p of r2.plans){
    assert.equal(p.courses.length,1);
    assert.equal(p.courses[0].type,'core');
  }
});
test('semester plans never exceed 1 core + 2 electives for targets two and three',()=>{
  const r2=P.generate({...state(),target:2},cs);
  assert.ok(r2.plans.length>=2);
  for(const p of r2.plans){
    assert.ok(p.courses.filter(x=>x.type==='core').length<=1);
    assert.ok(p.courses.filter(x=>x.type==='elective').length<=2);
  }
  const s={...state(),target:3},r=P.generate(s,cs);
  assert.ok(r.plans.length>=2);
  for(const p of r.plans){
    assert.equal(p.courses.length,3);
    assert.equal(p.courses.filter(x=>x.type==='core').length,1);
    assert.equal(p.courses.filter(x=>x.type==='elective').length,2);
    for(let i=0;i<p.courses.length;i++){
      assert.ok(!P.eligible(p.courses[i],s,cs).length);
      for(let j=i+1;j<p.courses.length;j++){
        assert.ok(!P.conflict(p.courses[i],p.courses[j]));
        assert.ok(!P.same(p.courses[i],p.courses[j]));
      }
    }
    assert.ok(!P.audit(p.courses).violations.length);
  }
});
test('manually excluded courses are filtered from eligible and generated plans',()=>{
  const first=P.generate(state(),cs).plans[0].courses[0];
  const s={...state(),excluded:[{code:first.code,name:first.name}]};
  assert.ok(P.eligible(first,s,cs).includes('已手动排除（不想要）'));
  const next=P.generate(s,cs);
  assert.ok(next.plans.length>=1);
  for(const p of next.plans)assert.ok(p.courses.every(x=>x.code!==first.code));
});
