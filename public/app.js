'use strict';
const P=window.Planner, BUNDLED=window.CATALOG, reviews=BUNDLED.reviews;
let catalog=BUNDLED.courses.map(P.prepare);
const SYNC_KEY='xjtu-general-catalog-sync-v1';
const $=id=>document.getElementById(id), esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const defaultState=()=>({version:1,curriculum:null,cohort:2026,target:2,completed:[],busy:[],retained:[],respectSiteConflict:false,avoidNegative:true,allowPractice:false});
let state=defaultState(),activeView='schedule',selectedWeeks=Array.from({length:16},(_,i)=>i+1),catalogPage=1,currentPlans=[],toastTimer;
function cleanState(raw){
  const s=defaultState();if(!raw||raw.version!==1)return s;
  for(const k of ['avoidNegative','allowPractice'])if(typeof raw[k]==='boolean')s[k]=raw[k];
  if(Number.isInteger(+raw.target)&&+raw.target>=1&&+raw.target<=6)s.target=Math.min(P.MAX_TARGET,+raw.target);
  if(Number.isInteger(+raw.cohort)&&+raw.cohort>=2000&&+raw.cohort<=2035)s.cohort=+raw.cohort;
  s.busy=[...new Set((raw.busy||[]).filter(k=>/^([1-9]|1[0-6])-[1-7]-([1-9]|1[0-4])$/.test(k)))];
  s.retained=[...new Set((raw.retained||[]).filter(id=>typeof id==='string'&&/^[A-Z]+\d+\[\d+\]$/.test(id)))];
  s.completed=P.dedupe((raw.completed||[]).filter(c=>c&&typeof c.name==='string'&&Number.isFinite(c.credits)&&c.credits>0&&c.credits<=10&&['core','elective','external'].includes(c.type)).map(c=>({...c,coreGroups:(c.coreGroups||[]).filter(g=>P.GROUPS.includes(g))})));
  if(raw.curriculum){try{s.curriculum=Curriculum.validate(raw.curriculum);}catch{notify('保存的培养方案无效，已恢复专业预设；请重新核对要求');}}
  return s;
}
function notify(t){$('toast').textContent=t;$('toast').style.display='block';clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').style.display='none',3500);}
function save(){
  state.updatedAt=new Date().toISOString();
  try{localStorage.setItem('xjtu-general-planner-public-v1',JSON.stringify(state));$('save-status').textContent='已保存到本机浏览器';}catch{$('save-status').textContent='浏览器存储不可用';}

  renderDegree();if($('energy-availability'))$('energy-availability').textContent=requiredAvailability();
}
function setView(view){activeView=view;document.querySelectorAll('.view').forEach(e=>e.classList.toggle('active',e.id===`view-${view}`));document.querySelectorAll('.sidebar nav button').forEach(e=>e.classList.toggle('active',e.dataset.view===view));if(view==='schedule')renderSettings();if(view==='plans')renderPlans();if(view==='catalog')renderCatalog();if(view==='history')renderHistory();if(view==='rules')renderRules();if(view==='curriculum')window.CurriculumUI.render();window.scrollTo({top:0,behavior:'instant'});}
function renderDegree(){const a=P.audit(state.completed,state.cohort,state.curriculum),r=state.curriculum||{total:12,core:6,elective:6,minModules:3};$('credit-total').textContent=a.core+a.elective;$('credit-target').textContent=r.total?`/ ${r.total} 学分`:'学分 · 总量不限';$('credit-bar').style.width=`${r.total?Math.min((a.core+a.elective)/r.total*100,100):0}%`;$('degree-mini').innerHTML=`<div class="mini-line"><span>核心课</span><span>${a.core} / ${r.core||'不限'}</span></div><div class="mini-line"><span>选修课</span><span>${a.elective} / ${r.elective||'不限'}</span></div><div class="mini-line"><span>模块</span><span>${Object.values(a.modules).filter(v=>v).length} / ${r.minModules||'不限'}</span></div>`;$('active-program').textContent='西安交通大学 · '+(state.curriculum?.name||'全校通用通识方案');$('rules-program').textContent='当前使用：'+(state.curriculum?.name||'全校通用通识方案')+'。下方按已保存的要求核对。';$('preset-reference').open=!state.curriculum;}
function auditHTML(a){return `<div class="audit-grid">${a.items.map(i=>`<div class="audit-item ${i.current>=i.target?'done':''} ${i.key==='energy'?'wide':''}"><span>${i.current>=i.target?'✓ ':''}${esc(i.label)}</span><b>${i.current} / ${i.target} ${i.unit}</b></div>`).join('')}</div>${a.violations.map(v=>`<div class="warning">${esc(v)}</div>`).join('')}`;}
function renderSettings(){
  state.target=Math.max(state.target,Math.min(P.MAX_TARGET,state.retained.length));
  for(const option of $('target').options)option.disabled=+option.value<state.retained.length;
  $('target').value=state.target;$('cohort').value=state.cohort;$('avoid-negative').checked=state.avoidNegative;$('allow-practice').checked=state.allowPractice;
  const available=catalog.filter(c=>!state.retained.includes(c.id)&&!state.completed.some(x=>P.same(x,c)));
  $('retained-list').innerHTML='<label class="field">本学期已经选上的课程<select id="retained-course"><option value="">选填：选择教学班</option>'+available.map(c=>`<option value="${esc(c.id)}">${esc(c.name)} · ${esc(c.id)} · ${esc(c.teachers)}</option>`).join('')+'</select></label><button class="small-button" id="add-retained">加入本学期在修</button>'+catalog.filter(c=>state.retained.includes(c.id)).map(c=>`<div class="retained"><label class="check"><input type="checkbox" data-retain="${esc(c.id)}" checked><span>保留已选：${esc(c.name)}</span></label><small>${esc(c.id)} · ${c.credits} 学分<br>${c.scheduleText.map(esc).join('<br>')}</small></div>`).join('')+'<p class="muted">仅记录你本学期已选上的课程，不会向学校提交选课或退课。</p>';
  $('add-retained').onclick=()=>{
    const id=$('retained-course').value;
    const course=catalog.find(c=>c.id===id);
    if(!course)return;
    if(state.retained.length>=P.MAX_TARGET){notify('本学期已保留 3 门通识课，请先核对在修记录');return;}
    const fixed=catalog.filter(c=>state.retained.includes(c.id));
    if(fixed.some(c=>P.same(c,course))){notify('同一课程只能保留一个教学班');return;}
    const core=course.type==='core',limit=core?P.MAX_TERM_CORE:P.MAX_TERM_ELECTIVE;
    if(fixed.filter(c=>c.type===course.type).length>=limit){
      notify('本学期'+(core?'核心课':'选修课')+'已达 '+limit+' 门上限，请先核对在修记录');return;
    }
    state.retained.push(id);
    state.target=Math.max(state.target,state.retained.length);
    save();renderSettings();renderTimeGrid();
  };
  state.retained.filter(id=>!catalog.some(c=>c.id===id)).forEach(id=>{const line=document.createElement('p'),button=document.createElement('button');line.textContent='当前列表未找到：'+id+' ';button.textContent='移除失效记录';button.className='small-button';button.onclick=()=>{state.retained=state.retained.filter(x=>x!==id);save();renderSettings();renderTimeGrid();};line.append(button);$('retained-list').append(line);});
  document.querySelectorAll('[data-retain]').forEach(el=>el.onchange=()=>{state.retained=state.retained.filter(id=>id!==el.dataset.retain);save();renderSettings();renderTimeGrid();});
}
function renderWeekChips(){$('week-chips').innerHTML=Array.from({length:16},(_,i)=>`<button class="${selectedWeeks.includes(i+1)?'active':''}" data-week="${i+1}" aria-pressed="${selectedWeeks.includes(i+1)}">${i+1}</button>`).join('');document.querySelectorAll('[data-week]').forEach(b=>b.onclick=()=>{let w=+b.dataset.week;if(selectedWeeks.includes(w)){if(selectedWeeks.length===1){notify('至少保留一个周次');return;}selectedWeeks=selectedWeeks.filter(x=>x!==w);}else selectedWeeks.push(w);renderWeekChips();renderTimeGrid();});}
function renderTimeGrid(){
  const busy=new Set(state.busy),fixed=catalog.filter(c=>state.retained.includes(c.id));
  let h='<thead><tr><th>节次</th>'+[... '一二三四五六日'].map(d=>`<th>周${d}</th>`).join('')+'</tr></thead><tbody>';
  for(let p=1;p<=12;p++){h+=`<tr><th>${p}</th>`;for(let d=1;d<=7;d++){
    const count=selectedWeeks.filter(w=>busy.has(`${w}-${d}-${p}`)).length,fs=fixed.filter(c=>c.sessions.some(s=>s.day===d&&p>=s.start&&p<=s.end&&s.weeks.some(w=>selectedWeeks.includes(w))));
    const cls=count===selectedWeeks.length?'busy':count?'partial':'';
    h+=`<td><button data-slot="${d}-${p}" class="${cls} ${fs.length?'fixed':''}" aria-label="周${'一二三四五六日'[d-1]}第${p}节" aria-pressed="${count>0}" title="${esc(fs.map(c=>c.name).join('、')||'点击切换没空状态')}">${count===selectedWeeks.length?'没空':count?'部分周':fs.length?'已选':''}</button></td>`;
  }h+='</tr>';}h+='</tbody>';$('timegrid').innerHTML=h;
  $('busy-summary').textContent=`已标记 ${state.busy.length} 个周次时段 · 本次设置 ${selectedWeeks.length} 周`;
  document.querySelectorAll('[data-slot]').forEach(b=>b.onclick=()=>{const keys=selectedWeeks.map(w=>`${w}-${b.dataset.slot}`),remove=keys.every(k=>busy.has(k));keys.forEach(k=>remove?busy.delete(k):busy.add(k));state.busy=[...busy];save();renderTimeGrid();});
}
function snapshotCourse(c){return {code:c.code,name:c.name,type:c.type,module:c.module,credits:c.credits,coreGroups:c.coreGroups,entrepreneurship:c.entrepreneurship,department:c.department||''};}
function addCompleted(c){if(state.completed.some(x=>P.same(x,c))){notify('这门课程已经在已修记录里');return;}if(catalog.some(x=>state.retained.includes(x.id)&&P.same(x,c))){notify('该课程仍在本学期保留列表，请确认是否已经修完');return;}state.completed.push(snapshotCourse(c));save();renderHistory();notify(`已添加：${c.name}`);}
function renderHistorySearch(){
  const q=P.norm($('history-search').value),unique=P.dedupe(catalog),matches=(q?unique.filter(c=>P.norm(c.name+c.code).includes(q)):[]).slice(0,12);
  $('history-results').innerHTML=!q?'<p class="muted">搜索后添加，或在下方手动录入未开设的往年课程。</p>':!matches.length?'<p class="empty">本学期课程库中未找到，请使用手动录入。</p>':matches.map(c=>`<div class="result-row"><div><b>${esc(c.name)}</b><small>${esc(c.code)} · ${c.type==='core'?'核心':'选修'} · ${c.credits} 学分<br>${esc(c.module)}</small></div><button class="small-button" data-add-past="${esc(c.id)}" ${state.completed.some(x=>P.same(x,c))?'disabled':''}>${state.completed.some(x=>P.same(x,c))?'已添加':'添加'}</button></div>`).join('');
  document.querySelectorAll('[data-add-past]').forEach(b=>b.onclick=()=>addCompleted(catalog.find(c=>c.id===b.dataset.addPast)));
}
function renderHistory(){renderHistorySearch();$('history-count').textContent=`${state.completed.length} 门`;$('completed-list').innerHTML=state.completed.length?state.completed.map((c,i)=>`<div class="completed-row"><div><b>${esc(c.name)}</b><small>${esc(c.code||'手动录入')} · ${c.credits} 学分 · ${c.type==='core'?'核心课':c.type==='external'?'外部创新创业课':'选修课'}<br>${esc(c.type==='external'?'不计入通识学分':c.module)}</small></div><button class="small-button" data-remove="${i}" aria-label="移除${esc(c.name)}">移除</button></div>`).join(''):'<div class="empty">还没有已修记录。<br>添加后，会计算剩余要求并排除重复课程。</div>';$('history-audit').innerHTML=auditHTML(P.audit(state.completed,state.cohort,state.curriculum));document.querySelectorAll('[data-remove]').forEach(b=>b.onclick=()=>{state.completed.splice(+b.dataset.remove,1);save();renderHistory();});}
function ratingLabel(c){return c.reviewScore===null?'暂无等级评价':`${c.reviewScore.toFixed(1)} / 5${c.reviewMixed?' · 分歧':''}`;}
function tags(c){const pr=P.pressure(c);return `<span class="tag ${pr.tone}">${pr.label} · ${c.remaining===null?'余量未知':`余 ${c.remaining} / ${c.capacity}`}</span><span class="tag">${c.type==='core'?'核心':'选修'} ${c.credits} 学分</span>${c.reviewScore!==null?`<span class="tag ${c.reviewMixed?'amber':''}">民间 ${ratingLabel(c)}</span>`:''}`;}
function courseButton(c){return `<button class="course-link" data-detail="${esc(c.id)}">${esc(c.name)}</button>`;}
function bindDetails(){document.querySelectorAll('[data-detail]').forEach(b=>b.onclick=()=>openDetail(b.dataset.detail));}
function renderCatalog(){
  const q=P.norm($('catalog-search').value),type=$('catalog-type').value,mod=$('catalog-module').value,status=$('catalog-status').value;
  const filtered=catalog.filter(c=>(!q||P.norm(c.name+c.code+c.teachers).includes(q))&&(!type||c.type===type)&&(!mod||c.module===mod)&&(!status||status==='full'&&c.full||status==='open'&&!c.full&&c.remaining>0||status==='reviewed'&&c.reviewIds.length||status==='eligible'&&!P.eligible(c,state,catalog).length));
  const totalPages=Math.max(1,Math.ceil(filtered.length/25));catalogPage=Math.min(catalogPage,totalPages);
  $('catalog-body').innerHTML=filtered.slice((catalogPage-1)*25,catalogPage*25).map(c=>{const pr=P.pressure(c),reasons=P.eligible(c,state,catalog);return `<tr><td>${courseButton(c)}<small>${esc(c.id)} · ${c.credits} 学分<br>${esc(c.teachers)}<br>${c.type==='core'?'核心':'选修'} · ${esc(c.module)}</small></td><td class="times">${c.scheduleText.map(esc).join('<br>')||'时间待确认'}${c.remarks.length?`<small>${c.remarks.map(esc).join('；')}</small>`:''}</td><td><div class="capacity-num">${c.remaining===null?'—':c.remaining}<small> / ${c.capacity}</small></div><small>已选 ${c.enrolled===null?esc(c.enrolledText):c.enrolled}</small><div class="pressure-bar ${pr.tone}"><i style="width:${pr.value}%"></i></div><span class="tag ${pr.tone}">${pr.label}</span></td><td>${ratingLabel(c)}<small>${c.reviewCount?`${c.reviewCount} 条等级评价`:'无评分不代表差评'}</small></td><td>${c.selected?'<span class="tag">本学期已选</span>':!reasons.length?'<span class="tag green">可纳入方案</span>':reasons.map(r=>`<span class="tag ${/满员|冲突/.test(r)?'amber':''}">${esc(r)}</span>`).join(' ')}</td></tr>`;}).join('')||'<tr><td colspan="5" class="empty">没有符合筛选条件的教学班。</td></tr>';
  $('catalog-count').textContent=`显示 ${filtered.length?((catalogPage-1)*25+1):0}–${Math.min(catalogPage*25,filtered.length)} / ${filtered.length} 个教学班`;$('catalog-page').textContent=`${catalogPage} / ${totalPages}`;$('prev-page').disabled=catalogPage<=1;$('next-page').disabled=catalogPage>=totalPages;bindDetails();
}
function renderPlans(){
  const missing=state.retained.filter(id=>!catalog.some(c=>c.id===id));if(missing.length){currentPlans=[];$('plans-summary').textContent='以下在修教学班不在当前课程库中，请先在安排时段中移除或重新选择：'+missing.join('、');$('plans-list').innerHTML='';return;}
  const result=P.generate(state,catalog);currentPlans=result.plans;
  const fixed=catalog.filter(c=>state.retained.includes(c.id)),conflicts=fixed.filter(c=>P.busyConflict(c,new Set(state.busy)));
  $('plans-summary').innerHTML=`<strong>${result.plans.length?`${result.eligible} 个教学班符合条件 · ${result.plans.length} 套可选方案`:'暂时没有新增课程方案'}</strong>${esc(result.message)}${fixed.length?`<p>本学期保留：${fixed.map(c=>`${esc(c.name)}（${c.credits} 学分）`).join('、')}。方案中的志愿仅针对新增课程。</p>`:''}${conflicts.length?`<p class="fixed-warning">已选课与新标记的没空时段冲突：${conflicts.map(c=>esc(c.name)).join('、')}。请先调整没空时段或本地保留设置。</p>`:''}`;
  if(conflicts.length){$('plans-list').innerHTML='<div class="panel empty">保留课程本身存在时间冲突，暂不展示可行方案。请先解决上方冲突。</div>';currentPlans=[];return;}
  const baseAudit=P.audit([...state.completed,...fixed],state.cohort,state.curriculum);
  if(baseAudit.violations.length){$('plans-summary').innerHTML+=`<div class="warning">现有记录需要核对：${baseAudit.violations.map(esc).join('；')}。下方只表示新增课程没有进一步突破限制。</div>`;}
  $('plans-list').innerHTML=result.plans.length?`<div class="plan-grid">${result.plans.map((plan,i)=>`<article class="plan-card"><header class="plan-heading"><h2>${esc(plan.title)}</h2><small>新增 ${plan.courses.length} 门 / ${plan.courses.reduce((s,c)=>s+c.credits,0)} 学分</small></header><div class="plan-note">${{balanced:'综合考虑专业要求、课程评价与当前余量',steady:'把绝对余量和已选比例放在更重要的位置',reviews:'优先考虑直接匹配的历史等级评价',requirements:'优先推进尚未满足的模块与学分类别'}[plan.mode]}</div>${plan.courses.map((c,j)=>`<div class="wish"><div class="wish-number"><strong>${j+1}</strong><small>志愿</small></div><div><h3>${courseButton(c)}</h3><div class="meta">${esc(c.id)} · ${esc(c.teachers)}</div><div class="times">${c.scheduleText.map(esc).join('<br>')}</div><div class="meta">${esc(c.module)}${c.coreGroups.length?' · '+esc(c.coreGroups.join(' / ')):''}</div><div class="tags">${tags(c)}</div>${c.extraPractice?'<p class="fixed-warning">另有未排定实践，须自行确认后再选。</p>':''}${j>=1?'<p class="muted">不同课程可能分别落选，请在学校系统中核对志愿。</p>':''}</div></div>`).join('')}<div class="plan-benefits"><p>新增课程带来的预计进展</p>${plan.differences.map(d=>`<div>＋ ${esc(d)}</div>`).join('')||'<div>本组合未推进尚未满足的要求，可按个人兴趣比较其他方案。</div>'}<div>${esc(requiredSummary(plan.after))}</div></div><div class="plan-preview" id="preview-${i}"></div><footer class="plan-footer"><span>仅为课程规划，不提交选课</span><div><button class="small-button" data-preview="${i}">看课表</button> <button class="small-button" data-export-plan="${i}">保存方案</button></div></footer></article>`).join('')}</div>`:'<div class="panel empty">调整目标门数或可用时段后，再生成方案。</div>';
  bindDetails();document.querySelectorAll('[data-preview]').forEach(b=>b.onclick=()=>renderPreview(+b.dataset.preview));document.querySelectorAll('[data-export-plan]').forEach(b=>b.onclick=()=>exportPlan(+b.dataset.exportPlan));
}
function renderPreview(i){const el=$(`preview-${i}`);if(el.classList.contains('open')){el.classList.remove('open');return;}const plan=currentPlans[i];let html='<p class="preview-label">周安排总览（跨周合并展示） · 具体周次以课程文字为准</p><div class="table-scroll"><table class="timegrid"><tr><th>节</th>'+[...'一二三四五六日'].map(x=>`<th>${x}</th>`).join('')+'</tr>';for(let p=1;p<=12;p++){html+=`<tr><th>${p}</th>`;for(let d=1;d<=7;d++){const hits=plan.courses.map((c,j)=>c.sessions.some(s=>s.day===d&&p>=s.start&&p<=s.end)?j+1:0).filter(Boolean);html+=`<td><button tabindex="-1" class="${hits[0]===1?'preview-one':hits[0]===2?'preview-two':hits[0]===3?'preview-three':''}">${hits.map(x=>`志愿${x}`).join('/')}</button></td>`;}html+='</tr>';}html+='</table></div>';el.innerHTML=html;el.classList.add('open');}
function reviewHTML(r,related=false){return `<article class="review"><header><span>${esc(r.sheet)} · 第 ${r.row} 行${related?' · 近似名称，仅供对照':''}</span><b>${esc(r.rating||'未给推荐等级')}</b></header><p class="muted">原表课程名：${esc(r.name)}</p>${r.comments.map(c=>`<blockquote>${esc(c.text)}<small>${esc(r.sheet)}!${esc(c.cell)}</small></blockquote>`).join('')||'<p class="muted">此行没有文字评价。</p>'}</article>`;}
function openDetail(id){const c=catalog.find(x=>x.id===id);if(!c)return;const reasons=P.eligible(c,state,catalog);$('dialog-content').innerHTML=`<h2 class="detail-title">${esc(c.name)}</h2><p class="muted">${esc(c.id)} · ${esc(c.teachers)}</p><div class="tags">${tags(c)}</div><div class="detail-grid"><div class="detail-field"><small>模块与类别</small>${esc(c.module)}<br>${c.type==='core'?'核心课':'选修课'}${c.coreGroups.length?' · '+esc(c.coreGroups.join(' / ')):''}</div><div class="detail-field"><small>已选人数 / 课容量</small>${c.enrolled===null?esc(c.enrolledText)+'（未公开精确人数）':c.enrolled} / ${c.capacity}</div><div class="detail-field"><small>上课时间地点</small>${c.scheduleText.map(esc).join('<br>')||'未提供'}</div><div class="detail-field"><small>开课单位 / 详情页考核方式</small>${esc(c.department||'选修课列表未提供开课单位')}<br>${esc(c.exam||'未采集考核方式')}<small>${esc(c.detailStatus||'初始快照')} · ${new Date(c.detailCapturedAt||BUNDLED.meta.capturedAt).toLocaleString('zh-CN')}。课程详情可能是历史版本，以本学期教师要求为准。</small></div></div>${c.entrepreneurship?'<p class="warning">按专业要求图片：哲学智慧与创新思维模块且名称含创新或创业，计入创新创业候选。实际认定以学院为准。</p>':''}${reasons.length?`<p class="warning">当前未纳入方案：${reasons.map(esc).join('；')}</p>`:''}${c.remarks.length?`<p class="warning">选课页备注：${c.remarks.map(esc).join('；')}</p>`:''}<h3>民间评价原文</h3><p class="muted">历史匿名评价可能包含不同教师和年份的体验，不能直接视作本学期承诺。只按原表推荐等级评分，保留相互矛盾的意见。</p>${c.reviewMixed?'<p class="warning">这门课的等级评价同时存在推荐与避雷意见，请结合教师和考核方式阅读原文。</p>':''}${c.reviewIds.map(i=>reviewHTML(reviews[i])).join('')||'<div class="empty">没有完整课程名直接匹配的评价。暂无评价不代表课程差。</div>'}${c.relatedReviewIds.length?'<h3>可能相关的教师后缀记录（不计分）</h3>'+c.relatedReviewIds.map(i=>reviewHTML(reviews[i],true)).join(''):''}${c.detailText?`<details class="details-small"><summary>展开学校课程详情原文</summary><div class="detail-raw">${esc(c.detailText)}</div></details>`:''}<p class="muted" style="margin-top:24px">课程来源：选课列表第 ${c.sourcePage} 页 · ${new Date(window.CATALOG.meta.capturedAt).toLocaleString('zh-CN')} 采集<br>评价来源：《西交选修课民间推荐表》，原文数据见“要求与数据”</p>`;$('course-dialog').showModal();}
async function exportPlan(i){const p=currentPlans[i],lines=['西交通识选课方案 · '+p.title,window.CATALOG.meta.scope,'课程数据采集完成：'+new Date(window.CATALOG.meta.capturedAt).toLocaleString('zh-CN'),'培养方案：'+(state.curriculum?.name||'全校通用通识方案'),'方案生成：'+new Date().toLocaleString('zh-CN'),'','本学期保留：'+catalog.filter(c=>state.retained.includes(c.id)).map(c=>c.name+' '+c.id).join('、'),''];p.courses.forEach((c,j)=>lines.push(`第${j+1}志愿：${c.name} ${c.id}`,`教师：${c.teachers}`,`类别：${c.module} / ${c.type==='core'?'核心':'选修'} / ${c.credits} 学分`,...c.scheduleText,`余量 ${c.remaining} / 容量 ${c.capacity}；已选 ${c.enrolled??c.enrolledText}；${P.pressure(c).label}`,`民间评价 ${ratingLabel(c)}`,...c.remarks,''));lines.push('修读进展：',...p.differences,'','编号表示规划优先级，各门课程的教学班志愿请按选课通知填写。','容量为采集快照，不是真实录取概率；提交前需复核系统余量和冲突。',requiredSummary(p.after));const text=lines.join('\n');const blob=new Blob(['\uFEFF'+text],{type:'text/plain;charset=utf-8'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='西交通识选课方案-'+p.title+'.txt';document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);notify('方案已下载');}

function renderRules(){const m=window.CATALOG.meta;$('full-audit').innerHTML=auditHTML(P.audit(state.completed,state.cohort,state.curriculum));$('source-facts').innerHTML=[['开课范围',m.scope],['课程采集完成',new Date(m.capturedAt).toLocaleString('zh-CN')],['列表完整性',`${m.pages} 页 / ${m.classes} 教学班 / ${m.courses} 门课程`],['开课单位核对',`${m.coreDetailCount} 门核心课`],['推荐表',`${m.reviewRows} 条课程记录 / ${m.matchedCourses} 门课程直接匹配`],['数据方式',m.synced?'官方同步后保存在当前浏览器':'网站附带静态快照'],['详情本次刷新',m.synced?`${m.freshDetails} 门；未刷新部分单独标注`:'未执行本次同步']].map(([a,b])=>`<div class="source-fact"><span>${esc(a)}</span><b>${esc(b)}</b></div>`).join('');}
async function init(){
  try{const cached=JSON.parse(localStorage.getItem(SYNC_KEY));if(cached&&SyncCore.scopeKey(cached.scope)===SyncCore.scopeKey(BUNDLED.meta.scope)){window.CATALOG=SyncCore.merge(cached,BUNDLED);catalog=window.CATALOG.courses.map(P.prepare);}}catch{notify('上次同步数据无法读取，已使用初始快照');}
  let local=null;try{local=JSON.parse(localStorage.getItem('xjtu-general-planner-public-v1'));}catch{}
  state=cleanState(local);
  $('manual-module').innerHTML=P.MODULES.map(m=>`<option>${esc(m)}</option>`).join('');$('catalog-module').innerHTML='<option value="">全部模块</option>'+P.MODULES.map(m=>`<option>${esc(m)}</option>`).join('');
  document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>setView(b.dataset.view));document.querySelector('.brand').onclick=e=>{e.preventDefault();setView('schedule');};$('generate-top').onclick=()=>setView('plans');
  $('target').onchange=()=>{state.target=+$('target').value;save();};$('cohort').onchange=()=>{state.cohort=+$('cohort').value;save();renderHistory();};
  [['avoid-negative','avoidNegative'],['allow-practice','allowPractice']].forEach(([id,key])=>$(id).onchange=()=>{state[key]=$(id).checked;save();});
  $('week-preset').onchange=()=>{const v=$('week-preset').value;$('week-chips').hidden=v!=='custom';selectedWeeks=v==='first'?Array.from({length:8},(_,i)=>i+1):v==='last'?Array.from({length:8},(_,i)=>i+9):v==='all'?Array.from({length:16},(_,i)=>i+1):selectedWeeks;renderWeekChips();renderTimeGrid();};
  $('clear-weeks').onclick=()=>{state.busy=state.busy.filter(k=>!selectedWeeks.includes(+k.split('-')[0]));save();renderTimeGrid();};
  $('history-search').oninput=renderHistorySearch;$('manual-form').onsubmit=e=>{e.preventDefault();const name=$('manual-name').value.trim(),code=$('manual-code').value.trim().toUpperCase(),credits=+$('manual-credits').value,type=$('manual-type').value,module=$('manual-module').value;if(!name||!Number.isFinite(credits)||credits<=0||credits>10){notify('请填写有效课程名称和学分');return;}const groups=[];if(type==='core'){if($('manual-econ').value==='yes')groups.push('经管类');if(module===P.MODULES[2])groups.push('艺术类');if([P.MODULES[0],P.MODULES[4]].includes(module))groups.push('创新类');}const entrepreneurship=$('manual-innovation').checked||(type!=='external'&&module===P.MODULES[4]&&/创新|创业/.test(name));if(type==='external'&&!entrepreneurship){notify('外部创新创业课程请先确认学院认定');return;}addCompleted({name,code,credits,type,module,coreGroups:groups,entrepreneurship});};
  ['catalog-search','catalog-type','catalog-module','catalog-status'].forEach(id=>$(id).addEventListener(id==='catalog-search'?'input':'change',()=>{catalogPage=1;renderCatalog();}));$('prev-page').onclick=()=>{catalogPage--;renderCatalog();};$('next-page').onclick=()=>{catalogPage++;renderCatalog();};
  $('close-dialog').onclick=()=>$('course-dialog').close();$('course-dialog').addEventListener('click',e=>{if(e.target===$('course-dialog')){const r=e.target.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)e.target.close();}});
  renderSettings();renderDegree();renderTimeGrid();renderHistory();renderRules();renderDataset();save();
}
init().catch(e=>{$('save-status').textContent='初始化失败';notify('应用初始化失败，请刷新页面重试。');console.error(e);});

