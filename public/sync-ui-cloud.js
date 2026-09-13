(function(){
  'use strict';
  const app=window.PlannerApp,S=window.SyncCore,$=id=>document.getElementById(id);
  const button=$('sync-open'),status=$('sync-status'),setup=$('desktop-setup'),fallback=$('sync-fallback');
  if(!button||!status||!setup||!fallback)return;
  const legacySync=button.onclick;
  const localPlanner=['http://127.0.0.1:8766','http://localhost:8766'].includes(location.origin);
  const windows=/Windows/i.test(navigator.userAgent||'');
  const say=text=>{status.textContent=text;};
  const transfer=$('sync-transfer');if(transfer)transfer.hidden=true;
  button.textContent='同步最新课程 ↻';
  setup.querySelector('summary').textContent='高级选项：从交大刷新';
  setup.querySelectorAll('p')[0].textContent='普通用户无需安装助手。项目维护者可在 Windows 电脑从交大刷新并发布公共快照；其他 Windows 用户也可用助手只更新当前浏览器。';
  setup.querySelectorAll('p')[1].textContent='账号密码、验证码和学校登录会话始终留在维护者的交大官方窗口。公共快照只含课程、教师、时间、容量与类别信息。';
  const school=document.createElement('button');school.type='button';school.id='sync-school';school.className='secondary';school.textContent='从交大本机同步';school.hidden=!windows;fallback.before(school);
  school.onclick=()=>{if(typeof legacySync==='function')legacySync.call(button);};
  say(localPlanner?'本地版由维护者直接刷新学校数据；公开网页在任意设备上可直接下载最近一次公共快照。':'任何设备都可直接取得最近一次完整官方快照，无需在当前设备安装助手或登录交大。');

  button.onclick=async()=>{
    if(localPlanner){if(typeof legacySync==='function')legacySync.call(button);return;}
    button.disabled=true;say('正在下载并校验最新公共课程快照…');
    try{
      const response=await fetch('/api/sync/latest',{headers:{Accept:'application/json'},cache:'no-store',signal:AbortSignal.timeout(20000)});
      if(!response.ok){
        if(response.status===404)throw Error('公共课程快照正在初始化。维护者刷新后即可在所有设备直接同步。');
        throw Error('公共课程快照暂时不可用，请稍后重试。');
      }
      const raw=await response.json(),safe=S.validate(raw);
      if(S.scopeKey(safe.scope)!==S.scopeKey(app.bundled.meta.scope))throw Error('公共快照的学期或校区与当前应用不一致，未更新课程。');
      const current=app.current(),change=S.diff(current.courses,S.merge(safe,app.bundled).courses);
      if(Date.parse(safe.capturedAt)<Date.parse(current.meta.capturedAt)){
        say('当前浏览器中的课程数据更新，已保留现有数据。公共快照时间：'+new Date(safe.capturedAt).toLocaleString('zh-CN'));
        return;
      }
      app.apply(safe);app.showCatalog();
      say(`同步完成：${safe.total} 个教学班；新增 ${change.added}、移除 ${change.removed}、变化 ${change.changed}。公共快照时间：${new Date(safe.capturedAt).toLocaleString('zh-CN')}。`);
    }catch(error){say(error?.name==='TimeoutError'?'连接公共课程服务超时，请稍后重试。':error?.message||'同步失败，现有课程未改变。');}
    finally{button.disabled=false;}
  };
})();
