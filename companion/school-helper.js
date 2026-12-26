/* Runs only when the user invokes the bookmark on the official course page. */
function xjtuSyncHelper(plannerOrigin,desktopMode){
  'use strict';
  const source='https://xkfw.xjtu.edu.cn';
  if(location.origin!==source||!['/grablessons.do','/curriculavariable.do'].some(path=>location.pathname.endsWith(path))){alert('请先在交大官方选课网站登录，进入“基础通识类（核心/选修）”列表，再点击同步书签。');return;}
  if(document.getElementById('xjtu-planner-sync-panel')){alert('同步助手已打开，请查看页面右上角。');return;}
  if(typeof window.queryPublicCourse!=='function'||typeof window.buildQueryTCParam!=='function'||!document.getElementById('publicBody')){alert('未检测到通识课查询接口，请进入通识课列表后重试。');return;}
  const scope=(document.getElementById('publicSpan')?.innerText||'').replace(/切换/g,'').trim();
  const panel=document.createElement('section');panel.id='xjtu-planner-sync-panel';panel.style.cssText='position:fixed;right:20px;top:20px;z-index:2147483647;background:#fff;color:#20394e;padding:22px;border:2px solid #20394e;border-radius:10px;box-shadow:0 8px 40px #0004;width:350px;font:15px/1.6 sans-serif';
  const title=document.createElement('strong'),status=document.createElement('p'),start=document.createElement('button'),cancel=document.createElement('button'),download=document.createElement('button');
  title.textContent='通识选课手册 · 官方数据同步';status.textContent='读取当前批次与校区的全部通识课及核心课详情。只传课程资料，不传账密、学号、已选记录或冲突描述。请同步期间不要切换批次。';start.textContent='开始同步';cancel.textContent='关闭';download.textContent='下载课程数据（备用）';download.hidden=true;
  [start,cancel,download].forEach(b=>{b.style.cssText='margin:5px;padding:7px 12px;cursor:pointer';});panel.append(title,status,start,cancel,download);document.body.append(panel);
  let detailWindow=null,stopped=false,running=false,result=null,receiver=null,nonce='',timer=null,channelTimer=null,pendingRequest=null;
  const activeFrames=new Set();
  const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const skipping=()=>stopped||Boolean(window.__xjtuPlannerSkipDetails);
  const cleanupFrames=()=>{for(const f of activeFrames){try{f.remove();}catch{}}activeFrames.clear();};
  const check=()=>{if(stopped)throw Error('同步已取消');if((document.getElementById('publicSpan')?.innerText||'').replace(/切换/g,'').trim()!==scope)throw Error('选课批次或校区已改变，请重新同步');};
  const send=(kind,extra={})=>{if(desktopMode){window.__xjtuPlannerEmit({type:kind,...extra});return;}if(receiver&&!receiver.closed)receiver.postMessage({type:'xjtu-sync-'+kind,nonce,...extra},plannerOrigin);};
  const message=e=>{if(e.origin!==plannerOrigin||e.source!==receiver||e.data?.nonce!==nonce)return;if(e.data.type==='xjtu-sync-ready'){send('progress',{message:status.textContent});if(result)send('result',{payload:result});}if(e.data.type==='xjtu-sync-ack'){clearInterval(channelTimer);status.textContent='课程数据已传到选课手册，请在新页面预览并应用更新。';}};
  if(!desktopMode)window.addEventListener('message',message);
  cancel.onclick=()=>{stopped=true;cleanupFrames();detailWindow?.close();pendingRequest?.abort?.();clearInterval(channelTimer);clearTimeout(timer);window.removeEventListener('message',message);send('error',{message:'同步已取消'});panel.remove();};
  const plain=value=>{const d=new DOMParser().parseFromString(String(value??''),'text/html');d.querySelectorAll('script,style').forEach(x=>x.remove());return (d.body.textContent||'').trim();};
  const num=value=>value===null||value===undefined||value===''?null:(Number.isFinite(Number(value))?Number(value):null);
  const place=value=>{const out=[];for(const line of String(value||'').split(/<br\s*\/?\s*>|\r?\n/i)){let current='';for(const part of line.split(/[,，]/)){if(/星期/.test(current)&&/^\s*\d.*周/.test(part)){out.push(plain(current));current=part;}else current+=(current?',':'')+part;}if(current.trim())out.push(plain(current));}return out;};
  const request=param=>new Promise((resolve,reject)=>{const t=setTimeout(()=>{pendingRequest?.abort?.();reject(Error('课程查询超时，请稍后重试'));},25000);try{pendingRequest=window.queryPublicCourse(param);pendingRequest.done(r=>{clearTimeout(t);resolve(r);}).fail(()=>{clearTimeout(t);reject(Error('课程查询失败，请确认官方登录仍有效'));});}catch{clearTimeout(t);reject(Error('官方查询接口不可用，请刷新官方页面后重试'));}});
  const cachedDetails=window.__xjtuPlannerDetailCache&&typeof window.__xjtuPlannerDetailCache==='object'?window.__xjtuPlannerDetailCache:null;
  const parseDetail=(text,code)=>{
    if(!text||!text.includes('开课单位')||/统一身份认证/.test(text))return null;
    if(code&&!text.includes(code))return null;
    const field=label=>{const m=text.match(new RegExp(label+'\\s*[:：]\\s*([^\\n]+)'));return m?m[1].trim():'';};
    const department=field('开课单位');if(!department)return null;
    return {department,exam:field('考试类型'),detailText:text.slice(0,60000),detailFresh:true};
  };
  function row(r,page){const code=plain(r.courseNumber),index=plain(r.courseIndex),enrolled=num(r.numberOfFirstVolunteer),capacity=num(r.classCapacity),type=plain(r.publicCourseTypeName);if(!/^[A-Z]+\d+$/.test(code)||!/^\d+$/.test(index)||capacity===null||!['基础通识类核心课','基础通识类选修课'].includes(type))throw Error('官方返回的课程格式已改变，请勿覆盖原数据');return {id:code+'['+index+']',code,name:plain(r.courseName),teachers:plain(r.teacherName),type:type.includes('核心')?'core':'elective',module:plain(r.courseSection),credits:num(r.credit),capacity,enrolled,full:String(r.isFull)==='1'||enrolled!==null&&enrolled>=capacity,scheduleText:place(r.teachingPlace),remarks:String(r.isHasExpTime)==='1'?['另有未排定实验或实践，请联系教师确认']:[],hours:plain(r.hours),sourcePage:page,department:'',exam:'',detailText:'',detailFresh:false};}
  async function detailFetch(code){
    const controller=new AbortController(),t=setTimeout(()=>controller.abort(),10000);
    try{const r=await fetch('/xsxkapp/sys/xsxkapp/*default/coursedetail.do?courseNum='+encodeURIComponent(code),{credentials:'same-origin',cache:'no-store',redirect:'error',signal:controller.signal});if(!r.ok)return null;const d=new DOMParser().parseFromString(await r.text(),'text/html');d.querySelectorAll('script,style,input,form').forEach(x=>x.remove());const text=(d.body.textContent||'').replace(/[ \t]+/g,' ').replace(/\n\s*\n/g,'\n').trim();return parseDetail(text);}catch{return null;}finally{clearTimeout(t);}
  }
  async function detailIframe(code,timeoutMs){
    if(typeof HTMLIFrameElement==='undefined')return 'blocked';
    const frame=document.createElement('iframe');
    frame.style.cssText='position:fixed;left:-9999px;top:-9999px;width:1px;height:1px;border:0;opacity:0;pointer-events:none';
    let loaded=false;
    frame.onload=()=>{loaded=true;};
    activeFrames.add(frame);
    document.body.append(frame);
    try{
      frame.src=source+'/xsxkapp/sys/xsxkapp/*default/coursedetail.do?courseNum='+encodeURIComponent(code);
      const deadline=Date.now()+timeoutMs;
      while(Date.now()<deadline&&!skipping()){
        await delay(80);
        try{
          const win=frame.contentWindow;
          if(!win)return 'blocked';
          const origin=win.location.origin;
          const href=win.location.href;
          if(origin!==source){
            if(loaded&&href!=='about:blank')return 'blocked';
            continue;
          }
          const text=(win.document?.body?.innerText||'').trim();
          if(/统一身份认证/.test(text))return 'blocked';
          const parsed=parseDetail(text,code);
          if(parsed)return parsed;
        }catch{
          if(loaded)return 'blocked';
        }
      }
      return null;
    }finally{
      activeFrames.delete(frame);
      try{frame.remove();}catch{}
    }
  }
  async function detailTab(code){
    if(!detailWindow||detailWindow.closed)detailWindow=window.open('about:blank','xjtu-planner-course-detail');
    if(!detailWindow)return null;
    try{detailWindow.location.href=source+'/xsxkapp/sys/xsxkapp/*default/coursedetail.do?courseNum='+encodeURIComponent(code);}catch{return null;}
    const deadline=Date.now()+12000;
    while(Date.now()<deadline&&!skipping()){
      await delay(80);
      try{
        if(detailWindow.closed)return null;
        if(detailWindow.location.origin!==source)continue;
        const text=(detailWindow.document.body?.innerText||'').trim();
        const parsed=parseDetail(text,code);
        if(parsed)return parsed;
      }catch{/* Official authentication may temporarily be on another origin. */}
    }
    return null;
  }
  start.onclick=async()=>{
    if(running)return;running=true;start.disabled=true;stopped=false;window.__xjtuPlannerSkipDetails=false;result=null;download.hidden=true;clearInterval(channelTimer);clearTimeout(timer);nonce=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('');
    if(!desktopMode)receiver=window.open(plannerOrigin+'/#sync-receive='+nonce,'_blank');
    const progress=(s,phase)=>{status.textContent=s;send('progress',phase?{message:s,phase}:{message:s});};
    try{
      check();const param=window.buildQueryTCParam(''),query=JSON.parse(param.querySetting);
      if(query.data.teachingClassType!=='XGXK')throw Error('请先切换到“基础通识类（核心/选修）”标签');
      // Official page keeps authentication and student context; only query controls are adjusted here.
      query.data.checkConflict='';query.data.checkCapacity='';query.data.queryContent='';query.pageSize='100';query.pageNumber='0';query.order='';
      const startedAt=new Date().toISOString(),rows=[],seen=new Set();let total=null,pages=0,actualPageSize=null;
      for(let page=0;page<500;page++){
        check();query.pageNumber=String(page);const response=await request({querySetting:JSON.stringify(query)});check();
        if(String(response?.code)!=='1')throw Error(String(response?.code)==='302'?'官方登录已过期，请重新登录后同步':'官方未返回有效课程列表，请稍后重试');
        const count=Number(response.totalCount);if(!Number.isInteger(count)||count<1||count>5000||!Array.isArray(response.dataList))throw Error('课程列表为空或总数无效，原数据保持不变');
        if(total!==null&&total!==count)throw Error('同步期间开课总数发生变化，请重新同步');total=count;
        if(actualPageSize===null){actualPageSize=response.dataList.length;if(actualPageSize<1)throw Error('课程列表为空，原数据保持不变');}
        const expected=Math.min(actualPageSize,total-page*actualPageSize);if(response.dataList.length!==expected)throw Error('分页数量不完整，原数据保持不变');
        for(const raw of response.dataList){const c=row(raw,page+1);if(seen.has(c.id))throw Error('分页出现重复课程，请重新同步');seen.add(c.id);rows.push(c);}
        pages=page+1;progress('正在同步课程：'+rows.length+' / '+total+' 个教学班');
        if(rows.length===total)break;await delay(40);
      }
      if(rows.length!==total)throw Error('未读取完整课程列表');
      if(cachedDetails)rows.forEach(course=>{const old=cachedDetails[course.code];if(old&&typeof old==='object')Object.assign(course,{department:plain(old.department),exam:plain(old.exam),detailText:plain(old.detailText),detailFresh:false});});
      // Only core courses need department metadata (for 经管类 classification); electives never require detail pages.
      const coreCodes=[...new Set(rows.filter(c=>c.type==='core').map(c=>c.code))];
      const detailCodes=cachedDetails?coreCodes.filter(code=>!(cachedDetails[code]?.department||cachedDetails[code]?.detailText)):coreCodes;
      let fresh=0,done=0,detailFailures=0,mode='auto',tabQueue=Promise.resolve();
      const safeTab=code=>{const run=tabQueue.then(()=>skipping()?null:detailTab(code));tabQueue=run.catch(()=>null);return run;};
      const probeDetail=async code=>{
        const fetched=await detailFetch(code);
        if(fetched){mode='fetch';return fetched;}
        if(!desktopMode||skipping())return null;
        const viaFrame=await detailIframe(code,5000);
        if(viaFrame&&viaFrame!=='blocked'){mode='iframe';return viaFrame;}
        if(viaFrame==='blocked')mode='tab';
        if(skipping())return null;
        const viaTab=await safeTab(code);
        if(viaTab)mode='tab';
        return viaTab;
      };
      const applyDetail=(code,d)=>{if(!d)return;fresh++;rows.filter(c=>c.code===code).forEach(c=>Object.assign(c,d));};
      if(detailCodes.length){
        progress('课程列表已完整；正在补取新增核心课详情 0 / '+detailCodes.length,'details');
        // Probe the first uncached core course to pick the fastest transport (HTML fetch -> silent iframe -> tab).
        const first=detailCodes[0];
        const firstResult=await probeDetail(first);
        check();
        done=1;
        if(firstResult){applyDetail(first,firstResult);detailFailures=0;}
        else detailFailures=1;
        progress('课程列表已完整；正在补取新增核心课详情 '+done+' / '+detailCodes.length,'details');
        if(detailCodes.length>1&&!skipping()){
          const rest=detailCodes.slice(1);
          const concurrency=(mode==='fetch'||mode==='iframe')?4:1;
          let cursor=0,aborted=false;
          const worker=async()=>{
            while(cursor<rest.length&&!aborted&&!skipping()){
              const code=rest[cursor++];
              let d=null;
              if(mode==='fetch'){
                d=await detailFetch(code);
              }else if(mode==='iframe'){
                const via=await detailIframe(code,8000);
                if(via==='blocked'){mode='tab';d=await safeTab(code);}
                else d=via;
              }else if(mode==='tab'){
                d=await safeTab(code);
              }else{
                d=await probeDetail(code);
              }
              if(stopped)return;
              done++;
              if(d){applyDetail(code,d);detailFailures=0;}
              else if(!skipping()){
                detailFailures++;
                if(detailFailures>=3){aborted=true;progress('新增详情暂不可访问，课程列表仍会完整更新。','details');return;}
              }
              if(!skipping())progress('课程列表已完整；正在补取新增核心课详情 '+done+' / '+detailCodes.length,'details');
            }
          };
          await Promise.all(Array.from({length:Math.min(concurrency,rest.length)},worker));
          check();
        }
      }
      result={format:'xjtu-general-sync',version:1,source,complete:true,scope,startedAt,capturedAt:new Date().toISOString(),pages,total,courses:rows};
      const tail=detailCodes.length?(window.__xjtuPlannerSkipDetails?'已跳过剩余详情，补取 '+fresh+' / '+detailCodes.length+' 门核心课详情。':'复用缓存，补取 '+fresh+' / '+detailCodes.length+' 门新增核心课详情。'):'全部核心课详情已复用缓存。';
      progress('完成：'+total+' 个教学班，共 '+pages+' 页；'+tail);download.hidden=false;
      send('result',{payload:result});if(!desktopMode)channelTimer=setInterval(()=>send('result',{payload:result}),1500);timer=setTimeout(()=>clearInterval(channelTimer),120000);
    }catch(e){progress(e.message||'同步失败，原数据保持不变');send('error',{message:status.textContent});}finally{cleanupFrames();detailWindow?.close();detailWindow=null;running=false;start.disabled=false;start.textContent='重新同步';}
  };
  download.onclick=()=>{if(!result)return;const url=URL.createObjectURL(new Blob([JSON.stringify(result)],{type:'application/json'})),a=document.createElement('a');a.href=url;a.download='交大通识课程-'+result.capturedAt.slice(0,10)+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
  if(desktopMode){status.textContent='正在自动同步课程…';start.onclick();}
}
if(typeof module!=='undefined'&&module.exports)module.exports=xjtuSyncHelper;