function requiredRules(){return state.curriculum?state.curriculum.required:[];}
function requiredSummary(a){const pending=a.items.filter(i=>i.key.startsWith('required-')&&i.current<i.target);return pending.length?'必修缺口：'+pending.map(i=>i.label).join('、')+'。':'已填写的必修课程要求已满足（未填写则不设必修限制）。';}
function requiredAvailability(){const rs=requiredRules(),base=P.dedupe([...state.completed,...catalog.filter(c=>state.retained.includes(c.id))]);const pending=rs.filter(r=>!base.some(c=>Curriculum.requiredMatch(r,c)));if(!pending.length)return rs.length?'已填写的必修课程均已修或已记入本学期在修。':'当前方案未设置必修通识课，可在“培养方案”中添加。';return pending.map(r=>{const cs=catalog.filter(c=>Curriculum.requiredMatch(r,c)),name=(r.code+' '+r.name).trim();return !cs.length?name+'：本学期未开设':cs.some(c=>!P.eligible(c,state,catalog).length)?name+'：有符合当前条件的教学班':name+'：当前不可纳入方案，请在全部课程查看原因';}).join('；')+'。';}
function renderDataset(){
  const m=window.CATALOG.meta;
  const term=/(\d{4})[-—](\d{4})学年\s*第([一二三123])学期/.exec(m.scope);
  const season=term&&({一:'秋',二:'春',三:'夏',1:'秋',2:'春',3:'夏'})[term[3]];
  $('term-label').textContent=term?(season==='秋'?term[1]:term[2])+' '+season:'当前学期';
  document.querySelector('.dataset-badge').textContent=`${catalog.length} 个教学班`;document.querySelector('.source-mini').innerHTML=`<b>${catalog.length} 个教学班</b><br>${m.courses} 门课程 · ${m.pages} 页<br>${new Date(m.capturedAt).toLocaleString('zh-CN')} ${m.synced?'同步快照':'初始快照'}`;$('sync-current').textContent=`${m.scope} · ${new Date(m.capturedAt).toLocaleString('zh-CN')} · ${m.synced?'已同步到当前浏览器':'初始快照'}`;$('active-scope').textContent=`当前范围：${m.scope}。`;$('energy-availability').textContent=requiredAvailability();}
