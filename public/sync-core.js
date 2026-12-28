(function(root){
  'use strict';
  const SOURCE='https://xkfw.xjtu.edu.cn',FORMAT='xjtu-general-sync',VERSION=1;
  const MODULES=['科学探索与技术创新','全球视野与中国道路','文化传承与艺术审美','生命关怀与社会认知','哲学智慧与创新思维','经典导读与学术写作'];
  const text=(v,max=200)=>{if(typeof v!=='string'||v.length>max)throw Error('同步数据字段格式不正确');return v.trim();};
  const number=(v,max,nullable=false)=>{if(nullable&&v===null)return null;if(typeof v!=='number'||!Number.isFinite(v)||v<0||v>max)throw Error('同步数据数值无效');return v;};
  const norm=s=>String(s||'').normalize('NFKC').replace(/[^\p{L}\p{N}]/gu,'').toLowerCase();
  function indexReviews(reviews){
    const byName=new Map(),byCode=new Map(),related=new Map(),cache=new Map();
    function add(map,key,i){
      if(!map.has(key))map.set(key,[]);
      map.get(key).push(i);
    }
    reviews.forEach((r,i)=>{
      const code=String(r.code||'').trim().toUpperCase();
      if(code)add(byCode,code,i);
      add(byName,norm(r.name),i);
      add(related,norm(String(r.name||'').split(/[（(]/)[0]),i);
    });
    return c=>{
      const code=String(c.code||'').trim().toUpperCase(),name=norm(c.name),key=code+'|'+name;
      if(cache.has(key))return cache.get(key);
      const reviewIds=[...new Set([...(byCode.get(code)||[]),...(byName.get(name)||[])])].sort((a,b)=>a-b);
      const values=reviewIds.map(i=>reviews[i].value).filter(v=>Number.isFinite(v)&&v>=1&&v<=5);
      const score={
        reviewIds,relatedReviewIds:reviewIds.length?[]:(related.get(name)||[]),
        reviewScore:values.length?values.reduce((a,b)=>a+b,0)/values.length:null,
        reviewCount:values.length,reviewMixed:values.some(x=>x<=2)&&values.some(x=>x>=4),
      };
      cache.set(key,score);
      return score;
    };
  }
  function attachReviews(dataset,reviews){
    const list=Array.isArray(reviews)?reviews:(dataset.reviews||[]);
    const score=indexReviews(list);
    const courses=dataset.courses.map(c=>({...c,...score(c)}));
    return {
      ...dataset,
      meta:{
        ...dataset.meta,
        reviewRows:list.length,
        matchedCourses:new Set(courses.filter(c=>c.reviewIds.length).map(c=>c.code)).size,
      },
      courses,
      reviews:list,
    };
  }
  function validate(payload){
    if(!payload||payload.format!==FORMAT||payload.version!==VERSION||payload.source!==SOURCE||payload.complete!==true)throw Error('请选择同步助手生成的完整课程数据');
    if(!Array.isArray(payload.courses)||!payload.courses.length||payload.courses.length>5000||payload.total!==payload.courses.length)throw Error('课程总数不一致或列表不完整，原数据保持不变');
    const capturedAt=text(payload.capturedAt,40),startedAt=text(payload.startedAt,40);
    if(!Number.isFinite(Date.parse(capturedAt))||!Number.isFinite(Date.parse(startedAt))||Date.parse(capturedAt)<Date.parse(startedAt)||Date.parse(capturedAt)>Date.now()+300000)throw Error('同步时间无效');
    const scope=text(payload.scope,160),pages=number(payload.pages,1000);
    if(!Number.isInteger(pages)||pages<1)throw Error('同步分页记录无效');
    const ids=new Set(),courses=payload.courses.map(raw=>{
      const id=text(raw.id,80),code=text(raw.code,50);
      if(!/^[A-Z]+\d+\[\d+\]$/.test(id)||id.split('[')[0]!==code||ids.has(id))throw Error('课程编号无效或分页重复，原数据保持不变');ids.add(id);
      const type=text(raw.type,20);if(!['core','elective'].includes(type))throw Error('数据包含非通识课程');
      const module=text(raw.module,100),capacity=number(raw.capacity,100000),enrolled=number(raw.enrolled,100000,true),credits=number(raw.credits,30);
      if(credits<=0||!Number.isInteger(capacity)||enrolled!==null&&!Number.isInteger(enrolled))throw Error('学分或容量无效');
      if(!Array.isArray(raw.scheduleText)||raw.scheduleText.length>100||!Array.isArray(raw.remarks)||raw.remarks.length>50)throw Error('课程时间或备注格式无效');
      if(typeof raw.full!=='boolean')throw Error('满员标记无效');
      // Explicit allowlist: personal course selection, conflict descriptions and auth data never survive this boundary.
      return {id,code,name:text(raw.name),teachers:text(raw.teachers,1000),type,module,credits,capacity,enrolled,full:raw.full||(enrolled!==null&&enrolled>=capacity),scheduleText:raw.scheduleText.map(x=>text(x,1000)),remarks:raw.remarks.map(x=>text(x,2000)),hours:raw.hours==null?'':text(String(raw.hours),80),department:text(raw.department||'',200),exam:text(raw.exam||'',200),detailText:text(raw.detailText||'',60000),detailFresh:raw.detailFresh===true,sourcePage:number(raw.sourcePage,pages)};
    });
    return {format:FORMAT,version:VERSION,source:SOURCE,complete:true,scope,capturedAt,startedAt,pages,total:courses.length,courses};
  }
  function merge(payload,bundled){
    const clean=validate(payload),oldByCode=new Map(bundled.courses.map(c=>[c.code,c])),reviews=bundled.reviews,score=indexReviews(reviews);
    const courses=clean.courses.map(c=>{
      const old=oldByCode.get(c.code),fresh=c.detailFresh;
      const department=fresh?c.department:(old?.department||c.department||''),exam=fresh?c.exam:(old?.exam||c.exam||''),detailText=fresh?c.detailText:(old?.detailText||c.detailText||'');
      const coreGroups=[];
      if(c.type==='core'){
        if(['公共政策与管理学院','经济与金融学院','金禾经济研究中心','管理学院'].includes(department))coreGroups.push('经管类');
        if(c.module===MODULES[2])coreGroups.push('艺术类');
        if([MODULES[0],MODULES[4]].includes(c.module))coreGroups.push('创新类');
      }
      return {...c,department,exam,detailText,detailCapturedAt:fresh?clean.capturedAt:(old?.detailCapturedAt||bundled.meta.capturedAt),detailStatus:fresh?'本次同步':'历史参考，详情未刷新',coreGroups,entrepreneurship:c.module===MODULES[4]&&/创新|创业/.test(c.name),...score(c),remaining:c.full?0:c.enrolled===null?null:Math.max(0,c.capacity-c.enrolled),enrolledText:c.enrolled===null?(c.full?'人数已满':'人数未公开'):String(c.enrolled)};
    });
    return {meta:{...bundled.meta,scope:clean.scope,capturedAt:clean.capturedAt,startedAt:clean.startedAt,source:SOURCE,pages:clean.pages,classes:courses.length,courses:new Set(courses.map(c=>c.code)).size,coreDetailCount:new Set(courses.filter(c=>c.type==='core'&&c.department).map(c=>c.code)).size,freshDetails:new Set(courses.filter(c=>c.detailFresh).map(c=>c.code)).size,reviewRows:reviews.length,matchedCourses:new Set(courses.filter(c=>c.reviewIds.length).map(c=>c.code)).size,missingRequired:[],snapshot:true,synced:true},courses,reviews};
  }
  function diff(before,after){const a=new Map(before.map(c=>[c.id,c])),b=new Map(after.map(c=>[c.id,c]));const fields=['name','teachers','type','module','credits','capacity','enrolled','full','scheduleText','remarks'];return {added:after.filter(c=>!a.has(c.id)).length,removed:before.filter(c=>!b.has(c.id)).length,changed:after.filter(c=>a.has(c.id)&&fields.some(k=>JSON.stringify(c[k])!==JSON.stringify(a.get(c.id)[k]))).length};}
  function scopeKey(s){return String(s).replace(/\s| |切换/g,'');}
  const api={SOURCE,FORMAT,VERSION,validate,merge,attachReviews,diff,scopeKey};if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.SyncCore=api;
})(typeof window!=='undefined'?window:globalThis);
