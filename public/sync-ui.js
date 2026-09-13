(function(){
  'use strict';
  const app=window.PlannerApp,S=window.SyncCore,$=id=>document.getElementById(id);
  let pending=null,received=false;
  const say=t=>{$('sync-status').textContent=t;};
  const nav=typeof navigator==='undefined'?{}:navigator;
  const mobile=/Android|iPhone|iPad|iPod|Mobile|MicroMessenger/i.test(nav.userAgent||'')||(/Macintosh/.test(nav.userAgent||'')&&nav.maxTouchPoints>1);
  const unsupported=mobile||!!nav.userAgent&&!/Windows/.test(nav.userAgent);
  function showTransfer(){
    $('sync-transfer').hidden=false;
    say(mobile?'手机不能运行 Windows 同步助手，也不能通过本机地址连接电脑。请导入电脑同步后导出的课程 JSON；微信中无法选文件时，请在系统浏览器打开本站。':'当前设备没有可用的 Windows 同步助手。可以从 Windows 电脑导出课程文件，在这里导入。');
  }
  if(unsupported){$('sync-open').textContent='更新课程数据（导入）';showTransfer();}
  $('sync-export').onclick=()=>{
    try{
      const raw=localStorage.getItem('xjtu-general-catalog-sync-v1');
      if(!raw)throw Error('尚无官方同步数据可导出。请先在 Windows 电脑完成一次官方同步，再导出课程文件。');
      const safe=S.validate(JSON.parse(raw));
      if(S.scopeKey(safe.scope)!==S.scopeKey(app.current().meta.scope))throw Error('缓存范围与当前课表不一致，请重新同步后再导出。');
      const blob=new Blob([JSON.stringify(safe,null,2)],{type:'application/json;charset=utf-8'}),url=URL.createObjectURL(blob),a=document.createElement('a');
      a.href=url;a.download='交大通识课程-'+safe.capturedAt.slice(0,10)+'.json';document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
      say('课程文件已导出。发送到手机后，在本站导入并应用更新；文件只含课程信息，不含账号、已修记录或没空时段。');
    }catch(e){say(e.message||'导出失败，请先完成一次官方同步。');}
  };
  function preview(raw){
    const safe=S.validate(raw),next=S.merge(safe,app.bundled),change=S.diff(app.current().courses,next.courses);
    if(S.scopeKey(safe.scope)!==S.scopeKey(app.bundled.meta.scope))throw Error('同步范围为“'+safe.scope+'”。当前课表仅支持“'+app.bundled.meta.scope+'”，未应用更新，请切换官方批次与校区后重试。');
    pending=safe;$('sync-preview').hidden=false;$('sync-apply').disabled=false;
    const detailCount=new Set(safe.courses.filter(c=>c.detailFresh).map(c=>c.code)).size;
    $('sync-preview-text').textContent=(Date.parse(safe.capturedAt)<Date.parse(app.current().meta.capturedAt)?'注意：这份数据早于当前快照。':'')+`${safe.scope}；完整读取 ${safe.pages} 页、${safe.total} 个教学班。新增 ${change.added} 个，移除 ${change.removed} 个，课程信息变化 ${change.changed} 个。课程详情刷新 ${detailCount} / ${new Set(safe.courses.map(c=>c.code)).size} 门。完成时间：${new Date(safe.capturedAt).toLocaleString('zh-CN')}。应用后重新计算方案；已修与没空记录保留。`;
    say('已收到完整数据。请预览变化后应用更新。');app.showCatalog();
  }
  $('sync-fallback').onclick=()=>{$('sync-guide').hidden=!$('sync-guide').hidden;};
  let desktopWindow=null,desktopNonce='',desktopDone=false,connectTimer=null,desktopTimer=null;
  const desktopOrigin='http://127.0.0.1:8768';
  $('sync-open').onclick=async()=>{
    if(unsupported){showTransfer();return;}
    if(desktopWindow&&!desktopWindow.closed&&!desktopDone){desktopWindow.focus();say('同步窗口已打开，请在官方窗口完成验证。');return;}
    clearTimeout(connectTimer);clearTimeout(desktopTimer);desktopDone=false;
    desktopNonce=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('');
    desktopWindow=window.open('about:blank','_blank');
    if(!desktopWindow){say('浏览器拦截了同步窗口。请允许本站弹窗后再次点击。');return;}
    desktopWindow.document.title='正在连接本机同步助手';
    desktopWindow.document.body.textContent='正在启动并连接本机同步助手，请稍候…';
    $('sync-open').disabled=true;say('正在连接本机助手…');
    try{
      const local=['http://127.0.0.1:8766','http://localhost:8766'].includes(location.origin);
      if(local){
        const r=await fetch('/api/sync-start',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}',signal:AbortSignal.timeout(12000)});
        if(!r.ok||!(await r.json()).ready)throw Error('本地助手未能启动。请重新运行“启动应用.cmd”后再试。');
      }else{
        const r=await fetch(desktopOrigin+'/health',{credentials:'omit',signal:AbortSignal.timeout(3500)});
        if(!r.ok||(await r.json()).app!=='xjtu-planner-sync')throw Error('本机同步助手不可用');
      }
      if(desktopWindow.closed)throw Error('同步窗口已关闭，请重新点击同步。');
      desktopWindow.location.href=desktopOrigin+'/sync.html#'+new URLSearchParams({parent:location.origin,nonce:desktopNonce});
      say('本机助手已连接，请在交大官方窗口完成验证。');
      connectTimer=setTimeout(()=>{say('同步窗口尚未响应。请检查窗口是否被浏览器隔离；也可从本地版重试。');$('desktop-setup').open=true;},10000);
      desktopTimer=setTimeout(()=>{desktopDone=true;say('同步等待已超时，现有数据未改变。请关闭同步窗口后重试。');},21*60*1000);
    }catch(e){
      desktopDone=true;
      try{desktopWindow.document.body.textContent='未能连接本机同步助手。请关闭此页，回到通识选课手册查看启动或课程文件导入指引。';}catch{}
      try{desktopWindow.close();}catch{}
      $('desktop-setup').open=true;$('sync-transfer').hidden=false;
      say(e.name==='TypeError'||e.name==='TimeoutError'?'无法连接本机助手。请先运行“启动同步助手.cmd”再试；若浏览器询问本地网络访问，请允许本次连接。也可打开本地版直接同步。':e.message);
    }finally{$('sync-open').disabled=false;}
  };
  window.addEventListener('message',e=>{
    if(e.origin!==desktopOrigin||e.source!==desktopWindow||e.data?.nonce!==desktopNonce||desktopDone)return;
    const d=e.data;
    if(d.type==='xjtu-desktop-connected'){clearTimeout(connectTimer);desktopWindow.postMessage({type:'xjtu-desktop-start',nonce:desktopNonce},desktopOrigin);}
    if(d.type==='xjtu-desktop-progress'&&typeof d.message==='string'){clearTimeout(connectTimer);say(d.message.slice(0,500));}
    if(d.type==='xjtu-desktop-error'){clearTimeout(connectTimer);clearTimeout(desktopTimer);desktopDone=true;say(typeof d.message==='string'?d.message.slice(0,500):'同步失败，原数据保持不变');}
    if(d.type==='xjtu-desktop-result'){
      desktopDone=true;clearTimeout(connectTimer);clearTimeout(desktopTimer);
      try{
        preview(d.payload);
        if(Date.parse(pending.capturedAt)<Date.parse(app.current().meta.capturedAt))throw Error('本次数据早于当前快照，请手动核对预览后决定是否应用。');
        app.apply(pending);pending=null;$('sync-preview').hidden=true;
        say('同步完成，已自动更新全部课程和方案候选；已修课程与没空时段保留。');
        desktopWindow.postMessage({type:'xjtu-desktop-ack',nonce:desktopNonce,applied:true},desktopOrigin);
      }catch(err){say(err.message||'更新失败，原数据保持不变');desktopWindow.postMessage({type:'xjtu-desktop-ack',nonce:desktopNonce,applied:false},desktopOrigin);}
    }
  });
  const supported=/^https?:$/.test(location.protocol);
  $('sync-bookmark').href=supported?'javascript:'+encodeURIComponent('('+window.xjtuSyncHelper.toString()+')('+JSON.stringify(location.origin)+');void 0'):'#';
  $('sync-bookmark').onclick=e=>{e.preventDefault();say(supported?'请把“交大通识同步”拖到浏览器书签栏，在交大通识课页面点击这个书签。':'请通过公开 HTTPS 网站或启动本地 HTTP 服务使用同步书签。');};
  $('sync-apply').onclick=()=>{if(!pending)return;try{app.apply(pending);pending=null;$('sync-preview').hidden=true;say('已应用最新课程数据，课程库与抢课方案已更新。');}catch(e){say(e.message||'保存失败，原数据保持不变');}};
  $('sync-discard').onclick=()=>{pending=null;$('sync-preview').hidden=true;say('已取消此次更新，保留现有课程数据。');};
  $('sync-file').onchange=async e=>{const f=e.target.files[0];if(!f)return;try{if(f.size>12000000)throw Error('文件过大，请选择同步助手导出的课程 JSON');preview(JSON.parse(await f.text()));}catch(err){say(err instanceof SyntaxError?'无法解析 JSON，请选择同步助手生成的文件':err.message);}finally{e.target.value='';}};
  $('sync-reset').onclick=()=>{try{app.reset();pending=null;$('sync-preview').hidden=true;say('已恢复网站附带的初始快照，个人记录保持不变。');}catch(e){say(e.message);}};
  const match=location.hash.match(/^#sync-receive=([a-f0-9]{32})$/);
  if(match){
    const nonce=match[1],sender=window.opener;app.showCatalog();$('sync-guide').hidden=false;
    if(!sender){say('浏览器隔离了页面连接。请在官方同步助手中下载课程 JSON，再在此导入。');return;}
    let readyTimer,deadline;
    const receive=e=>{
      if(e.origin!==S.SOURCE||e.source!==sender||e.data?.nonce!==nonce)return;
      if(e.data.type==='xjtu-sync-progress'&&typeof e.data.message==='string')say(e.data.message.slice(0,500));
      if(e.data.type==='xjtu-sync-error'){say(typeof e.data.message==='string'?e.data.message.slice(0,500):'同步失败，原数据保持不变');clearInterval(readyTimer);}
      if(e.data.type==='xjtu-sync-result'&&!received){try{preview(e.data.payload);received=true;sender.postMessage({type:'xjtu-sync-ack',nonce},S.SOURCE);clearInterval(readyTimer);clearTimeout(deadline);history.replaceState(null,'',location.pathname+location.search+'#catalog');}catch(err){say(err.message);clearInterval(readyTimer);}}
    };
    window.addEventListener('message',receive);
    const ready=()=>sender.postMessage({type:'xjtu-sync-ready',nonce},S.SOURCE);ready();readyTimer=setInterval(ready,1200);
    deadline=setTimeout(()=>{clearInterval(readyTimer);window.removeEventListener('message',receive);if(!received)say('等待同步超时。原课程数据未改变，可使用助手导出的 JSON 继续导入。');},30*60*1000);
    window.addEventListener('pagehide',()=>{clearInterval(readyTimer);clearTimeout(deadline);window.removeEventListener('message',receive);},{once:true});
  }
})();
