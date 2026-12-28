import re
import time
import unicodedata
import urllib.parse
from copy import deepcopy

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QStackedWidget,
    QTextEdit,
)
from shiboken6 import isValid

from companion import desktop_sync

from . import forms
from .design import THEME, AnimatedProgressBar, ProgressRing
from .model import (
    MAX_TARGET,
    MAX_TERM_CORE,
    MAX_TERM_ELECTIVE,
    ROOT,
    TYPES,
    generate,
    merge,
    rating,
    stamp,
    write_file,
)
from .personal import term_full_label, term_label
from .reviews import (
    RATING_OPTIONS,
    REVIEW_SUBMIT_ENDPOINT,
    TENCENT_DOC_URL,
    build_github_issue_url,
    build_issue_body,
    format_review_date,
    format_tencent_form_text,
    make_review_entry,
    submit_to_endpoint,
)
from .schedule import Grid, legend_row
from .sync import apply_merged, create_school_job
from .ui import (
    ACCENT,
    INK,
    MUTE,
    box,
    button,
    combo,
    dialog,
    fill,
    icon,
    label,
    muted,
    palette,
    row,
    scroll,
    svg,
    table,
    tooltip_text,
)


def program(win):
    cohort = combo(range(2035, 1999, -1), win.s["cohort"])

    def change(v):
        win.s["cohort"] = int(v)
        win.save()
        if win.page == 5:
            win.go(5)

    cohort.currentTextChanged.connect(change)
    fields = [label("入学年份", 14, bold=True), cohort]
    if win.page == 5 or win.s["curriculum"]:
        fields.extend([None, (label(win.model.program, 15, ACCENT, True, True), 2)])
    else:
        fields.append(None)
    if win.page != 5:
        fields.append(button("更改培养方案", lambda: win.go(5), "link", "settings"))
    return row(*fields)


def records(win):
    w, layout = box(gap=14)
    bar, controls = box(pad=(0, 4, 0, 4), kind="paper")
    controls.addWidget(program(win))
    unresolved = win.model.planning["unresolved"]
    if unresolved:
        controls.addWidget(
            muted(
                "已选通识待匹配，请添加对应在修教学班或更新课程库    "
                + "、".join(unresolved)
            )
        )
    layout.addWidget(bar)
    panels, columns = box(False, 26)
    layout.addWidget(panels, 1)

    def section(retained):
        key = "retained" if retained else "completed"
        entries = win.model.planning[key]
        card, body = box(gap=14, kind="paper")
        columns.addWidget(card, 1)
        title = "本学期在修" if retained else "已修完"
        count = label(f"{len(entries)} 门", 16, MUTE, True)
        body.addWidget(box(kind="rule")[0])
        body.addWidget(row(label(title, 22, bold=True), None, count))
        if not entries:
            center, content = box(gap=8)
            content.addStretch()
            art = label("")
            art.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            art.setPixmap(svg((ROOT / f"desktop/{key}.svg").read_text("utf8"), 140, 91))
            content.addWidget(art)
            message = "还没有在修课程" if retained else "还没有已修课程"
            title_label = label(message, 16, bold=True)
            content.addSpacing(12)
            content.addWidget(title_label)
            hint = muted(
                "已选上的课会占用名额和上课时段。"
                if retained
                else "从课程库添加，或手动录入往年课程。"
            )

            content.addWidget(hint)
            content.addStretch()
            body.addWidget(center, 1)
        else:
            block, items = box(gap=8)

            def remove(i):
                win.s[key].pop(i)
                win.save()
                win.go(1)

            for i, entry in enumerate(entries):
                course = win.model.by_id.get(entry) if retained else entry
                tile, lines = box(gap=4, pad=12, kind="quiet")
                name = course["name"] if course else entry
                if i < len(win.s[key]):
                    action = button("移除", lambda i=i: remove(i), "remove")
                elif not retained and course and course.get("module") in ("", "待确认"):
                    action = button(
                        "补充模块", lambda c=course: forms.manual(win, c), "link"
                    )
                else:
                    action = label("教务同步", 12, MUTE, True)
                lines.addWidget(
                    row(
                        (label(name, 15, bold=True, wrap=True), 1),
                        action,
                    )
                )
                if course:
                    code = course["id"] if retained else course["code"] or "手动录入"
                    lines.addWidget(muted(f"{code}   ·   {course['credits']:g} 学分"))
                    sub = (
                        "\n".join([course["teachers"], *course["scheduleText"]])
                        if retained
                        else TYPES[course["type"]]
                        + "   "
                        + (course["module"] or "模块待确认")
                    )
                else:
                    sub = "课程库未找到此教学班，请移除并重新添加"
                lines.addWidget(muted(sub))
                items.addWidget(tile)
            items.addStretch()
            body.addWidget(scroll(block), 1)

        add = button(
            "＋ 添加在修课" if retained else "＋ 添加已修课",
            lambda: picker(win, retained),
            "add",
        )
        if retained:
            body.addWidget(add)
        else:
            body.addWidget(
                row(
                    button("手动录入", lambda: forms.manual(win), "link", "edit"),
                    (add, 1),
                )
            )

    section(False)
    section(True)
    return w


def norm(value):
    return "".join(
        c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum()
    )


def picker(win, retained):
    d, l = dialog(win, "添加在修教学班" if retained else "从课程库添加已修课", 850, 570)
    search = QLineEdit()
    search.setPlaceholderText(
        "输入课程名、教师或课程号"
        if retained
        else "输入课程名、课程号或模块（含往期已停开课程）"
    )
    l.addWidget(search)
    t = table(
        [
            "课程",
            "教学班 / 教师" if retained else "课程号",
            "上课时间" if retained else "所属模块",
            "学分",
        ]
    )
    t.horizontalHeader().setSectionResizeMode(3, QHeaderView.Fixed)
    t.setColumnWidth(3, 64)
    l.addWidget(t, 1)
    found = []

    def past_badge(c):
        if c.get("inCurrent", True):
            return c["code"]
        term = c.get("lastTerm", "")
        if term:
            try:
                return f"{c['code']}\n往期开设 · {term_label(term)}"
            except ValueError:
                pass
        return f"{c['code']}\n往期课程"

    def refresh():
        found.clear()
        q = norm(search.text())
        if retained:
            for c in win.model.courses:
                if q not in norm(c["name"] + c["id"] + c["teachers"]):
                    continue
                found.append(c)
        else:
            for c in win.model.known_courses:
                if q not in norm(
                    c["name"] + c["code"] + c["module"] + TYPES.get(c["type"], "")
                ):
                    continue
                found.append(c)
        fill(
            t,
            [
                (
                    c["name"],
                    c["id"] + "\n" + c["teachers"] if retained else past_badge(c),
                    "\n".join(c["scheduleText"])
                    if retained
                    else (c["module"] or "模块待确认")
                    + "\n"
                    + TYPES.get(c["type"], ""),
                    f"{c['credits']:g}",
                )
                for c in found
            ],
        )
        if found:
            t.selectRow(0)
        submit.setEnabled(bool(found))
        if found:
            past_count = (
                0 if retained else sum(1 for c in found if not c.get("inCurrent", True))
            )
            status.setText(
                f"找到 {len(found)} 条记录（含 {past_count} 门往期停开课）"
                if past_count
                else f"找到 {len(found)} 条记录"
            )
        else:
            status.setText(
                "没有匹配课程，请换个关键词"
                if retained
                else "未找到匹配课程，可点「手动录入」直接添加"
            )

    def add():
        if t.currentRow() < 0:
            return
        try:
            win.model.add(found[t.currentRow()], retained)
        except ValueError as e:
            QMessageBox.warning(d, "无法添加", str(e))
            return
        d.accept()
        win.save()
        win.go(1)

    jump_manual = None

    def open_manual():
        nonlocal jump_manual
        query = search.text().strip()
        jump_manual = (
            {"code": query.upper()}
            if re.fullmatch(r"[A-Za-z]+\d+", query)
            else {"name": query}
            if query
            else {}
        )
        d.accept()

    search.textChanged.connect(refresh)
    t.cellDoubleClicked.connect(lambda *_: add())
    status = muted("")
    submit = button("确认添加", add, "primary")
    controls = [(status, 1)]
    if not retained:
        controls.append(button("手动录入", open_manual, "link", "edit"))
    controls.extend([button("取消", d.reject), submit])
    l.addWidget(row(*controls))
    refresh()
    d.exec()
    if jump_manual is not None:
        forms.manual(win, jump_manual)


def _excluded_bar(win, target_page):
    excluded = win.s.get("excluded") or []
    if not excluded:
        return None
    card, cl = box(gap=8, pad=(12, 10, 12, 10), kind="quiet")

    def restore_one(item):
        keep_tab = win.selected_plan
        win.model.restore_excluded(item)
        win.save()
        win.selected_plan = keep_tab
        win.go(target_page)

    def restore_all():
        keep_tab = win.selected_plan
        win.model.clear_excluded()
        win.save()
        win.selected_plan = keep_tab
        win.go(target_page)

    cl.addWidget(
        row(
            label(f"已排除不想选的课程（{len(excluded)} 门）", 13, ACCENT, True),
            (muted("点击课程标签可恢复参与推荐"), 1),
            button("全部恢复", restore_all, "link"),
            gap=10,
        )
    )
    chunk_size = 3
    tags, rows = box(gap=5)
    for start in range(0, len(excluded), chunk_size):
        chips = []
        for item in excluded[start : start + chunk_size]:
            text = item.get("name") or item.get("code")
            chip = button("", lambda it=item: restore_one(it), "chip")
            chip.ensurePolished()
            chip.setText(
                chip.fontMetrics().elidedText(text, Qt.ElideRight, 150) + "  ×"
            )
            chip.setAccessibleName(f"恢复推荐《{text}》")
            chip.setToolTip(
                tooltip_text(
                    f"点击恢复：{item.get('name', '')} {item.get('code', '')}".strip()
                )
            )
            chips.append(chip)
        chips.append(None)
        rows.addWidget(row(*chips, gap=6))
    if len(excluded) > 2 * chunk_size:
        area = scroll(tags)
        area.setFixedHeight(
            2 * rows.itemAt(0).widget().sizeHint().height() + rows.spacing()
        )
        cl.addWidget(area)
    else:
        cl.addWidget(tags)
    return card


