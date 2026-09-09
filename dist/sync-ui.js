(function(){
  'use strict';
  const app=window.PlannerApp,S=window.SyncCore,$=id=>document.getElementById(id);
  let pending=null,received=false;
  const say=t=>{$('sync-status').textContent=t;};
  function preview(raw){
    const safe=S.validate(raw),next=S.merge(safe,app.bundled),change=S.diff(app.current().courses,next.courses);
    if(S.scopeKey(safe.scope)!==S.scopeKey(app.bundled.meta.scope))throw Error('同步范围为“'+safe.scope+'”。当前课表仅支持“'+app.bundled.meta.scope+'”，未应用更新，请切换官方批次与校区后重试。');
    pending=safe;$('sync-preview').hidden=false;$('sync-apply').disabled=false;
    const detailCount=new Set(safe.courses.filter(c=>c.detailFresh).map(c=>c.code)).size;
    $('sync-preview-text').textContent=(Date.parse(safe.capturedAt)<Date.parse(app.current().meta.capturedAt)?'注意：这份数据早于当前快照。':'')+`${safe.scope}；完整读取 ${safe.pages} 页、${safe.total} 个教学班。新增 ${change.added} 个，移除 ${change.removed} 个，课程信息变化 ${change.changed} 个。课程详情刷新 ${detailCount} / ${new Set(safe.courses.map(c=>c.code)).size} 门。完成时间：${new Date(safe.capturedAt).toLocaleString('zh-CN')}。应用后重新计算方案；已修与没空记录保留。`;
    say('已收到完整数据。请预览变化后应用更新。');app.showCatalog();
  }
  $('sync-open').onclick=()=>{$('sync-guide').hidden=!$('sync-guide').hidden;};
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
