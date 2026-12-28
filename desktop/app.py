"""Windows desktop entry point. Run with python -m desktop.app."""

import os
import queue
import re
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QLockFile, QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from desktop import pages
from desktop.account import Account
from desktop.guide import Guide
from desktop.jwxt import Session
from desktop.model import MAX_TARGET, ROOT, Model
from desktop.personal import scope_badge
from desktop.reviews import fetch_community_reviews
from desktop.schedule import schedule
from desktop.tour import TourOverlay
from desktop.ui import (
    ACCENT,
    INK,
    MUTE,
    STYLE,
    box,
    button,
    icon,
    label,
    number,
    row,
    svg,
)
from desktop.updater import (
    cleanup_stale_updates,
    fetch_latest_release,
    is_newer,
    normalize_version,
    open_update_dialog,
    show_check_error_dialog,
    show_up_to_date_dialog,
)

STEPS = ["安排时段", "修读记录", "选课偏好", "志愿方案"]
TOOLS = ["课程库", "培养方案", "学分进度", "评价与反馈"]
TITLES = [
    "标记没空的时段",
    "核对修读记录",
    "设置选课偏好",
    "比较志愿方案",
    "全部课程",
    "培养方案",
    "学分进度",
    "评价与反馈",
]
HINTS = [
    "点击或拖选课表格子，再点一次取消。留白的时段都可以排课。",
    "已修课计入毕业学分，在修课占用本学期的时间和名额。没有记录可直接继续。",
    "选择本学期总门数，确认培养方案和筛选条件，再生成志愿。",
    "编号表示课程推荐顺序。选一套导出后，在学校系统核对各门课的教学班志愿。",
]
TIPS = [
    "可在左下角登录并同步课表，也可以手动拖选忙时。",
    "确认入学年份。往年课程可手动录入，本学期已选的课请按教学班添加。",
    "每学期最多 3 门通识（1 门核心 + 2 门选修）。已选上 2 门时，可将目标设为 3 门继续排课。",
    "切换推荐方向查看不同组合，点开课程看详细评价，不喜欢的课可直接排除重排。",
]


class AccountCard(QPushButton):
    def __init__(self, on_click):
        super().__init__()
        self.setObjectName("account")
        self.setAutoDefault(False)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(54)
        self.clicked.connect(lambda: on_click())
        outer = QHBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(9)
        self.avatar = label("")
        self.avatar.setFixedSize(20, 20)
        self.avatar.setAttribute(Qt.WA_TransparentForMouseEvents)
        outer.addWidget(self.avatar)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(2)
        self.title = label("", 13, INK, True)
        self.meta = label("", 11, MUTE)
        for widget in (self.title, self.meta):
            widget.setAttribute(Qt.WA_TransparentForMouseEvents)
            text.addWidget(widget)
        outer.addLayout(text, 1)

    def update_info(self, title, meta, *, active=False, tooltip=""):
        self.title.setText(title)
        self.meta.setText(meta)
        self.avatar.setPixmap(icon("user", ACCENT if active else INK).pixmap(20, 20))
        self.setAccessibleName(f"{title}，{meta}")
        self.setToolTip(tooltip)
        flag = "true" if active else "false"
        if self.property("active") != flag:
            self.setProperty("active", flag)
            self.style().unpolish(self)
            self.style().polish(self)


