"""Integration tests exercise the same Qt widgets and bundled rules as the exe."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
)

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
        self.assertEqual({9}, g.weeks)
        self.click("6")
        self.assertEqual({6}, g.weeks)
        self.click("10")
        self.assertEqual({10}, g.weeks)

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
        def texts():
            return [w.text() for w in self.win.content.findChildren(QLabel)] + [
                b.text() for b in self.win.content.findChildren(QPushButton)
            ]

        original = self.m.engine("audit", self.m.state)
        self.assertEqual(self.m.program, "全校通用通识方案")
        self.assertFalse(any("能源互联网" in i["label"] for i in original["items"]))
        for step in (1, 2, 5, 6, 7):
            self.win.go(step)
            for t in texts():
                self.assertNotIn("能源互联网", t)
        self.win.go(5)
        self.assertIn("全校通用通识方案", texts())

        # Optional major preset picker retains Energy Internet Engineering on demand.
        def choose_major():
            d = self.app.activeModalWidget()
            btns = [
                b
                for b in d.findChildren(QPushButton)
                if b.text().strip() == "应用此模板"
            ]
            self.assertEqual(len(btns), 1)
            btns[0].click()

        QTimer.singleShot(30, choose_major)
        self.click("切换专业模板")
        self.assertEqual(self.m.program, "能源互联网工程")
        self.assertTrue(
            any(
                "CORE100204" in i["label"]
                for i in self.m.engine("audit", self.m.state)["items"]
            )
        )

        # Restoring general scheme returns cleanly to default.
        from PySide6.QtWidgets import QMessageBox

        with patch("desktop.pages.QMessageBox.question", return_value=QMessageBox.Yes):
            self.click("恢复通用方案")
        self.assertIsNone(self.m.state["curriculum"])
        self.assertEqual(self.m.program, "全校通用通识方案")

        self.m.state["curriculum"] = self.m.engine("blank")
        self.m.state["curriculum"]["name"] = "自定义通识要求"
        self.win.go(1)
        self.assertIn("自定义通识要求", texts())

    def audit_sections(self):
        self.win.go(6)
        self.app.processEvents()
        self.assertEqual(self.win.content.horizontalScrollBar().maximum(), 0)
        return {
            panel.accessibleName(): {
                bar.accessibleName(): (
                    bar.parentWidget().findChildren(QLabel)[-1].text(),
                    bar.value(),
                )
                for bar in panel.findChildren(QProgressBar)
            }
            for panel in self.win.content.findChildren(QFrame, "quiet")
        }

    def test_audit_groups_credits_modules_and_entrepreneurship(self):
        self.m.add(self.m.by_id["CORE100101[01]"])
        self.m.add(self.m.by_id["GNED107510[01]"], retained=True)
        sections = self.audit_sections()
        self.assertEqual(list(sections), ["通识课类别", "课程板块", "创新创业"])
        credits = sections["通识课类别"]
        self.assertEqual(credits["通识总学分"], ("2 / 12 学分", 16))
        self.assertEqual(credits["核心课学分"], ("2 / 6 学分", 33))
        self.assertEqual(credits["选修课学分"], ("0 / 6 学分", 0))
        self.assertEqual(credits["创新类"], ("2 / 2 学分", 100))
        modules = sections["课程板块"]
        self.assertEqual(list(modules), ["覆盖板块", *self.m.modules])
        self.assertEqual(modules["覆盖板块"], ("1 / 3 个", 33))
        self.assertEqual(modules["科学探索与技术创新"], ("已修 1 门", 100))
        self.assertEqual(modules["全球视野与中国道路"], ("已修 0 门", 0))
        self.assertEqual(modules["文化传承与艺术审美"], ("0 / 1 门", 0))
        self.assertEqual(modules["经典导读与学术写作"], ("0 / 1 门", 0))
        self.assertEqual(sections["创新创业"]["创新创业课程"], ("0 / 2 学分", 0))

        self.m.add(self.m.by_id["GNED100609[01]"])
        sections = self.audit_sections()
        self.assertEqual(sections["创新创业"]["创新创业课程"], ("2 / 2 学分", 100))
        self.assertEqual(sections["课程板块"]["覆盖板块"], ("2 / 3 个", 66))

    def test_audit_keeps_major_and_custom_rules_without_adding_targets(self):
        self.m.state["cohort"] = 2023
        self.m.state["curriculum"] = self.m.presets()[1]["curriculum"]
        sections = self.audit_sections()
        self.assertIn("CORE100204 能源互联网", sections["通识课类别"])
        self.assertFalse(sections["创新创业"])

        rules = self.m.engine("blank")
        rules["categories"] = [
            {
                "name": "艺术学分",
                "kind": "module",
                "scope": "all",
                "values": [self.m.modules[2]],
                "target": 3,
            },
            {
                "name": "指定课程学分",
                "kind": "course",
                "scope": "all",
                "values": ["CORE100101"],
                "target": 2,
            },
        ]
        self.m.state["curriculum"] = self.m.engine("validate", rules)
        self.m.add(self.m.by_id["CORE100101[01]"])
        sections = self.audit_sections()
        self.assertEqual(sections["通识课类别"]["指定课程学分"], ("2 / 2 学分", 100))
        self.assertNotIn("创新类", sections["通识课类别"])
        self.assertNotIn("覆盖板块", sections["课程板块"])
        self.assertEqual(sections["课程板块"]["文化传承与艺术审美"], ("已修 0 门", 0))
        self.assertEqual(sections["课程板块"]["艺术学分"], ("0 / 3 学分", 0))
        self.assertFalse(sections["创新创业"])

    def test_plan_detailed_reviews_and_exclude_course(self):
        self.win.go(3)
        limit = time.monotonic() + 30
        while self.win.pending and time.monotonic() < limit:
            QTest.qWait(50)
        self.assertTrue(self.win.result and self.win.result["plans"])
        first_course = self.win.plan["courses"][0]

        # Open detailed reviews dialog by clicking the course title button.
        opened_tabs = []

        def inspect_detail():
            d = self.app.activeModalWidget()
            opened_tabs.extend(
                b.text().strip()
                for b in d.findChildren(QPushButton)
                if "详细评价" in b.text() or "不想要这门课" in b.text()
            )
            self.click("关闭", d)

        QTimer.singleShot(30, inspect_detail)
        self.click(first_course["name"])
        self.assertTrue(any("详细评价" in t for t in opened_tabs))
        self.assertIn("不想要这门课", opened_tabs)

        # Click "不想要这门课" directly on the plan card and verify regeneration excludes it.
        dislike_btns = [
            b
            for b in self.win.content.findChildren(QPushButton)
            if b.text().strip() == "不想要这门课"
        ]
        self.assertTrue(dislike_btns)
        dislike_btns[0].click()
        self.app.processEvents()
        limit = time.monotonic() + 30
        while self.win.pending and time.monotonic() < limit:
            QTest.qWait(50)
        self.assertTrue(
            any(x["code"] == first_course["code"] for x in self.m.state["excluded"])
        )
        self.assertTrue(
            any(
                x["code"] == first_course["code"]
                for x in Model(self.tmp.name).state["excluded"]
            )
        )
        for plan in self.win.result["plans"]:
            self.assertTrue(
                all(c["code"] != first_course["code"] for c in plan["courses"])
            )

        # Restore via "全部恢复" restores eligibility cleanly.
        self.click("全部恢复")
        limit = time.monotonic() + 30
        while self.win.pending and time.monotonic() < limit:
            QTest.qWait(50)
        self.assertEqual(self.m.state["excluded"], [])

    def test_reviews_page_table_submit_and_remote_sync(self):
        from PySide6.QtWidgets import QTextEdit

        self.win.go(7)
        tbl = self.win.content.findChild(QTableWidget)
        self.assertEqual(tbl.rowCount(), 310)
        search = self.win.content.findChild(QLineEdit)
        search.setText("电磁通史")
        self.app.processEvents()
        self.assertGreaterEqual(tbl.rowCount(), 1)
        search.setText("")
        self.app.processEvents()

        # Switch to submit tab and add a local review.
        self.click("提交课程评价")
        edits = self.win.content.findChildren(QLineEdit)
        # First QLineEdit is search on hidden tab 0; locate form inputs by placeholder.
        name_in = next(e for e in edits if "课程名称" in e.placeholderText())
        code_in = next(e for e in edits if "课程号" in e.placeholderText())
        name_in.setText("制造与社会发展")
        code_in.setText("CORE100101")
        self.win.content.findChild(QTextEdit).setPlainText(
            "老师讲课清晰，平时无负担，期末论文友好。"
        )
        with patch("desktop.pages._show_cloud_share_dialog") as share_mock:
            self.click("确认提交评价")
        share_mock.assert_called_once()
        self.assertEqual(len(self.m.local_reviews), 1)
        tbl2 = self.win.content.findChild(QTableWidget)
        self.assertEqual(tbl2.rowCount(), 311)

        # Remote sync merges GitHub review and deduplicates the local pending copy.
        submitted = self.m.local_reviews[0]
        remote_payload = {
            "version": 1,
            "updatedAt": "2026-12-26T16:00:00Z",
            "reviews": [
                {
                    "id": submitted["id"],
                    "code": "CORE100101",
                    "name": "制造与社会发展",
                    "rating": "推荐",
                    "value": 4,
                    "comment": submitted["comment"],
                    "createdAt": submitted["createdAt"],
                    "source": "community",
                    "issueNumber": 9,
                }
            ],
        }
        self.win.sync_community_reviews(manual=False, fetcher=lambda: remote_payload)
        limit = time.monotonic() + 5
        while self.win._reviews_busy and time.monotonic() < limit:
            QTest.qWait(30)
        self.app.processEvents()
        self.assertEqual(len(self.m.local_reviews), 0)
        self.assertEqual(self.m.review_counts()["community"], 1)
        self.assertEqual(self.m.review_counts()["total"], 311)

    def test_remote_edits_invalidate_result_and_preserve_draft(self):
        from PySide6.QtWidgets import QTextEdit

        from desktop.reviews import make_review_entry

        self.win.open_review_form()
        comment = self.win.content.findChild(QTextEdit)
        comment.setPlainText("未提交的草稿")
        course = self.m.courses[0]
        entry = make_review_entry(
            name=course["name"], code=course["code"], rating="强推", comment="测试"
        )

        def sync(items):
            payload = {
                "version": 1,
                "updatedAt": "2026-12-27T16:00:00Z",
                "reviews": items,
            }
            self.win._reviews_queue.put(("ok", payload, False))
            self.win._poll_reviews()
            self.assertIs(self.win.content.findChild(QTextEdit), comment)
            self.assertEqual(comment.toPlainText(), "未提交的草稿")

        sync([entry])
        self.win.result = {"plans": []}
        with patch.object(self.m, "rebuild_reviews") as rebuild:
            sync([entry])
            rebuild.assert_not_called()
        self.assertIsNotNone(self.win.result)
        sync([{**entry, "rating": "强避雷"}])
        self.assertIsNone(self.win.result)
        self.win.result = {"plans": []}
        sync([])
        self.assertIsNone(self.win.result)
        with (
            patch("desktop.model.write_file", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.m.add_local_review(entry)
        self.assertEqual(self.m.local_reviews, [])

    def test_newer_publication_prevents_stale_mirror_after_restart(self):
        first = {"version": 1, "updatedAt": "2026-12-27T10:00:00Z", "reviews": []}
        self.m.apply_remote_reviews(first)
        last = {**first, "updatedAt": "2026-12-27T12:00:00Z"}
        with patch.object(self.m, "rebuild_reviews") as rebuild:
            self.m.apply_remote_reviews(last)
            rebuild.assert_not_called()
        restored = Model(self.tmp.name)
        self.assertEqual(restored.community_cache["updatedAt"], last["updatedAt"])
        stale = {
            **first,
            "reviews": [{"id": "issue-1", "name": "测试", "rating": "推荐"}],
        }
        for stamp in ("2026-12-27T11:00:00Z", "", "invalid"):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                restored.apply_remote_reviews({**stale, "updatedAt": stamp})
        self.assertEqual(restored.community_cache, last)

    def test_old_generation_cannot_restore_stale_plan(self):
        callbacks = []
        with patch.object(
            self.win, "run", side_effect=lambda work, done: callbacks.append(done)
        ):
            self.win.go(3)
            self.m.review_revision += 1
            callbacks[0]({"plans": []})
        self.assertEqual(len(callbacks), 2)
        self.assertIsNone(self.win.result)

    def test_catalog_records(self):
        self.win.go(4)
        field = self.win.content.findChild(QLineEdit)
        t = self.win.content.findChild(QTableWidget)
        self.assertEqual(t.rowCount(), len(self.m.courses))
        self.assertEqual(t.rowCount(), 379)
        field.setText("CORE100101")
        self.assertEqual(t.rowCount(), 1)
        with patch.object(self.m, "apply_remote_reviews", return_value=(1, 1)) as sync:

            def apply(_payload):
                self.m.review_revision += 1
                return (1, 1)

            sync.side_effect = apply
            self.win._reviews_queue.put(("ok", {}, False))
            self.win._poll_reviews()
        self.assertIs(self.win.content.findChild(QLineEdit), field)
        self.assertEqual(field.text(), "CORE100101")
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

    def test_many_exclusions_stay_within_small_plan_window(self):
        from PySide6.QtWidgets import QScrollArea

        self.m.state["excluded"] = [
            {"name": "一门非常非常长的通识课程名称" + str(i), "code": f"TEST{i}"}
            for i in range(30)
        ]
        self.win.go(3)
        limit = time.monotonic() + 15
        while self.win.pending and time.monotonic() < limit:
            QTest.qWait(30)
        self.app.processEvents()
        self.assertTrue(self.win.result["plans"])
        tags = next(
            s
            for s in self.win.content.findChildren(QScrollArea)
            if s.findChild(QPushButton, "chip")
        )
        self.assertGreater(tags.verticalScrollBar().maximum(), 0)
        self.assertEqual(tags.horizontalScrollBar().maximum(), 0)
        self.assertLessEqual(self.win.minimumSizeHint().height(), 680)
        self.assertLessEqual(self.win.minimumSizeHint().width(), 960)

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
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        cards = [
            card
            for card in self.win.content.findChildren(QFrame, "quiet")
            if card.isVisible()
        ]
        self.assertEqual(len(cards), len(self.win.plan["courses"]))
        category = {"core": "基础通识类核心课", "elective": "基础通识类选修课"}
        for card, course in zip(cards, self.win.plan["courses"]):
            fields = [w.text() for w in card.findChildren(QLabel)]
            self.assertEqual(
                fields[fields.index("通识课类别") + 1], category[course["type"]]
            )
            self.assertEqual(fields[fields.index("课程板块") + 1], course["module"])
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

    def test_schedule_grid_displays_course_names_and_categories(self):
        from desktop.personal import snapshot
        from desktop.schedule import COURSE_STYLES, PARTIAL_COURSE_STYLES, Grid

        def make_row(name, code, nature, day, start, end, weeks="1" * 16, kxh=""):
            return {
                "KCM": name,
                "KCH": code,
                "KXH": kxh,
                "KCXZDM_DISPLAY": nature,
                "XF": "2",
                "SKZC": weeks,
                "SKXQ": str(day),
                "KSJC": str(start),
                "JSJC": str(end),
                "SKJS": "示例教师",
                "JASMC": "主楼A301",
            }

        fixed_course = self.m.by_id["CORE100102[01]"]
        first_slot = fixed_course["sessions"][0]
        fixed_weeks = "".join(
            "1" if w in first_slot["weeks"] else "0" for w in range(1, 17)
        )
        rows = [
            make_row("高等数学II-2", "MATH102", "必修", 1, 1, 2),
            make_row("体育（羽毛球）", "PHED101", "选修", 4, 5, 6),
            make_row("工程制图基础", "MECH101", "必修", 5, 5, 6, "1" * 8 + "0" * 8),
            make_row("电工电子技术实验", "ELEC101", "必修", 5, 5, 6, "0" * 8 + "1" * 8),
            make_row(
                fixed_course["name"],
                fixed_course["code"],
                "基础通识类核心课",
                first_slot["day"],
                first_slot["start"],
                first_slot["end"],
                fixed_weeks,
                kxh="1",
            ),
            make_row("制造与社会发展", "CORE100101", "基础通识类核心课", 4, 9, 10),
        ]
        self.m.set_school(snapshot(rows, [], {}))
        self.win.go(0)
        g = self.win.grid

        req = g.cell_state(1, 1)
        self.assertEqual(req["kind"], "required")
        self.assertEqual(req["names"], ["高等数学II-2"])
        self.assertEqual((req["bg"], req["fg"], req["bar"]), COURSE_STYLES["required"])

        gen_fixed = g.cell_state(first_slot["day"], first_slot["start"])
        self.assertEqual(gen_fixed["kind"], "general")
        self.assertEqual(gen_fixed["names"], [fixed_course["name"]])
        expected_fixed_style = (
            PARTIAL_COURSE_STYLES["general"][:3]
            if len(first_slot["weeks"]) < 16
            else COURSE_STYLES["general"]
        )
        self.assertEqual(
            (gen_fixed["bg"], gen_fixed["fg"], gen_fixed["bar"]),
            expected_fixed_style,
        )

        gen_school = g.cell_state(4, 9)
        self.assertEqual(gen_school["kind"], "general")
        self.assertEqual(gen_school["names"], ["制造与社会发展"])
        self.assertNotEqual(req["bg"], gen_school["bg"])

        other = g.cell_state(4, 5)
        self.assertEqual(other["kind"], "other")
        self.assertEqual(other["names"], ["体育（羽毛球）"])
        self.assertNotEqual(other["bg"], req["bg"])

        split_all = g.cell_state(5, 5)
        self.assertEqual(split_all["names"], ["工程制图基础", "电工电子技术实验"])
        self.click("前 8 周")
        self.assertEqual(g.cell_state(5, 5)["names"], ["工程制图基础"])
        self.click("后 8 周")
        self.assertEqual(g.cell_state(5, 5)["names"], ["电工电子技术实验"])
        self.click("全学期")

        tip = g.tooltip_text(1, 1)
        self.assertIn("高等数学II-2（必修 · 1–16 周）", tip)
        self.assertFalse(tip.endswith("\n"))

        legend_texts = [w.text() for w in self.win.content.findChildren(QLabel)]
        for expected in ("忙时", "部分周", "必修", "通识", "其他"):
            self.assertIn(expected, legend_texts)

        # Non-overlapping busy week does not trigger conflict; overlapping week does.
        other_week = next(
            (w for w in range(1, 17) if w not in first_slot["weeks"]), None
        )
        if other_week is not None:
            g.busy.add(f"{other_week}-{first_slot['day']}-{first_slot['start']}")
            self.assertEqual(
                g.cell_state(first_slot["day"], first_slot["start"])["kind"], "general"
            )
        g.busy.add(
            f"{first_slot['weeks'][0]}-{first_slot['day']}-{first_slot['start']}"
        )
        conflict = g.cell_state(first_slot["day"], first_slot["start"])
        self.assertEqual(conflict["kind"], "conflict")
        self.assertEqual(conflict["label"], "请核对")
        self.assertIn(
            "与在修课冲突", g.tooltip_text(first_slot["day"], first_slot["start"])
        )

        # Preview grid renders picks cleanly alongside named schedule cells.
        preview_grid = Grid(
            self.m.state,
            self.m.fixed,
            [self.m.by_id["CORE100103[01]"]],
            school=self.m.academic.current,
        )
        p_slot = self.m.by_id["CORE100103[01]"]["sessions"][0]
        pick_state = preview_grid.cell_state(p_slot["day"], p_slot["start"])
        self.assertEqual(pick_state["kind"], "preview")
        self.assertEqual(pick_state["label"], "志愿1")
        preview_grid.resize(860, 480)
        self.assertFalse(preview_grid.grab().isNull())

    def test_schedule_distinguishes_lab_sessions_and_empty_nature(self):
        from desktop.personal import snapshot
        from desktop.schedule import COURSE_STYLES, PARTIAL_COURSE_STYLES

        def row(name, code, section, day, start, end, weeks, location, **extra):
            return {
                "KCM": name,
                "KCH": code,
                "KXH": section,
                "XF": "",
                "SKZC": weeks,
                "SKXQ": str(day),
                "KSJC": str(start),
                "JSJC": str(end),
                "SKJS": "示例教师",
                "JASMC": location,
                **extra,
            }

        w_all = "1" * 16
        w_6 = "0" * 5 + "1" + "0" * 10
        w_10 = "0" * 9 + "1" + "0" * 6
        w_last8 = "0" * 8 + "1" * 8
        rows = [
            row("电路", "ELEC321104", "05", 1, 1, 2, w_all, "主楼C-405"),
            row("电路", "ELEC321104", "05", 4, 3, 4, w_all, "主楼C-405"),
            row(
                "电路",
                "ELEC321104",
                "05",
                3,
                7,
                8,
                w_6,
                "电路实验室(东一西301)",
            ),
            row(
                "【实】电路【综合实验2(第5分组)】",
                "ELEC321104",
                "05",
                5,
                5,
                8,
                w_10,
                "主楼机房",
            ),
            row("大学物理实验I-1", "PHYS281809", "07", 2, 3, 4, w_all, "物理实验中心"),
            row("能源互联网", "CORE100204", "01", 1, 9, 10, w_last8, "主楼A-204"),
        ]
        # Strip explicit lab flag from week-6 session to verify legacy profile.json compatibility.
        snap = snapshot(rows, [], {})
        for c in snap["current"]:
            if c["code"] == "ELEC321104":
                for s in c["sessions"]:
                    if s["weeks"] == [6]:
                        s.pop("lab", None)
        self.m.set_school(snap)
        self.win.go(0)
        g = self.win.grid

        # Theory slots keep course name "电路"; lab slots display "电路实验".
        self.assertEqual(g.cell_state(1, 1)["names"], ["电路"])
        self.assertEqual(g.cell_state(4, 3)["names"], ["电路"])
        self.assertEqual(g.cell_state(3, 7)["names"], ["电路实验"])
        self.assertEqual(g.cell_state(5, 5)["names"], ["电路实验"])
        self.assertEqual(g.cell_state(2, 3)["names"], ["大学物理实验I-1"])
        self.assertIn("电路实验（实验 · 6 周）", g.tooltip_text(3, 7))
        self.assertIn("电路实验（实验 · 10 周）", g.tooltip_text(5, 5))

        # Full-term view: every-week course is solid; partial-week courses have fine stripes.
        full_req = g.cell_state(1, 1)
        self.assertEqual(full_req["kind"], "required")
        self.assertFalse(full_req["partial"])
        self.assertIsNone(full_req["stripe"])
        self.assertEqual(
            (full_req["bg"], full_req["fg"], full_req["bar"]),
            COURSE_STYLES["required"],
        )

        partial_lab = g.cell_state(3, 7)
        self.assertTrue(partial_lab["partial"])
        self.assertEqual(
            (
                partial_lab["bg"],
                partial_lab["fg"],
                partial_lab["bar"],
                partial_lab["stripe"],
            ),
            PARTIAL_COURSE_STYLES["required"],
        )

        partial_gen = g.cell_state(1, 9)
        self.assertEqual(partial_gen["kind"], "general")
        self.assertTrue(partial_gen["partial"])
        self.assertEqual(
            (
                partial_gen["bg"],
                partial_gen["fg"],
                partial_gen["bar"],
                partial_gen["stripe"],
            ),
            PARTIAL_COURSE_STYLES["general"],
        )

        # In single-week mode ("自选周次"), picking another week jumps instead of unioning,
        # and courses scheduled in that exact week show normal solid style.
        self.click("自选周次")
        self.assertEqual(g.weeks, {1})
        self.assertEqual(g.cell_state(3, 7)["kind"], "empty")
        self.assertEqual(g.cell_state(5, 5)["kind"], "empty")

        self.click("6")
        self.assertEqual(g.weeks, {6})
        w6_lab = g.cell_state(3, 7)
        self.assertEqual(w6_lab["names"], ["电路实验"])
        self.assertFalse(w6_lab["partial"])
        self.assertIsNone(w6_lab["stripe"])
        self.assertEqual(
            (w6_lab["bg"], w6_lab["fg"], w6_lab["bar"]),
            COURSE_STYLES["required"],
        )
        self.assertEqual(g.cell_state(5, 5)["kind"], "empty")

        self.click("10")
        self.assertEqual(g.weeks, {10})
        self.assertEqual(g.cell_state(3, 7)["kind"], "empty")
        w10_lab = g.cell_state(5, 5)
        self.assertEqual(w10_lab["names"], ["电路实验"])
        self.assertFalse(w10_lab["partial"])
        self.assertEqual(
            (w10_lab["bg"], w10_lab["fg"], w10_lab["bar"]),
            COURSE_STYLES["required"],
        )
        w10_gen = g.cell_state(1, 9)
        self.assertFalse(w10_gen["partial"])
        self.assertEqual(
            (w10_gen["bg"], w10_gen["fg"], w10_gen["bar"]),
            COURSE_STYLES["general"],
        )

        self.click("全学期")
        legend_texts = [w.text() for w in self.win.content.findChildren(QLabel)]
        self.assertIn("必修 / 课表", legend_texts)
        self.assertIn("通识", legend_texts)
        self.assertNotIn("其他", legend_texts)

    def test_catalog_refresh_requires_opt_in_session_and_confirmation(self):
        from PySide6.QtWidgets import QCheckBox, QMessageBox

        from desktop.sync import apply_merged

        self.win.session.online = True
        self.assertFalse(self.win._should_auto_sync_catalog())
        self.win.go(2)
        check = next(
            b
            for b in self.win.content.findChildren(QCheckBox)
            if "自动同步课程库" in b.text()
        )
        check.click()
        self.assertTrue(Model(self.tmp.name).state["autoSyncCatalog"])
        self.assertTrue(self.win._should_auto_sync_catalog())
        self.win.session.online = False
        self.assertFalse(self.win._should_auto_sync_catalog())
        payload = {
            "next": self.m.data,
            "missing": [],
            "clean": {},
            "diff": {"added": 0, "removed": 4, "changed": 0},
        }
        with (
            patch(
                "desktop.sync.QMessageBox.question", return_value=QMessageBox.No
            ) as confirm,
            patch.object(self.win, "go") as go,
        ):
            self.assertFalse(
                apply_merged(self.win, payload, official=True, target_page=3)
            )
            confirm.assert_called_once()
            go.assert_called_once_with(3)
        self.assertFalse(self.m.cache.exists())

    def test_plans_auto_sync_progress_panels_and_prominent_preview(self):
        import threading

        from PySide6.QtWidgets import QMessageBox, QScrollArea

        from companion import desktop_sync

        sample_course = dict(self.m.data["courses"][0])
        sample_course["capacity"] = 88
        sample_course["enrolled"] = 10
        sample_course["full"] = False
        fresh_payload = {
            "courses": [sample_course, *self.m.data["courses"][1:]],
            "format": "xjtu-general-sync",
            "source": "https://xkfw.xjtu.edu.cn",
            "version": 1,
            "complete": True,
            "scope": self.m.data["meta"]["scope"],
            "startedAt": "2026-12-28T10:30:00Z",
            "capturedAt": "2026-12-28T10:31:00Z",
            "pages": max(c.get("sourcePage", 1) for c in self.m.data["courses"]),
            "total": len(self.m.data["courses"]),
        }

        calls = []

        def fake_submit_ok(job):
            self.assertTrue(job["silent"])
            calls.append("ok")

            def worker():
                desktop_sync.update(
                    job,
                    state="done",
                    message="课程读取完成",
                    payload=fresh_payload,
                    finished=True,
                )

            t = threading.Thread(target=worker, daemon=True)
            t.start()
            return t

        self.win.s["autoSyncCatalog"] = True
        self.win.session.online = True
        with (
            patch.object(self.win.session, "submit_catalog", fake_submit_ok),
            patch(
                "desktop.sync.QMessageBox.question", return_value=QMessageBox.Yes
            ) as confirm,
        ):
            self.win.go(3)
            limit = time.monotonic() + 20
            while (
                self.win._active_catalog_sync is not None
                or self.win.pending
                or self.win.result is None
            ) and time.monotonic() < limit:
                QTest.qWait(40)
                self.app.processEvents()

        confirm.assert_called_once()
        self.assertEqual(len(calls), 1)
        self.assertTrue(self.win.result and self.win.result["plans"])
        self.assertEqual(self.m.by_id[sample_course["id"]]["capacity"], 88)
        self.assertIn("已从交大同步课程库", self.win._catalog_sync_banner)

        # Returning to page 3 within cooldown does not re-trigger auto-sync.
        with patch.object(self.win.session, "submit_catalog", fake_submit_ok):
            self.win.go(0)
            self.win.go(3)
            self.app.processEvents()
        self.assertEqual(len(calls), 1)

        # Prominent "预览课表" button stays outside the scroll area with solid "add" styling.
        preview_btn = next(
            b
            for b in self.win.content.findChildren(QPushButton)
            if b.text().strip() == "预览课表"
        )
        self.assertEqual(preview_btn.objectName(), "add")
        scroll_area = self.win.content.findChild(QScrollArea)
        self.assertIsNotNone(scroll_area)
        self.assertNotIn(preview_btn, scroll_area.findChildren(QPushButton))

        # "预计修读进展" mirrors the structured "学分进度" panels with explicit categories & modules.
        panels = {
            panel.accessibleName(): {
                bar.accessibleName(): bar.parentWidget().findChildren(QLabel)[-1].text()
                for bar in panel.findChildren(QProgressBar)
            }
            for panel in scroll_area.findChildren(QFrame, "progress")
            if panel.accessibleName()
        }
        self.assertEqual(list(panels), ["通识课类别", "课程板块", "创新创业"])
        self.assertIn("→", panels["通识课类别"]["通识总学分"])
        self.assertEqual(list(panels["课程板块"]), ["覆盖板块", *self.m.modules])
        planned_modules = {c["module"] for c in self.win.plan["courses"]}
        for mod in planned_modules:
            self.assertIn("→", panels["课程板块"][mod])

        # Manual skip button cancels in-flight sync and immediately generates plans.
        blocker = threading.Event()
        cancelled_jobs = []

        def fake_submit_slow(job):
            cancelled_jobs.append(job)
            t = threading.Thread(target=lambda: blocker.wait(3), daemon=True)
            t.start()
            return t

        with patch.object(self.win.session, "submit_catalog", fake_submit_slow):
            self.win.trigger_plan_sync()
            self.app.processEvents()
            self.assertFalse(self.win.next.isEnabled())
            self.click("跳过同步，使用当前课程库")
            blocker.set()
            limit = time.monotonic() + 20
            while (
                self.win.pending or self.win.result is None
            ) and time.monotonic() < limit:
                QTest.qWait(40)
                self.app.processEvents()
        self.assertTrue(cancelled_jobs[0]["cancelled"])
        self.assertFalse(cancelled_jobs[0]["silent"])
        self.assertTrue(self.win.account.isEnabled())
        self.assertTrue(self.win.result and self.win.result["plans"])
        self.assertTrue(self.win.next.isEnabled())

        # Sync error falls back gracefully with a retry banner and still computes plans.
        def fake_submit_fail(job):
            def worker():
                desktop_sync.update(
                    job, state="error", message="网络超时", finished=True
                )

            t = threading.Thread(target=worker, daemon=True)
            t.start()
            return t

        with patch.object(self.win.session, "submit_catalog", fake_submit_fail):
            self.win.trigger_plan_sync()
            limit = time.monotonic() + 20
            while (
                self.win._active_catalog_sync is not None
                or self.win.pending
                or self.win.result is None
            ) and time.monotonic() < limit:
                QTest.qWait(40)
                self.app.processEvents()
        self.assertTrue(self.win._catalog_sync_error)
        self.assertIn("网络超时", self.win._catalog_sync_banner)
        self.assertTrue(self.win.result and self.win.result["plans"])
        self.assertTrue(
            any(
                b.text().strip() == "重试同步"
                for b in self.win.content.findChildren(QPushButton)
            )
        )

    def test_plan_snippet_ignores_requests_for_reviews(self):
        from desktop.pages import _review_snippet

        comments = [{"text": "蹲蹲"}, {"text": "同问！"}]
        with patch.dict(self.m.data, {"reviews": [{"comments": comments}]}):
            course = {"reviewIds": [0]}
            self.assertNotIn("精选评价", _review_snippet(self.win, course))
            comments.append({"text": "期末写小论文"})
            self.assertIn("期末写小论文", _review_snippet(self.win, course))

    def test_laboratory_listed_first_keeps_lecture_and_credit(self):
        from desktop.personal import snapshot

        common = {
            "KCH": "ELEC321104",
            "KXH": "05",
            "SKXQ": "1",
            "SKZC": "1111",
            "KSJC": "1",
            "JSJC": "2",
        }
        lab = dict(common, KCM="电路实验", SKXQ="2")
        lecture = dict(common, KCM="电路", XF="3", KCXZDM_DISPLAY="必修")
        for rows in ([lab, lecture], [lecture, lab]):
            (item,) = snapshot(rows, [], {})["current"]
            self.assertEqual(
                (item["name"], item["credits"], item["nature"]), ("电路", 3, "必修")
            )
            self.assertEqual(
                {s["day"]: s.get("lab", False) for s in item["sessions"]},
                {1: False, 2: True},
            )

    def test_manual_retained_limits_and_legacy_data(self):
        for kind, count in (("core", 1), ("elective", 2)):
            with self.subTest(kind=kind):
                distinct = {c["code"]: c for c in self.m.courses if c["type"] == kind}
                choices = list(distinct.values())[: count + 1]
                self.m.state["retained"] = []
                for course in choices[:-1]:
                    self.m.add(course, True)
                with self.assertRaisesRegex(ValueError, "上限"):
                    self.m.add(choices[-1], True)
                self.assertEqual(len(self.m.state["retained"]), count)
                self.m.state["retained"].append(choices[-1]["id"])
                result = self.m.engine("generate", self.m.planning)
                self.assertEqual(result["reason"], "invalid_retained")
                self.assertFalse(result["plans"])

    def test_two_retained_courses_can_plan_more_and_three_way_conflict_checked(self):
        piano = self.m.by_id["GNED107510[03]"]
        energy = self.m.by_id["CORE100204[01]"]
        self.m.add(piano, True)
        self.m.add(energy, True)
        self.assertEqual(self.m.state["target"], 2)

        # Preferences page exposes 1/2/3 门 with 1 门 disabled and 2/3 门 enabled.
        self.win.go(2)
        btns = {
            b.text().strip(): b
            for b in self.win.content.findChildren(QPushButton)
            if b.text().strip().endswith("门")
        }
        self.assertEqual(set(btns), {"1 门", "2 门", "3 门"})
        self.assertFalse(btns["1 门"].isEnabled())
        self.assertTrue(btns["2 门"].isEnabled())
        self.assertTrue(btns["3 门"].isEnabled())

        # Plans page at target=2 offers direct one-click bump to elective wish (3 门).
        self.win.go(3)
        limit = time.monotonic() + 30
        while self.win.pending and time.monotonic() < limit:
            QTest.qWait(50)
        self.assertEqual(self.win.result["plans"], [])
        self.assertEqual(self.win.result.get("reason"), "target_reached")
        self.click("再排 1 门选修（设为 3 门）")
        limit = time.monotonic() + 30
        while self.win.pending and time.monotonic() < limit:
            QTest.qWait(50)
        self.assertEqual(self.m.state["target"], 3)
        self.assertEqual(Model(self.tmp.name).state["target"], 3)
        self.assertTrue(self.win.result["plans"])
        for plan in self.win.result["plans"]:
            self.assertEqual(len(plan["courses"]), 1)
            self.assertEqual(plan["courses"][0]["type"], "elective")

        # Adding a 3rd retained course that conflicts with the 2nd (not 1st) must be caught.
        conflict_with_energy = next(
            c
            for c in self.m.courses
            if c["id"] not in (piano["id"], energy["id"])
            and c["type"] == "elective"
            and c["code"] not in (piano["code"], energy["code"])
            and any(
                s["day"] == 1
                and s["start"] <= 10
                and s["end"] >= 9
                and any(w >= 9 for w in s["weeks"])
                for s in c["sessions"]
            )
            and not any(
                s["day"] in (2, 3) and s["start"] <= 4 and s["end"] >= 3
                for s in c["sessions"]
            )
        )
        self.m.add(conflict_with_energy, True)
        res = self.m.engine("generate", self.m.planning)
        self.assertEqual(res["plans"], [])
        self.assertIn("冲突", res["message"])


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
