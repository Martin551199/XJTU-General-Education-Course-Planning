"""Account dashboard and local snapshot controls."""

import queue

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from .design import apply_window_dwm
from .model import TYPES, stamp
from .personal import term_full_label, term_label
from .schedule import DAYS
from .sync import manage
from .ui import (
    ACCENT,
    MUTE,
    box,
    button,
    dialog,
    fill,
    label,
    muted,
    palette,
    row,
    table,
)


def weeks_text(values):
    spans = []
    for v in values:
        if spans and spans[-1][1] + 1 == v:
            spans[-1][1] = v
        else:
            spans.append([v, v])
    return "、".join(str(a) if a == b else f"{a}–{b}" for a, b in spans)


def details(c):
    result = []
    for s in c["sessions"]:
        extra = (
            f"  {s['detail']}"
            if s.get("detail")
            else ("  实验" if s.get("lab") else "")
        )
        result.append(
            f"{weeks_text(s['weeks'])} 周  周{DAYS[s['day'] - 1]} {s['start']}–{s['end']} 节  {s['location']}{extra}"
        )
    return "\n".join(result) or "时间待确认"


class Account(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win, self.session = win, win.session
        self.running = self.changed = False
        self.setWindowTitle("交大账号与同步")
        self.resize(min(900, win.width() - 28), min(655, win.height() - 35))
        apply_window_dwm(self, dark=palette().is_dark)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        self.time = label("", 13, MUTE)
        layout.addWidget(row(label("交大账号与同步", 24, bold=True), None, self.time))
        layout.addWidget(box(kind="rule")[0])
        self.login = button("登录交大账号并同步", self.refresh, "primary")
        self.creds = button("保存登录账号", self.manage_credentials)
        self.logout = button("退出登录", self.disconnect_school)
        self.clear = button("清除同步记录", self.reset, "remove")
        self.action = button("更新交大通识课列表", self.catalog, "add")
        layout.addWidget(row(self.login, self.creds, self.logout, None, self.action))
        self.status = muted("")
        panel, l = box(pad=(12, 10, 12, 10), kind="guide")
        l.addWidget(self.status)
        layout.addWidget(panel)
        self.group = QButtonGroup(self)
        tabs = []
        for i, text in enumerate(
            ("个人课表", "必修课", "已选通识", "曾选通识", "已修学分")
        ):
            b = button(text, kind="tab")
            b.setCheckable(True)
            self.group.addButton(b, i)
            tabs.append((b, 1))
        layout.addWidget(row(*tabs, gap=5))
        self.group.button(0).setChecked(True)
        self.group.idClicked.connect(self.display)
        self.summary = label("", 14, bold=True, wrap=True)
        layout.addWidget(self.summary)
        self.listing = table(["课程", "性质", "学期", "状态"])
        header = self.listing.horizontalHeader()
        for index, width in ((1, 136), (3, 153)):
            header.setSectionResizeMode(index, QHeaderView.Fixed)
            self.listing.setColumnWidth(index, width)
        header.sectionResized.connect(lambda *_: self.listing.resizeRowsToContents())
        layout.addWidget(self.listing, 1)
        self.instructions, steps = box(gap=14, pad=(18, 14, 18, 14), kind="quiet")
        steps.addStretch()
        for i, (title, hint) in enumerate(
            [
                (
                    "登录或保存交大账号",
                    "可点击「保存登录账号」本机加密记住 NetID 与密码，或直接登录；系统自动保留独立浏览器登录态，后续同步免反复输入。",
                ),
                (
                    "核对个人信息",
                    "自动同步完成后，切换上方标签查看课表、必修课、通识课和已修学分。",
                ),
                (
                    "返回规划",
                    "教务课表自动占用时段。选课前可单独更新通识课列表，查看最新余量。",
                ),
            ],
            1,
        ):
            copy, lines = box(gap=4)
            lines.addWidget(label(title, 15, bold=True))
            lines.addWidget(muted(hint))
            steps.addWidget(row(label(f"{i:02}", 22, ACCENT, True), (copy, 1), gap=22))
        steps.addStretch()
        layout.addWidget(self.instructions, 1)
        self.note = muted("")
        layout.addWidget(self.note)
        self.back = button("返回规划", self.reject)
        layout.addWidget(row(self.clear, None, self.back))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(160)
        self.render()

    def render(self, message=""):
        data = self.win.s["school"]
        a = self.win.model.academic
        auth = self.win.model.auth
        hint = auth.hint()
        has_session = auth.has_session()
        has_auto = bool(hint or has_session)
        online = self.session.online
        self.login.setText(
            "更新个人信息"
            if online or (data and has_auto)
            else (
                "登录并更新个人信息"
                if data
                else ("自动登录并同步" if has_auto else "登录交大账号并同步")
            )
        )
        self.creds.setText("管理已存账号" if hint else "保存登录账号")
        state_text = (
            "已登录"
            if online
            else (
                f"已存账号 {hint}"
                if hint
                else ("已保留登录态" if has_session else "未登录")
            )
        )
        self.time.setText(
            state_text
            + ("    /    上次同步  " + data["updated"] if data else "    /    尚未同步")
        )
        self.logout.setVisible(online)
        self.clear.setEnabled(bool(data))
        default_status = (
            f"当前保存的教务课表属于 {term_full_label(a.term)}，与课程库学期（{term_full_label(self.win.model.term)}）不一致。"
            f"旧学期课表不会参与本学期排课，请点击「{self.login.text()}」刷新。"
            if a.term_mismatch
            else (
                "已保留本机课表、学分与本地登录态。更新个人信息会替换教务记录，手动录入的内容会保留。"
                if data and has_auto
                else (
                    "已保留本机课表和学分。更新个人信息会替换教务记录，手动录入的内容会保留。"
                    if data
                    else (
                        "已保存本机登录态或加密账号，点击上方按钮将优先在后台自动登录并同步；若需验证码或二次验证会自动弹出学校窗口。"
                        if has_auto
                        else "在独立 Edge 窗口验证后自动读取课表与有效成绩，并保留登录态；也可点「保存登录账号」本机加密保存账密，后续自动登录。"
                    )
                )
            )
        )
        self.status.setText(message or default_status)
        self.display(self.group.checkedId())

    def display(self, index):
        m = self.win.model
        a = m.academic
        rows = [
            a.current,
            [c for c in a.current + a.history if "必修" in c["nature"]],
            [c for c in a.current if c["type"]],
            [c for c in a.history if c["type"]],
            a.earned,
        ][index]
        term_text = term_full_label(m.term)
        summary = [
            f"{term_text}    /    尚未同步当前学期课表（原记录为 {term_full_label(a.term)}）"
            if a.term_mismatch
            else f"{term_text}    /    {len(rows)} 门课，已排时段自动避开",
            f"课表与历史记录中标为必修的课程    /    {len(rows)} 条",
            f"{term_text}已选通识    /    需先同步当前学期课表"
            if a.term_mismatch
            else f"本学期已选通识    /    {len(rows)} 门",
            f"历年课表与成绩中的通识课    /    {len(rows)} 条",
            f"全校课程已修    /    {a.credits:g} 学分    ·    {len(rows)} 门有效通过课程",
        ][index]
        if not self.win.s["school"]:
            summary = "登录后可查看" + self.group.button(index).text()
        elif not rows and not (a.term_mismatch and index in (0, 2)):
            summary += "    ·    暂无对应记录"
        self.listing.setVisible(bool(self.win.s["school"]))
        self.instructions.setVisible(not self.win.s["school"])
        self.summary.setText(summary)
        current = index in (0, 2)
        self.listing.setHorizontalHeaderLabels(
            [
                "课程 / 课程号",
                "性质 / 学分",
                "上课时间与地点" if current else "学期",
                "教师" if index == 0 else ("教学班" if current else "修读状态"),
            ]
        )
        records = []
        for c in rows:
            nature = TYPES.get(c["type"], c["nature"] or "性质待核对")
            if "必修" in c["nature"] and c["type"]:
                nature += " · 必修"
            credits = f"{c['credits']:g} 学分" if c["credits"] else "—"
            records.append(
                (
                    c["name"] + "\n" + c["code"],
                    nature + "\n" + credits,
                    details(c) if current else c["term"] or "—",
                    c["teachers"]
                    if index == 0
                    else (c.get("id", "待核对") if current else c["status"]),
                )
            )
        fill(self.listing, records)
        self.listing.resizeRowsToContents()
        notes = [
            "仅规划第 1–16 周。课表未列出的课程或实践，请另行标记忙时。",
            "仅按教务返回的课程性质识别。未标注性质的课程仍会占用课表时段。",
            "教学班待核对时，请更新通识课列表或在修读记录中手动添加对应班次。",
            "曾选课不一定已通过。已退选且课表、成绩均未留下记录的课程无法恢复。",
            "按有效通过记录去重。左侧进度只计算通识学分，最终认定以学校审核为准。",
        ]
        self.note.setText(
            notes[index]
            + "    ·    通识课列表  "
            + term_label(m.term)
            + "  "
            + stamp(m.data["meta"]["capturedAt"])
        )

    def busy(self, value):
        self.running = value
        for b in (self.login, self.creds, self.logout, self.clear, self.action):
            b.setEnabled(not value)
        self.back.setText("取消同步" if value else "返回规划")

    def manage_credentials(self):
        auth = self.win.model.auth
        d, l = dialog(self, "本机登录账号与会话", 480, 325)
        hint = auth.hint()
        has_session = auth.has_session()
        l.addWidget(
            label(
                (f"已加密保存账号  {hint}" if hint else "尚未保存本地账号密码")
                + "    /    "
                + ("已保留本机登录态" if has_session else "尚未建立登录态"),
                13,
                MUTE,
                wrap=True,
            )
        )
        l.addWidget(label("NetID / 学号", 13, bold=True))
        user_edit = QLineEdit()
        user_edit.setPlaceholderText("输入交大 NetID、学号或手机号")
        l.addWidget(user_edit)
        l.addWidget(label("统一认证密码", 13, bold=True))
        pwd_edit = QLineEdit()
        pwd_edit.setEchoMode(QLineEdit.Password)
        pwd_edit.setPlaceholderText("仅通过 Windows 本机 DPAPI 加密保存，不显示明文")
        l.addWidget(pwd_edit)
        l.addWidget(
            muted(
                "账号密码与独立浏览器登录态仅保存在当前 Windows 用户目录，不写入个人档案、不随仓库或导出的方案上传。"
                "保存时会清除旧的独立浏览器登录态，下一次同步将重新登录。"
            )
        )

        def save_creds():
            try:
                if auth.clear_pending.exists():
                    raise OSError("上次清除尚未完成，请先重试清除。")
                if not user_edit.text().strip() or not pwd_edit.text():
                    raise ValueError("请输入完整的账号和密码。")
                if max(len(user_edit.text().strip()), len(pwd_edit.text())) > 200:
                    raise ValueError("账号或密码长度超出限制。")
                self.session.clear_auth(session_only=True)
                auth.save(user_edit.text(), pwd_edit.text())
            except (ValueError, OSError) as exc:
                if auth.clear_pending.exists():
                    clear_btn.setEnabled(True)
                    QMessageBox.warning(
                        d,
                        "清除未完成",
                        "请关闭独立 Edge 窗口后重试清除。新账号尚未保存。",
                    )
                    return
                QMessageBox.warning(d, "保存失败", str(exc))
                return
            d.accept()
            self.render(
                "已加密保存本机登录账号。后续同步个人信息和通识课列表将优先自动登录。"
            )

        def clear_creds():
            if (
                QMessageBox.question(
                    d,
                    "清除账号与登录态",
                    "将删除本机加密保存的账号密码并清空独立浏览器登录态（离线课表与手动记录不受影响）。继续？",
                )
                == QMessageBox.Yes
            ):
                try:
                    self.session.clear_auth()
                except OSError:
                    clear_btn.setEnabled(True)
                    QMessageBox.warning(
                        d,
                        "清除未完成",
                        "请关闭独立 Edge 窗口，检查目录权限后重试。清除完成前已暂停同步。",
                    )
                    return
                d.accept()
                self.render("已清除本机登录账号和浏览器登录态。")

        clear_btn = button("清除账号与登录态", clear_creds, "remove")
        clear_btn.setEnabled(
            bool(
                hint
                or has_session
                or auth.clear_pending.exists()
                or auth.path.exists()
                or auth.profile_dir.exists()
            )
        )
        l.addWidget(
            row(
                clear_btn,
                None,
                button("取消", d.reject),
                button("加密保存", save_creds, "primary"),
            )
        )
        d.exec()

    def refresh(self):
        self.busy(True)
        auth = self.win.model.auth
        self.status.setText(
            "正在使用本地登录态连接交大教务系统…"
            if self.session.online or auth.has_session() or auth.has_credentials()
            else "正在连接交大教务系统，请在学校窗口完成验证…"
        )
        try:
            self.session.refresh(self.win.s["cohort"], self.win.model.term)
        except OSError as exc:
            self.busy(False)
            self.render(str(exc))

    def poll(self):
        while True:
            try:
                kind, value = self.session.events.get_nowait()
            except queue.Empty:
                return
            if kind == "closed":
                if self.running or self.session.online:
                    self.session.close()
                    self.busy(False)
                    self.render("登录窗口已关闭，保留上次同步记录与本机登录态。")
            elif kind == "status":
                self.status.setText(value)
            elif kind == "error":
                self.session.close()
                self.busy(False)
                self.render(value)
            elif kind == "done":
                if self.session.thread is None or self.session.visible:
                    self.session.online = True
                self.busy(False)
                old = self.win.s["school"]
                if any(old.get(k) and not value[k] for k in ("current", "history")):
                    prompt = (
                        "学校返回的当前学期课表为空（可能尚未发布），历史记录与已修学分已读取。仍要应用本次同步记录吗？"
                        if old.get("term") != value.get("term")
                        and not value["current"]
                        and value["history"]
                        else "学校返回的课表或历史为空。仍要替换上次同步记录吗？"
                    )
                    if (
                        QMessageBox.question(self, "确认空记录", prompt)
                        != QMessageBox.Yes
                    ):
                        self.render("已保留上次记录。")
                        return
                self.apply_snapshot(value)
                return

    def apply_snapshot(self, data):
        try:
            self.win.model.set_school(data)
        except (OSError, ValueError, TypeError, KeyError):
            self.render("无法保存教务记录，原记录已保留。请检查目录权限及数据格式。")
            return
        self.changed = True
        self.win.result = None
        self.win.progress()
        a = self.win.model.academic
        warnings = a.warnings.copy()
        if self.win.model.planning["unresolved"]:
            warnings.insert(0, "部分通识课需核对教学班，请查看「已选通识」")
        self.render(
            (
                "个人信息已更新。"
                + (
                    "。".join(warnings[:2])
                    if warnings
                    else "回到规划即可查看课表与通识进度。保留 Edge 窗口可再次更新。"
                )
            )
            if data
            else "本机教务记录已清除。"
        )

    def disconnect_school(self):
        self.session.close()
        self.render(
            "已关闭独立登录窗口。本机登录态与同步记录已保留，如需换号请在「管理已存账号」中清除。"
        )

    def reset(self):
        if (
            QMessageBox.question(
                self,
                "清除教务记录",
                "清除本机同步的个人课表、历史和学分？手动记录、课程库与已保存登录账号将保留。",
            )
            == QMessageBox.Yes
        ):
            self.session.close()
            self.apply_snapshot({})

    def catalog(self):
        self.accept()
        manage(self.win, direct=True)

    def reject(self):
        if self.running:
            self.session.close()
            self.busy(False)
            self.render("已取消同步，原记录已保留。")
            return
        super().reject()

    def done(self, code):
        self.timer.stop()
        super().done(code)
        if self.changed:
            self.win.save()
            self.win.go(1 if self.win.page == 3 else self.win.page)
        self.deleteLater()
