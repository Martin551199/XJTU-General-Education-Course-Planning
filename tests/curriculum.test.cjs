const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const prefix=fs.existsSync(path.join(__dirname,'../dist/client/engine.js'))?'../dist/client/':'../public/';
const P=require(prefix+'engine.js'),C=require(prefix+'curriculum.js');
const rule=changes=>C.validate({...C.blank(),...changes});
const course=(code,changes={})=>P.prepare({code,id:code+'[01]',name:code,type:'core',module:P.MODULES[0],credits:2,coreGroups:['创新类'],scheduleText:['1-16周 星期一 第1-2节'],remarks:[],remaining:30,enrolled:10,capacity:40,full:false,selected:false,siteConflict:false,reviewScore:3,reviewCount:2,...changes});
const state=curriculum=>({curriculum,target:2,cohort:2026,completed:[],retained:[],busy:[],avoidNegative:true,allowPractice:false,respectSiteConflict:false});
test('custom rules replace every implicit degree requirement; default preset is general and major presets remain optional',()=>{
  const a=P.audit([course('CORE1')],2026,rule({total:2,core:2,elective:0}));
  assert.equal(a.complete,true);assert.deepEqual(a.items.map(x=>x.key),['total','core']);
  const general=P.audit([],2026);
  assert.ok(!general.items.some(x=>x.key==='energy'||x.label.includes('能源互联网')));
  const energyPreset=C.PRESETS.find(p=>p.id==='energy-internet');
  assert.ok(energyPreset);
  const withPreset=P.audit([],2026,C.validate(energyPreset.curriculum));
  assert.ok(withPreset.items.some(x=>x.key==='required-0'&&x.label.includes('CORE100204')));
  assert.ok(withPreset.items.some(x=>x.key==='经管类'));
  assert.ok(withPreset.items.some(x=>x.key==='entrepreneurship'));
});
test('credits deduplicate teaching classes and exclude external credits',()=>{
  const a=P.audit([course('CORE1'),course('CORE1',{id:'CORE1[02]'}),course('EXT1',{type:'external',credits:4})],2026,rule({total:2,core:2,elective:0}));
  assert.equal(a.core,2);assert.equal(a.complete,true);
});
test('category scopes and module lists distinguish core from elective',()=>{
  const r=rule({categories:[{name:'艺术选修',target:2,scope:'elective',kind:'module',values:[P.MODULES[2]]}]});
  const cs=[course('CORE1',{module:P.MODULES[2]}),course('GNED2',{type:'elective',module:P.MODULES[2]})];
  const a=P.audit(cs,2026,r);assert.equal(a.items.find(x=>x.key==='category-0').current,2);assert.deepEqual(a.assigned,[['GNED2']]);
});
test('exclusive categories follow saved order even when first target is met',()=>{
  const cats=[{name:'技术',target:2,scope:'all',kind:'module',values:[P.MODULES[0]]},{name:'创新',target:2,scope:'core',kind:'group',values:['创新类']}];
  const cs=[course('CORE1'),course('CORE2')];
  const a=P.audit(cs,2026,rule({categories:cats}));assert.deepEqual(a.assigned,[['CORE1','CORE2'],[]]);
  const b=P.audit(cs,2026,rule({categories:[...cats].reverse()}));assert.deepEqual(b.assigned,[['CORE1','CORE2'],[]]);
  const reuse=P.audit(cs,2026,rule({categories:cats,overlap:'independent'}));assert.deepEqual(reuse.assigned,[['CORE1','CORE2'],['CORE1','CORE2']]);assert.equal(reuse.core,4);
});
test('required course code is authoritative and name-only matching normalizes punctuation',()=>{
  assert.equal(C.requiredMatch({code:'CORE1',name:'同名课'},course('CORE2',{name:'同名课'})),false);
  assert.equal(C.requiredMatch({code:'',name:'《时间简史》'},course('GNED1',{name:'时间简史'})),true);
});
test('an unavailable required course remains a gap in all generated plans',()=>{
  const s=state(rule({total:0,core:0,elective:0,required:[{code:'CORE999',name:'未开必修'}]}));s.target=1;
  const result=P.generate(s,[course('CORE1'),course('CORE2')]);assert.ok(result.plans.length);
  for(const p of result.plans){assert.equal(p.after.complete,false);assert.equal(p.after.items[0].current,0);assert.ok(Number.isFinite(p.score));}
});
test('requirements ranking prioritizes a feasible specified required course',()=>{
  const s=state(rule({total:0,core:0,elective:0,required:[{code:'CORE9',name:''}]}));s.target=1;
  const result=P.generate(s,[course('CORE1'),course('CORE9')]);assert.equal(result.plans[0].courses[0].code,'CORE9');
});
test('custom cap one forbids two same-module courses while unlimited permits them',()=>{
  const cs=[course('CORE1'),course('CORE2',{scheduleText:['1-16周 星期二 第1-2节']})];
  const limited=P.generate(state(rule({maxPerModule:1})),cs);assert.equal(limited.fallback,true);assert.equal(limited.plans[0].courses.length,1);
  const unlimited=P.generate(state(rule({maxPerModule:0})),cs);assert.equal(unlimited.plans[0].courses.length,2);
});
test('custom cap greater than two is used for both history and combinations',()=>{
  const s=state(rule({maxPerModule:3}));s.completed=[course('PAST1'),course('PAST2')];
  const cs=[course('CORE1'),course('CORE2',{scheduleText:['1-16周 星期二 第1-2节']})];
  assert.deepEqual(P.eligible(cs[0],s,cs),[]);const result=P.generate(s,cs);assert.equal(result.fallback,true);assert.equal(result.plans[0].courses.length,1);
  s.curriculum=rule({maxPerModule:0});assert.equal(P.generate(s,cs).plans[0].courses.length,2);
});
test('validation rejects malformed, ambiguous and empty configurations without coercing them',()=>{
  for(const changes of [{total:-1},{core:'6'},{total:NaN},{core:.2},{minModules:7},{maxPerModule:1.5},{overlap:'auto'},{total:0,core:0,elective:0}])assert.throws(()=>rule(changes));
  assert.throws(()=>rule({categories:[{name:'艺术',target:2,scope:'all',kind:'module',values:['艺术']}] }));
  assert.throws(()=>rule({required:[{code:'CORE1',name:'A'},{code:'CORE1',name:'B'}]}));
});
test('configuration survives JSON persistence without sharing its source arrays',()=>{
  const input=rule({required:[{code:'CORE1',name:'必修'}]});const copy=C.validate(JSON.parse(JSON.stringify(input)));copy.required[0].name='修改';assert.equal(input.required[0].name,'必修');
});
test('custom requirements preserve time, full-capacity and two-wish constraints',()=>{
  const s=state(rule({maxPerModule:0}));s.busy=['1-1-1'];
  const cs=[course('CORE1'),course('CORE2',{full:true,remaining:0}),course('CORE3',{scheduleText:['1-16周 星期三 第1-2节']}),course('CORE4',{scheduleText:['1-16周 星期四 第1-2节']})];
  const result=P.generate(s,cs);assert.equal(result.eligible,2);for(const p of result.plans){assert.equal(p.courses.length,2);assert.ok(p.courses.every(c=>['CORE3','CORE4'].includes(c.code)));}
});
