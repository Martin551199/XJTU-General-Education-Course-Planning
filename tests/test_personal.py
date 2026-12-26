"""Synthetic school responses only. The Edge integration intercepts every request."""

import json
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from desktop.account import Account
from desktop.app import Window
from desktop.jwxt import read_personal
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