def _term_quota_counts(win):
    fixed = win.model.fixed
    core = sum(1 for c in fixed if c.get("type") == "core")
    elective = sum(1 for c in fixed if c.get("type") == "elective")
    return (
        len(win.model.planning["retained"]),
        core,
        elective,
        max(0, MAX_TERM_CORE - core),
        max(0, MAX_TERM_ELECTIVE - elective),
    )


def preferences(win):
    w, l = box(gap=15, pad=(0, 6, 0, 12), kind="paper")
    l.addWidget(label("本学期一共想上几门通识课？", 18, bold=True))
    tabs = QButtonGroup(w)
    count, fixed_core, fixed_elective, rem_core, rem_elective = _term_quota_counts(win)
    info = muted("")
    parts = [
        p
        for p in (
            f"核心 {fixed_core} 门" if fixed_core else "",
            f"选修 {fixed_elective} 门" if fixed_elective else "",
        )
        if p
    ]
    fixed_desc = f"{count} 门（{' · '.join(parts)}）" if parts else f"{count} 门"

    def quota_hint(needed):
        if rem_core == 0 and rem_elective == 0:
            return "核心与选修名额均已满"
        if rem_core == 0:
            return f"仅限选修课，核心课已达本学期 {MAX_TERM_CORE} 门上限"
        if rem_elective == 0:
            return f"仅限核心课，选修课已达本学期 {MAX_TERM_ELECTIVE} 门上限"
        if needed == 3:
            return f"{MAX_TERM_CORE} 门核心课 + {MAX_TERM_ELECTIVE} 门选修课"
        if needed == 2 and rem_elective == 1:
            return "1 门核心课 + 1 门选修课"
        if needed == 2:
            return "1 门核心 + 1 门选修，或 2 门选修"
        return "核心或选修均可"

    def summary_text(n):
        needed = max(0, n - count)
        if not needed:
            if count >= MAX_TARGET or (rem_core == 0 and rem_elective == 0):
                return (
                    f"本学期在修 {fixed_desc}，已达到每学期 {MAX_TARGET} 门通识课上限。"
                )
            if count == MAX_TARGET - 1:
                extra = (
                    "1 门选修课"
                    if rem_core == 0
                    else ("1 门核心课" if rem_elective == 0 else "1 门通识课")
                )
                return f"本学期在修 {fixed_desc}，还可安排 0 个新志愿。如需继续增选，可将目标设为 {MAX_TARGET} 门（还可再选 {extra}）。"
            return f"本学期在修 {fixed_desc}，还可安排 0 个新志愿。如需继续增选，可将目标设为 {count + 1} 门或 {MAX_TARGET} 门。"
        avail = min(needed, rem_core + rem_elective)
        return f"本学期在修 {fixed_desc}，还可安排 {avail} 个新志愿（{quota_hint(avail)}）。"

    def select(n):
        win.s["target"] = n
        info.setText(summary_text(n))
        win.save()

    options = []
    for n in range(1, MAX_TARGET + 1):
        b = button(f"{n} 门", lambda n=n: select(n), "tab")
        b.setMinimumHeight(50)
        b.setCheckable(True)
        b.setChecked(win.s["target"] == n)
        b.setEnabled(n >= count)
        tabs.addButton(b, n)
        options.append((b, 1))
    l.addWidget(row(*options))
    l.addWidget(info)
    info.setText(summary_text(win.s["target"]))
    l.addWidget(
        muted(
            f"通用上限为每学期 {MAX_TARGET} 门（最多 {MAX_TERM_CORE} 门核心课、{MAX_TERM_ELECTIVE} 门选修课）。钱学森学院学生请按学院规定核对。"
        )
    )
    l.addWidget(box(kind="line")[0])
    l.addWidget(label("筛选条件", 17, bold=True))
    for title, key in [
        ("排除民间平均评价低于 3 分的课程（无评分课程保留）", "avoidNegative"),
        ("允许有未排定实践的课程，具体时间需自行确认", "allowPractice"),
        ("进入志愿方案时自动同步课程库（需已登录，3 分钟内不重复）", "autoSyncCatalog"),
    ]:
        check = QCheckBox(title)
        check.setChecked(win.s[key])

        def change(value, key=key):
            win.s[key] = value
            win.save()

        check.toggled.connect(change)
        l.addWidget(check)
    ex_bar = _excluded_bar(win, target_page=2)
    if ex_bar is not None:
        l.addWidget(ex_bar)
    l.addWidget(box(kind="line")[0])
    l.addWidget(program(win))
    required = win.model.engine("availability", win.model.planning)
    l.addWidget(
        muted(
            "待修必修课    " + "   ·   ".join(required)
            if required
            else "当前培养方案无待核对的指定必修通识课。"
        )
    )
    l.addStretch()
    l.addWidget(
        muted(
            "系统自动避开忙时、重复课程、满员教学班、手动排除课程及无法确认时间或余量的课程。"
        )
    )
    return scroll(w)


def _review_source_text(r, *, multiline=False):
    source = r.get("source", "table")
    sep = "\n" if multiline else " · "
    if source == "table":
        sheet = r.get("sheet") or "工作表1"
        row_num = r.get("row") or 0
        pos = f"{sheet} 第 {row_num} 行" if row_num else sheet
        return f"民间推荐表{sep}{pos}"
    date_part = format_review_date(r.get("createdAt", ""))
    teacher = r.get("teacher", "")
    term = r.get("term", "")
    issue_num = r.get("issueNumber") or 0
    extra = " · ".join(p for p in (date_part, teacher, term) if p)
    if source == "local":
        head = "本机待同步"
    elif source == "tencent":
        head = "腾讯文档汇总"
    else:
        head = f"社区评价 #{issue_num}" if issue_num else "社区评价"
    return f"{head}{sep}{extra}" if extra else head


def _review_rating_badge(r):
    text = r.get("rating")
    val = r.get("value")
    if text and val:
        return f"{text} · {val}分"
    if text:
        return str(text)
    return "未评分"


def _review_snippet(win, c):
    reviews = win.model.data.get("reviews", [])
    matched = [reviews[i] for i in c.get("reviewIds", []) if 0 <= i < len(reviews)]
    if not matched:
        related = c.get("relatedReviewIds", [])
        if related:
            return f"有 {len(related)} 条近似名称参考记录，点击课程名或「查看详细评价」展开"
        return "暂无直接评价记录 · 点击课程名可查看详情或写一条评价"
    all_comments = [
        re.sub(r"\s+", " ", cm.get("text", "")).strip()
        for r in matched
        for cm in r.get("comments", [])
        if cm.get("text", "").strip()
    ]
    substantive = [
        t for t in all_comments if not re.fullmatch(r"[蹲同求问？?！!、，,\s]+", t)
    ]
    if substantive:
        sample = substantive[0]
        if len(sample) > 52:
            sample = sample[:51] + "…"
        return f"精选评价（共 {len(all_comments)} 条文字）：「{sample}」"
    return f"共 {len(matched)} 条评价记录，点击课程名或「查看详细评价」查看完整来源"


