"""One temporary Edge context per login, owned by a single worker thread."""

import queue
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright

from companion import desktop_sync

from .personal import DEFAULT_TERM, earlier_terms, snapshot, term_label

HOME = "https://jwxt.xjtu.edu.cn/jwapp/sys/homeapp/index.do"


def official(page):
    address = urlsplit(page.url)
    return (
        address.scheme == "https"
        and address.netloc == "jwxt.xjtu.edu.cn"
        and address.path.startswith("/jwapp/")
    )


def read_personal(page, cohort, notify, stopped, term=DEFAULT_TERM):
    script = Path(__file__).with_name("academic.js").read_text("utf-8-sig")

    def read(action, term=None):
        if stopped.is_set() or not official(page):
            raise RuntimeError
        return page.evaluate(script, {"action": action, "term": term})

    def role():
        try:
            return official(page) and read("role")
        except BrowserError:
            return None

    if not role():
        notify("请在独立 Edge 窗口完成交大统一身份认证，进入教务系统后自动同步。")
        page.goto(HOME, wait_until="commit", timeout=45000)
        deadline = time.monotonic() + 300
        while not stopped.is_set() and time.monotonic() < deadline:
            page.wait_for_timeout(1200)
            if not official(page):
                continue
            student = role()
            if student:
                break
            if student is False:
                notify("请在教务系统切换到学生身份，应用会自动继续。")
        else:
            raise RuntimeError
    notify(f"正在读取 {term_label(term)} 个人课表…")
    current = read("schedule", term)
    notify("正在核对有效成绩与已修学分…")
    grades = read("grades")
    previous = {}
    for old_term in earlier_terms(cohort, grades, term):
        notify(f"正在核对历史课表  {old_term} …")
        previous[old_term] = read("schedule", old_term)
    if not role():
        raise RuntimeError
    return snapshot(current, grades, previous, term)


class Session:
    def __init__(self):
        self.events = queue.Queue()
        self.thread = None
        self.online = False

    def refresh(self, cohort, term=DEFAULT_TERM):
        if not self.thread or not self.thread.is_alive():
            self.online = False
            self.tasks = queue.Queue()
            self.stopped = threading.Event()
            self.events = queue.Queue()
            self.thread = threading.Thread(
                target=self._worker,
                args=(self.tasks, self.stopped, self.events),
                daemon=True,
            )
            self.thread.start()
        self.tasks.put((cohort, term))

    def submit_catalog(self, job):
        if self.online and self.thread and self.thread.is_alive():
            self.tasks.put(job)
            return self.thread
        return None

    def close(self):
        if self.thread:
            self.stopped.set()
            self.tasks.put(None)
            self.thread = None
        self.events = queue.Queue()
        self.online = False

    def _worker(self, tasks, stopped, events):
        def status(message):
            events.put(("status", message))

        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="msedge", headless=False)
                try:
                    context = browser.new_context(
                        no_viewport=True, accept_downloads=False
                    )
                    page = context.new_page()
                    while not stopped.is_set():
                        try:
                            item = tasks.get(timeout=0.25)
                        except queue.Empty:
                            page.wait_for_timeout(30)
                            if page.is_closed() or not browser.is_connected():
                                return
                            continue
                        if item is None:
                            return
                        if isinstance(item, dict):
                            try:
                                desktop_sync.run_browser_tasks(
                                    item, shared_context=context
                                )
                            finally:
                                desktop_sync.update(item, finished=True)
                            continue
                        cohort, term = item
                        data = read_personal(page, cohort, status, stopped, term)
                        if not stopped.is_set():
                            events.put(("done", data))
                finally:
                    if browser.is_connected():
                        browser.close()
        except Exception:  # noqa: BLE001 - no page contents or URLs in desktop errors
            if not stopped.is_set():
                events.put(
                    (
                        "error",
                        "教务读取未完成，原记录已保留。请检查网络、Edge 和学生身份，保持登录窗口打开后重试。",
                    )
                )
        finally:
            events.put(("closed", None))
