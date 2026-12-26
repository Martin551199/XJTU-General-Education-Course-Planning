from copy import deepcopy

from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QLineEdit,
    QMessageBox,
    QSpinBox,
)

from .model import TYPES
from .ui import ACCENT, MUTE, box, button, combo, dialog, label, muted, row, scroll


def spin(value, maximum=120, integer=False):
    b = QSpinBox() if integer else QDoubleSpinBox()
    b.setRange(0, maximum)
    if not integer:
        b.setDecimals(1)
        b.setSingleStep(0.5)
    b.setValue(value)
    return b


def manual(win, prefill=None):
    prefill = prefill or {}
    d, l = dialog(win, "手动录入已修课程", 520, 430)
    form = QFormLayout()
    l.addLayout(form)
    name = QLineEdit(str(prefill.get("name", "")))
    name.setMaxLength(100)
    code = QLineEdit(str(prefill.get("code", "")).upper())
    code.setMaxLength(40)
    credits = spin(float(prefill.get("credits") or 2), 10)
    credits.setMinimum(0.5)
    kind = combo(TYPES.values())
    prefill_type = prefill.get("type")
    kind.setCurrentIndex(
        list(TYPES).index(prefill_type) if prefill_type in TYPES else 1
    )
    module = combo(win.model.modules)
    if prefill.get("module") in win.model.modules:
        module.setCurrentText(prefill["module"])
    econ = QCheckBox("已确认属于指定学院的经管类核心课")
    econ.setChecked("经管类" in (prefill.get("coreGroups") or ()))
    innovation = QCheckBox("已获学院认定为创新创业课程")
    innovation.setChecked(bool(prefill.get("entrepreneurship")))
    for title, item in [
        ("课程名", name),
        ("课程号（选填）", code),
        ("学分", credits),
        ("类别", kind),
        ("模块", module),
    ]:
        form.addRow(title, item)

    def enable():
        econ.setVisible(kind.currentIndex() == 0)
        module.setEnabled(kind.currentIndex() != 2)

    kind.currentIndexChanged.connect(enable)
    enable()
    l.addWidget(econ)
    l.addWidget(innovation)
    l.addWidget(muted("艺术类、创新类核心课按模块识别。外部创新创业课不计入通识学分。"))

    def submit():
        t = list(TYPES)[kind.currentIndex()]
        m = module.currentIndex()
        title = name.text().strip()
        if not title or (t == "external" and not innovation.isChecked()):
            QMessageBox.warning(
                d, "还需确认", "请填写课程名。外部创新创业课还需确认学院认定。"
            )
            return
        groups = []
        if t == "core":
            if econ.isChecked():
                groups.append("经管类")
            if m == 2:
                groups.append("艺术类")
            if m in (0, 4):
                groups.append("创新类")
        try:
            win.model.add(
                {
                    "name": title,
                    "code": code.text().strip().upper(),
                    "credits": credits.value(),
                    "type": t,
                    "module": module.currentText() if t != "external" else "",
                    "coreGroups": groups,
                    "entrepreneurship": innovation.isChecked()
                    or (m == 4 and ("创新" in title or "创业" in title)),
                }
            )
        except ValueError as e:
            QMessageBox.warning(d, "无法添加", str(e))
            return
        d.accept()
        win.save()
        win.go(1)

    l.addWidget(
        row(None, button("取消", d.reject), button("添加已修课", submit, "primary"))
    )
    d.exec()


def preset_picker(win):
    d, l = dialog(win, "选择培养方案模板", 680, 480)
    l.addWidget(
        muted(
            "默认使用全校通用通识方案；如果学院有额外专业指定必修课，可选用对应专业模板或点「自定义培养方案」自行配置。"
        )
    )
    presets = win.model.presets()
    current_name = win.model.program
    current_is_default = win.s["curriculum"] is None
    container, body = box(gap=10)

    def apply_preset(preset):
        raw = preset.get("curriculum")
        if raw is None:
            win.s["curriculum"] = None
        else:
            win.s["curriculum"] = win.model.engine("validate", deepcopy(raw))
        d.accept()
        win.save()
        win.go(5)

    for preset in presets:
        is_active = (
            current_is_default
            if preset.get("isDefault")
            else (not current_is_default and current_name == preset["name"])
        )
        card, cl = box(gap=6, pad=14, kind="quiet")
        badge = (
            label("当前使用", 12, ACCENT, True)
            if is_active
            else label(
                "默认模板" if preset.get("isDefault") else "可选专业模板",
                12,
                MUTE,
                True,
            )
        )
        act = button(
            "当前已选中" if is_active else "应用此模板",
            lambda p=preset: apply_preset(p),
            "primary" if not is_active and preset.get("isDefault") else "",
        )
        act.setEnabled(not is_active)
        cl.addWidget(row((label(preset["name"], 16, bold=True), 1), badge, act))
        cl.addWidget(muted(preset.get("summary", "")))
        body.addWidget(card)

    body.addWidget(
        muted(
            "提示：后续可在模板配置中继续扩充其他专业模板，也可随时在当前方案基础上自定义修改。"
        )
    )
    body.addStretch()
    l.addWidget(scroll(container), 1)
    l.addWidget(
        row(
            button("自定义培养方案", lambda: (d.accept(), editor(win)), "link"),
            None,
            button("关闭", d.reject),
        )
    )
    d.exec()


