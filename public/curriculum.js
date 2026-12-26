(function(root){
  'use strict';
  const MODULES=['科学探索与技术创新','全球视野与中国道路','文化传承与艺术审美','生命关怀与社会认知','哲学智慧与创新思维','经典导读与学术写作'];
  const GROUPS=['经管类','艺术类','创新类'];
  const norm=s=>String(s||'').normalize('NFKC').replace(/[^\p{L}\p{N}]/gu,'').toLowerCase();
  const PRESETS=[
    {
      id:'general',
      name:'全校通用通识方案',
      summary:'适用于西安交通大学大多数本科专业：通识 12 学分（核心 6 + 选修 6）、经管/艺术/创新核心各 2 学分、覆盖至少 3 个模块、每模块最多 2 门、文化传承与经典导读各至少 1 门，2024 级起含创新创业 2 学分；无特定专业必修课。',
      isDefault:true,
      curriculum:null,
    },
    {
      id:'energy-internet',
      name:'能源互联网工程',
      summary:'在全校通用通识要求基础上，增加指定必修通识课 CORE100204《能源互联网》（1 门）。',
      isDefault:false,
      curriculum:{
        version:1,
        base:'general',
        name:'能源互联网工程',
        total:12,
        core:6,
        elective:6,
        minModules:3,
        maxPerModule:2,
        overlap:'exclusive',
        categories:[],
        required:[{code:'CORE100204',name:'能源互联网'}],
      },
    },
  ];
  const blank=()=>({version:1,name:'我的培养方案',total:12,core:6,elective:6,minModules:0,maxPerModule:0,overlap:'exclusive',categories:[],required:[]});
  function validate(raw){
    if(!raw||raw.version!==1)throw Error('培养方案格式不正确');
    const text=(v,label,max=100)=>{if(typeof v!=='string'||!v.trim()||v.trim().length>max)throw Error(`${label}不能为空，且不能超过 ${max} 字`);return v.trim();};
    const number=(v,label,max=120,integer=false)=>{if(typeof v!=='number'||!Number.isFinite(v)||v<0||v>max||(integer?!Number.isInteger(v):v*2!==Math.round(v*2)))throw Error(`${label}需为 0–${max} 的${integer?'整数':'0.5 学分倍数'}`);return v;};
    const out={version:1,name:text(raw.name,'方案名称'),total:number(raw.total,'总学分'),core:number(raw.core,'核心学分'),elective:number(raw.elective,'选修学分'),minModules:number(raw.minModules,'覆盖模块数',6,true),maxPerModule:number(raw.maxPerModule,'模块门数上限',30,true),overlap:raw.overlap,categories:[],required:[]};
    if(raw.base!==undefined&&raw.base!==null&&raw.base!==''){
      if(raw.base!=='general')throw Error('未知的培养方案基础规则');
      out.base='general';
    }
    if(!['exclusive','independent'].includes(out.overlap))throw Error('请选择类别重复计分方式');
    if(!Array.isArray(raw.categories)||raw.categories.length>20||!Array.isArray(raw.required)||raw.required.length>50)throw Error('最多支持 20 个类别、50 门必修课程');
    for(const c of raw.categories){
      const name=text(c.name,'类别名称'),target=number(c.target,'类别学分');
      if(!target)throw Error('类别学分须大于 0；没有要求请移除此行');
      if(!['all','core','elective'].includes(c.scope)||!['module','group','course'].includes(c.kind))throw Error('类别匹配方式不正确');
      if(!Array.isArray(c.values)||!c.values.length||c.values.length>100)throw Error(`“${name}”至少填写一个匹配条件，最多 100 个`);
      const values=[...new Set(c.values.map(v=>text(v,'匹配条件')))];
      if(c.kind==='module'&&values.some(v=>!MODULES.includes(v)))throw Error(`“${name}”含未知模块，请使用页面给出的完整模块名`);
      if(c.kind==='group'&&values.some(v=>!GROUPS.includes(v)))throw Error(`“${name}”仅支持经管类、艺术类、创新类标签`);
      out.categories.push({name,target,scope:c.scope,kind:c.kind,values});
    }
    if(new Set(out.categories.map(c=>norm(c.name))).size!==out.categories.length)throw Error('类别名称不能重复');
    for(const r of raw.required){
      const code=typeof r.code==='string'?r.code.trim().toUpperCase():'',name=typeof r.name==='string'?r.name.trim():'';
      if((!code&&!name)||code.length>40||name.length>100||code&&!/^[A-Z0-9_-]+$/.test(code))throw Error('必修课程请填写有效课程号或名称');
      if(out.required.some(x=>code&&x.code===code||!code&&!x.code&&norm(x.name)===norm(name)))throw Error('必修课程不能重复');
      out.required.push({code,name});
    }
    if(!out.base&&!out.total&&!out.core&&!out.elective&&!out.minModules&&!out.categories.length&&!out.required.length)throw Error('请至少填写一项学分、覆盖模块或必修课程要求');
    return out;
  }
  // A supplied course code is authoritative. Names are used only for name-only rules.
  const requiredMatch=(r,c)=>r.code?String(c.code||'').toUpperCase()===r.code:norm(c.name)===norm(r.name);
  function matches(rule,c){
    if(!['core','elective'].includes(c.type)||rule.scope!=='all'&&c.type!==rule.scope)return false;
    if(rule.kind==='module')return rule.values.includes(c.module);
    if(rule.kind==='group')return c.type==='core'&&rule.values.some(v=>(c.coreGroups||[]).includes(v));
    return rule.values.some(v=>norm(v)===norm(c.code)||norm(v)===norm(c.name));
  }
  function audit(cs,r){
    const modules=Object.fromEntries(MODULES.map(m=>[m,0])),counts=r.categories.map(()=>0),assigned=r.categories.map(()=>[]);
    let core=0,elective=0;
    for(const c of cs){
      if(!['core','elective'].includes(c.type))continue;
      if(c.type==='core')core+=c.credits;else elective+=c.credits;
      if(c.module in modules)modules[c.module]++;
      for(let i=0;i<r.categories.length;i++)if(matches(r.categories[i],c)){
        counts[i]+=c.credits;assigned[i].push(c.code||c.name);
        // Exclusive rules are intentionally ordered, even after a category reaches its target.
        if(r.overlap==='exclusive')break;
      }
    }
    const items=[];
    const add=(key,label,current,target,unit='学分')=>{if(target>0)items.push({key,label,current,target,unit});};
    add('total','通识总学分',core+elective,r.total);add('core','核心课学分',core,r.core);add('elective','选修课学分',elective,r.elective);
    add('modules','覆盖模块',Object.values(modules).filter(v=>v>0).length,r.minModules,'个');
    r.categories.forEach((c,i)=>add(`category-${i}`,c.name,counts[i],c.target));
    r.required.forEach((c,i)=>add(`required-${i}`,`${c.code} ${c.name}`.trim(),cs.some(x=>requiredMatch(c,x))?1:0,1,'门'));
    const violations=[];
    if(r.maxPerModule)for(const [m,n] of Object.entries(modules))if(n>r.maxPerModule)violations.push(`${m}已有 ${n} 门，超过 ${r.maxPerModule} 门上限`);
    const unknown=cs.filter(c=>c.type!=='external'&&!MODULES.includes(c.module));
    if(unknown.length)violations.push(`${unknown.length} 门已修课程的模块未确认`);
    return {items,modules,core,elective,groups:{},entrepreneurship:0,assigned,violations,complete:items.every(i=>i.current>=i.target)&&!violations.length};
  }
  const api={PRESETS,blank,validate,matches,requiredMatch,audit};
  if(typeof module!=='undefined')module.exports=api;else root.Curriculum=api;
})(typeof window==='undefined'?this:window);