def plans(win):
    w, l = box(gap=12, pad=(0, 6, 0, 12), kind="paper")
    if win._plan_sync:
        silent = win._plan_sync == "auto"
        win._plan_sync = None
        win._catalog_synced_at = time.monotonic()
        win._catalog_sync_banner = ""
        win._catalog_sync_error = False
        job = create_school_job(win)
        job["silent"] = silent
        try:
            worker = win.session.submit_catalog(job)
        except OSError as exc:
            win._catalog_sync_banner = (
                f"同步课程库暂不可用（{exc}），已按当前课程库排课。"
            )
            win._catalog_sync_error = True
        else:
            l.addStretch()
            l.addWidget(
                label("正在从交大同步最新课程库…", 17, ACCENT, True),
                0,
                Qt.AlignCenter,
            )
            status = muted(job["message"])
            status.setAlignment(Qt.AlignCenter)
            l.addWidget(status)
            bar = AnimatedProgressBar(accent_color=palette().accent, height=6)
            bar.setRange(0, 0)
            l.addWidget(bar)

            def skip_details():
                skip_detail_btn.setEnabled(False)
                status.setText("正在跳过剩余详情，准备应用完整课程列表…")
                desktop_sync.update(job, skip_details=True)

            def skip_sync():
                win.cancel_plan_sync()
                win._catalog_synced_at = time.monotonic()
                win._catalog_sync_error = False
                win._catalog_sync_banner = "已跳过同步，当前使用本地课程库 · " + stamp(
                    win.model.data["meta"]["capturedAt"]
                )
                win.go(3)

            skip_detail_btn = button("跳过详情", skip_details)
            skip_detail_btn.hide()
            skip_sync_btn = button("跳过同步，使用当前课程库", skip_sync)
            l.addWidget(row(None, skip_detail_btn, skip_sync_btn, None, gap=10))
            l.addStretch()

            timer = QTimer(w)

            def check():
                with desktop_sync.LOCK:
                    if not job.get("skip_details"):
                        status.setText(job["message"])
                    if job["state"] == "details" and not skip_detail_btn.isVisible():
                        skip_detail_btn.show()
                    done = bool(job.get("finished") or not worker.is_alive())
                    state = job["state"]
                    msg = job["message"]
                    payload = job.get("payload")
                if not done:
                    return
                timer.stop()
                win._active_catalog_sync = None
                win.account.setEnabled(True)
                win._catalog_synced_at = time.monotonic()
                if state == "done" and payload is not None:
                    win.saved.setText("正在校验交大课程库…")

                    def run_merge():
                        try:
                            return (
                                "ok",
                                merge(
                                    payload,
                                    win.model.bundled,
                                    win.model.data,
                                    official=True,
                                ),
                            )
                        except ValueError as exc:
                            return ("err", str(exc))

                    def done_merge(outcome):
                        kind, val = outcome
                        if kind == "ok":
                            apply_merged(win, val, official=True, target_page=3)
                        else:
                            win._catalog_sync_error = True
                            win._catalog_sync_banner = (
                                f"同步校验未通过（{val}），已保留并使用当前课程库排课。"
                            )
                            win.go(3)

                    win.run(run_merge, done_merge)
                else:
                    win._catalog_sync_error = True
                    if state == "needs_interactive" and silent:
                        msg = "请点击重试同步，在学校窗口完成验证或选择批次"
                    win._catalog_sync_banner = (
                        f"同步未完成（{msg}），已使用当前课程库（"
                        + stamp(win.model.data["meta"]["capturedAt"])
                        + "）排课。"
                    )
                    win.go(3)

            timer.timeout.connect(check)
            win._active_catalog_sync = (job, timer)
            win.account.setEnabled(False)
            win.next.setEnabled(False)
            timer.start(200)
            return w

    if win.result is None:
        l.addStretch()
        l.addWidget(
            label("正在核对时段、学分和志愿组合…", 17, ACCENT, True), 0, Qt.AlignCenter
        )
        bar = AnimatedProgressBar(accent_color=palette().accent, height=6)
        bar.setRange(0, 0)
        l.addWidget(bar)
        l.addStretch()

        keep_tab = win.selected_plan

        revision = win.model.review_revision

        def ready(value):
            if revision != win.model.review_revision:
                win.result = None
                win.go(3)
                return
            win.result = value
            win.selected_plan = keep_tab
            win.go(3)

        data, state = win.model.data, deepcopy(win.model.planning)
        win.run(lambda: generate(data, state), ready)
        return w
    if win._catalog_sync_error and win._catalog_sync_banner:
        notice, nl = box(False, 10, (12, 8, 12, 8), "guide")
        nl.addWidget(label(win._catalog_sync_banner, 13, INK, wrap=True), 1)
        nl.addWidget(button("重试同步", win.trigger_plan_sync, "dismiss"))
        l.addWidget(notice)
    ex_bar = _excluded_bar(win, target_page=3)
    if ex_bar is not None:
        l.addWidget(ex_bar)
    result = win.result
    if not result["plans"]:
        l.addStretch()
        l.addWidget(label("暂无新增志愿", 20, bold=True))
        l.addWidget(label(result["message"], wrap=True))
        fixed_count, _, _, rem_core, rem_elective = _term_quota_counts(win)
        target_reached = result.get("reason") == "target_reached"
        can_add_more = (
            target_reached
            and fixed_count < MAX_TARGET
            and (rem_core + rem_elective) > 0
        )
        if can_add_more:

            def bump_target(n):
                win.s["target"] = n
                win.save()
                win.go(3)

            one_label = f"再排 1 门（设为 {fixed_count + 1} 门）"
            if fixed_count == MAX_TARGET - 1:
                if rem_core == 0 and rem_elective > 0:
                    one_label = f"再排 1 门选修（设为 {MAX_TARGET} 门）"
                elif rem_elective == 0 and rem_core > 0:
                    one_label = f"再排 1 门核心（设为 {MAX_TARGET} 门）"
            raise_actions = [
                button(
                    one_label,
                    lambda n=fixed_count + 1: bump_target(n),
                    "primary",
                )
            ]
            if fixed_count + 2 <= MAX_TARGET and (rem_core + rem_elective) >= 2:
                raise_actions.append(
                    button(
                        f"再排 2 门（设为 {fixed_count + 2} 门）",
                        lambda n=fixed_count + 2: bump_target(n),
                    )
                )
            raise_actions.extend([button("调整选课偏好", lambda: win.go(2)), None])
            l.addWidget(row(*raise_actions))
        l.addWidget(
            row(
                button("重新同步课程库", win.trigger_plan_sync, "add", "data"),
                button("检查修读记录", lambda: win.go(1)),
                button("查看课程库", lambda: win.go(4)),
                None,
            )
        )
        l.addStretch()
        win.next.setText("调整选课偏好  " if can_add_more else "重新安排时段  ")
        win.next.setIcon(icon("next", "white"))
        return w
    win.selected_plan = max(0, min(win.selected_plan, len(result["plans"]) - 1))
    tabs = QButtonGroup(w)
    buttons = []
    for j, plan in enumerate(result["plans"]):
        b = button(plan["title"], kind="tab")
        b.setCheckable(True)
        tabs.addButton(b, j)
        buttons.append((b, 1))
    l.addWidget(row(*buttons))
    sync_info = (
        win._catalog_sync_banner
        if (win._catalog_sync_banner and not win._catalog_sync_error)
        else "课程库采集于 " + stamp(win.model.data["meta"]["capturedAt"])
    )
    summary_text = (
        f"{result['eligible']} 个可选教学班   ·   {result['combinations']:,} 个可行组合   ·   "
        + (
            f"当前只能安排 {len(result['plans'][0]['courses'])} 门新课"
            if result["fallback"]
            else sync_info
        )
    )
    preview_btn = button("预览课表", lambda: preview(win), "add", "calendar")
    preview_btn.setToolTip("查看本套志愿与当前课表的每周时段排布")
    sync_btn = button("同步课程库", win.trigger_plan_sync, "link", "data")
    sync_btn.setToolTip("从交大选课系统刷新最新通识课列表与余量")
    l.addWidget(row((muted(summary_text), 1), sync_btn, preview_btn, gap=8))
    holder, h = box()
    l.addWidget(holder, 1)

    def open_course(course):
        keep_tab = win.selected_plan
        changed = detail(win, course, focus_reviews=True, allow_exclude=True)
        if changed:
            win.selected_plan = keep_tab
            win.go(3)

    def dislike_course(course):
        keep_tab = win.selected_plan
        win.model.exclude_course(course)
        win.save()
        if hasattr(win, "notify"):
            win.notify(f"已排除《{course['name']}》，正在重排替代方案", kind="info")
        win.selected_plan = keep_tab
        win.go(3)

    def select(index):
        if h.count():
            h.takeAt(0).widget().deleteLater()
        win.selected_plan = index
        win.plan = p = result["plans"][index]
        body, v = box(gap=12)
        if win.model.fixed:
            v.addWidget(
                muted("保留在修    " + "、".join(c["name"] for c in win.model.fixed))
            )
        for i, c in enumerate(p["courses"]):
            card, f = box(gap=6, pad=14, kind="quiet")
            title_btn = button(c["name"], lambda c=c: open_course(c), "courseTitle")
            title_btn.setToolTip("点击查看该课程的详细评价与学校说明")
            f.addWidget(
                row(
                    label(f"第 {i + 1} 志愿", 13, ACCENT, True),
                    (title_btn, 1),
                    button("查看详细评价", lambda c=c: open_course(c), "link"),
                    button("不想要这门课", lambda c=c: dislike_course(c), "remove"),
                )
            )
            f.addWidget(
                row(
                    row(
                        label("通识课类别", 13, MUTE),
                        label(f"基础通识类{TYPES[c['type']]}", bold=True),
                    ),
                    row(
                        label("课程板块", 13, MUTE),
                        label(c["module"] or "待确认", bold=True),
                    ),
                    None,
                    gap=26,
                )
            )
            f.addWidget(
                label(
                    f"{c['id']}  {c['teachers']}  ·  {c['credits']} 学分  ·  余 {c['remaining']} / {c['capacity']}  ·  评价 {rating(c)}",
                    wrap=True,
                )
            )
            f.addWidget(muted("   /   ".join(c["scheduleText"] + c["remarks"])))
            f.addWidget(muted(_review_snippet(win, c)))
            v.addWidget(card)
        v.addWidget(
            row(
                label("预计修读进展", 16, bold=True),
                label(
                    "含本学期在修与本套志愿 · 蓝色为本套志愿新增，红色为尚未达标",
                    12,
                    MUTE,
                ),
                None,
                gap=12,
            )
        )
        before_audit = result.get("before") or win.model.engine(
            "audit", win.model.planning
        )
        _add_audit_panels(win, v, p["after"], before=before_audit)
        if p["after"]["violations"]:
            for violation in p["after"]["violations"]:
                v.addWidget(label(violation, 13, ACCENT, wrap=True))
        v.addStretch()
        h.addWidget(scroll(body))

    tabs.idClicked.connect(select)
    tabs.button(win.selected_plan).setChecked(True)
    select(win.selected_plan)
    return w


