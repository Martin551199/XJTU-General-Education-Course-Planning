import re
import unicodedata
from copy import deepcopy

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QTextEdit,
)

from . import forms
from .model import PUBLIC, ROOT, TYPES, generate, rating, stamp, write_file
from .personal import term_label
from .schedule import Grid
from .ui import (
    ACCENT,
    MUTE,
    box,
    button,
    combo,
    dialog,
    fill,
    label,
    muted,
    row,
    scroll,
    svg,
    table,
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


def preferences(win):
    w, l = box(gap=15, pad=(0, 6, 0, 12), kind="paper")
    l.addWidget(label("本学期一共想上几门通识课？", 18, bold=True))
    tabs = QButtonGroup(w)
    count = len(win.model.planning["retained"])
    info = muted("")

    def select(n):
        win.s["target"] = n
        info.setText(f"本学期在修 {count} 门，还可安排 {max(0, n - count)} 个新志愿。")
        win.save()

    options = []
    for n in (1, 2):
        b = button(f"{n} 门", lambda n=n: select(n), "tab")
        b.setMinimumHeight(50)
        b.setCheckable(True)
        b.setChecked(win.s["target"] == n)
        b.setEnabled(n >= count)
        tabs.addButton(b, n)
        options.append((b, 1))
    l.addWidget(row(*options))
    l.addWidget(info)
    info.setText(
        f"本学期在修 {count} 门，还可安排 {max(0, win.s['target'] - count)} 个新志愿。"
    )
    l.addWidget(box(kind="line")[0])
    l.addWidget(label("筛选条件", 17, bold=True))
    for title, key in [
        ("排除民间平均评价低于 3 分的课程（无评分课程保留）", "avoidNegative"),
        ("允许有未排定实践的课程，具体时间需自行确认", "allowPractice"),
    ]:
        check = QCheckBox(title)
        check.setChecked(win.s[key])

        def change(value, key=key):
            win.s[key] = value
            win.save()

        check.toggled.connect(change)
        l.addWidget(check)
    l.addWidget(box(kind="line")[0])
    l.addWidget(program(win))
    required = win.model.engine("availability", win.model.planning)
    l.addWidget(
        muted(
            "待修必修课    " + "   ·   ".join(required)
            if required
            else "没有待核对的必修课程。"
        )
    )
    l.addStretch()
    l.addWidget(
        muted("系统自动避开忙时、重复课程、满员教学班及无法确认时间或余量的课程。")
    )
    return scroll(w)


def plans(win):
    w, l = box(gap=12, pad=(0, 6, 0, 12), kind="paper")
    if win.result is None:
        l.addStretch()
        l.addWidget(
            label("正在核对时段、学分和志愿组合…", 17, ACCENT, True), 0, Qt.AlignCenter
        )
        bar = QProgressBar()
        bar.setRange(0, 0)
        l.addWidget(bar)
        l.addStretch()

        def ready(value):
            win.result = value
            win.go(3)

        data, state = win.model.data, deepcopy(win.model.planning)
        win.run(lambda: generate(data, state), ready)
        return w
    result = win.result
    if not result["plans"]:
        l.addStretch()
        l.addWidget(label("暂无新增志愿", 20, bold=True))
        l.addWidget(label(result["message"], wrap=True))
        l.addWidget(
            row(
                button("检查修读记录", lambda: win.go(1)),
                button("查看课程库", lambda: win.go(4)),
                None,
            )
        )
        l.addStretch()
        win.next.setText("重新安排时段  ")
        return w
    tabs = QButtonGroup(w)
    buttons = []
    for j, plan in enumerate(result["plans"]):
        b = button(plan["title"], kind="tab")
        b.setCheckable(True)
        tabs.addButton(b, j)
        buttons.append((b, 1))
    l.addWidget(row(*buttons))
    l.addWidget(
        muted(
            f"{result['eligible']} 个可选教学班   ·   {result['combinations']} 个可行组合   ·   "
            + (
                "当前只能安排一门新课"
                if result["fallback"]
                else "余量为采集快照，不代表录取概率"
            )
        )
    )
    holder, h = box()
    l.addWidget(holder, 1)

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
            f.addWidget(
                row(
                    label(f"第 {i + 1} 志愿", 13, ACCENT, True),
                    (label(c["name"], 17, bold=True, wrap=True), 1),
                    button("查看详情", lambda c=c: detail(win, c), "link"),
                )
            )
            f.addWidget(
                label(
                    f"{c['id']}   {c['teachers']}   ·   {c['credits']} 学分   ·   {TYPES[c['type']]}   ·   余 {c['remaining']} / {c['capacity']}   ·   评价 {rating(c)}",
                    wrap=True,
                )
            )
            f.addWidget(muted("   /   ".join(c["scheduleText"] + c["remarks"])))
            v.addWidget(card)
        v.addWidget(
            row(
                label("预计修读进展", 16, bold=True),
                None,
                button("预览课表", lambda: preview(win)),
            )
        )
        v.addWidget(
            muted(
                "    ·    ".join(p["differences"]) or "本套方案不会减少当前学分缺口。"
            )
        )
        if p["after"]["violations"]:
            v.addWidget(muted("  ".join(p["after"]["violations"])))
        v.addStretch()
        h.addWidget(scroll(body))

    tabs.idClicked.connect(select)
    tabs.button(win.selected_plan).setChecked(True)
    select(win.selected_plan)
    return w


def preview(win):
    d, l = dialog(win, "本套课表预览", 930, 650)
    l.addWidget(muted("跨周合并显示，具体周次以上课安排为准。"))
    for i, c in enumerate(win.plan["courses"]):
        l.addWidget(
            label(
                f"志愿 {i + 1}    {c['name']}    " + "  ".join(c["scheduleText"]),
                wrap=True,
            )
        )
    l.addWidget(
        Grid(
            win.s,
            win.model.fixed,
            win.plan["courses"],
            school=win.model.academic.current,
        ),
        1,
    )
    l.addWidget(row(None, button("关闭", d.accept)))
    d.exec()


def export(win):
    path, _ = QFileDialog.getSaveFileName(
        win,
        "保存志愿方案",
        "西交通识选课方案-" + win.plan["title"] + ".txt",
        "文本文件 (*.txt)",
    )
    if path:
        try:
            write_file(path, win.model.export(win.plan))
            win.stop_tutorial()
            QMessageBox.information(
                win, "导出成功", "方案已保存到 " + path + "\n请去学校系统核对并提交。"
            )
        except OSError as exc:
            win.warn(exc)


def detail(win, c):
    d, l = dialog(win, c["name"], 790, 650)
    meta = win.model.data["meta"]
    reasons = all_reasons(win)[c["id"]]
    lines = [
        c["id"] + "    " + c["teachers"],
        f"{TYPES[c['type']]}   {c['credits']} 学分   {c['module']}   {' / '.join(c['coreGroups'])}",
        c["department"] + "    " + (c["exam"] or "考核方式未提供"),
        "",
        *c["scheduleText"],
        *c["remarks"],
        "",
        f"已选 {c['enrolledText']}    容量 {c['capacity']}    余量 {c['remaining'] if c['remaining'] is not None else '未知'}    "
        + win.model.engine("pressure", c),
        "未纳入方案    " + "、".join(reasons) if reasons else "符合当前条件",
        "课程范围    " + meta["scope"],
        "课程采集时间    " + stamp(meta["capturedAt"]),
        "",
        "民间评价    " + rating(c),
        "历史评价可能涉及不同年份和教师，仅供参考。",
    ]
    for key in ["reviewIds", "relatedReviewIds"]:
        if key == "relatedReviewIds" and c[key]:
            lines.append("近似名称的记录不计入评分")
        for idx in c[key]:
            r = win.model.data["reviews"][idx]
            lines.extend(
                [
                    "",
                    f"{r['name']}  ·  {r['sheet']} 第 {r['row']} 行  ·  {r['rating'] or '未评分'}",
                ]
            )
            lines.extend(v["text"] + "  (" + v["cell"] + ")" for v in r["comments"])
    lines.extend(
        [
            "",
            "课程详情    "
            + c.get("detailStatus", "内置快照")
            + "   "
            + stamp(c.get("detailCapturedAt") or meta["capturedAt"]),
            c["detailText"] or "暂无课程详情",
        ]
    )
    text = QTextEdit()
    text.setReadOnly(True)
    text.setPlainText("\n".join(lines))
    l.addWidget(text, 1)
    l.addWidget(row(None, button("关闭", d.accept)))
    d.exec()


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
            detail(win, found[t.currentRow()])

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

    l.addWidget(row(count, None, view))
    for b in [kind, mod, status]:
        b.currentIndexChanged.connect(refresh)
    q.textChanged.connect(refresh)
    t.cellDoubleClicked.connect(lambda *_: open_selected())
    refresh()
    return w


def curriculum(win):
    w, l = box(gap=14, pad=(0, 6, 0, 12), kind="paper")
    l.addWidget(program(win))
    r = win.s["curriculum"]

    def reset():
        if (
            QMessageBox.question(
                win, "恢复预设", "恢复能源互联网工程预设？当前自定义要求将被替换。"
            )
            == QMessageBox.Yes
        ):
            win.s["curriculum"] = None
            win.save()
            win.go(5)

    def image():
        d, layout = dialog(win, "能源互联网工程限选要求", 850, 625)
        img = QLabel()
        pix = QPixmap(str(PUBLIC / "资料/基础通识类课程限选要求.jpg"))
        img.setPixmap(pix.scaledToWidth(750, Qt.SmoothTransformation))
        layout.addWidget(scroll(img))
        d.exec()

    l.addWidget(
        row(
            button("恢复专业预设", reset) if r else button("查看要求原图", image),
            button("编辑要求" if r else "自定义培养方案", lambda: forms.editor(win)),
            None,
        )
    )
    l.addWidget(box(kind="line")[0])
    l.addWidget(label("当前要求", 18, bold=True))
    if r:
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
        l.addWidget(
            muted("每模块最多两门。核心课类别不重复计分，2024 级起另核对创新创业学分。")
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


def audit(win):
    w, l = box(gap=15, pad=(0, 6, 0, 12), kind="paper")
    a = win.model.engine("audit", win.model.planning)
    l.addWidget(
        row(
            (label(win.model.program, 18, bold=True, wrap=True), 1),
            button("查看要求", lambda: win.go(5)),
        )
    )
    for item in a["items"]:
        x, y = item["current"], item["target"]
        p = QProgressBar()
        p.setTextVisible(False)
        p.setValue(min(100, int(x * 100 / y)))
        l.addWidget(
            row(
                (label(item["label"], wrap=True), 3),
                (p, 3),
                (label(f"{x} / {y} {item['unit']}", 14, ACCENT, True), 2),
            )
        )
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
        muted(
            "评价来自《西交选修课民间推荐表》。历史经验与余量只作参考，最终要求以学院和教务系统为准。"
        )
    )
    l.addStretch()
    return scroll(w)
