(function(root){
  'use strict';
  const Curriculum=typeof module!=='undefined'?require('./curriculum.js'):root.Curriculum;
  const MODULES=['科学探索与技术创新','全球视野与中国道路','文化传承与艺术审美','生命关怀与社会认知','哲学智慧与创新思维','经典导读与学术写作'];
  const GROUPS=['经管类','艺术类','创新类'];
  const norm=s=>String(s||'').normalize('NFKC').replace(/[^\p{L}\p{N}]/gu,'').toLowerCase();
  const range=(a,b)=>Array.from({length:b-a+1},(_,i)=>a+i);
  function weeks(text){
    const values=new Set();
    for(const part of text.replaceAll('（','(').replaceAll('）',')').split(/[,，]/)){
      const m=part.trim().match(/^(\d+)(?:-(\d+))?周(?:\(([单双])\))?$/);
      if(!m) return null;
      const a=+m[1], b=+(m[2]||m[1]); if(a<1||b>30||a>b)return null;
      for(const w of range(a,b)) if(!m[3]||w%2===(m[3]==='单'?1:0))values.add(w);
    }
    return [...values].sort((a,b)=>a-b);
  }
  function parseSession(text){
    const m=text.match(/^(.+?)\s+星期([一二三四五六日天])\s+(?:第)?(\d+)(?:节)?(?:-(?:第)?(\d+))?节(?:\s+(.*))?$/);
    if(!m)return null;
    const w=weeks(m[1]), start=+m[3],end=+(m[4]||m[3]);
    if(!w||!w.length||start>end||start<1||end>14)return null;
    return {weeks:w,day:'一二三四五六日'.indexOf(m[2]==='天'?'日':m[2])+1,start,end,location:m[5]||'',text};
  }
  function prepare(c){const sessions=c.scheduleText.map(parseSession);return {...c,sessions:sessions.filter(Boolean),timeUnknown:!sessions.length||sessions.some(s=>!s),extraPractice:c.remarks.some(r=>/实践|另行|联系|未录入|待定/.test(r))};}
  function overlaps(a,b){return a.day===b.day&&a.start<=b.end&&b.start<=a.end&&a.weeks.some(w=>b.weeks.includes(w));}
  function conflict(a,b){return a.sessions.some(x=>b.sessions.some(y=>overlaps(x,y)));}
  function busyConflict(c,busy){return c.sessions.some(s=>s.weeks.some(w=>range(s.start,s.end).some(p=>busy.has(`${w}-${s.day}-${p}`))));}
  function same(a,b){return !!(a.code&&b.code&&a.code.toUpperCase()===b.code.toUpperCase())||norm(a.name)===norm(b.name);}
  function isExcluded(c,excluded){
    if(!Array.isArray(excluded)||!excluded.length)return false;
    return excluded.some(item=>{
      if(typeof item==='string'){
        const val=item.trim();
        if(!val)return false;
        return (c.code&&c.code.toUpperCase()===val.toUpperCase())||norm(c.name)===norm(val);
      }
      if(!item||typeof item!=='object')return false;
      if(item.code&&c.code&&String(item.code).toUpperCase()===c.code.toUpperCase())return true;
      return !!(item.name&&norm(item.name)===norm(c.name));
    });
  }
  function dedupe(cs){const out=[];for(const c of cs)if(!out.some(x=>same(x,c)))out.push(c);return out;}
  function audit(cs,cohort=2026,requirements=null){
    if(requirements&&requirements.base!=='general')return Curriculum.audit(dedupe(cs),requirements);
    cs=dedupe(cs); const modules=Object.fromEntries(MODULES.map(m=>[m,0]));
    const r=requirements;
    const counts=r?r.categories.map(()=>0):[],assigned=r?r.categories.map(()=>[]):[];
    let core=0,elective=0,entrepreneurship=0;
    let allocations=new Map([['0,0,0',[0,0,0]]]);
    for(const c of cs){
      if(c.type!=='external'){
        if(c.module in modules)modules[c.module]++;
        if(c.type==='core')core+=c.credits;else elective+=c.credits;
        if(r){
          for(let i=0;i<r.categories.length;i++)if(Curriculum.matches(r.categories[i],c)){
            counts[i]+=c.credits;assigned[i].push(c.code||c.name);
            if(r.overlap==='exclusive')break;
          }
        }
      }
      if(c.entrepreneurship)entrepreneurship+=c.credits;
      if(c.type==='core'){
        const next=new Map(allocations);
        for(const state of allocations.values()) for(const group of c.coreGroups||[]){const j=GROUPS.indexOf(group);if(j<0)continue;const v=[...state];v[j]=Math.min(2,v[j]+c.credits);next.set(v.join(','),v);}
        allocations=next;
      }
    }
    const states=[...allocations.values()].sort((a,b)=>(b[0]+b[1]+b[2])-(a[0]+a[1]+a[2])||b[0]-a[0]||b[1]-a[1]);
    const groups=Object.fromEntries(GROUPS.map((g,i)=>[g,states[0][i]]));
    const totalTarget=r?r.total:12, coreTarget=r?r.core:6, electiveTarget=r?r.elective:6, minModules=r?r.minModules:3, maxPerModule=r?r.maxPerModule:2;
    const items=[];
    const add=(key,label,current,target,unit='学分')=>{if(target>0)items.push({key,label,current,target,unit});};
    add('total','通识总学分',core+elective,totalTarget);
    add('core','核心课学分',core,coreTarget);
    add('elective','选修课学分',elective,electiveTarget);
    GROUPS.forEach(g=>items.push({key:g,label:`核心 · ${g}`,current:groups[g],target:2,unit:'学分'}));
    add('modules','覆盖模块',Object.values(modules).filter(v=>v>0).length,minModules,'个');
    items.push({key:'art',label:'文化传承与艺术审美',current:modules[MODULES[2]],target:1,unit:'门'});
    items.push({key:'writing',label:'经典导读与学术写作',current:modules[MODULES[5]],target:1,unit:'门'});
    if(r){
      r.categories.forEach((c,i)=>add(`category-${i}`,c.name,counts[i],c.target));
      r.required.forEach((c,i)=>add(`required-${i}`,`${c.code} ${c.name}`.trim(),cs.some(x=>Curriculum.requiredMatch(c,x))?1:0,1,'门'));
    }
    if(cohort>=2024)items.push({key:'entrepreneurship',label:'创新创业课程',current:entrepreneurship,target:2,unit:'学分'});
    const violations=maxPerModule?Object.entries(modules).filter(([k,v])=>v>maxPerModule).map(([k,v])=>maxPerModule===2?`${k}已有 ${v} 门，超过两门上限`:`${k}已有 ${v} 门，超过 ${maxPerModule} 门上限`):[];
    const unknown=cs.filter(c=>c.type!=='external'&&!MODULES.includes(c.module));
    if(unknown.length)violations.push(`${unknown.length} 门已修课程的模块未确认`);
    const complete=items.every(i=>i.current>=i.target)&&!violations.length;
    return {items,modules,core,elective,groups,entrepreneurship,assigned,violations,complete};
  }
  function pressure(c){
    if(c.full||(c.remaining!==null&&c.remaining<=0))return {value:100,label:'已满',tone:'red'};
    if(c.enrolled===null||!c.capacity)return {value:80,label:'人数未知',tone:'amber'};
    const ratio=c.enrolled/c.capacity,rem=c.capacity-c.enrolled;
    const value=Math.min(99,Math.round(75*ratio+25*(1-Math.min(rem/30,1))));
    return {value,label:ratio>=.9||rem<=5?'较难':ratio>=.65||rem<=15?'中等':'较宽松',tone:ratio>=.9||rem<=5?'red':ratio>=.65||rem<=15?'amber':'green'};
  }
  const MAX_TARGET=3, MAX_TERM_CORE=1, MAX_TERM_ELECTIVE=2;
  function retainedError(fixed,state){
    if(fixed.length!==(state.retained||[]).length)return '有在修教学班已不在课程库，请核对修读记录。';
    if(fixed.some(c=>c.timeUnknown))return '在修课时间不完整，暂时无法核对冲突。';
    const busy=new Set(state.busy||[]);
    if(fixed.some(c=>busyConflict(c,busy)))return '在修课程与忙时重叠，请调整时间。';
    for(let i=0;i<fixed.length;i++)for(let j=i+1;j<fixed.length;j++){
      if(same(fixed[i],fixed[j]))return '在修课与其他记录重复，请核对教学班。';
      if(conflict(fixed[i],fixed[j]))return '在修课程之间存在时间冲突，请核对修读记录。';
    }
    if(fixed.filter(c=>c.type==='core').length>MAX_TERM_CORE ||
       fixed.filter(c=>c.type==='elective').length>MAX_TERM_ELECTIVE)
      return '在修记录超出通用上限（核心 1 门、选修 2 门），请核对记录及学院要求。';
    return '';
  }
  function eligible(c,state,catalog){
    const past=state.completed||[], fixed=catalog.filter(x=>(state.retained||[]).includes(x.id)), base=dedupe([...past,...fixed]);
    const reasons=[];
    if(isExcluded(c,state.excluded))reasons.push('已手动排除（不想要）');
    if(base.some(x=>same(x,c)))reasons.push('已修或本学期保留');
    if(c.selected)reasons.push('选课页已选');
    if(c.full||c.remaining===0)reasons.push('当前满员');
    if(c.timeUnknown)reasons.push('上课时间待确认');
    if(c.remaining===null)reasons.push('课程余量待确认');
    if(!MODULES.includes(c.module))reasons.push('课程模块待确认');
    if(c.sessions.some(s=>s.end>12||s.weeks.some(w=>w>16)))reasons.push('超出当前课表可安排范围');
    if(c.extraPractice&&!state.allowPractice)reasons.push('另有未排定实践');
    if(state.respectSiteConflict&&c.siteConflict)reasons.push('选课页标记冲突');
    if(busyConflict(c,new Set(state.busy||[])))reasons.push('与没空时段冲突');
    if(fixed.some(x=>conflict(c,x)))reasons.push('与本学期保留课程冲突');
    const fixedCore=fixed.filter(x=>x.type==='core').length;
    const fixedElective=fixed.filter(x=>x.type==='elective').length;
    if(c.type==='core'&&fixedCore>=MAX_TERM_CORE)reasons.push(`本学期核心课已达 ${MAX_TERM_CORE} 门上限`);
    if(c.type==='elective'&&fixedElective>=MAX_TERM_ELECTIVE)reasons.push(`本学期选修课已达 ${MAX_TERM_ELECTIVE} 门上限`);
    const count=base.filter(x=>x.type!=='external'&&x.module===c.module).length;
    const cap=state.curriculum?state.curriculum.maxPerModule:2;
    if(cap&&count>=cap)reasons.push(cap===2?'该模块已达两门':`该模块已达 ${cap} 门`);
    if(state.avoidNegative&&c.reviewScore!==null&&c.reviewScore<3)reasons.push('民间评价偏负面');
    return [...new Set(reasons)];
  }
  const weights={balanced:[.45,.35,.2],steady:[.25,.15,.6],reviews:[.25,.6,.15],requirements:[.7,.2,.1]};
  const benefits=(before,after)=>after.items.reduce((s,it)=>{let old=before.items.find(x=>x.key===it.key);return s+(Math.min(it.current,it.target)-Math.min(old.current,it.target))/it.target*(it.key.startsWith('required-')?3:1);},0);
  function generate(state,catalog){
    const fixed=catalog.filter(c=>(state.retained||[]).includes(c.id));
    const error=retainedError(fixed,state);
    if(error)return {plans:[],eligible:0,reason:'invalid_retained',message:error};
    const prior=state.completed||[],base=dedupe([...prior,...fixed]),before=audit(base,state.cohort,state.curriculum);
    const fixedCore=fixed.filter(x=>x.type==='core').length;
    const fixedElective=fixed.filter(x=>x.type==='elective').length;
    const remCore=Math.max(0,MAX_TERM_CORE-fixedCore);
    const remElective=Math.max(0,MAX_TERM_ELECTIVE-fixedElective);
    const rawTarget=+state.target;
    const target=Number.isFinite(rawTarget)&&rawTarget>=1?Math.min(MAX_TARGET,Math.trunc(rawTarget)):2;
    const needed=Math.max(0,target-fixed.length);
    if(!needed)return {plans:[],eligible:0,reason:'target_reached',message:fixed.length>=MAX_TARGET?`本学期在修课程（${fixed.length} 门）已达到每学期最多 ${MAX_TARGET} 门（${MAX_TERM_CORE} 核心 + ${MAX_TERM_ELECTIVE} 选修）的上限。`:`本学期在修课程（${fixed.length} 门）已达到目标门数（${target} 门）；如需继续增选，可将目标提高至最多 ${MAX_TARGET} 门（${MAX_TERM_CORE} 核心 + ${MAX_TERM_ELECTIVE} 选修）。`};
    const slots=Math.min(needed,remCore+remElective);
    if(!slots)return {plans:[],eligible:0,reason:'quota_reached',message:`本学期核心课（${fixedCore}/${MAX_TERM_CORE} 门）与选修课（${fixedElective}/${MAX_TERM_ELECTIVE} 门）均已达到上限，无需新增志愿。`};
    const candidates=catalog.filter(c=>!eligible(c,state,catalog).length);
    if(!candidates.length)return {plans:[],eligible:0,message:'没有符合当前条件的课程。请核对没空时段、已修记录、本学期核心/选修门数上限、已排除课程和选课页冲突设置；满员课程可在全部课程中查看。'};
    // Once duplicates are excluded, only credit fields and rule matches affect gain.
    const cap=state.curriculum?state.curriculum.maxPerModule:2;
    const counts=new Map(), gains=new Map(), metrics=[];
    for(const c of base)if(c.type!=='external')counts.set(c.module,(counts.get(c.module)||0)+1);
    const options=candidates.map(c=>({
      c, name:norm(c.name), code:(c.code||'').toUpperCase(),
      quality:c.reviewScore===null?.5:((c.reviewScore*c.reviewCount+3*2)/(c.reviewCount+2)-1)/4,
      ease:1-pressure(c).value/100,
      progressKey:JSON.stringify([c.type,c.module,c.credits,c.coreGroups,c.entrepreneurship,
        state.curriculum?.categories.map(rule=>Curriculum.matches(rule,c)),
        state.curriculum?.required.map(rule=>Curriculum.requiredMatch(rule,c))]),
    }));
    const different=(a,b)=>!((a.code&&a.code===b.code)||a.name===b.name||conflict(a.c,b.c));
    const fitsModules=items=>{
      if(!cap)return true;
      const added=new Map();
      for(const o of items){
        const m=o.c.module, next=(added.get(m)||0)+1;
        if((counts.get(m)||0)+next>cap)return false;
        added.set(m,next);
      }
      return true;
    };
    const fitsTypes=items=>{
      let addCore=0, addElective=0;
      for(const o of items){
        if(o.c.type==='core')addCore++;
        else if(o.c.type==='elective')addElective++;
      }
      return addCore<=remCore&&addElective<=remElective;
    };
    let maxGain=1, combinations=0;
    function gainOf(items){
      const progressKey=items.map(o=>o.progressKey).sort().join('|');
      let gain=gains.get(progressKey);
      if(gain===undefined){
        gain=benefits(before,audit([...base,...items.map(o=>o.c)],state.cohort,state.curriculum));
        gains.set(progressKey,gain);
      }
      if(gain>maxGain)maxGain=gain;
      return gain;
    }
    const keyOf=items=>items.map(o=>o.c.code).sort().join('|');
    function add(items){
      combinations++;
      metrics.push({
        items,key:keyOf(items),gain:gainOf(items),
        quality:items.reduce((s,o)=>s+o.quality,0)/items.length,
        ease:items.reduce((s,o)=>s+o.ease,0)/items.length,
      });
    }
    const modes=['balanced','steady','reviews','requirements'];
    // A three-course plan is a core plus an elective pair. Group by the exact
    // audit features, but keep every section and its own week-level conflicts.
    const triples=[];
    if(slots===3){
      const cores=new Map(), pairs=new Map();
      const electives=options.filter(o=>o.c.type==='elective');
      for(const a of options){
        if(a.c.type!=='core')continue;
        a.compatible=Uint8Array.from(electives,b=>different(a,b)?1:0);
        if(!cores.has(a.progressKey))cores.set(a.progressKey,[]);
        cores.get(a.progressKey).push(a);
      }
      for(let i=0;i<electives.length;i++)for(let j=i+1;j<electives.length;j++){
        const b=electives[i],d=electives[j];
        if(!different(b,d)||!fitsModules([b,d]))continue;
        const key=[b.progressKey,d.progressKey].sort().join('|');
        if(!pairs.has(key))pairs.set(key,[]);
        pairs.get(key).push({i,j,b,d,quality:b.quality+d.quality,ease:b.ease+d.ease});
      }
      for(const group of cores.values())for(const list of pairs.values()){
        const sample=[group[0],list[0].b,list[0].d];
        if(!fitsModules(sample))continue;
        let count=0;
        for(const a of group){
          const ok=a.compatible;
          for(const pair of list)count+=ok[pair.i]&ok[pair.j];
        }
        if(!count)continue;
        combinations+=count;
        triples.push({group,list,gain:gainOf(sample)});
      }
    }
    if(slots>=2&&!combinations)for(let i=0;i<options.length;i++)for(let j=i+1;j<options.length;j++){
      const a=options[i],b=options[j];
      if(!different(a,b)||!fitsTypes([a,b])||!fitsModules([a,b]))continue;
      add([a,b]);
    }
    if(!combinations)for(const a of options)if(fitsTypes([a]))add([a]);
    const actualSize=triples.length?3:(metrics[0]?.items.length||0);
    const fallback=actualSize>0&&actualSize<slots;
    const titles={balanced:'均衡安排',steady:'余量优先',reviews:'口碑优先',requirements:'补齐要求'};
    const seen=new Set(),plans=[];
    for(const mode of modes){
      const w=weights[mode];
      let winner=null,score=-Infinity;
      for(const m of metrics){
        if(seen.has(m.key))continue;
        const value=100*(w[0]*m.gain/maxGain+w[1]*m.quality+w[2]*m.ease);
        if(value>score||(value===score&&m.key.localeCompare(winner.key)<0)){
          winner=m;score=value;
        }
      }
      // A block shares one gain. Check the highest weighted cores first for
      // each pair; lower scores cannot win, but equal scores still use the key.
      const sorted=new Map();
      for(const {group,list,gain} of triples){
        if(!sorted.has(group)){
          const rank=a=>w[1]*a.quality+w[2]*a.ease;
          sorted.set(group,[...group].sort((a,b)=>rank(b)-rank(a)));
        }
        const ranked=sorted.get(group), credit=w[0]*gain/maxGain;
        for(const pair of list)for(const a of ranked){
          const quality=(a.quality+pair.quality)/3, ease=(a.ease+pair.ease)/3;
          const value=100*(credit+w[1]*quality+w[2]*ease);
          if(value<score-1e-10)break;
          if(value<score||!a.compatible[pair.i]||!a.compatible[pair.j])continue;
          const items=[a,pair.b,pair.d],key=keyOf(items);
          if(seen.has(key)||(value===score&&key.localeCompare(winner.key)>=0))continue;
          winner={items,key,gain,quality,ease};score=value;
        }
      }
      if(!winner)break;
      const {items,key,gain,quality,ease}=winner;
      seen.add(key);
      const courses=items.map(o=>o.c);
      const best={courses,after:audit([...base,...courses],state.cohort,state.curriculum),gain,quality,ease,key,score};
      const ordered=[...best.courses].sort((a,b)=>{
        const priority=c=>benefits(before,audit([...base,c],state.cohort,state.curriculum))*25+(c.reviewScore||3)*5+pressure(c).value*.25;
        return priority(b)-priority(a)||a.id.localeCompare(b.id);
      });
      const differences=best.after.items.flatMap(it=>{const old=before.items.find(x=>x.key===it.key);return it.current>old.current&&old.current<it.target?[`${it.label} ${old.current} → ${it.current}/${it.target} ${it.unit}`]:[];});
      plans.push({...best,courses:ordered,mode,title:titles[mode],differences});
    }
    const fallbackMsg=actualSize===2?'没有三门同时可行的组合（每学期最多 1 核心 + 2 选修），已给出两门课程方案。':(slots===3?'没有三门或两门同时可行的组合（每学期最多 1 核心 + 2 选修），已给出一门课程方案。':'没有两门同时可行的组合（每学期最多 1 核心 + 2 选修），已给出一门课程方案。');
    return {plans,before,eligible:candidates.length,combinations,fallback,message:fallback?fallbackMsg:'每套方案为独立选择（遵守每学期最多 1 门核心 + 2 门选修）；请按学校系统要求填写各门课程的教学班志愿。余量不代表录取概率。'};
  }
  const api={MODULES,GROUPS,MAX_TARGET,MAX_TERM_CORE,MAX_TERM_ELECTIVE,norm,weeks,parseSession,prepare,overlaps,conflict,busyConflict,same,isExcluded,dedupe,audit,pressure,retainedError,eligible,generate};
  if(typeof module!=='undefined')module.exports=api; else root.Planner=api;
})(typeof window==='undefined'?this:window);