def preview(win):
    d, l = dialog(win, "本套课表预览", 930, 650)
    grid = Grid(
        win.s,
        win.model.fixed,
        win.plan["courses"],
        school=win.model.academic.current,
    )
    l.addWidget(
        row(
            label("跨周合并显示，具体周次以上课安排为准。", 13, MUTE),
            None,
            legend_row(grid, include_preview=True),
            gap=10,
        )
    )
    for i, c in enumerate(win.plan["courses"]):
        l.addWidget(
            label(
                f"志愿 {i + 1}    {c['name']}    " + "  ".join(c["scheduleText"]),
                wrap=True,
            )
        )
    l.addWidget(grid, 1)
    l.addWidget(row(None, button("关闭", d.accept)))
    d.exec()


def export(win):
    revision = win.model.review_revision
    path, _ = QFileDialog.getSaveFileName(
        win,
        "保存志愿方案",
        "西交通识选课方案-" + win.plan["title"] + ".txt",
        "文本文件 (*.txt)",
    )
    if path:
        if revision != win.model.review_revision or not win.result:
            win.warn("社区评价已更新，请确认新生成的志愿后重新导出。")
            return
        try:
            write_file(path, win.model.export(win.plan))
            win.stop_tutorial()
            QMessageBox.information(
                win, "导出成功", "方案已保存到 " + path + "\n请去学校系统核对并提交。"
            )
        except OSError as exc:
            win.warn(exc)


def _review_card(r, *, related=False):
    card, body = box(gap=6, pad=12, kind="quiet")
    val = r.get("value")
    color = ACCENT if (val is not None and val <= 2) else INK
    badge = _review_rating_badge(r)
    source_text = _review_source_text(r)
    if related:
        source_text += " · 近似名称（不计入评分）"
    body.addWidget(
        row(
            label(badge, 14, color, True),
            (label(r.get("name", ""), 14, bold=True, wrap=True), 1),
            label(source_text, 12, MUTE),
        )
    )
    comments = r.get("comments") or []
    if comments:
        for cm in comments:
            cell = cm.get("cell", "")
            text = cm.get("text", "").strip()
            if not text:
                continue
            body.addWidget(label(text, 14, INK, wrap=True))
            if cell:
                body.addWidget(label(f"来源标注：{cell}", 12, MUTE))
    else:
        body.addWidget(muted("该条记录仅含推荐等级，无文字评价。"))
    return card


def detail(win, c, *, focus_reviews=False, allow_exclude=False):
    d, l = dialog(win, c["name"], 820, 660)
    meta = win.model.data["meta"]
    reviews_all = win.model.data.get("reviews", [])
    reasons = all_reasons(win).get(c["id"], [])
    matched = [
        reviews_all[i] for i in c.get("reviewIds", []) if 0 <= i < len(reviews_all)
    ]
    related = [
        reviews_all[i]
        for i in c.get("relatedReviewIds", [])
        if 0 <= i < len(reviews_all)
    ]

    summary, sl = box(gap=4, pad=(14, 10, 14, 10), kind="quiet")
    sl.addWidget(
        label(
            f"{c['id']}   ·   {c['teachers']}   ·   {TYPES[c['type']]}   ·   {c['credits']:g} 学分   ·   {c['module']}",
            14,
            INK,
            True,
            wrap=True,
        )
    )
    rem_text = c["remaining"] if c["remaining"] is not None else "未知"
    sl.addWidget(
        muted(
            f"余量 {rem_text} / 容量 {c['capacity']}（{win.model.engine('pressure', c)}）   ·   评价 {rating(c)}"
            + (
                f"   ·   未纳入方案：{'、'.join(reasons)}"
                if reasons
                else "   ·   符合当前选课条件"
            )
        )
    )
    l.addWidget(summary)

    tab_group = QButtonGroup(d)
    rev_tab = button(f"详细评价（{len(matched)}）", kind="tab")
    info_tab = button("课程信息与学校详情", kind="tab")
    for idx, b in enumerate((rev_tab, info_tab)):
        b.setCheckable(True)
        tab_group.addButton(b, idx)
    l.addWidget(row((rev_tab, 1), (info_tab, 1)))

    stack = QStackedWidget()
    l.addWidget(stack, 1)

    # Tab 0: Structured Reviews
    rev_box, rl = box(gap=10, pad=(2, 4, 8, 4))
    rl.addWidget(
        muted(
            f"综合评分：{rating(c)}   ·   直接匹配 {len(matched)} 条记录"
            + (f"（含 {len(related)} 条近似名称参考）" if related else "")
            + "。历史评价来自《西交选修课民间推荐表》与社区反馈，可能涉及不同年份和教师，仅供参考。"
        )
    )
    if c.get("reviewMixed"):
        rl.addWidget(
            label(
                "提示：这门课同时存在推荐与避雷评价，建议结合教师与考核方式仔细阅读。",
                13,
                ACCENT,
                True,
                wrap=True,
            )
        )
    for r in matched:
        rl.addWidget(_review_card(r))
    if related:
        rl.addWidget(label("近似名称记录（不计入评分）", 15, bold=True))
        for r in related:
            rl.addWidget(_review_card(r, related=True))

    jump_write = False

    def go_write():
        nonlocal jump_write
        jump_write = True
        d.accept()

    if not matched and not related:
        empty_card, el = box(gap=8, pad=16, kind="quiet")
        el.addWidget(label("暂无匹配评价记录", 15, bold=True))
        el.addWidget(
            muted(
                "没有评分不代表课程体验不好。如果你上过这门课，欢迎分享给后续选课的同学。"
            )
        )
        el.addWidget(row(button("来写第一条评价", go_write, "add"), None))
        rl.addWidget(empty_card)
    rl.addStretch()
    stack.addWidget(scroll(rev_box))

    # Tab 1: Course metadata & official detailText
    info_box, il = box(gap=8, pad=(2, 4, 2, 4))
    lines = [
        f"教学班与教师：{c['id']}    {c['teachers']}",
        f"类别与模块：{TYPES[c['type']]}   {c['credits']:g} 学分   {c['module']}"
        + (f"   ({' / '.join(c['coreGroups'])})" if c.get("coreGroups") else ""),
        f"开课单位与考核：{c['department'] or '未提供'}    {c['exam'] or '考核方式未提供'}",
        "上课安排：" + ("   /   ".join(c["scheduleText"]) or "未提供"),
        *(["选课备注：" + "   /   ".join(c["remarks"])] if c.get("remarks") else []),
        f"容量与余量：已选 {c['enrolledText']}   容量 {c['capacity']}   余量 {rem_text}   {win.model.engine('pressure', c)}",
        "当前状态："
        + ("未纳入方案：" + "、".join(reasons) if reasons else "符合当前条件"),
        f"课程范围：{meta['scope']}   ·   采集时间：{stamp(meta['capturedAt'])}",
        "",
        "学校课程详情（"
        + c.get("detailStatus", "内置快照")
        + " · "
        + stamp(c.get("detailCapturedAt") or meta["capturedAt"])
        + "）：",
        c["detailText"] or "暂无课程详情",
    ]
    text = QTextEdit()
    text.setReadOnly(True)
    text.setPlainText("\n".join(lines))
    il.addWidget(text, 1)
    stack.addWidget(info_box)

    initial_tab = 0 if (focus_reviews or matched) else 1
    tab_group.button(initial_tab).setChecked(True)
    stack.setCurrentIndex(initial_tab)
    tab_group.idClicked.connect(stack.setCurrentIndex)

    excluded_changed = False
    is_ex = win.model.is_excluded(c)

    def toggle_exclude():
        nonlocal excluded_changed
        if is_ex:
            win.model.restore_excluded(c)
        else:
            win.model.exclude_course(c)
        win.save()
        excluded_changed = True
        d.accept()

    footer = [button("写一条评价", go_write, "link", "review")]
    if allow_exclude:
        footer.append(
            button(
                "恢复此课程" if is_ex else "不想要这门课",
                toggle_exclude,
                "link" if is_ex else "remove",
            )
        )
    footer.extend([None, button("关闭", d.accept)])
    l.addWidget(row(*footer))
    d.exec()
    if jump_write:
        win.open_review_form(
            {
                "name": c["name"],
                "code": c["code"],
                "teacher": c.get("teachers", ""),
            }
        )
    return excluded_changed


def all_reasons(win):
    return {
        c["id"]: v
        for c, v in zip(
            win.model.courses, win.model.engine("reasons", win.model.planning)
        )
    }