function applyCatalogPayload(payload){
  const safe=SyncCore.validate(payload);if(SyncCore.scopeKey(safe.scope)!==SyncCore.scopeKey(BUNDLED.meta.scope))throw Error('同步学期或校区与当前应用范围不一致');
  const next=SyncCore.merge(safe,BUNDLED);try{localStorage.setItem(SYNC_KEY,JSON.stringify(safe));}catch{throw Error('浏览器存储空间不足，未替换现有课程数据；可清理本站其他缓存后重试');}
  installCatalog(next);
}
function installCatalog(next){
  const vanished=state.retained.filter(id=>!next.courses.some(c=>c.id===id));
  window.CATALOG=next;catalog=next.courses.map(P.prepare);currentPlans=[];catalogPage=1;
  renderSettings();renderTimeGrid();renderHistory();renderRules();renderCatalog();renderDataset();
  if(vanished.length)notify('部分在修教学班不在新列表中，请核对在修记录；生成方案暂时停用。');
  if(activeView==='plans')renderPlans();
}
window.PlannerApp={requirements:()=>state.curriculum,degreeAudit:()=>P.audit(state.completed,state.cohort,state.curriculum),auditHTML,applyRequirements:r=>{state.curriculum=r?Curriculum.validate(r):null;currentPlans=[];save();renderHistory();renderRules();renderDataset();},bundled:BUNDLED,current:()=>window.CATALOG,apply:applyCatalogPayload,reset:()=>{try{localStorage.removeItem(SYNC_KEY);}catch{throw Error('无法清除同步缓存');}installCatalog(BUNDLED);},showCatalog:()=>setView('catalog')};