class Window(QMainWindow):
    def __init__(self, model):
        super().__init__()
        self.model = model
        self.session = Session(model.auth)
        self.s = model.state
        self.page = -1
        self.result = None
        self.selected_plan = 0
        self.pending = None
        self.failed = False
        self.setWindowTitle("西交通识选课规划")
        self.setMinimumSize(960, 680)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1190, area.width() - 30), min(810, area.height() - 55))
        main, layout = box(False, 0)
        main.setObjectName("main")
        self.setCentralWidget(main)
        rail, l = box(gap=5, pad=(18, 26, 18, 22), kind="rail")
        rail.setFixedWidth(216)
        layout.addWidget(rail)
        logo = label("")
        logo.setPixmap(svg((ROOT / "desktop/logo.svg").read_text("utf8"), 42, 42))
        name, n = box(gap=3)
        n.addWidget(label("通识选课规划", 18, INK, True))
        n.addWidget(label("西安交通大学", 12, MUTE))
        l.addWidget(row(logo, name, None))
        l.addSpacing(18)
        self.nav = []
        for i, title in enumerate(STEPS + TOOLS):
            if i in (0, 4):
                if i:
                    l.addSpacing(10)
                    l.addWidget(box(kind="line")[0])
                    l.addSpacing(8)
                l.addWidget(
                    label("本学期规划" if not i else "常用工具", 13, MUTE, True)
                )
            b = button("   " + title, lambda i=i: self.go(i), "nav")
            b.setCheckable(True)
            b.setIconSize(QSize(22, 22))
            self.nav.append(b)
            l.addWidget(b)
        l.addStretch()
        l.addWidget(box(kind="rule")[0])
        l.addWidget(label("已修学分", 13, MUTE, True))
        self.credit = label("", 26, INK, True)
        self.meter = QProgressBar()
        self.meter.setTextVisible(False)
        l.addWidget(self.credit)
        l.addSpacing(3)
        l.addWidget(self.meter)
        l.addSpacing(14)
        self.account = AccountCard(self.open_account)
        l.addWidget(self.account)
        body, self.l = box(gap=14, pad=(30, 23, 30, 22))
        layout.addWidget(body, 1)
        self.index_label = label("", 34, ACCENT, True)
        self.heading = label("", 30, bold=True)
        self.sub = label("", 14, MUTE, wrap=True)
        self.scope = label("", 14, INK, True)
        self.manual = None
        self.update_button = button("", self.open_pending_update, "update")
        self.update_button.hide()
        self.help_button = button("使用指南", self.open_guide, "help", "guide")
        self.help_button.setIconSize(QSize(14, 14))
        self.help_button.setShortcut("F1")
        self.help_button.setToolTip("打开图文指南  F1")
        self.refresh_scope()
        self.l.addWidget(
            row(
                self.index_label,
                self.heading,
                None,
                self.scope,
                self.update_button,
                self.help_button,
                gap=14,
            )
        )
        self.l.addWidget(self.sub)
        self.guide, g = box(False, 10, (14, 5, 8, 5), "guide")
        self.badge = label("", 13, INK, True)
        self.tip = label("", 13, INK, wrap=True)
        g.addWidget(self.badge)
        g.addWidget(self.tip, 1)
        self.skip = button("跳过引导", self.stop_tutorial, "dismiss")
        g.addWidget(self.skip)
        self.l.addWidget(self.guide)
        self.content = None
        self.saved = label("", 13, MUTE)
        saved_icon = label("")
        saved_icon.setPixmap(icon("save", MUTE).pixmap(17, 17))
        self.back = button("上一步", lambda: self.go(self.page - 1))
        self.next = button("", self.advance, "primary")
        self.next.setLayoutDirection(Qt.RightToLeft)
        self.next.setIconSize(QSize(19, 19))
        self.l.addWidget(row(saved_icon, self.saved, None, self.back, self.next))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self._tour_checked = False
        self._update_checked = False
        self._update_busy = False
        self._update_queue = queue.Queue()
        self._update_timer = QTimer(self)
        self._update_timer.timeout.connect(self._poll_update)
        self._pending_update = None
        self._deferred_update = None
        self._update_callback = None
        self._reviews_checked = False
        self._reviews_busy = False
        self._reviews_queue = queue.Queue()
        self._reviews_timer = QTimer(self)
        self._reviews_timer.timeout.connect(self._poll_reviews)
        self._reviews_callback = None
        self.review_tab = 0
        self.review_prefill = None
        cleanup_stale_updates(self.model.folder / "updates")
        self.tour = TourOverlay(self, on_finish=self._finish_tour)
        self.go(self.s["step"])
        if self.model.warnings:
            QTimer.singleShot(0, lambda: self.warn("\n".join(self.model.warnings)))

    def open_account(self):
        Account(self).exec()
        self.refresh_account()

    def refresh_account(self):
        auth = self.model.auth
        hint = auth.hint()
        has_session = auth.has_session()
        online = self.session.online
        data = self.s["school"]
        a = self.model.academic
        short_time = data["updated"][5:] if data else ""
        title = hint or (
            "交大账号" if (online or has_session or data) else "登录交大账号"
        )
        if data and a.term_mismatch:
            meta = "旧学期课表 · 待刷新"
        elif data:
            meta = f"已同步 · {short_time}"
        elif online:
            meta = "已登录 · 点击同步"
        elif hint:
            meta = "已存账号 · 点击同步"
        elif has_session:
            meta = "已保登录态 · 点击同步"
        else:
            meta = "未登录 · 点击同步"
        tip = ["交大账号与同步（点击打开详情）"]
        if hint:
            tip.append(f"账号：{hint}（本机加密保存）")
        elif online or has_session:
            tip.append("登录态：已保留本机独立会话")
        else:
            tip.append("状态：尚未登录")
        if data:
            tip.append(
                f"上次同步：{data['updated']}  ·  {len(a.current)} 门课  ·  已修 {a.credits:g} 学分"
            )
        self.account.update_info(
            title,
            meta,
            active=bool(online or hint or has_session or data),
            tooltip="\n".join(tip),
        )

    def refresh_scope(self):
        scope = self.model.data["meta"]["scope"]
        self.scope.setText(scope_badge(scope))
        self.scope.setToolTip(scope)
        self.refresh_account()

    def warn(self, msg):
        QMessageBox.warning(self, "通识选课规划", str(msg))

    def progress(self):
        audit = self.model.engine("audit", self.model.planning)
        total = (self.s["curriculum"] or {"total": 12})["total"]
        got = audit["core"] + audit["elective"]
        self.credit.setText(f"{got}" + (f"  /  {total}" if total else ""))
        self.meter.setVisible(bool(total))
        self.meter.setValue(min(100, round(100 * got / (total or 1))))
        self.refresh_account()

    def save(self, changed=True):
        if changed:
            self.result = None
            self.selected_plan = 0
        self.progress()
        try:
            self.model.save()
            self.saved.setText("已保存到本机")
            self.failed = False
        except OSError:
            self.saved.setText("保存失败，请检查本机目录权限和空间")
            self.failed = True
        self.saved.setToolTip(str(self.model.profile))

    def stop_tutorial(self):
        self.set_tutorial(False)

    def _finish_tour(self):
        if self.s.get("tour", True):
            self.s["tour"] = False
            self.save(False)
        if self._deferred_update is not None:
            release = self._deferred_update
            self._deferred_update = None
            QTimer.singleShot(150, lambda r=release: self.prompt_update(r))

    def _maybe_start_tour(self):
        if self.s.get("tour") and not self.pending:
            self.tour.start(0)

    def start_tour(self, force=False):
        if self.pending:
            return
        if self.page != 0:
            self.go(0)
        if force or self.s.get("tour"):
            layout = self.centralWidget().layout()
            if layout is not None:
                layout.activate()
            self.tour.start(0)

    def clear_pending_update(self):
        self._pending_update = None
        self._deferred_update = None
        self.update_button.hide()

    def open_pending_update(self):
        if self._pending_update is not None:
            self.prompt_update(self._pending_update)

    def prompt_update(self, release, **dialog_kwargs):
        applied = open_update_dialog(self, release, **dialog_kwargs)
        if applied:
            # The update dialog already asked before starting the installer.
            self.failed = False
            if self.manual is not None:
                self.manual.close()
            self.close()
            app = QApplication.instance()
            if app is not None:
                app.quit()
        return applied

    def _auto_check_update(self):
        if not self.isVisible() or self.testAttribute(Qt.WA_DontShowOnScreen):
            return
        self.check_updates(manual=False)

    def _auto_sync_reviews(self):
        if not self.isVisible() or self.testAttribute(Qt.WA_DontShowOnScreen):
            return
        self.sync_community_reviews(manual=False)

    def sync_community_reviews(self, *, manual=False, fetcher=None, on_done=None):
        if self._reviews_busy:
            if on_done:
                on_done(False, "正在同步云端评价…")
            return
        self._reviews_busy = True
        self._reviews_callback = on_done
        fetch = fetcher or fetch_community_reviews

        def task():
            try:
                payload = fetch()
                self._reviews_queue.put(("ok", payload, manual))
            except Exception as exc:  # noqa: BLE001
                self._reviews_queue.put(("error", str(exc), manual))

        threading.Thread(target=task, daemon=True).start()
        self._reviews_timer.start(80)

    def _poll_reviews(self):
        if self._reviews_queue.empty():
            return
        self._reviews_timer.stop()
        self._reviews_busy = False
        callback = self._reviews_callback
        self._reviews_callback = None
        kind, payload, manual = self._reviews_queue.get()
        if kind == "error":
            if callback:
                callback(False, payload)
            elif manual:
                self.warn(payload)
            return
        previous = self.model.review_revision
        try:
            added, total = self.model.apply_remote_reviews(payload)
        except Exception as exc:  # noqa: BLE001
            if callback:
                callback(False, str(exc))
            elif manual:
                self.warn(exc)
            return
        changed = self.model.review_revision != previous
        if changed:
            self.result = None
        msg = f"社区评价已同步，共 {total} 条"
        if changed:
            msg += f"（新增 {added} 条）" if added else "（内容有更新）"
        if callback:
            callback(True, msg)
        if self.page == 7:
            self.content.refresh_reviews(changed)
        elif changed and self.page in (3, 4) and not self.pending:
            self.go(self.page)

    def open_review_form(self, prefill=None):
        self.review_tab = 1
        self.review_prefill = dict(prefill) if prefill else None
        self.go(7)

    def check_updates(self, *, manual=False, fetcher=None, parent=None, on_done=None):
        if self._update_busy:
            if on_done:
                on_done()
            return
        self._update_busy = True
        self._update_callback = on_done
        fetch = fetcher or fetch_latest_release

        def task():
            try:
                release = fetch()
                self._update_queue.put(("ok", release, manual, parent))
            except Exception as exc:  # noqa: BLE001 - surface cleanly on manual check
                self._update_queue.put(("error", str(exc), manual, parent))

        threading.Thread(target=task, daemon=True).start()
        self._update_timer.start(80)

    def _poll_update(self):
        if self._update_queue.empty():
            return
        self._update_timer.stop()
        self._update_busy = False
        callback = self._update_callback
        self._update_callback = None
        kind, payload, manual, parent = self._update_queue.get()
        if callback:
            callback()
        if kind == "error":
            if manual:
                show_check_error_dialog(parent or self, payload)
            return
        release = payload
        if not is_newer(release.tag):
            self.clear_pending_update()
            if manual:
                show_up_to_date_dialog(parent or self, release)
            return
        skipped = normalize_version(self.s.get("skippedVersion", ""))
        if not manual and skipped and skipped == normalize_version(release.version):
            return
        self._pending_update = release
        self.update_button.setText(f"更新 v{release.version}")
        self.update_button.setToolTip(f"发现新版本 v{release.version}，点击查看更新")
        self.update_button.show()
        if not manual and self.tour.active:
            self._deferred_update = release
            return
        self.prompt_update(release)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._tour_checked:
            self._tour_checked = True
            if self.s.get("tour"):
                QTimer.singleShot(0, self._maybe_start_tour)
        if not self._update_checked:
            self._update_checked = True
            if not self.testAttribute(Qt.WA_DontShowOnScreen):
                QTimer.singleShot(1500, self._auto_check_update)
        if not self._reviews_checked:
            self._reviews_checked = True
            if not self.testAttribute(Qt.WA_DontShowOnScreen):
                QTimer.singleShot(1900, self._auto_sync_reviews)

    def open_guide(self):
        if self.manual is None:
            self.manual = Guide(self)
        else:
            self.manual.show_topic(self.page)
        self.manual.show()
        self.manual.raise_()
        self.manual.activateWindow()

    def set_tutorial(self, enabled):
        self.s["tutorial"] = enabled
        if self.manual is not None:
            self.manual.tutorial.setChecked(enabled)
        self.guide.setVisible(enabled and self.page < 4)
        self.save(False)

    def advance(self):
        if self.page >= 4:
            self.go(self.s["step"])
        elif self.page < 3:
            self.go(self.page + 1)
        elif self.result and self.result["plans"]:
            pages.export(self)
        elif (
            self.result
            and self.result.get("reason") == "target_reached"
            and len(self.model.planning["retained"]) < MAX_TARGET
        ):
            self.go(2)
        else:
            self.go(0)

    def go(self, i):
        if self.pending:
            self.nav[i].setChecked(i == self.page)
            return
        if self.tour.active:
            self.tour.abort()
        self.page = i
        if i < 4:
            self.s["step"] = i
        for j, b in enumerate(self.nav):
            b.setChecked(i == j)
            b.setIcon(
                number(j + 1, i == j, j < self.s["step"])
                if j < 4
                else icon(
                    ["search", "book", "chart", "review"][j - 4],
                    "white" if i == j else INK,
                )
            )
        self.index_label.setVisible(i < 4)
        self.index_label.setText(f"{i + 1:02}")
        self.heading.setText(TITLES[i])
        self.sub.setText(
            HINTS[i]
            if i < 4
            else [
                "查询教学班、余量和民间评价。双击任意一行查看明细与排除原因。",
                "默认使用全校通用通识方案，也可切换专业模板或按学院文件自定义。",
                "仅统计已经修完的课程。在修课与推荐志愿不计入当前学分。",
                "查看全部课程评分与评价来源表，或在页内提交通识课评价并从 GitHub 自动同步。",
            ][i - 4]
        )
        self.guide.setVisible(i < 4 and self.s["tutorial"])
        if i < 4:
            self.badge.setText(f"新手引导  {i + 1}/4")
            self.tip.setText(TIPS[i])
            self.skip.setText("完成引导" if i == 3 else "跳过引导")
        self.back.setVisible(0 < i < 4)
        self.next.setText(
            [
                "下一步  ·  修读记录",
                "下一步  ·  选课偏好",
                "生成志愿方案",
                "导出当前方案",
            ][i]
            + "  "
            if i < 4
            else "返回" + STEPS[self.s["step"]] + "  "
        )
        self.next.setIcon(icon("save" if i == 3 else "next", "white"))
        if self.content:
            self.l.removeWidget(self.content)
            self.content.hide()
            self.content.deleteLater()
        self.save(False)
        self.content = [
            schedule,
            pages.records,
            pages.preferences,
            pages.plans,
            pages.catalog,
            pages.curriculum,
            pages.audit,
            pages.reviews_page,
        ][i](self)
        self.l.insertWidget(3, self.content, 1)

    def run(self, work, done):
        self.pending = (queue.Queue(), done)
        out = self.pending[0]
        self.centralWidget().setEnabled(False)

        def task():
            try:
                out.put((True, work()))
            except Exception as exc:  # noqa: BLE001 - surface errors at the GUI boundary
                out.put((False, str(exc)))

        threading.Thread(target=task, daemon=True).start()
        self.timer.start(60)

    def poll(self):
        out, done = self.pending
        if out.empty():
            return
        self.timer.stop()
        self.pending = None
        self.centralWidget().setEnabled(True)
        ok, value = out.get()
        if ok:
            done(value)
        else:
            self.warn(value)
            self.go(2 if self.page == 3 else self.page)

    def closeEvent(self, event):
        if (
            self.failed
            and QMessageBox.question(self, "尚未保存", "个人记录保存失败，仍然关闭？")
            != QMessageBox.Yes
        ):
            event.ignore()
            return
        self._update_timer.stop()
        self._reviews_timer.stop()
        self.session.close()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setWindowIcon(QIcon(str(ROOT / "desktop/logo.svg")))
    path = Path(os.getenv("LOCALAPPDATA", Path.home())) / "XJTUCoursePlanner"
    try:
        path.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(path / "app.lock"))
        if not lock.tryLock(0):
            QMessageBox.information(
                None,
                "通识选课规划",
                "无法锁定个人记录，请检查应用是否已打开或目录是否可写。",
            )
            return
        win = Window(Model(path))
    except Exception as exc:  # noqa: BLE001 - surface errors at the GUI boundary
        QMessageBox.critical(None, "启动失败", str(exc))
        return
    win.show()
    if getattr(sys, "frozen", False) and len(sys.argv) == 2:
        match = re.fullmatch(r"--update-ready=([a-f0-9]{32})", sys.argv[1])
        if match:
            ready = path / "updates" / ("ready-" + match[1])

            def confirm_startup():
                if win.isVisible() and not win.failed:
                    try:
                        ready.touch(exist_ok=False)
                    except OSError:
                        win.warn(
                            "无法确认更新成功，原程序备份将保留。请检查本机存储空间及权限。"
                        )

            QTimer.singleShot(250, confirm_startup)
    app.exec()


if __name__ == "__main__":
    main()