def catalog(win):
    from .sync import manage

    w, l = box(gap=12, pad=(0, 6, 0, 12), kind="paper")
    meta = win.model.data["meta"]
    info = label(
        term_label(win.model.term)
        + "  ·  "
        + ("同步" if meta.get("synced") else "内置")
        + " "
        + stamp(meta["capturedAt"])
        + f"  ·  {meta['courses']} 门课程",
        13,
        MUTE,
    )
    info.setToolTip(meta["scope"])
    l.addWidget(
        row(
            info,
            None,
            button("更新交大通识课列表", lambda: manage(win, direct=True), "add"),
            button("更新课程数据", lambda: manage(win), "", "data"),
        )
    )
    q = QLineEdit()
    q.setPlaceholderText("课程名、编号或教师")
    kind = combo(["全部类别", "核心课", "选修课"])
    mod = combo(["全部模块"] + win.model.modules)
    status = combo(["全部状态", "符合当前条件", "有余量", "已满", "有评价"])
    l.addWidget(row((q, 1), kind, mod, status, gap=7))
    t = table(["课程 / 教学班", "教师 / 学分", "上课安排", "余量与评价", "当前条件"])
    for i, width in [(1, 120), (3, 100), (4, 130)]:
        t.horizontalHeader().setSectionResizeMode(i, QHeaderView.Fixed)
        t.setColumnWidth(i, width)
    t.verticalHeader().setDefaultSectionSize(72)
    t.setWordWrap(False)
    l.addWidget(t, 1)
    found = []
    win.reasons = all_reasons(win)
    count = muted("")

    def open_selected():
        if t.currentRow() >= 0:
            changed = detail(
                win, found[t.currentRow()], focus_reviews=False, allow_exclude=True
            )
            if changed:
                win.go(4)

    view = button("课程详情与评价", open_selected, "link")

    def refresh():
        search = norm(q.text())
        found.clear()
        rows = []
        for c in win.model.courses:
            why = win.reasons[c["id"]]
            if search not in norm(c["name"] + c["id"] + c["teachers"]):
                continue
            if kind.currentIndex() and TYPES[c["type"]] != kind.currentText():
                continue
            if mod.currentIndex() and mod.currentText() != c["module"]:
                continue
            if not [
                True,
                not why,
                (c["remaining"] or 0) > 0,
                c["full"],
                c["reviewIds"],
            ][status.currentIndex()]:
                continue
            found.append(c)
            rows.append(
                (
                    c["name"] + "\n" + c["id"],
                    c["teachers"] + f"\n{TYPES[c['type']]} · {c['credits']} 分",
                    "\n".join(c["scheduleText"]) or "尚未排定",
                    f"{c['remaining'] if c['remaining'] is not None else '—'} / {c['capacity']}\n"
                    + rating(c),
                    "、".join(why) or "可纳入方案",
                )
            )
        fill(t, rows)
        count.setText(
            f"共 {len(rows)} 个教学班" if found else "没有匹配课程，请更换筛选条件"
        )
        if found:
            t.selectRow(0)
        view.setEnabled(bool(found))

    def _debounced_search(edit, callback):
        timer = QTimer(edit)
        timer.setSingleShot(True)
        timer.setInterval(100)
        timer.timeout.connect(callback)
        typing_flag = [False]

        def on_edited(_text):
            typing_flag[0] = True
            timer.start()

        def on_changed(_text):
            if typing_flag[0]:
                typing_flag[0] = False
                return
            timer.stop()
            callback()

        edit.textEdited.connect(on_edited)
        edit.textChanged.connect(on_changed)

    l.addWidget(row(count, None, view))
    for b in [kind, mod, status]:
        b.currentIndexChanged.connect(refresh)
    _debounced_search(q, refresh)
    t.cellDoubleClicked.connect(lambda *_: open_selected())

    def refresh_catalog():
        selected = (
            found[t.currentRow()]["id"] if 0 <= t.currentRow() < len(found) else None
        )
        position = t.verticalScrollBar().value()
        win.reasons = all_reasons(win)
        refresh()
        for index, course in enumerate(found):
            if course["id"] == selected:
                t.selectRow(index)
                t.verticalScrollBar().setValue(position)
                break

    w.refresh_catalog = refresh_catalog
    refresh()
    return w


def curriculum(win):
    w, l = box(gap=14, pad=(0, 6, 0, 12), kind="paper")
    l.addWidget(program(win))
    r = win.s["curriculum"]

    def reset():
        if (
            QMessageBox.question(
                win,
                "恢复通用方案",
                "恢复全校通用通识方案？当前自定义或专业模板要求将被替换。",
            )
            == QMessageBox.Yes
        ):
            win.s["curriculum"] = None
            win.save()
            win.go(5)

    actions = [button("切换专业模板", lambda: forms.preset_picker(win), "add")]
    if r:
        actions.append(button("恢复通用方案", reset))
    actions.append(
        button("编辑要求" if r else "自定义培养方案", lambda: forms.editor(win))
    )
    actions.append(None)
    l.addWidget(row(*actions))
    l.addWidget(box(kind="line")[0])
    l.addWidget(label("当前要求", 18, bold=True))
    if r and r.get("base") != "general":
        l.addWidget(
            muted(
                "每模块最多 " + str(r["maxPerModule"]) + " 门"
                if r["maxPerModule"]
                else "每模块门数不限"
            )
        )
        if r["categories"]:
            l.addWidget(
                muted(
                    "允许跨类别兼算"
                    if r["overlap"] == "independent"
                    else "按顺序只计入首个匹配的类别"
                )
            )
            for cat in r["categories"]:
                l.addWidget(
                    muted(
                        cat["name"]
                        + "  ·  "
                        + TYPES.get(cat["scope"], "全部课程")
                        + "  ·  "
                        + "、".join(cat["values"])
                    )
                )
    else:
        max_mod = r["maxPerModule"] if r else 2
        cap_hint = f"每模块最多 {max_mod} 门。" if max_mod else "每模块门数不限。"
        l.addWidget(
            muted(
                cap_hint
                + "核心课经管/艺术/创新三类单课不重复计分，2024 级起另核对创新创业学分。若本专业有额外指定通识必修课，可点「切换专业模板」或「自定义培养方案」添加。"
            )
        )
    for item in win.model.engine("audit", win.model.planning)["items"]:
        l.addWidget(
            row(
                (label(item["label"], wrap=True), 1),
                label(f"{item['target']} {item['unit']}", 14, ACCENT, True),
            )
        )
    l.addStretch()
    return scroll(w)


def _progress_row(title, current, target, unit="学分", *, module=False, before=None):
    p = THEME.palette
    changed = before is not None and current != before
    if changed:
        text = (
            f"{before:g} → {current:g} / {target:g} {unit}"
            if target
            else f"{before:g} → {current:g} {unit}"
        )
        color = p.info
    elif target:
        text = f"{current:g} / {target:g} {unit}"
        color = ACCENT if current < target else INK
    else:
        text = (
            f"{current:g} {unit}"
            if before is not None
            else (f"已修 {current:g} {unit}" if module else f"{current:g} {unit}")
        )
        color = MUTE if before is not None else INK
    compact = before is not None
    value = label(text, 13 if compact else 14, color, True)
    value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    value.setMinimumWidth(110 if compact else 86)
    line, layout = box(False, gap=8)
    name = label(
        title,
        13 if compact else 14,
        INK if (not compact or changed or (target and current < target)) else MUTE,
        bold=changed,
        wrap=True,
    )
    name.setMinimumWidth(122 if compact else 130)
    layout.addWidget(name, 3)
    if target or module:
        bar_color = (
            p.info if changed else (p.success if target and current >= target else None)
        )
        bar = AnimatedProgressBar(accent_color=bar_color, height=6)
        bar.setAccessibleName(title)
        bar.setMinimumWidth(28 if compact else 36)
        # 板块未设最低门数时，仅表示是否覆盖，不把门数上限当作目标。
        progress = current / target if target else bool(current)
        bar.set_value_immediate(min(100, int(progress * 100)))
        layout.addWidget(bar, 1 if compact else 2)
    layout.addWidget(value)
    return line


def _add_audit_panels(win, target_layout, a, *, before=None):
    items = {item["key"]: item for item in a["items"]}
    before_items = {item["key"]: item for item in before["items"]} if before else {}
    rules = win.s["curriculum"] or {}
    compact = before is not None

    def section(title, hint=""):
        card, body = box(
            gap=8 if compact else 10,
            pad=12 if compact else 14,
            kind="progress" if compact else "quiet",
        )
        card.setAccessibleName(title)
        heading = label(title, 15 if compact else 17, bold=True)
        body.addWidget(
            row(heading, None, label(hint, 12 if compact else 13, MUTE))
            if hint
            else heading
        )
        body.addWidget(box(kind="line")[0])
        return card, body

    def subheading(title):
        return row(
            label(title, 12 if compact else 13, MUTE, True),
            (box(kind="line")[0], 1),
        )

    def requirement(item):
        old = before_items.get(item["key"], {}).get("current") if before else None
        return _progress_row(
            item["label"],
            item["current"],
            item["target"],
            item["unit"],
            before=old,
        )

    categories, credits = section("通识课类别")
    cap = rules.get("maxPerModule", 2)
    modules, coverage = section("课程板块", f"每板块最多 {cap} 门" if cap else "")
    target_layout.addWidget(
        row((categories, 1), (modules, 1), gap=14 if compact else 16)
    )

    for key, title, count, old_count in (
        (
            "total",
            "通识总学分",
            a["core"] + a["elective"],
            (before["core"] + before["elective"]) if before else None,
        ),
        ("core", "核心课学分", a["core"], before["core"] if before else None),
        (
            "elective",
            "选修课学分",
            a["elective"],
            before["elective"] if before else None,
        ),
    ):
        target = items.get(key, {}).get("target")
        credits.addWidget(_progress_row(title, count, target, before=old_count))
    if a["groups"]:
        credits.addWidget(subheading("核心课分项"))
        before_groups = before.get("groups", {}) if before else {}
        for group, count in a["groups"].items():
            credits.addWidget(
                _progress_row(
                    group,
                    count,
                    items[group]["target"],
                    before=before_groups.get(group) if before else None,
                )
            )

    covered = sum(n > 0 for n in a["modules"].values())
    before_covered = sum(n > 0 for n in before["modules"].values()) if before else None
    minimum = items.get("modules", {}).get("target")
    coverage.addWidget(
        _progress_row("覆盖板块", covered, minimum, "个", before=before_covered)
    )
    minimums = {
        item["label"]: item["target"]
        for item in a["items"]
        if item["key"] in ("art", "writing")
    }
    before_modules = before.get("modules", {}) if before else {}
    for name, count in a["modules"].items():
        coverage.addWidget(
            _progress_row(
                name,
                count,
                minimums.get(name),
                "门",
                module=True,
                before=before_modules.get(name) if before else None,
            )
        )

    extra_credits, extra_modules = [], []
    for i, category in enumerate(rules.get("categories", [])):
        group = extra_modules if category["kind"] == "module" else extra_credits
        group.append(items[f"category-{i}"])
    required = [item for key, item in items.items() if key.startswith("required-")]
    for layout, title, entries in (
        (credits, "自定义类别", extra_credits),
        (credits, "指定必修课", required),
        (coverage, "自定义板块要求", extra_modules),
    ):
        if entries:
            layout.addWidget(subheading(title))
            for item in entries:
                layout.addWidget(requirement(item))
    credits.addStretch()
    coverage.addStretch()

    entrepreneurship = items.get("entrepreneurship")
    if entrepreneurship or not compact:
        hint = "「创新类」核心课不会自动计入创新创业学分" if entrepreneurship else ""
        innovation, body = section("创新创业", hint)
        if entrepreneurship:
            body.addWidget(requirement(entrepreneurship))
        else:
            body.addWidget(muted("当前培养方案未对本年级单设创新创业学分要求。"))
        target_layout.addWidget(innovation)


