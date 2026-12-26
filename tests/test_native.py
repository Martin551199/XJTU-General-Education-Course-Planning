"""Integration tests exercise the same Qt widgets and bundled rules as the exe."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QTableWidget

from desktop.app import Window
from desktop.model import Model, merge
from desktop.ui import STYLE


class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(STYLE)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.m = Model(self.tmp.name)
        self.win = Window(self.m)
        self.win.setAttribute(Qt.WA_DontShowOnScreen)
        self.win.resize(960, 680)
        self.win.show()
        self.app.processEvents()
        self.addCleanup(self.win.close)

    def click(self, text, root=None):
        target = next(
            b
            for b in (root or self.win.content).findChildren(QPushButton)
            if text == b.text().strip()
        )
        QTest.mouseClick(target, Qt.LeftButton)
        self.app.processEvents()

    def test_weeks_drag_and_undo(self):
        self.click("前 8 周")
        g = self.win.grid
        a, b = [g.cell(1, n).center().toPoint() for n in (1, 4)]
        QTest.mousePress(g, Qt.LeftButton, pos=a)
        QTest.mouseMove(g, b)
        QTest.mouseRelease(g, Qt.LeftButton, pos=b)
        self.assertEqual(32, len(self.m.state["busy"]))
        self.click("后 8 周")
        QTest.mouseClick(g, Qt.LeftButton, pos=a)
        self.assertEqual(40, len(self.m.state["busy"]))
        self.click("清空所选周")
        self.assertEqual(32, len(self.m.state["busy"]))
        self.click("撤销")
        self.assertEqual(40, len(Model(self.tmp.name).state["busy"]))
        self.click("自选周次")
        self.click("9")
        self.assertEqual(7, len(g.weeks))

    def test_navigation_and_tutorial(self):
        self.assertTrue(self.win.guide.isVisible())
        self.win.skip.click()
        self.win.next.click()
        self.assertEqual(1, self.win.page)
        self.win.nav[5].click()
        self.win.next.click()
        self.assertEqual(1, self.win.page)
        restored = Model(self.tmp.name).state
        self.assertFalse(restored["tutorial"])
        self.assertEqual(restored["step"], 1)
        from desktop.guide import TOPICS, Guide

        self.win.manual = Guide(self.win)
        self.win.manual.setAttribute(Qt.WA_DontShowOnScreen)
        self.win.help_button.click()
        guide = self.win.manual
        self.assertTrue(guide.isVisible())
        self.assertFalse(guide.isModal())
        self.assertEqual(guide.index, 1)
        self.assertFalse(self.win.guide.isVisible())
        for i, link in enumerate(guide.links):
            link.click()
            self.app.processEvents()
            self.assertEqual(guide.index, i)
            self.assertEqual(guide.title.text(), TOPICS[i][1])
            self.assertFalse(guide.image.isNull())
            self.assertEqual(self.win.page, 1)
        self.assertEqual(Model(self.tmp.name).state, restored)
        guide.prev.click()
        self.assertEqual(guide.index, len(TOPICS) - 2)
        guide.next.click()
        self.assertEqual(guide.index, len(TOPICS) - 1)
        guide.tutorial.click()
        self.assertTrue(self.win.guide.isVisible())
        guide.close()
        self.assertFalse(guide.isVisible())
        self.assertEqual(self.win.page, 1)
        self.assertTrue(Model(self.tmp.name).state["tutorial"])

    def test_program_label_does_not_change_default_requirements(self):
        def titles():
            return [w.text() for w in self.win.content.findChildren(QLabel)]

        original = self.m.engine("audit", self.m.state)
        for step in (1, 2):
            self.win.go(step)
            self.assertNotIn("能源互联网工程", titles())
            self.assertIsNone(self.m.state["curriculum"])
            self.assertEqual(self.m.engine("audit", self.m.state), original)
        self.click("更改培养方案")
        self.assertIn("能源互联网工程", titles())
        self.m.state["curriculum"] = self.m.engine("blank")
        self.m.state["curriculum"]["name"] = "自定义通识要求"
        self.win.go(1)
        self.assertIn("自定义通识要求", titles())

    def test_catalog_records(self):
        self.win.go(4)
        field = self.win.content.findChild(QLineEdit)
        t = self.win.content.findChild(QTableWidget)
        self.assertEqual(t.rowCount(), len(self.m.courses))
        self.assertEqual(t.rowCount(), 379)
        field.setText("CORE100101")
        self.assertEqual(t.rowCount(), 1)
        self.win.go(1)

        def confirm():
            d = self.app.activeModalWidget()
            d.findChild(QLineEdit).setText("CORE100101")
            self.click("确认添加", d)

        QTimer.singleShot(30, confirm)
        self.click("＋ 添加已修课")
        self.assertEqual(2, self.m.engine("audit", self.m.state)["core"])
        with self.assertRaises(ValueError):
            self.m.add(self.m.courses[0], True)
        self.click("移除")
        self.assertFalse(self.m.state["completed"])

    def test_invalid_and_conflicting_retained(self):
        self.m.add(self.m.courses[0], True)
        self.assertEqual(0, self.m.engine("audit", self.m.state)["core"])
        self.m.state["busy"] = ["1-1-9"]
        self.assertIn("忙时", self.m.engine("generate", self.m.state)["message"])
        self.m.state["busy"] = []
        self.m.state["target"] = 1
        self.assertFalse(self.m.engine("generate", self.m.state)["plans"])
        self.m.state["retained"] = ["CORE999999[99]"]
        self.assertIn("不在", self.m.engine("generate", self.m.state)["message"])

    def test_full_flow_and_export(self):
        for _ in range(3):
            self.win.next.click()
        limit = time.monotonic() + 30
        while self.win.pending and time.monotonic() < limit:
            QTest.qWait(50)
        self.assertEqual(4, len(self.win.result["plans"]))
        self.click("余量优先")
        self.assertEqual("steady", self.win.plan["mode"])
        path = Path(self.tmp.name) / "志愿.txt"
        with (
            patch(
                "desktop.pages.QFileDialog.getSaveFileName",
                return_value=(str(path), ""),
            ),
            patch("desktop.pages.QMessageBox.information"),
        ):
            self.win.next.click()
        content = path.read_text("utf-8-sig")
        self.assertIn("第2志愿", content)
        self.assertIn(self.win.plan["courses"][0]["id"], content)
        self.assertFalse(Model(self.tmp.name).state["tutorial"])
        self.win.back.click()
        self.click("1 门")
        self.assertEqual(1, self.m.state["target"])
        self.assertIsNone(self.win.result)

    def test_custom_program(self):
        self.win.go(5)

        def edit():
            d = self.app.activeModalWidget()
            d.findChild(QLineEdit).setText("自定义测试")
            self.click("＋ 添加必修课", d)
            next(
                v for v in d.findChildren(QLineEdit) if "优先" in v.placeholderText()
            ).setText("CORE100101")
            self.click("应用培养方案", d)

        QTimer.singleShot(30, edit)
        self.click("自定义培养方案")
        m = Model(self.tmp.name)
        self.assertEqual(m.program, "自定义测试")
        self.assertEqual(m.state["curriculum"]["required"][0]["code"], "CORE100101")

    def test_sync_guards(self):
        data = self.m.data
        meta = data["meta"]
        c = dict(data["courses"][0], ignoredField=True)
        payload = {
            "courses": [c],
            "format": "xjtu-general-sync",
            "source": "https://xkfw.xjtu.edu.cn",
            "version": 1,
            "complete": True,
            "scope": meta["scope"],
            "startedAt": meta["capturedAt"],
            "capturedAt": meta["capturedAt"],
            "pages": 1,
            "total": 1,
        }
        clean = merge(payload, data, data)["clean"]
        self.assertNotIn("ignoredField", clean["courses"][0])
        for scope, expected_scope in (
            (
                "2026—2027学年 第1学期 第01至16周（兴庆校区）",
                "2026-2027学年 第一学期 1-16周 兴庆校区",
            ),
            (
                "批次：2026-2027学年 第一学期 1~16周 校区：兴庆校区 切换",
                "2026-2027学年 第一学期 1-16周 兴庆校区",
            ),
            (
                "2026-2027学年 第二学期 1-16周兴庆校区",
                "2026-2027学年 第二学期 1-16周 兴庆校区",
            ),
            (
                "2027-2028学年 春季学期 1-16周 兴庆校区",
                "2027-2028学年 第二学期 1-16周 兴庆校区",
            ),
            (
                "2026-2027学年 第三学期 1-16周 兴庆校区",
                "2026-2027学年 第三学期 1-16周 兴庆校区",
            ),
        ):
            result = merge(dict(payload, scope=scope), data, data)
            self.assertEqual(result["clean"]["scope"], expected_scope)
        partial = dict(payload, scope="2026-2027学年 第二学期 第1-16周")
        partial_res = merge(partial, data, data, official=True)
        self.assertEqual(partial_res["missing"], ["校区"])
        self.assertEqual(
            partial_res["clean"]["scope"], "2026-2027学年 第二学期 1-16周 兴庆校区"
        )
        with self.assertRaises(ValueError):
            merge(partial, data, data)
        for scope in (
            "2026-2027学年 第一学期 1-18周 兴庆校区",
            "2026-2027学年 第二学期 1-18周 兴庆校区",
            "2026-2027学年 第二学期 1-16周 雁塔校区",
            "2026-2028学年 第一学期 1-16周 兴庆校区",
            "2026-2027学年 1-16周 兴庆校区",
            "2026-2027学年 第三学期 兴庆校区",
        ):
            with self.assertRaisesRegex(ValueError, "学校返回"):
                merge(dict(payload, scope=scope), data, data, official=True)
        next_term = merge(
            dict(
                payload,
                scope="2027-2028学年 第一学期 1-16周兴庆校区",
                startedAt="2026-12-26T09:36:00Z",
                capturedAt="2026-12-26T09:37:00Z",
            ),
            data,
            data,
            official=True,
        )
        with self.assertRaisesRegex(ValueError, "早于当前快照"):
            merge(payload, data, next_term["next"])
        self.m.cache.write_text(json.dumps(next_term["clean"]), encoding="utf8")
        reloaded = Model(self.tmp.name)
        self.assertEqual(len(reloaded.courses), 1)
        self.assertEqual(reloaded.term, "2027-2028-1")
        self.assertFalse(reloaded.warnings)
        win2 = Window(reloaded)
        win2.setAttribute(Qt.WA_DontShowOnScreen)
        self.addCleanup(win2.close)
        self.assertEqual(win2.scope.text(), "2027 秋    /    兴庆校区")
        for change in [
            {"scope": "其他校区"},
            {"total": 5},
            {"startedAt": "2025-01-01", "capturedAt": "2025-01-02"},
        ]:
            with self.assertRaises(ValueError):
                merge({**payload, **change}, data, data)

    def test_sync_dialog_updates_scope_and_resets(self):
        from PySide6.QtWidgets import QMessageBox

        from desktop.sync import manage

        c = dict(self.m.data["courses"][0])
        next_payload = {
            "courses": [c],
            "format": "xjtu-general-sync",
            "source": "https://xkfw.xjtu.edu.cn",
            "version": 1,
            "complete": True,
            "scope": "2027-2028学年 第一学期 1-16周兴庆校区",
            "startedAt": "2026-12-26T09:36:00Z",
            "capturedAt": "2026-12-26T09:37:00Z",
            "pages": 1,
            "total": 1,
        }
        prompts = []

        def fake_question(parent, title, text, *args):
            prompts.append((title, text))
            return QMessageBox.Yes

        def fake_school(win, apply):
            apply(lambda: next_payload, official=True)

        with (
            patch("desktop.sync.school", fake_school),
            patch("desktop.sync.QMessageBox.question", fake_question),
        ):
            manage(self.win, direct=True)
            limit = time.monotonic() + 10
            while self.win.pending and time.monotonic() < limit:
                QTest.qWait(30)
        self.assertEqual(self.m.term, "2027-2028-1")
        self.assertEqual(self.win.scope.text(), "2027 秋    /    兴庆校区")
        self.assertTrue(any("切换为" in text for _, text in prompts))

        def click_reset():
            d = self.app.activeModalWidget()
            self.click("恢复内置快照", d)

        with patch("desktop.sync.QMessageBox.question", fake_question):
            QTimer.singleShot(30, click_reset)
            manage(self.win)
        self.assertEqual(self.m.term, "2026-2027-2")
        self.assertEqual(self.win.scope.text(), "2027 春    /    兴庆校区")

    def test_past_term_completed_picker_and_cross_term_archive(self):
        from PySide6.QtWidgets import QMessageBox

        from desktop.sync import manage

        # Fall-only course CORE100109 is absent from Spring current classes,
        # but selectable in completed picker and excluded from retained picker.
        self.assertFalse(any(c["code"] == "CORE100109" for c in self.m.courses))
        fall_course = next(c for c in self.m.known_courses if c["code"] == "CORE100109")
        self.assertFalse(fall_course["inCurrent"])
        self.assertEqual(fall_course["lastTerm"], "2026-2027-1")
        self.win.go(1)

        seen_badge = []

        def pick_past():
            d = self.app.activeModalWidget()
            d.findChild(QLineEdit).setText("CORE100109")
            self.app.processEvents()
            tbl = d.findChild(QTableWidget)
            self.assertEqual(tbl.rowCount(), 1)
            seen_badge.append(tbl.item(0, 1).text())
            self.click("确认添加", d)

        QTimer.singleShot(30, pick_past)
        self.click("＋ 添加已修课")
        self.assertIn("2026 秋", seen_badge[0])
        audit = self.m.engine("audit", self.m.state)
        self.assertEqual(audit["core"], 2)
        self.assertEqual(audit["modules"]["科学探索与技术创新"], 1)
        self.assertEqual(audit["groups"]["创新类"], 2)
        self.assertFalse(audit["violations"])

        # Retained picker stays strictly current-term.
        retained_rows = []

        def check_retained():
            d = self.app.activeModalWidget()
            d.findChild(QLineEdit).setText("CORE100109")
            self.app.processEvents()
            retained_rows.append(d.findChild(QTableWidget).rowCount())
            self.click("取消", d)

        QTimer.singleShot(30, check_retained)
        self.click("＋ 添加在修课")
        self.assertEqual(retained_rows, [0])

        # Unlisted discontinued course jumps straight to prefilled manual entry.
        prefilled = []

        def jump_to_manual():
            d = self.app.activeModalWidget()
            d.findChild(QLineEdit).setText("CORE888888")
            self.app.processEvents()

            def finish_manual():
                md = self.app.activeModalWidget()
                edits = md.findChildren(QLineEdit)
                prefilled.append((edits[0].text(), edits[1].text()))
                edits[0].setText("绝版通识测试课")
                self.click("添加已修课", md)

            QTimer.singleShot(40, finish_manual)
            self.click("手动录入", d)

        QTimer.singleShot(30, jump_to_manual)
        self.click("＋ 添加已修课")
        self.assertEqual(prefilled, [("", "CORE888888")])
        self.assertTrue(
            any(c["code"] == "CORE888888" for c in self.m.state["completed"])
        )

        # Syncing to a newer term persists previous-term courses in course-archive.json.
        next_payload = {
            "courses": [dict(self.m.data["courses"][0])],
            "format": "xjtu-general-sync",
            "source": "https://xkfw.xjtu.edu.cn",
            "version": 1,
            "complete": True,
            "scope": "2027-2028学年 第一学期 1-16周兴庆校区",
            "startedAt": "2026-12-26T09:36:00Z",
            "capturedAt": "2026-12-26T09:37:00Z",
            "pages": 1,
            "total": 1,
        }
        with (
            patch(
                "desktop.sync.school",
                lambda win, apply: apply(lambda: next_payload, official=True),
            ),
            patch("desktop.sync.QMessageBox.question", return_value=QMessageBox.Yes),
        ):
            manage(self.win, direct=True)
            limit = time.monotonic() + 10
            while self.win.pending and time.monotonic() < limit:
                QTest.qWait(30)
        self.assertTrue(self.m.archive_path.is_file())
        reloaded = Model(self.tmp.name)
        self.assertEqual(reloaded.term, "2027-2028-1")
        spring_item = next(
            c for c in reloaded.known_courses if c["code"] == "CORE100204"
        )
        self.assertFalse(spring_item["inCurrent"])
        self.assertEqual(spring_item["lastTerm"], "2026-2027-2")

    def test_persistent_detail_cache(self):
        from desktop.sync import load_details, save_details

        initial = load_details(self.m)
        self.assertIn("CORE100101", initial)
        self.assertIn("GNED100116", initial)
        save_details(
            self.m,
            [
                {
                    "code": "CORE999001",
                    "department": "管理学院",
                    "exam": "论文",
                    "detailText": "测试详情",
                },
                {"code": "GNED999001", "department": "", "exam": "", "detailText": ""},
            ],
        )
        reloaded = load_details(Model(self.tmp.name))
        self.assertEqual(reloaded["CORE999001"]["department"], "管理学院")
        self.assertNotIn("GNED999001", reloaded)

    def test_corrupt_profile_backed_up(self):
        self.m.profile.write_text("broken", encoding="utf8")
        self.assertTrue(Model(self.tmp.name).warnings)
        self.assertEqual(
            next(self.m.folder.glob("profile-*.bak")).read_text(), "broken"
        )

    def test_first_open_spotlight_tour_flow_and_replay(self):
        from desktop.guide import Guide

        tour = self.win.tour
        self.assertTrue(tour.active)
        self.assertEqual(tour.index, 0)
        self.assertEqual(len(tour.steps), 6)
        self.assertFalse(tour.prev_btn.isVisible())
        self.assertTrue(tour.skip_btn.isVisible())
        self.assertEqual(tour.next_btn.text(), "下一步")

        for tutorial_on in (True, False):
            self.win.set_tutorial(tutorial_on)
            for width, height in ((960, 680), (1190, 810)):
                self.win.resize(width, height)
                self.app.processEvents()
                bounds = self.win.rect()
                for step_idx in range(len(tour.steps)):
                    tour.index = step_idx
                    tour._apply_step()
                    self.app.processEvents()
                    self.assertFalse(tour.spot_rect.isEmpty())
                    self.assertTrue(bounds.contains(tour.spot_rect))
                    self.assertTrue(bounds.contains(tour.card_rect))
                    self.assertFalse(tour.card_rect.intersects(tour.spot_rect))
                    self.assertIsNotNone(tour.arrow_side)
        self.win.set_tutorial(True)

        tour.start(0)
        self.app.processEvents()
        tour.next_btn.click()
        self.assertEqual(tour.index, 1)
        self.assertTrue(tour.prev_btn.isVisible())
        QTest.keyClick(tour, Qt.Key_Left)
        self.assertEqual(tour.index, 0)
        QTest.keyClick(tour, Qt.Key_Right)
        self.assertEqual(tour.index, 1)
        for _ in range(len(tour.steps) - 2):
            tour.next_btn.click()
        self.assertEqual(tour.index, len(tour.steps) - 1)
        self.assertFalse(tour.skip_btn.isVisible())
        self.assertEqual(tour.next_btn.text(), "开始规划")
        tour.next_btn.click()
        self.assertFalse(tour.active)
        self.assertFalse(Model(self.tmp.name).state["tour"])

        reopened = Window(Model(self.tmp.name))
        reopened.setAttribute(Qt.WA_DontShowOnScreen)
        reopened.show()
        self.app.processEvents()
        self.addCleanup(reopened.close)
        self.assertFalse(reopened.tour.active)

        reopened.go(4)
        reopened.manual = Guide(reopened)
        reopened.manual.setAttribute(Qt.WA_DontShowOnScreen)
        reopened.help_button.click()
        reopened.manual.replay_tour.click()
        self.app.processEvents()
        self.assertEqual(reopened.page, 0)
        self.assertTrue(reopened.tour.active)
        self.assertEqual(reopened.tour.index, 0)
        QTest.keyClick(reopened.tour, Qt.Key_Escape)
        self.assertFalse(reopened.tour.active)

    def test_tour_skip_and_legacy_profile_compat(self):
        self.assertTrue(self.win.tour.active)
        self.win.tour.skip_btn.click()
        self.assertFalse(self.win.tour.active)
        self.assertFalse(Model(self.tmp.name).state["tour"])

        legacy = json.loads(self.m.profile.read_text(encoding="utf8"))
        legacy.pop("tour", None)
        self.m.profile.write_text(json.dumps(legacy), encoding="utf8")
        reloaded = Model(self.tmp.name)
        self.assertFalse(reloaded.warnings)
        self.assertTrue(reloaded.state["tour"])


class StartupTests(unittest.TestCase):
    def test_entry_point_writes_profile_and_releases_lock(self):
        import os
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            code = """
from desktop.app import main, QApplication, QTimer, QMessageBox
from unittest.mock import patch
original = QApplication.exec
def run(app):
    QTimer.singleShot(30,app.quit)
    return original()
with patch.object(QApplication,'exec',run), patch.object(QMessageBox,'critical',side_effect=RuntimeError('startup failed')):
    main()
"""
            env = {**os.environ, "LOCALAPPDATA": tmp, "QT_QPA_PLATFORM": "offscreen"}
            subprocess.run(
                [sys.executable, "-c", code], env=env, check=True, timeout=20
            )
            folder = Path(tmp) / "XJTUCoursePlanner"
            self.assertTrue((folder / "profile.json").is_file())
            self.assertFalse((folder / "app.lock").exists())
