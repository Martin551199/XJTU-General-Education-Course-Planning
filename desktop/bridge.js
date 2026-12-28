// Pure data boundary for the Qt client. No DOM, network, or file access.
const P = Planner, S = SyncCore;
const TERM_NAMES = {'1': '第一学期', '2': '第二学期', '3': '第三学期'};
let catalog;
// Match the planning fields, independently of the portal's labels and punctuation.
function scopeParts(value) {
  const t = String(value || '').normalize('NFKC').replace(/[\s\u200b-\u200f\ufeff]/g,'')
    .replace(/[–—−~至到]/g,'-').replace(/切换/g,'');
  const years = [...t.matchAll(/(\d{4})[-/](\d{4})/g)];
  const terms = [...t.matchAll(/(?:第?([一二三123])|([秋春夏])季?)学期/g)];
  const weeks = [...t.matchAll(/(?:^|[^\d])第?0?(\d{1,2})周?-第?0?(\d{1,2})周/g)];
  const campus = t.replace(/校区[:：]/g,'').replace(/校区名称/g,'');
  const campuses = campus.match(/校区/g) || [];
  const one = (matches, parse) => matches.length===1 ? parse(matches[0]) : matches.length ? '多项' : '';
  const year = one(years, m => {
    const start = Number(m[1]), end = Number(m[2]);
    return end === start + 1 && start >= 2000 && start <= 2099 ? m[1]+'-'+m[2] : '无效';
  });
  const term = one(terms, m =>
    m[1] ? String('一二三'.indexOf(m[1])+1 || +m[1]) : String('秋春夏'.indexOf(m[2])+1)
  );
  return [
    year,
    term,
    one(weeks, m=>Number(m[1])+'-'+Number(m[2])),
    campuses.length===1 && campus.includes('兴庆校区') ? '兴庆' :
      campuses.length || /雁塔|创新港|曲江|苏州/.test(t) ? '其他' : ''
  ];
}
const actions = {
  init(data) {
    catalog = data.courses.map(P.prepare);
    return {courses: catalog, modules: P.MODULES, groups: P.GROUPS};
  },
  validate: Curriculum.validate,
  blank: Curriculum.blank,
  presets: () => Curriculum.PRESETS,
  attachReviews: ({data, reviews}) => S.attachReviews(data, reviews),
  audit: s => P.audit(s.completed, s.cohort, s.curriculum),
  availability(s) {
    const rules = s.curriculum?.required ?? [];
    const base = s.completed.concat(catalog.filter(c => s.retained.includes(c.id)));
    return rules.filter(r => !base.some(c => Curriculum.requiredMatch(r, c))).map(r => {
      const cs = catalog.filter(c => Curriculum.requiredMatch(r, c));
      const reason = !cs.length ? '本学期未开设' :
        cs.some(c => !P.eligible(c, s, catalog).length) ? '有可选教学班' : '暂不符合条件';
      return [r.code, r.name, reason].filter(Boolean).join('  ');
    });
  },
  duplicate: ({course, others}) => others.some(c => P.same(course, c)),
  reasons: s => catalog.map(c => P.eligible(c, s, catalog)),
  pressure: c => P.pressure(c).label,
  generate(s) {
    const fixed = catalog.filter(c => s.retained.includes(c.id));
    const fail = (message, extra = {}) => ({plans: [], message, ...extra});
    if (s.unresolved?.length) return fail('请到修读记录添加已选通识的教学班，或先更新课程库。待核对课程  ' + s.unresolved.join('、'));
    const error = P.retainedError(fixed,s);
    if (error) return fail(error, {reason:'invalid_retained'});
    const fixedCore = fixed.filter(c => c.type === 'core').length;
    const fixedElective = fixed.filter(c => c.type === 'elective').length;
    const detail = [
      fixedCore ? `核心 ${fixedCore} 门` : '',
      fixedElective ? `选修 ${fixedElective} 门` : '',
    ].filter(Boolean).join(' · ');
    const fixedText = detail ? `${fixed.length} 门（${detail}）` : `${fixed.length} 门`;
    if (fixed.length >= P.MAX_TARGET)
      return fail(`当前在修 ${fixedText} 已达到每学期最多 ${P.MAX_TARGET} 门（${P.MAX_TERM_CORE} 核心 + ${P.MAX_TERM_ELECTIVE} 选修）的上限，无需新增志愿。`, {reason: 'target_reached'});
    if (fixed.length >= s.target) {
      const remCore = Math.max(0, P.MAX_TERM_CORE - fixedCore);
      const remElective = Math.max(0, P.MAX_TERM_ELECTIVE - fixedElective);
      const nextHint = fixed.length === P.MAX_TARGET - 1
        ? (remCore === 0 && remElective > 0 ? '还可再排 1 门选修课。' : remElective === 0 && remCore > 0 ? '还可再排 1 门核心课。' : '还可再排 1 门通识课。')
        : `如需继续增选，可将目标提高至最多 ${P.MAX_TARGET} 门（${P.MAX_TERM_CORE} 核心 + ${P.MAX_TERM_ELECTIVE} 选修）。`;
      return fail(`当前在修 ${fixedText} 已达到本学期目标（${s.target} 门），无需新增志愿。${nextHint}`, {reason: 'target_reached'});
    }
    return P.generate(s, catalog);
  },
  sync({raw, bundled, current, official}) {
    const clean = S.validate(raw);
    const received = clean.scope.replace(/\s+/g,' ').replace(/[<>]/g,'').trim();
    const got = scopeParts(received), want = scopeParts(bundled.meta.scope);
    const fields = ['学年','学期','周次','校区'];
    const validYear = /^\d{4}-\d{4}$/.test(got[0]);
    const validTerm = ['1','2','3'].includes(got[1]);
    const wrong = [];
    if (got[0] && !validYear) wrong.push('学年');
    if (got[1] && !validTerm) wrong.push('学期');
    if (got[2] && got[2] !== want[2]) wrong.push('周次');
    if (got[3] && got[3] !== want[3]) wrong.push('校区');
    const missing = fields.filter((_,i)=>!got[i]);
    const expected = validYear && validTerm
      ? `${got[0]}学年 ${TERM_NAMES[got[1]]} ${want[2]}周 兴庆校区`
      : `学年、学期、${want[2]}周 兴庆校区`;
    // Only a live portal read with a valid academic year and term may ask for
    // explicit confirmation of missing weeks/campus. Never override a conflict
    // or assume 1-16 weeks for summer/short terms.
    const partial = official && validYear && validTerm && !wrong.length && missing.length &&
      (got[2] || (got[1] !== '3' && !/单周|双周|短学期|暑期|小学期|夏季|第?\d+周(?!次)/.test(received)));
    if (wrong.length || (missing.length && !partial)) {
      const reason = wrong.length ? wrong.join('、')+'不一致' : '未识别'+missing.join('、');
      throw Error(reason+'。学校返回「'+(received || '空')+'」，本机需要「'+expected+'」。请在学校页面点「切换」核对批次和校区，原课程库已保留。');
    }
    clean.scope = expected;
    if (Date.parse(clean.capturedAt) < Date.parse(current.meta.capturedAt)) throw Error('课程数据早于当前快照，已保留现有课程');
    const next = S.merge(clean, bundled);
    return {clean, next, received, missing, diff: S.diff(current.courses, next.courses)};
  }
};
// Python looks this function up by name on the QuickJS global object.
globalThis.invoke = function invoke(action, json) {
  return JSON.stringify(actions[action](JSON.parse(json)));
};