def audit(win):
    w, l = box(gap=14, pad=(0, 6, 0, 12), kind="paper")
    a = win.model.engine("audit", win.model.planning)
    l.addWidget(
        row(
            (label(win.model.program, 18, bold=True, wrap=True), 1),
            button("查看要求", lambda: win.go(5)),
        )
    )
    items_map = {item["key"]: item for item in a["items"]}
    got = a["core"] + a["elective"]
    total_target = items_map.get("total", {}).get("target", 0)
    covered_mods = sum(n > 0 for n in a["modules"].values())
    mod_target = items_map.get("modules", {}).get("target", 0)
    hero, hl = box(False, gap=18, pad=(18, 14, 18, 14), kind="insetCard")
    ring = ProgressRing(size=66, thickness=6, show_percent=True)
    ring.set_progress(got, total_target, animate=False)
    hl.addWidget(ring)
    hero_info, hil = box(gap=4)
    if total_target > 0:
        remain = max(0, total_target - got)
        if got > total_target:
            delta_desc = f"已超额完成 {got - total_target:g} 学分"
            delta_tone = THEME.palette.success
        elif remain == 0:
            delta_desc = "总学分已达标"
            delta_tone = THEME.palette.success
        else:
            delta_desc = f"距离总目标还差 {remain:g} 学分"
            delta_tone = MUTE
        big_text = f"{got:g} / {total_target:g} 学分"
    else:
        delta_desc = "当前方案未设通识总学分下限"
        delta_tone = MUTE
        big_text = f"已修 {got:g} 学分"
    hil.addWidget(
        row(
            label(big_text, 24, INK, True),
            label(
                "全部达标" if a["complete"] else delta_desc,
                13,
                THEME.palette.success if a["complete"] else delta_tone,
                True,
            ),
            None,
            gap=12,
        )
    )
    hil.addWidget(
        muted(
            f"核心课 {a['core']:g} 学分   ·   选修课 {a['elective']:g} 学分   ·   "
            + (
                f"覆盖 {covered_mods} / {mod_target:g} 个板块"
                if mod_target
                else f"覆盖 {covered_mods} 个板块"
            )
            + "（仅统计已修完课程，不含本学期在修）"
        )
    )
    hl.addWidget(hero_info, 1)
    l.addWidget(hero)
    _add_audit_panels(win, l, a)
    for v in a["violations"]:
        l.addWidget(label(v, 14, ACCENT, wrap=True))
    l.addWidget(
        row(
            label(
                "已满足全部要求" if a["complete"] else "尚有要求待完成", 15, bold=True
            ),
            None,
            button("编辑修读记录", lambda: win.go(1)),
        )
    )
    l.addWidget(box(kind="line")[0])
    l.addWidget(label("方案如何排序", 16, bold=True))
    l.addWidget(
        muted(
            "均衡安排综合考虑要求缺口、历史评价和余量，权重为 45%、35%、20%。余量优先和口碑优先分别将对应权重调至 60%，补齐要求将缺口权重调至 70%。"
        )
    )
    l.addWidget(
        row(
            (
                muted(
                    "评价来自《西交选修课民间推荐表》与 GitHub 社区共建评价。历史经验与余量只作参考，最终要求以学院和教务系统为准。"
                ),
                1,
            ),
            button("查看评价与反馈", lambda: win.go(7), "link", "review"),
        )
    )
    l.addStretch()
    return scroll(w)


def review_record_detail(win, record, current_course=None):
    d, l = dialog(win, record.get("name") or "课程评价详情", 740, 560)
    l.addWidget(_review_card(record))
    content, body = box(gap=8)
    body.addWidget(
        muted(
            "提示：评价仅代表往年同学个人体验，不同年份、不同任课教师的作业与考核方式可能变化。"
        )
    )
    if current_course:
        body.addWidget(
            muted(
                f"本学期开设教学班：{current_course['id']}  ·  {current_course['teachers']}  ·  "
                f"余量 {current_course['remaining'] if current_course['remaining'] is not None else '—'} / {current_course['capacity']}"
            )
        )
    body.addStretch()
    l.addWidget(scroll(content), 1)
    jump_action = None

    def to_write():
        nonlocal jump_action
        jump_action = "write"
        d.accept()

    def to_course():
        nonlocal jump_action
        jump_action = "course"
        d.accept()

    buttons = [button("为此课补充评价", to_write, "add")]
    if current_course:
        buttons.append(button("查看本学期课程详情", to_course, "link"))
    buttons.extend([None, button("关闭", d.accept)])
    l.addWidget(row(*buttons))
    d.exec()
    if jump_action == "write":
        win.open_review_form(
            {
                "name": record.get("name", ""),
                "code": record.get("code")
                or (current_course["code"] if current_course else ""),
                "teacher": record.get("teacher", ""),
            }
        )
    elif jump_action == "course" and current_course:
        detail(win, current_course, focus_reviews=True, allow_exclude=True)


def _pick_course_for_review(win):
    d, l = dialog(win, "选择要评价的通识课", 760, 520)
    search = QLineEdit()
    search.setPlaceholderText("输入课程名、课程号或模块（支持本学期与往期课程）")
    l.addWidget(search)
    t = table(["课程名", "课程号", "模块 / 类别", "状态"])
    for idx, width in ((1, 120), (3, 100)):
        t.horizontalHeader().setSectionResizeMode(idx, QHeaderView.Fixed)
        t.setColumnWidth(idx, width)
    l.addWidget(t, 1)
    found = []
    chosen = None

    def refresh():
        found.clear()
        q = norm(search.text())
        for c in win.model.known_courses:
            if q not in norm(c["name"] + c["code"] + c["module"]):
                continue
            found.append(c)
        fill(
            t,
            [
                (
                    c["name"],
                    c["code"],
                    f"{c['module'] or '未分类'} · {TYPES.get(c['type'], '')}",
                    "本学期在开" if c.get("inCurrent") else "往期课程",
                )
                for c in found
            ],
        )
        if found:
            t.selectRow(0)
        ok_btn.setEnabled(bool(found))

    def confirm():
        nonlocal chosen
        if t.currentRow() >= 0:
            chosen = found[t.currentRow()]
            d.accept()

    search.textChanged.connect(refresh)
    t.cellDoubleClicked.connect(lambda *_: confirm())
    ok_btn = button("选定此课", confirm, "primary")
    l.addWidget(row(None, button("取消", d.reject), ok_btn))
    refresh()
    d.exec()
    return chosen


def open_review_issue(parent, entry):
    url = build_github_issue_url(entry)
    if "body" not in dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)):
        if (
            QMessageBox.question(
                parent,
                "评价较长",
                "链接无法容纳全文。要复制完整评价并打开 GitHub 吗？请将剪贴板内容粘贴到正文后提交。",
            )
            != QMessageBox.Yes
        ):
            return False
        QApplication.clipboard().setText(build_issue_body(entry))
    if not QDesktopServices.openUrl(QUrl(url)):
        QMessageBox.warning(
            parent, "打开失败", "请检查默认浏览器设置。评价仍保存在本机。"
        )
        return False
    return True


