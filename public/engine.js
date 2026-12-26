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
    const prior=state.completed||[],base=dedupe([...prior,...fixed]),before=audit(base,state.cohort,state.curriculum);
    const slots=Math.max(0,Math.min(2,+state.target||2)-fixed.length);
    if(!slots)return {plans:[],eligible:0,message:'本学期保留课程已达到目标门数；可以提高目标至两门，或调整本地保留状态。'};
    const candidates=catalog.filter(c=>!eligible(c,state,catalog).length);
    if(!candidates.length)return {plans:[],eligible:0,message:'没有符合当前条件的课程。请核对没空时段、已修记录、已排除课程和选课页冲突设置；满员课程可在全部课程中查看。'};
    let combinations=[];
    if(slots===1)combinations=candidates.map(c=>[c]);
    else for(let i=0;i<candidates.length;i++)for(let j=i+1;j<candidates.length;j++){
      let a=candidates[i],b=candidates[j];
      if(same(a,b)||conflict(a,b))continue;
      const cap=state.curriculum?state.curriculum.maxPerModule:2;
      if(cap&&a.module===b.module&&base.filter(c=>c.type!=='external'&&c.module===a.module).length+2>cap)continue;
      combinations.push([a,b]);
    }
    const fallback=slots===2&&!combinations.length;
    if(fallback)combinations=candidates.map(c=>[c]);
    const metrics=combinations.map(cs=>{
      const after=audit([...base,...cs],state.cohort,state.curriculum);
      const gain=benefits(before,after);
      const quality=cs.reduce((s,c)=>s+(c.reviewScore===null?.5:((c.reviewScore*c.reviewCount+3*2)/(c.reviewCount+2)-1)/4),0)/cs.length;
      const ease=cs.reduce((s,c)=>s+(1-pressure(c).value/100),0)/cs.length;
      return {courses:cs,after,gain,quality,ease,key:cs.map(c=>c.code).sort().join('|')};
    });
    const maxGain=Math.max(1,...metrics.map(x=>x.gain));
    const modes=['balanced','steady','reviews','requirements'];
    const titles={balanced:'均衡安排',steady:'余量优先',reviews:'口碑优先',requirements:'补齐要求'};
    const seen=new Set(),plans=[];
    for(const mode of modes){
      const w=weights[mode];
      const sorted=metrics.map(m=>({...m,score:100*(w[0]*m.gain/maxGain+w[1]*m.quality+w[2]*m.ease)})).sort((a,b)=>b.score-a.score||a.key.localeCompare(b.key));
      const best=sorted.find(m=>!seen.has(m.key)); if(!best)continue;
      seen.add(best.key);
      const ordered=[...best.courses].sort((a,b)=>{
        const priority=c=>benefits(before,audit([...base,c],state.cohort,state.curriculum))*25+(c.reviewScore||3)*5+pressure(c).value*.25;
        return priority(b)-priority(a)||a.id.localeCompare(b.id);
      });
      const differences=best.after.items.flatMap(it=>{const old=before.items.find(x=>x.key===it.key);return it.current>old.current&&old.current<it.target?[`${it.label} ${old.current} → ${it.current}/${it.target} ${it.unit}`]:[];});
      plans.push({...best,courses:ordered,mode,title:titles[mode],differences});
    }
    return {plans,eligible:candidates.length,combinations:combinations.length,fallback,message:fallback?'没有两门同时可行的组合，已给出一门课程方案。':'每套方案为独立选择；只提交选定方案中的一至二志愿。第二志愿仍有落选风险，余量不是录取概率。'};
  }
  const api={MODULES,GROUPS,norm,weeks,parseSession,prepare,overlaps,conflict,busyConflict,same,isExcluded,dedupe,audit,pressure,eligible,generate};
  if(typeof module!=='undefined')module.exports=api; else root.Planner=api;
})(typeof window==='undefined'?this:window);
