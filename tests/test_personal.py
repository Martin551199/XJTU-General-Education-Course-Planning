"""Synthetic school responses only. The Edge integration intercepts every request."""

import json
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox, QPushButton

from desktop.account import Account
from desktop.app import Window
from desktop.auth import CredentialStore, mask_username, try_auto_login
from desktop.jwxt import NeedsInteractiveLogin, read_personal
from desktop.model import Model, generate, merge
from desktop.personal import TERM, earlier_terms, slots, snapshot

MATH = {
    "KCM": "高等数学",
    "KCH": "MATH101",
    "KCXZDM_DISPLAY": "必修",
    "XF": "5",
    "SKZC": "1010000000000000",
    "SKXQ": "1",
    "KSJC": "1",
    "JSJC": "2",
    "SKJS": "示例教师",
    "JASMC": "主楼 A301",
}
CURRENT = [
    MATH,
    *[
        dict(
            MATH,
            KCM="3D打印.材料之光",
            KCH="CORE100102",
            KXH="1",
            XF="2",
            KCXZDM_DISPLAY="基础通识核心",
            SKXQ=d,
            KSJC="9",
            JSJC="10",
            SKZC="1111111100000000",
            JASMC="中3-2358",
        )
        for d in ("2", "5")
    ],
]
PAST = "2025-2026-1"
GRADES = [
    {
        "KCM": "制造与社会发展",
        "KCH": "CORE100101",
        "SFJG": "1",
        "XF": "2",
        "XNXQDM": PAST,
    },
    {"KCM": "新能源导论", "KCH": "CORE100104", "SFJG": "0", "XF": "2", "XNXQDM": PAST},
    {
        "KCM": "大学英语",
        "KCH": "ENG001",
        "SFJG": "1",
        "XF": "2.5",
        "KCXZDM_DISPLAY": "必修",
        "XNXQDM": PAST,
    },
]


class PersonalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.m = Model(self.tmp.name)

    def test_merge_refresh_clear(self):
        self.m.add(self.m.courses[0])
        self.m.state["busy"] = ["4-4-1"]
        school = snapshot(
            CURRENT,
            [
                *GRADES,
                dict(GRADES[0], XNXQDM="2024-2025-1"),
                dict(GRADES[1], SFJG="1", SFYX="0"),
            ],
            {PAST: [{"KCM": "往年通识", "KCH": "GNED012"}]},
        )
        self.m.set_school(school)
        self.m.set_school(school)
        restored = Model(self.tmp.name)
        a = restored.academic
        self.assertEqual(len(a.current), 2)
        self.assertEqual(len(a.history), 5)
        self.assertEqual(a.credits, 4.5)
        plan = restored.planning
        self.assertEqual(plan["retained"], ["CORE100102[01]"])
        self.assertEqual(len(plan["completed"]), 1)
        self.assertEqual(
            set(plan["busy"]), {"4-4-1", "1-1-1", "1-1-2", "3-1-1", "3-1-2"}
        )
        choices = generate(restored.data, plan)["plans"]
        self.assertTrue(choices)
        for item in choices:
            self.assertEqual(len(item["courses"]), 1)
            self.assertFalse(slots(item["courses"][0]) & set(plan["busy"]))
        restored.set_school({})
        self.assertEqual(restored.planning["retained"], [])
        self.assertEqual(restored.planning["busy"], ["4-4-1"])
        self.assertEqual(len(restored.planning["completed"]), 1)

    def test_ambiguous_assignment_and_relink(self):
        c = dict(
            MATH, KCM="能源与人类文明发展", KCH="CORE100103", KCXZDM_DISPLAY="选修"
        )
        self.m.set_school(snapshot([c], [], {}))
        self.assertTrue(self.m.planning["unresolved"])
        self.assertFalse(generate(self.m.data, self.m.planning)["plans"])
        self.m.add(self.m.by_id["CORE100103[01]"], True)
        self.assertFalse(self.m.planning["unresolved"])

    def test_reject_bad_or_unwritable_updates(self):
        for row in (
            dict(MATH, SKZC="???"),
            dict(MATH, XNXQDM=PAST),
            dict(MATH, SKXQ="0"),
        ):
            with self.assertRaises(ValueError):
                snapshot([row], [], {})
        data = snapshot(CURRENT, GRADES, {})
        self.m.set_school(data)
        with (
            patch("desktop.model.write_file", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.m.set_school({})
        self.assertEqual(self.m.state["school"], data)

    def test_dashboard(self):
        app = QApplication.instance() or QApplication([])
        win = Window(self.m)
        win.setAttribute(Qt.WA_DontShowOnScreen)
        win.show()
        self.addCleanup(win.close)
        d = Account(win)
        d.setAttribute(Qt.WA_DontShowOnScreen)
        d.show()
        app.processEvents()
        with patch.object(win.session, "refresh") as call:
            d.login.click()
            call.assert_called_once_with(2026, TERM)
        win.session.events.put(("done", snapshot(CURRENT, GRADES, {})))
        d.poll()
        self.assertEqual(d.login.text(), "更新个人信息")
        for index, count in enumerate([2, 2, 1, 2, 2]):
            d.group.button(index).click()
            self.assertEqual(d.listing.rowCount(), count)
        original = self.m.state["school"]
        win.session.events.put(("error", "失败"))
        d.poll()
        self.assertEqual(self.m.state["school"], original)
        d.accept()
        self.assertIn("1-1-1", win.grid.school)
        self.assertNotIn("1-1-1", win.grid.busy)
        win.go(1)
        self.assertEqual(len(self.m.planning["completed"]), 1)
        d = Account(win)
        with patch(
            "desktop.account.QMessageBox.question", return_value=QMessageBox.Yes
        ):
            d.reset()
        d.accept()
        self.assertFalse(self.m.state["school"])

    def test_dynamic_term_switch_and_earlier_terms(self):
        self.assertEqual(list(earlier_terms(2026, [], "2026-2027-2")), ["2026-2027-1"])
        self.assertEqual(
            list(earlier_terms(2026, [], "2026-2027-3")),
            ["2026-2027-1", "2026-2027-2"],
        )
        self.m.state["busy"] = ["4-4-1"]
        self.m.set_school(snapshot(CURRENT, GRADES, {}, TERM))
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
        merged = merge(next_payload, self.m.bundled, self.m.data, official=True)
        self.m.cache.write_text(json.dumps(merged["clean"]), encoding="utf8")
        reloaded = Model(self.tmp.name)
        self.assertEqual(reloaded.term, "2027-2028-1")
        self.assertFalse(reloaded.warnings)
        self.assertFalse(list(reloaded.folder.glob("profile-*.bak")))
        self.assertTrue(reloaded.academic.term_mismatch)
        self.assertEqual(reloaded.academic.current, [])
        self.assertEqual(reloaded.academic.credits, 4.5)
        self.assertEqual(reloaded.planning["busy"], ["4-4-1"])
        self.assertEqual(reloaded.planning["retained"], [])
        self.assertEqual(len(reloaded.planning["completed"]), 1)
        app = QApplication.instance() or QApplication([])
        win = Window(reloaded)
        win.setAttribute(Qt.WA_DontShowOnScreen)
        win.show()
        self.addCleanup(win.close)
        self.assertEqual(win.scope.text(), "2027 秋    /    兴庆校区")
        self.assertEqual(win.grid.school, {})
        d = Account(win)
        d.setAttribute(Qt.WA_DontShowOnScreen)
        d.show()
        app.processEvents()
        self.assertIn("不一致", d.status.text())
        with patch.object(win.session, "refresh") as call:
            d.login.click()
            call.assert_called_once_with(2026, "2027-2028-1")
        next_school = snapshot(
            [MATH],
            GRADES,
            {"2026-2027-2": [{"KCM": "上学期通识", "KCH": "GNED099"}]},
            "2027-2028-1",
        )
        win.session.events.put(("done", next_school))
        d.poll()
        self.assertFalse(reloaded.academic.term_mismatch)
        self.assertEqual(len(reloaded.academic.current), 1)
        d.accept()
        self.assertIn("1-1-1", win.grid.school)

    def test_academic_matches_past_term_archive_and_supplement_button(self):
        # CORE100119 (国际经济学) was offered in 2026-2027-1 only; CORE999888 is unknown.
        self.assertFalse(any(c["code"] == "CORE100119" for c in self.m.courses))
        grades = [
            {
                "KCM": "国际经济学",
                "KCH": "CORE100119",
                "SFJG": "1",
                "XF": "2",
                "XNXQDM": "2026-2027-1",
            },
            {
                "KCM": "早年停开通识课",
                "KCH": "CORE999888",
                "SFJG": "1",
                "XF": "2",
                "XNXQDM": "2023-2024-1",
            },
        ]
        self.m.set_school(snapshot([], grades, {}))
        by_code = {c["code"]: c for c in self.m.academic.completed}
        self.assertEqual(by_code["CORE100119"]["module"], "全球视野与中国道路")
        self.assertEqual(by_code["CORE100119"]["coreGroups"], ["经管类"])
        self.assertEqual(by_code["CORE100119"]["department"], "经济与金融学院")
        self.assertFalse(any("国际经济学" in w for w in self.m.academic.warnings))
        self.assertEqual(by_code["CORE999888"]["module"], "待确认")
        self.assertTrue(any("早年停开通识课" in w for w in self.m.academic.warnings))

        before_audit = self.m.engine("audit", self.m.planning)
        self.assertEqual(before_audit["groups"]["经管类"], 2)
        self.assertTrue(any("模块未确认" in v for v in before_audit["violations"]))

        app = QApplication.instance() or QApplication([])
        win = Window(self.m)
        win.setAttribute(Qt.WA_DontShowOnScreen)
        win.show()
        self.addCleanup(win.close)
        win.go(1)
        app.processEvents()

        prefilled = []

        def confirm_supplement():
            dlg = app.activeModalWidget()
            edits = dlg.findChildren(QLineEdit)
            prefilled.append((edits[0].text(), edits[1].text()))
            next(
                b
                for b in dlg.findChildren(QPushButton)
                if b.text().strip() == "添加已修课"
            ).click()

        QTimer.singleShot(30, confirm_supplement)
        next(
            b
            for b in win.content.findChildren(QPushButton)
            if b.text().strip() == "补充模块"
        ).click()
        app.processEvents()
        self.assertEqual(prefilled, [("早年停开通识课", "CORE999888")])
        after_audit = self.m.engine("audit", self.m.planning)
        self.assertEqual(after_audit["core"], 4)
        self.assertFalse(after_audit["violations"])

    def test_locked_profile_pauses_sync_until_cleared(self):
        from desktop.jwxt import Session

        store = self.m.auth
        store.profile_dir.mkdir()
        (store.profile_dir / "test-marker").touch()
        session = Session(store)
        with (
            patch("desktop.auth.shutil.rmtree", side_effect=PermissionError),
            self.assertRaises(OSError),
        ):
            session.clear_auth()
        self.assertTrue(store.clear_pending.exists())
        with self.assertRaisesRegex(OSError, "清除"):
            Session(store).refresh(2026)
        session.clear_auth()
        self.assertFalse(store.clear_pending.exists())
        self.assertFalse(store.profile_dir.exists())

    def test_dpapi_credential_store_and_dialog(self):
        self.assertEqual(mask_username("2212345678"), "221***78")
        self.assertEqual(mask_username("ab"), "a***")
        store = CredentialStore(self.tmp.name)
        store.save("2212345678", "TestPass#2026")
        raw = store.path.read_text(encoding="utf8")
        self.assertNotIn("2212345678", raw)
        self.assertNotIn("TestPass#2026", raw)
        self.assertEqual(store.hint(), "221***78")
        self.assertEqual(store.load(), ("2212345678", "TestPass#2026"))
        tampered = json.loads(raw)
        tampered["blob"] = "AAAA"
        store.path.write_text(json.dumps(tampered), encoding="utf8")
        self.assertIsNone(store.load())
        store.save_cookies(
            [
                {
                    "name": "TGC",
                    "value": "secret-cas-ticket",
                    "domain": "login.xjtu.edu.cn",
                    "path": "/cas",
                    "httpOnly": True,
                    "secure": True,
                    "expires": -1,
                },
                {
                    "name": "evil",
                    "value": "skip-me",
                    "domain": "evil.example",
                    "path": "/",
                },
            ]
        )
        self.assertTrue(store.has_session())
        raw_session = store.session_path.read_text(encoding="utf8")
        self.assertNotIn("secret-cas-ticket", raw_session)
        loaded_cookies = store.load_cookies()
        self.assertEqual(len(loaded_cookies), 1)
        self.assertEqual(loaded_cookies[0]["name"], "TGC")
        self.assertEqual(loaded_cookies[0]["value"], "secret-cas-ticket")
        store.clear_all()
        self.assertFalse(store.has_credentials())
        self.assertFalse(store.has_session())

        app = QApplication.instance() or QApplication([])
        win = Window(self.m)
        win.setAttribute(Qt.WA_DontShowOnScreen)
        win.show()
        self.addCleanup(win.close)
        d = Account(win)
        d.setAttribute(Qt.WA_DontShowOnScreen)
        d.show()
        app.processEvents()

        def fill_and_save():
            dlg = app.activeModalWidget()
            edits = dlg.findChildren(QLineEdit)
            edits[0].setText("2212345678")
            edits[1].setText("Secret#123")
            next(
                b
                for b in dlg.findChildren(QPushButton)
                if b.text().strip() == "加密保存"
            ).click()

        QTimer.singleShot(30, fill_and_save)
        d.creds.click()
        app.processEvents()
        self.assertEqual(self.m.auth.load(), ("2212345678", "Secret#123"))
        self.assertEqual(d.creds.text(), "管理已存账号")
        self.assertIn("221***78", d.time.text())
        win.refresh_account()
        self.assertEqual(win.account.title.text(), "221***78")
        self.assertIn("已存账号", win.account.meta.text())
        self.m.save()
        self.assertNotIn("Secret#123", self.m.profile.read_text(encoding="utf8"))
        self.m.auth.profile_dir.mkdir(parents=True, exist_ok=True)
        (self.m.auth.profile_dir / "Cookies").write_text("x", encoding="utf8")

        def click_clear():
            dlg = app.activeModalWidget()
            next(
                b
                for b in dlg.findChildren(QPushButton)
                if b.text().strip() == "清除账号与登录态"
            ).click()

        with patch(
            "desktop.account.QMessageBox.question", return_value=QMessageBox.Yes
        ):
            QTimer.singleShot(30, click_clear)
            d.creds.click()
            app.processEvents()
        self.assertFalse(self.m.auth.has_credentials())
        self.assertFalse(self.m.auth.has_session())
        d.accept()


class BrowserTests(unittest.TestCase):
    def test_login_schedule_history_pagination_and_broken_refresh(self):
        seen = []

        def intercept(route):
            request = route.request
            path = request.url.rsplit("/", 1)[-1]
            form = parse_qs(request.post_data or "")
            seen.append(path)
            if path == "index.do":
                route.fulfill(content_type="text/html", body="<title>模拟教务</title>")
                return
            if path == "currentUser.do":
                data = {"userGroups": [{"roleName": "学生", "currentRole": True}]}
            elif path == "xskcb.do":
                term = form["XNXQDM"][0]
                records = (
                    CURRENT
                    if term == TERM
                    else [{"KCM": "往年通识", "KCH": "GNED002"}]
                    if term == PAST
                    else []
                )
                data = {"xskcb": {"rows": records}}
            elif path == "xscjcx.do":
                n = int(form["pageNumber"][0])
                records = [dict(item, EXTRA="discard-me") for item in GRADES[n - 1 : n]]
                data = {
                    "xscjcx": {"rows": records, "totalSize": 3 if not broken else 4}
                }
            else:
                route.abort()
                return
            route.fulfill(json={"code": "0", "datas": data})

        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="msedge", headless=True)
            except BrowserError:
                self.skipTest("需要本机 Edge")
            try:
                page = browser.new_page(service_workers="block")
                page.route("**/*", intercept)

                def sync(term=TERM):
                    return read_personal(
                        page, 2026, lambda _: None, threading.Event(), term
                    )

                broken = False
                data = sync()
                self.assertNotIn("discard-me", json.dumps(data))
                self.assertEqual(len(data["current"]), 2)
                self.assertEqual(len(data["history"]), 4)
                self.assertEqual(seen.count("xscjcx.do"), 3)
                sync()
                self.assertEqual(seen.count("index.do"), 1)
                next_data = sync("2027-2028-1")
                self.assertEqual(next_data["term"], "2027-2028-1")
                self.assertEqual(next_data["current"], [])
                self.assertTrue(any(c["term"] == TERM for c in next_data["history"]))
                broken = True
                with self.assertRaises(BrowserError):
                    sync()
            finally:
                browser.close()

    def test_official_catalog_two_pages_shared_context(self):
        from companion import desktop_sync
        from desktop.model import merge

        with tempfile.TemporaryDirectory() as temp:
            model = Model(temp)
        html = """<meta charset="utf-8"><div id="publicBody"></div><div id="publicSpan">SCOPE</div>
        <nav><span>主修推荐课程</span><span onclick="window.category='XGXK'">基础通识类（核心/选修）</span></nav>
        <script>
        history.replaceState(null,"","/xsxkapp/sys/xsxkapp/*default/CATALOG_PAGE");
        window.category = 'MAJOR';
        function buildQueryTCParam(){return {querySetting:JSON.stringify({data:{
          teachingClassType:window.category,checkCapacity:1,checkConflict:1,queryContent:'filter'}})}}
        function queryPublicCourse(p) {
          const q=JSON.parse(p.querySetting);
          if(q.data.checkCapacity || q.data.checkConflict || q.data.queryContent)throw Error();
          return {done(cb) {cb({code:'1',totalCount:2,dataList:[{courseNumber:'CORE100101',
             courseIndex:'0'+(Number(q.pageNumber)+1),classCapacity:50,numberOfFirstVolunteer:3,
             courseName:'制造与社会发展',teacherName:'示例教师',credit:2,courseSection:'科学探索与技术创新',
             publicCourseTypeName:'基础通识类核心课',teachingPlace:'1-8周 星期一 9-10节 西2西-305',
             personal:'discard-me'}]});return this;},fail(){}};
        }
        </script>""".replace("SCOPE", "2026-2027学年 第二学期 1-16周兴庆校区")

        def intercept(route):
            if route.request.url == "https://xkfw.xjtu.edu.cn/":
                route.fulfill(
                    content_type="text/html",
                    body=html.replace("CATALOG_PAGE", endpoint),
                )
            else:
                route.abort()

        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="msedge", headless=True)
            except BrowserError:
                self.skipTest("需要本机 Edge")
            try:
                context = browser.new_context(service_workers="block")
                page = context.new_page()
                context.route("**/*", intercept)
                for endpoint in ("curriculavariable.do", "grablessons.do"):
                    job = {
                        "state": "opening",
                        "message": "",
                        "cancelled": False,
                        "details": {
                            "CORE100101": {
                                "department": "机械工程学院",
                                "exam": "开卷",
                                "detailText": "cached",
                            }
                        },
                    }
                    with (
                        patch.object(desktop_sync, "TTL", 6),
                        patch.object(desktop_sync, "publish_cloud_snapshot") as publish,
                    ):
                        desktop_sync.run_browser_tasks(job, shared_context=context)
                        publish.assert_not_called()
                    self.assertEqual(job["state"], "done", job["message"])
                    self.assertEqual([page], context.pages)
                    clean = merge(
                        job["payload"], model.data, model.data, official=True
                    )["clean"]
                    self.assertEqual(clean["pages"], 2)
                    self.assertEqual(clean["total"], 2)
                    self.assertEqual(
                        clean["scope"], "2026-2027学年 第二学期 1-16周 兴庆校区"
                    )
                    self.assertNotIn("discard-me", json.dumps(job["payload"]))
            finally:
                browser.close()

    def test_detail_sync_skips_electives_uses_silent_iframes_and_falls_back_on_xfo(
        self,
    ):
        from companion import desktop_sync

        catalog_html = """<meta charset="utf-8"><div id="publicBody"></div>
        <div id="publicSpan">2026-2027学年 第二学期 1-16周兴庆校区</div>
        <script>
        history.replaceState(null,"","/xsxkapp/sys/xsxkapp/*default/curriculavariable.do");
        function buildQueryTCParam(){return {querySetting:JSON.stringify({data:{
          teachingClassType:'XGXK'}})}}
        function queryPublicCourse() {
          return {done(cb) {cb({code:'1',totalCount:4,dataList:[
            {courseNumber:'CORE900001',courseIndex:'01',classCapacity:50,numberOfFirstVolunteer:3,
             courseName:'新增核心一',teacherName:'甲',credit:2,courseSection:'科学探索与技术创新',
             publicCourseTypeName:'基础通识类核心课',teachingPlace:'1-8周 星期一 9-10节 A'},
            {courseNumber:'CORE900002',courseIndex:'01',classCapacity:50,numberOfFirstVolunteer:3,
             courseName:'新增核心二',teacherName:'乙',credit:2,courseSection:'科学探索与技术创新',
             publicCourseTypeName:'基础通识类核心课',teachingPlace:'1-8周 星期二 9-10节 B'},
            {courseNumber:'GNED900001',courseIndex:'01',classCapacity:50,numberOfFirstVolunteer:3,
             courseName:'选修一',teacherName:'丙',credit:2,courseSection:'科学探索与技术创新',
             publicCourseTypeName:'基础通识类选修课',teachingPlace:'1-8周 星期三 9-10节 C'},
            {courseNumber:'GNED900002',courseIndex:'01',classCapacity:50,numberOfFirstVolunteer:3,
             courseName:'选修二',teacherName:'丁',credit:2,courseSection:'科学探索与技术创新',
             publicCourseTypeName:'基础通识类选修课',teachingPlace:'1-8周 星期四 9-10节 D'}
          ]});return this;},fail(){}};
        }
        </script>"""
        detail_spa = """<meta charset="utf-8"><img src="/banner.png"><div id="app">loading</div>
        <script>
        const code = new URLSearchParams(location.search).get('courseNum');
        setTimeout(() => {
          document.getElementById('app').innerText =
            '课程号:' + code + '\\n开课单位:管理学院\\n考试类型:论文';
        }, 40);
        </script>"""
        detail_slow = (
            "<meta charset='utf-8'><div id='app'>still loading without fields</div>"
        )

        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="msedge", headless=True)
            except BrowserError:
                self.skipTest("需要本机 Edge")
            try:
                for mode in ("iframe", "xfo_deny", "skip"):
                    context = browser.new_context(service_workers="block")
                    page = context.new_page()
                    requested = []
                    image_hit = []
                    popups = []
                    context.on("page", lambda p, popups=popups: popups.append(p))

                    def make_intercept(cur_mode, req_list, img_list):
                        def intercept(route):
                            url = route.request.url
                            if url == "https://xkfw.xjtu.edu.cn/":
                                route.fulfill(
                                    content_type="text/html", body=catalog_html
                                )
                            elif "/coursedetail.do" in url:
                                req_list.append(url)
                                headers = (
                                    {"X-Frame-Options": "DENY"}
                                    if cur_mode == "xfo_deny"
                                    else {}
                                )
                                body = detail_slow if cur_mode == "skip" else detail_spa
                                route.fulfill(
                                    content_type="text/html",
                                    headers=headers,
                                    body=body,
                                )
                            elif url.endswith("/banner.png"):
                                img_list.append(url)
                                route.fulfill(content_type="image/png", body=b"")
                            else:
                                route.abort()

                        return intercept

                    context.route("**/*", make_intercept(mode, requested, image_hit))
                    job = {
                        "state": "opening",
                        "message": "",
                        "cancelled": False,
                        "skip_details": False,
                        "details": {},
                    }

                    def trigger_skip(job=job):
                        import time

                        end = time.monotonic() + 10
                        while time.monotonic() < end:
                            with desktop_sync.LOCK:
                                if job["state"] == "details":
                                    job["skip_details"] = True
                                    return
                                if job["state"] in ("done", "error"):
                                    return
                            time.sleep(0.05)

                    stopper = (
                        threading.Thread(target=trigger_skip, daemon=True)
                        if mode == "skip"
                        else None
                    )
                    if stopper:
                        stopper.start()
                    with (
                        patch.object(desktop_sync, "TTL", 15),
                        patch.object(desktop_sync, "publish_cloud_snapshot"),
                    ):
                        desktop_sync.run_browser_tasks(job, shared_context=context)
                    if stopper:
                        stopper.join(timeout=2)
                    self.assertEqual(job["state"], "done", f"{mode}: {job['message']}")
                    self.assertEqual([page], context.pages)
                    self.assertFalse(
                        any("GNED" in u for u in requested),
                        f"{mode} fetched electives: {requested}",
                    )
                    by_code = {c["code"]: c for c in job["payload"]["courses"]}
                    self.assertEqual(len(by_code), 4)
                    if mode == "iframe":
                        self.assertEqual(
                            len(popups), 1
                        )  # Only the initial sync tab, zero detail popups!
                        self.assertEqual(image_hit, [])
                        for code in ("CORE900001", "CORE900002"):
                            self.assertEqual(by_code[code]["department"], "管理学院")
                            self.assertEqual(by_code[code]["exam"], "论文")
                            self.assertTrue(by_code[code]["detailFresh"])
                    elif mode == "xfo_deny":
                        self.assertEqual(len(popups), 2)
                        for code in ("CORE900001", "CORE900002"):
                            self.assertEqual(by_code[code]["department"], "管理学院")
                            self.assertTrue(by_code[code]["detailFresh"])
                        self.assertEqual(sum("CORE900002" in u for u in requested), 1)
                    else:
                        self.assertEqual(by_code["CORE900001"]["department"], "")
                    context.close()
            finally:
                browser.close()

    def test_cas_auto_login_guards_and_headless_personal_sync(self):
        cas_html = """<meta charset="utf-8"><title>登录 - 西安交通大学统一身份认证网关</title>
        <ul class="el-menu">
          <li class="el-menu-item" onclick="show('sms')">手机动态码登录</li>
          <li class="el-menu-item" onclick="show('pwd')">账号密码登录</li>
        </ul>
        <form id="pwd-form" class="el-form login-form" style="display:none" onsubmit="event.preventDefault();window.submitted=(window.submitted||0)+1;window.lastForm={u:this.querySelector('input[type=text]').value,p:this.querySelector('input[type=password]').value};if(location.search.includes('redirect=1')){location.href='https://jwxt.xjtu.edu.cn/jwapp/sys/homeapp/index.do';}">
          <input type="text" class="el-input__inner" placeholder="请输入职工号/学号/手机号">
          <input type="password" class="el-input__inner" placeholder="请输入登录密码">
          <button type="submit" class="el-button login-btn">登录</button>
        </form>
        <form id="sms-form" class="el-form login-form">
          <input type="text" class="el-input__inner" placeholder="请输入手机号">
          <button type="submit" class="el-button login-btn">登录</button>
        </form>
        <script>
        function show(which){
          document.getElementById('pwd-form').style.display=which==='pwd'?'block':'none';
          document.getElementById('sms-form').style.display=which==='sms'?'block':'none';
        }
        </script>"""
        mfa_html = "<meta charset='utf-8'><title>Safety Verify</title><form id='fm1'><input name='secState' value='1'></form>"
        captcha_html = "<meta charset='utf-8'><input type='text' placeholder='请输入验证码'><input type='password'>"

        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="msedge", headless=True)
            except BrowserError:
                self.skipTest("需要本机 Edge")
            try:
                context = browser.new_context(service_workers="block")
                page = context.new_page()
                authed = {"ok": False}

                def intercept(route):
                    url = route.request.url
                    if url.startswith("https://evil.example/"):
                        route.fulfill(content_type="text/html", body=cas_html)
                    elif url.startswith("https://login.xjtu.edu.cn/cas/login"):
                        if "mfa=1" in url:
                            route.fulfill(content_type="text/html", body=mfa_html)
                        elif "captcha=1" in url:
                            route.fulfill(content_type="text/html", body=captcha_html)
                        else:
                            route.fulfill(content_type="text/html", body=cas_html)
                    elif url == "https://jwxt.xjtu.edu.cn/jwapp/sys/homeapp/index.do":
                        if not authed["ok"]:
                            authed["ok"] = True
                            route.fulfill(
                                content_type="text/html",
                                body="<script>location.replace('https://login.xjtu.edu.cn/cas/login?redirect=1')</script>",
                            )
                        else:
                            route.fulfill(
                                content_type="text/html", body="<title>模拟教务</title>"
                            )
                    elif url.endswith("/currentUser.do"):
                        route.fulfill(
                            json={
                                "code": "0",
                                "datas": {
                                    "userGroups": [
                                        {"roleName": "学生", "currentRole": True}
                                    ]
                                },
                            }
                        )
                    elif url.endswith("/xskcb.do"):
                        route.fulfill(
                            json={"code": "0", "datas": {"xskcb": {"rows": [MATH]}}}
                        )
                    elif url.endswith("/xscjcx.do"):
                        route.fulfill(
                            json={
                                "code": "0",
                                "datas": {"xscjcx": {"rows": [], "totalSize": 0}},
                            }
                        )
                    else:
                        route.abort()

                context.route("**/*", intercept)
                # 1. Non-XJTU host is never filled
                page.goto("https://evil.example/cas/login")
                self.assertEqual(
                    try_auto_login(page, ("2212345678", "secret")), ("not_auth", "")
                )
                # 2. Captcha and MFA require human action without submitting
                page.goto("https://login.xjtu.edu.cn/cas/login?captcha=1")
                self.assertEqual(
                    try_auto_login(page, ("2212345678", "secret"))[0], "needs_human"
                )
                page.goto("https://login.xjtu.edu.cn/cas/login?mfa=1")
                self.assertEqual(
                    try_auto_login(page, ("2212345678", "secret"))[0], "needs_human"
                )
                # 3. Real XJTU tab switch + single submit guard
                page.goto("https://login.xjtu.edu.cn/cas/login")
                status, _ = try_auto_login(page, ("2212345678", "secret"))
                self.assertEqual(status, "submitted")
                self.assertEqual(
                    page.evaluate("() => window.lastForm"),
                    {"u": "2212345678", "p": "secret"},
                )
                self.assertEqual(page.evaluate("() => window.submitted"), 1)
                status_wait, _ = try_auto_login(
                    page,
                    ("2212345678", "secret"),
                    already_attempted=True,
                    wait_for_redirect=True,
                )
                self.assertEqual(status_wait, "loading")
                status2, _ = try_auto_login(
                    page, ("2212345678", "secret"), already_attempted=True
                )
                self.assertEqual(status2, "needs_human")
                self.assertEqual(page.evaluate("() => window.submitted"), 1)
                # 4. Headless personal sync auto-logs in and reads schedule
                data = read_personal(
                    page,
                    2026,
                    lambda _: None,
                    threading.Event(),
                    TERM,
                    credentials=("2212345678", "secret"),
                    headless=True,
                )
                self.assertEqual(len(data["current"]), 1)
                # 5. Headless raises NeedsInteractiveLogin when MFA appears
                page.goto("https://login.xjtu.edu.cn/cas/login?mfa=1")
                authed["ok"] = False
                context.unroute("**/*", intercept)

                def mfa_route(route):
                    if route.request.url.startswith("https://jwxt.xjtu.edu.cn/"):
                        route.fulfill(
                            content_type="text/html",
                            body="<script>location.replace('https://login.xjtu.edu.cn/cas/login?mfa=1')</script>",
                        )
                    elif route.request.url.startswith("https://login.xjtu.edu.cn/"):
                        route.fulfill(content_type="text/html", body=mfa_html)
                    else:
                        route.abort()

                context.route("**/*", mfa_route)
                with self.assertRaises(NeedsInteractiveLogin):
                    read_personal(
                        page,
                        2026,
                        lambda _: None,
                        threading.Event(),
                        TERM,
                        credentials=("2212345678", "secret"),
                        headless=True,
                    )
                context.close()
            finally:
                browser.close()

    def test_headless_xkfw_auto_login_round_modal_and_course_btn(self):
        from companion import desktop_sync

        cas_html = """<meta charset="utf-8"><title>登录 - 西安交通大学统一身份认证网关</title>
        <ul class="el-menu">
          <li class="el-menu-item" onclick="show('pwd')">账号密码登录</li>
        </ul>
        <form id="pwd-form" class="el-form login-form" style="display:none" onsubmit="event.preventDefault();setTimeout(()=>{location.href='https://xkfw.xjtu.edu.cn/xsxkapp/sys/xsxkapp/*default/index.do';},2800);">
          <input type="text" class="el-input__inner" placeholder="请输入职工号/学号/手机号">
          <input type="password" class="el-input__inner" placeholder="请输入登录密码">
          <button type="submit" class="el-button login-btn">登录</button>
        </form>
        <script>function show(){document.getElementById('pwd-form').style.display='block';}</script>"""
        index_html = """<meta charset="utf-8">
        <div id="modal">
          <input class="cv-electiveBatch-select" name="electiveBatchSelect" type="radio"
                 data-value='{"code":"EXP1","batchType":"02","name":"实验选课"}' checked>
          <input class="cv-electiveBatch-select" name="electiveBatchSelect" type="radio"
                 data-value='{"code":"TH1","batchType":"01","name":"2026-2027第二学期"}'
                 onclick="window.picked='TH1'">
          <div class="electiveBatchXznr NOTICE_CLASS"><input id="tyxz-input" type="checkbox"></div>
          <button class="bh-btn bh-btn-primary" onclick="if(window.picked==='TH1'){document.getElementById('modal').style.display='none';var b=document.getElementById('courseBtn');b.removeAttribute('disabled');b.textContent='查看选课';}">确定</button>
        </div>
        <button id="courseBtn" disabled onclick="location.href='https://xkfw.xjtu.edu.cn/xsxkapp/sys/xsxkapp/*default/curriculavariable.do?token=t'">加载中</button>"""
        catalog_html = """<meta charset="utf-8"><div id="publicBody"></div>
        <div id="publicSpan">2026-2027学年 第二学期 1-16周兴庆校区</div>
        <nav><span onclick="window.cat='XGXK'">基础通识类（核心/选修）</span></nav>
        <script>
        window.cat='MAJOR';
        function buildQueryTCParam(){return {querySetting:JSON.stringify({data:{teachingClassType:window.cat}})}}
        function queryPublicCourse(){return {done(cb){cb({code:'1',totalCount:1,dataList:[{
          courseNumber:'CORE100101',courseIndex:'01',classCapacity:50,numberOfFirstVolunteer:0,
          courseName:'制造与社会发展',teacherName:'李兵',credit:2,courseSection:'科学探索与技术创新',
          publicCourseTypeName:'基础通识类核心课',teachingPlace:'1-8周 星期一 9-10节 主楼C-206'
        }]});return this;},fail(){}}}
        </script>"""

        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="msedge", headless=True)
            except BrowserError:
                self.skipTest("需要本机 Edge")
            try:
                for notice_shown in (False, True):
                    context = browser.new_context(service_workers="block")
                    page = context.new_page()

                    def make_route(show_notice):
                        def route_fn(route):
                            url = route.request.url
                            if url == "https://xkfw.xjtu.edu.cn/":
                                route.fulfill(
                                    content_type="text/html",
                                    body="<script>location.replace('https://login.xjtu.edu.cn/cas/login?service=xkfw')</script>",
                                )
                            elif url.startswith("https://login.xjtu.edu.cn/cas/login"):
                                route.fulfill(content_type="text/html", body=cas_html)
                            elif "/index.do" in url:
                                route.fulfill(
                                    content_type="text/html",
                                    body=index_html.replace(
                                        "NOTICE_CLASS",
                                        "cv-show" if show_notice else "cv-hide",
                                    ),
                                )
                            elif "/curriculavariable.do" in url:
                                route.fulfill(
                                    content_type="text/html", body=catalog_html
                                )
                            else:
                                route.abort()

                        return route_fn

                    context.route("**/*", make_route(notice_shown))
                    job = {
                        "state": "opening",
                        "message": "",
                        "cancelled": False,
                        "details": {
                            "CORE100101": {
                                "department": "机械工程学院",
                                "exam": "开卷",
                                "detailText": "cached",
                            }
                        },
                    }
                    with (
                        patch.object(desktop_sync, "TTL", 20),
                        patch.object(desktop_sync, "publish_cloud_snapshot"),
                    ):
                        desktop_sync.run_browser_tasks(
                            job,
                            shared_context=context,
                            auth_fn=lambda p, tried, waiting=False: try_auto_login(
                                p,
                                ("2212345678", "secret"),
                                already_attempted=tried,
                                wait_for_redirect=waiting,
                            ),
                            headless=True,
                        )
                    if notice_shown:
                        self.assertEqual(job["state"], "needs_interactive")
                        self.assertFalse(job.get("auth_failed"))
                    else:
                        self.assertEqual(job["state"], "done", job["message"])
                        self.assertEqual(job["payload"]["total"], 1)
                    self.assertEqual([page], context.pages)
                    context.close()
            finally:
                browser.close()