def editor(win):
    d, l = dialog(win, "自定义培养方案", 825, 650)
    r = win.s["curriculum"] or win.model.engine("blank")
    w, f = box(gap=13, pad=16, kind="paper")
    l.addWidget(scroll(w), 1)
    name = QLineEdit(r["name"])
    f.addWidget(row(label("方案名称"), (name, 1)))
    base_general = QCheckBox(
        "继承全校通用通识规则（自动包含经管/艺术/创新三类核心、文化传承与经典导读各 1 门及 2024 级创新创业 2 学分）"
    )
    base_general.setChecked(r.get("base") == "general")
    f.addWidget(base_general)
    fields = {}
    for group in [
        [("total", "总学分"), ("core", "核心学分"), ("elective", "选修学分")],
        [("minModules", "至少覆盖模块数"), ("maxPerModule", "每模块最多门数")],
    ]:
        widgets = []
        for k, text in group:
            integer = k in ("minModules", "maxPerModule")
            fields[k] = spin(
                r[k], {"minModules": 6, "maxPerModule": 30}.get(k, 120), integer
            )
            widgets.extend([label(text), (fields[k], 1)])
        f.addWidget(row(*widgets))
    f.addWidget(
        muted(
            "填 0 表示该项不限。类别按下方顺序匹配，多个条件用逗号分隔，满足任一个即可。"
        )
    )
    overlap = combo(["仅计入首个匹配类别", "允许跨类别兼算"])
    overlap.setCurrentIndex(int(r["overlap"] == "independent"))
    f.addWidget(row(label("类别学分", 16, bold=True), None, overlap))
    f.addWidget(
        muted(
            "模块可填  "
            + "、".join(win.model.modules)
            + "\n标签可填  经管类、艺术类、创新类"
        )
    )
    cats, reqs = [], []
    scopes, kinds = ["all", "core", "elective"], ["module", "group", "course"]

    def remove(rows, entry, widget):
        rows.remove(entry)
        widget.hide()
        widget.deleteLater()

    def add_cat(c=None):
        c = c or {
            "name": "",
            "target": 2,
            "scope": "all",
            "kind": "module",
            "values": [],
        }
        title = QLineEdit(c["name"])
        title.setPlaceholderText("类别名")
        target = spin(c["target"])
        scope = combo(["所有课", "核心课", "选修课"])
        scope.setCurrentIndex(scopes.index(c["scope"]))
        kind = combo(["模块", "标签", "课程号或名称"])
        kind.setCurrentIndex(kinds.index(c["kind"]))
        values = QLineEdit("，".join(c["values"]))
        values.setPlaceholderText("匹配条件")
        fields = [title, target, scope, kind, values]
        cats.append(fields)
        part = row(
            (title, 2),
            target,
            scope,
            kind,
            (values, 3),
            button("移除", lambda: remove(cats, fields, part), "remove"),
            gap=4,
        )
        catbox.addWidget(part)

    def add_req(v=None):
        code = QLineEdit((v or {}).get("code", ""))
        title = QLineEdit((v or {}).get("name", ""))
        code.setPlaceholderText("课程号（优先匹配）")
        title.setPlaceholderText("课程名（无编号时匹配）")
        fields = [code, title]
        reqs.append(fields)
        part = row(
            (code, 1),
            (title, 1),
            button("移除", lambda: remove(reqs, fields, part), "remove"),
        )
        reqbox.addWidget(part)

    cw, catbox = box()
    f.addWidget(cw)
    f.addWidget(button("＋ 添加类别", add_cat))
    f.addWidget(label("必修课程", 16, bold=True))
    rw, reqbox = box()
    f.addWidget(rw)
    f.addWidget(button("＋ 添加必修课", add_req))
    for c in r["categories"]:
        add_cat(c)
    for c in r["required"]:
        add_req(c)
    f.addStretch()

    def apply():
        draft = dict(
            version=1,
            name=name.text(),
            base="general" if base_general.isChecked() else "",
            overlap=["exclusive", "independent"][overlap.currentIndex()],
            **{k: v.value() for k, v in fields.items()},
        )
        draft["categories"] = [
            {
                "name": n.text(),
                "target": t.value(),
                "scope": scopes[s.currentIndex()],
                "kind": kinds[k.currentIndex()],
                "values": [
                    p.strip()
                    for p in v.text().replace("、", ",").replace("，", ",").split(",")
                    if p.strip()
                ],
            }
            for n, t, s, k, v in cats
        ]
        draft["required"] = [{"code": c.text(), "name": n.text()} for c, n in reqs]
        try:
            win.s["curriculum"] = win.model.engine("validate", draft)
        except ValueError as e:
            QMessageBox.warning(d, "请检查培养方案", str(e))
            return
        d.accept()
        win.save()
        win.go(5)

    l.addWidget(
        row(None, button("取消", d.reject), button("应用培养方案", apply, "primary"))
    )
    d.exec()