def _show_cloud_share_dialog(win, entry, *, relay_error=""):
    d, l = dialog(win, "评价已保存到本机 · 同步至云端", 620, 380)
    intro = f"《{entry['name']}》（{entry['rating']}）已立即保存到本机，并同步体现在当前课程评分与评价总表中。"
    if relay_error:
        intro += f"\n直连提交暂不可用（{relay_error}），你可以通过下方任一方式共享给全校同学："
    else:
        intro += "\n为保障仓库安全，客户端不内置 GitHub 密钥。请选择一种方式将本条评价共享到公共评价库："
    l.addWidget(label(intro, 14, INK, wrap=True))

    gh_card, ghl = box(gap=6, pad=12, kind="quiet")
    ghl.addWidget(
        label("方式一：提交到 GitHub（推荐，自动合入全员同步库）", 14, bold=True)
    )
    ghl.addWidget(
        muted(
            "将打开公开的 GitHub Issue 页面。请核对正文并提交。首次提交通过校验后收录，之后的修改需由维护者重新审核。"
        )
    )
    gh_btn = button(
        "打开 GitHub 提交页",
        lambda: open_review_issue(d, entry) and d.accept(),
        "primary",
        "external",
    )
    ghl.addWidget(row(gh_btn, None))
    l.addWidget(gh_card)

    td_card, tdl = box(gap=6, pad=12, kind="quiet")
    tdl.addWidget(
        label("方式二：复制内容并打开腾讯文档收集表（免 GitHub 账号）", 14, bold=True)
    )
    tdl.addWidget(
        muted(
            "自动复制本条评价内容，打开【腾讯文档】西交通识选课规划 · 通识课评价反馈表（收集表），填写提交即可，无需登录 GitHub。"
        )
    )

    def copy_and_open_tdoc():
        QApplication.clipboard().setText(format_tencent_form_text(entry))
        QDesktopServices.openUrl(QUrl(TENCENT_DOC_URL))
        QMessageBox.information(
            d,
            "已复制到剪贴板",
            "已复制本条评价摘要，并正在打开腾讯文档收集表。\n按表单项填写或粘贴详细评价后点击提交即可。",
        )
        d.accept()

    tdl.addWidget(
        row(
            button("复制内容并打开收集表", copy_and_open_tdoc, "add", "external"),
            None,
        )
    )
    l.addWidget(td_card)
    l.addWidget(row(None, button("暂仅保存在本机", d.accept, "dismiss")))
    d.exec()


def reviews_page(win):
    w, l = box(gap=12, pad=(0, 6, 0, 12), kind="paper")

    counts = win.model.review_counts()
    sync_info = (
        f"共 {counts['total']} 条（原表 {counts['table']} · 社区 {counts['community']}"
        + (f" · 本机 {counts['local']}" if counts["local"] else "")
        + "）"
    )
    if win.model.reviews_synced_at:
        sync_info += f"  ·  已同步 {win.model.reviews_synced_at}"

    tab_group = QButtonGroup(w)
    tab_table = button("评价来源总表", kind="tab")
    tab_submit = button("提交课程评价", kind="tab")
    for idx, b in enumerate((tab_table, tab_submit)):
        b.setCheckable(True)
        tab_group.addButton(b, idx)

    sync_label = label(sync_info, 12, MUTE)
    refresh_btn = button("刷新云端评价", None, "link", "data")
    tdoc_btn = button(
        "腾讯文档收集表",
        lambda: QDesktopServices.openUrl(QUrl(TENCENT_DOC_URL)),
        "link",
        "external",
    )
    tdoc_btn.setToolTip(TENCENT_DOC_URL)

    def trigger_sync():
        refresh_btn.setEnabled(False)
        refresh_btn.setText("同步中…")

        def done(ok, message):
            if isValid(refresh_btn):
                refresh_btn.setEnabled(True)
                refresh_btn.setText("刷新云端评价")
            if isValid(sync_label):
                sync_label.setText(message)
            if not ok:
                win.warn(message)

        win.sync_community_reviews(manual=True, on_done=done)

    refresh_btn.clicked.connect(trigger_sync)
    l.addWidget(row(tab_table, tab_submit, None, refresh_btn, tdoc_btn, gap=8))
    l.addWidget(sync_label)

    stack = QStackedWidget()
    l.addWidget(stack, 1)

    # ===== Tab 0: Full Reviews & Source Table =====
    table_panel, tl = box(gap=10)
    source_banner, sbl = box(gap=3, pad=(12, 8, 12, 8), kind="quiet")
    sbl.addWidget(
        muted(
            "评价来源：《西交选修课民间推荐表》（内置 310 条原始记录，保留工作表与行号）+ GitHub 仓库社区共建评价（每次启动自动从 GitHub 同步，离线自动使用本机缓存）。双击任意行可查看全部原文。"
        )
    )
    tl.addWidget(source_banner)

    search_edit = QLineEdit()
    search_edit.setPlaceholderText("搜索课程名、课程号、教师或评价关键词")
    rating_filter = combo(
        [
            "全部评分",
            "强推 (5分)",
            "推荐 (4分)",
            "一般 (3分)",
            "避雷 (2分)",
            "强避雷 (1分)",
            "未评分 / 仅提问",
        ]
    )
    source_filter = combo(
        ["全部来源", "仅民间推荐表", "仅社区与本机评价", "仅本学期开设"]
    )
    tl.addWidget(row((search_edit, 1), rating_filter, source_filter, gap=7))

    tbl = table(["课程名称", "评分等级", "评价内容摘要", "评价来源"])
    for idx, width in ((1, 108), (3, 170)):
        tbl.horizontalHeader().setSectionResizeMode(idx, QHeaderView.Fixed)
        tbl.setColumnWidth(idx, width)
    tbl.verticalHeader().setDefaultSectionSize(64)
    tbl.setWordWrap(False)
    tl.addWidget(tbl, 1)

    # Index current-term courses for quick matching badges
    by_code = {}
    by_name = {}
    for c in win.model.courses:
        by_code.setdefault(c["code"].upper(), c)
        by_name.setdefault(norm(c["name"]), c)

    def match_current_course(r):
        code = str(r.get("code") or "").upper()
        if code and code in by_code:
            return by_code[code]
        return by_name.get(norm(r.get("name", "")))

    shown_records = []
    count_label = muted("")

    def open_selected_record():
        if tbl.currentRow() >= 0:
            rec, cur = shown_records[tbl.currentRow()]
            review_record_detail(win, rec, cur)

    def write_for_selected():
        if tbl.currentRow() >= 0:
            rec, cur = shown_records[tbl.currentRow()]
            win.open_review_form(
                {
                    "name": rec.get("name", ""),
                    "code": rec.get("code") or (cur["code"] if cur else ""),
                    "teacher": rec.get("teacher", ""),
                }
            )
        else:
            switch_tab(1)

    view_btn = button("查看完整评价", open_selected_record, "link")
    write_btn = button("为此课写评价", write_for_selected, "add")

    rating_filter_map = {1: "强推", 2: "推荐", 3: "一般", 4: "避雷", 5: "强避雷"}

    def refresh_table():
        q = norm(search_edit.text())
        raw_q = search_edit.text().strip().casefold()
        rf = rating_filter.currentIndex()
        sf = source_filter.currentIndex()
        shown_records.clear()
        rows_data = []
        # Show community/local reviews first when no filter, or keep table intuitive:
        # Community + local newest first, followed by original table order.
        all_reviews = win.model.data.get("reviews", [])
        ordered = [r for r in all_reviews if r.get("source", "table") != "table"][
            ::-1
        ] + [r for r in all_reviews if r.get("source", "table") == "table"]

        for r in ordered:
            cur = match_current_course(r)
            src = r.get("source", "table")
            if sf == 1 and src != "table":
                continue
            if sf == 2 and src == "table":
                continue
            if sf == 3 and not cur:
                continue
            if rf in rating_filter_map and r.get("rating") != rating_filter_map[rf]:
                continue
            if rf == 6 and r.get("rating"):
                continue
            comments_text = " ".join(cm.get("text", "") for cm in r.get("comments", []))
            if raw_q:
                hay_norm = norm(
                    r.get("name", "")
                    + r.get("code", "")
                    + (cur["code"] if cur else "")
                    + r.get("teacher", "")
                )
                if q not in hay_norm and raw_q not in comments_text.casefold():
                    continue
            shown_records.append((r, cur))
            title_cell = r.get("name", "")
            if cur:
                title_cell += f"\n本学期在开 · {cur['code']}"
            elif r.get("code"):
                title_cell += f"\n{r['code']}"
            cm_list = [
                re.sub(r"\s+", " ", cm.get("text", "")).strip()
                for cm in r.get("comments", [])
                if cm.get("text", "").strip()
            ]
            if cm_list:
                first_cm = cm_list[0]
                if len(first_cm) > 46:
                    first_cm = first_cm[:45] + "…"
                summary_cell = (
                    f"[{len(cm_list)} 条评价] {first_cm}"
                    if len(cm_list) > 1
                    else first_cm
                )
            else:
                summary_cell = "暂无文字评价"
            rows_data.append(
                (
                    title_cell,
                    _review_rating_badge(r),
                    summary_cell,
                    _review_source_text(r, multiline=True),
                )
            )
        fill(tbl, rows_data)
        rated_n = sum(1 for r, _ in shown_records if r.get("rating"))
        count_label.setText(
            f"显示 {len(shown_records)} 条记录（已评分 {rated_n} 条 · 本学期匹配 {counts['matched']} 门课）"
            if shown_records
            else "没有匹配的评价记录，请更换筛选条件"
        )
        if shown_records:
            tbl.selectRow(0)
        view_btn.setEnabled(bool(shown_records))

    rev_search_timer = QTimer(search_edit)
    rev_search_timer.setSingleShot(True)
    rev_search_timer.setInterval(100)
    rev_search_timer.timeout.connect(refresh_table)
    rev_typing = [False]

    def _on_rev_edited(_text):
        rev_typing[0] = True
        rev_search_timer.start()

    def _on_rev_changed(_text):
        if rev_typing[0]:
            rev_typing[0] = False
            return
        rev_search_timer.stop()
        refresh_table()

    for wgt in (rating_filter, source_filter):
        wgt.currentIndexChanged.connect(refresh_table)
    search_edit.textEdited.connect(_on_rev_edited)
    search_edit.textChanged.connect(_on_rev_changed)
    tbl.cellDoubleClicked.connect(lambda *_: open_selected_record())
    tl.addWidget(row(count_label, None, write_btn, view_btn))
    refresh_table()
    stack.addWidget(table_panel)

    # ===== Tab 1: Submit Course Review & Feedback =====
    form_body, fl = box(gap=9, pad=(2, 2, 8, 8))
    fl.addWidget(
        muted(
            "填写你上过的通识课评分与真实体验：提交后本机立即生效，并可同步至 GitHub 公共评价仓库（全员每次打开自动同步）或写入腾讯文档。请勿填写学号、姓名等个人隐私。"
        )
    )

    prefill = win.review_prefill or {}
    win.review_prefill = None

    name_edit = QLineEdit(str(prefill.get("name", "")))
    name_edit.setMaxLength(120)
    name_edit.setPlaceholderText("输入课程名称，或点右侧按钮从课程库选择")
    code_edit = QLineEdit(str(prefill.get("code", "")).upper())
    code_edit.setMaxLength(40)
    code_edit.setPlaceholderText("课程号（选填，如 CORE100101）")
    code_edit.setFixedWidth(185)

    def choose_course():
        picked = _pick_course_for_review(win)
        if picked:
            name_edit.setText(picked["name"])
            code_edit.setText(picked["code"])
            cur = by_code.get(picked["code"].upper())
            if cur and not teacher_edit.text().strip():
                teacher_edit.setText(cur.get("teachers", "")[:80])

    fl.addWidget(
        row(
            label("课程名称", 14, bold=True),
            (name_edit, 1),
            code_edit,
            button("从课程库选择", choose_course, "link", "search"),
            gap=8,
        )
    )

    teacher_edit = QLineEdit(str(prefill.get("teacher", "")))
    teacher_edit.setMaxLength(80)
    teacher_edit.setPlaceholderText("任课教师（选填，便于区分同课不同老师）")
    term_edit = QLineEdit(term_full_label(win.model.term))
    term_edit.setMaxLength(40)
    term_edit.setPlaceholderText("修读学期（选填）")
    fl.addWidget(
        row(
            label("授课教师", 14, bold=True),
            (teacher_edit, 1),
            label("修读学期", 14, bold=True),
            (term_edit, 1),
            gap=8,
        )
    )

    fl.addWidget(label("推荐等级", 14, bold=True))
    rating_group = QButtonGroup(form_body)
    rating_btns = []
    for idx, (r_label, r_val) in enumerate(RATING_OPTIONS):
        rb = button(f"{r_label}（{r_val}分）", kind="tab")
        rb.setCheckable(True)
        rb.setChecked(idx == 1)  # default: 推荐 (4)
        rating_group.addButton(rb, idx)
        rating_btns.append((rb, 1))
    fl.addWidget(row(*rating_btns, gap=6))

    fl.addWidget(
        label("详细评价（考核方式 / 考勤 / 作业量 / 给分体验）", 14, bold=True)
    )
    comment_edit = QTextEdit()
    comment_edit.setMinimumHeight(80)
    comment_edit.setMaximumHeight(130)
    comment_edit.setPlaceholderText(
        "例如：平时不点名，只有两次小作业，期末开卷/2000字论文，老师讲课有趣，给分在 90 左右…"
    )
    fl.addWidget(comment_edit)

    def clear_form():
        name_edit.clear()
        code_edit.clear()
        teacher_edit.clear()
        comment_edit.clear()
        rating_group.button(1).setChecked(True)

    def current_entry_or_warn():
        checked_id = rating_group.checkedId()
        r_label = RATING_OPTIONS[checked_id][0] if checked_id >= 0 else ""
        try:
            return make_review_entry(
                name=name_edit.text(),
                code=code_edit.text(),
                teacher=teacher_edit.text(),
                term=term_edit.text(),
                rating=r_label,
                comment=comment_edit.toPlainText(),
            )
        except ValueError as exc:
            QMessageBox.warning(win, "请完善评价信息", str(exc))
            return None

    def submit_review():
        entry = current_entry_or_warn()
        if entry is None:
            return
        try:
            win.model.add_local_review(entry)
        except OSError:
            win.warn("本机保存失败，评价未提交。请检查目录权限和磁盘空间后重试。")
            return
        win.result = None

        if REVIEW_SUBMIT_ENDPOINT:

            def after_relay(result):
                issue_num = result.get("issueNumber")
                msg = (
                    f"《{entry['name']}》（{entry['rating']}）已提交到 GitHub Issue"
                    + (f"（#{issue_num}）" if issue_num else "")
                    + "。本机已保存，公共评价库将在校验通过后收录。"
                )
                QMessageBox.information(win, "提交成功", msg)
                win.review_tab = 0
                win.go(7)

            def do_post():
                try:
                    return ("ok", submit_to_endpoint(entry))
                except ValueError as exc:
                    return ("err", str(exc))

            def finish(pair):
                status_kind, data = pair
                if status_kind == "ok":
                    after_relay(data)
                else:
                    _show_cloud_share_dialog(win, entry, relay_error=data)
                    win.review_tab = 0
                    win.go(7)

            win.run(do_post, finish)
            return

        _show_cloud_share_dialog(win, entry)
        win.review_tab = 0
        win.go(7)

    mode_text = (
        "当前已接入云端直交中转：确认后将自动提交至 GitHub 仓库。"
        if REVIEW_SUBMIT_ENDPOINT
        else "确认后本机立即生效，并可一键提交到 GitHub 自动入库或复制填入腾讯文档。"
    )
    submit_panel, submit_layout = box(gap=6)
    submit_layout.addWidget(scroll(form_body), 1)
    submit_layout.addWidget(
        row(
            (muted(mode_text), 1),
            button("清空", clear_form, "dismiss"),
            button("确认提交评价", submit_review, "primary"),
        )
    )

    # Tencent Doc quick-access card
    td_box, tdl = box(gap=6, pad=12, kind="quiet")
    tdl.addWidget(label("在线收集表入口 · 【腾讯文档】通识课评价反馈表", 14, bold=True))
    tdl.addWidget(
        muted(
            "无需 GitHub 账号，点击即可在腾讯文档收集表中提交通识课评价。如果你已在上方填好内容，可点左侧按钮复制摘要再打开收集表。"
        )
    )

    def copy_form_to_tdoc():
        entry = current_entry_or_warn()
        if entry is None:
            return
        QApplication.clipboard().setText(format_tencent_form_text(entry))
        QDesktopServices.openUrl(QUrl(TENCENT_DOC_URL))
        QMessageBox.information(
            win,
            "已复制到剪贴板",
            "已复制当前表单评价内容并正在打开腾讯文档收集表，粘贴填入后提交即可。",
        )

    tdl.addWidget(
        row(
            button("复制内容并打开收集表", copy_form_to_tdoc, "add", "external"),
            button(
                "直接打开收集表",
                lambda: QDesktopServices.openUrl(QUrl(TENCENT_DOC_URL)),
                "link",
                "external",
            ),
            None,
        )
    )
    fl.addWidget(td_box)

    pending_tiles = {}
    # Pending local submissions
    if win.model.local_reviews:
        pending_heading = label(
            f"本机已保存的待同步评价（{len(win.model.local_reviews)} 条）",
            15,
            bold=True,
        )
        fl.addWidget(pending_heading)
        for item in reversed(win.model.local_reviews):
            tile, til = box(gap=4, pad=10, kind="quiet")

            pending_tiles[item["id"]] = tile

            def remove_local(rid=item["id"]):
                try:
                    win.model.remove_local_review(rid)
                except OSError:
                    win.warn("未能移除本机评价，请检查目录权限后重试。")
                    return
                win.result = None
                refresh_reviews(True)

            til.addWidget(
                row(
                    (
                        label(
                            f"{item['name']}  ·  {item.get('rating', '')}",
                            14,
                            bold=True,
                            wrap=True,
                        ),
                        1,
                    ),
                    button(
                        "去 GitHub 提交",
                        lambda it=item: open_review_issue(win, it),
                        "link",
                    ),
                    button(
                        "复制内容",
                        lambda it=item: QApplication.clipboard().setText(
                            format_tencent_form_text(it)
                        ),
                        "link",
                    ),
                    button("移除", remove_local, "remove"),
                )
            )
            til.addWidget(muted(item.get("comment", "")))
            fl.addWidget(tile)

    fl.addStretch()
    stack.addWidget(submit_panel)

    def refresh_reviews(changed):
        nonlocal counts
        counts = win.model.review_counts()
        sync_label.setText(
            f"共 {counts['total']} 条（原表 {counts['table']} · 社区 {counts['community']} · 本机 {counts['local']}）  {win.model.reviews_synced_at}"
        )
        if not changed:
            return
        for course in win.model.courses:
            by_code[course["code"].upper()] = course
            by_name[norm(course["name"])] = course
        previous_scroll = tbl.verticalScrollBar().value()
        refresh_table()
        tbl.verticalScrollBar().setValue(previous_scroll)
        if pending_tiles:
            ids = {item["id"] for item in win.model.local_reviews}
            pending_heading.setVisible(bool(ids))
            pending_heading.setText(f"本机已保存的待同步评价（{len(ids)} 条）")
            for rid, tile in pending_tiles.items():
                tile.setVisible(rid in ids)

    w.refresh_reviews = refresh_reviews

    def switch_tab(index):
        win.review_tab = index
        tab_group.button(index).setChecked(True)
        stack.setCurrentIndex(index)

    tab_group.idClicked.connect(switch_tab)
    switch_tab(1 if win.review_tab == 1 else 0)
    return w
