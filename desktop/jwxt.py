"""Persistent isolated Edge session owned by a single worker thread."""

import queue
import threading
import time
from contextlib import ExitStack, suppress
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as BrowserError

from companion import desktop_sync

from .auth import COOKIE_URLS, CredentialStore, is_auth_page, try_auto_login
from .personal import DEFAULT_TERM, earlier_terms, snapshot, term_label
from .runtime import browser_driver

HOME = "https://jwxt.xjtu.edu.cn/jwapp/sys/homeapp/index.do"


class NeedsInteractiveLogin(Exception):
    def __init__(self, reason: str, attempted: bool = False):
        super().__init__(reason)
        self.reason = reason
        self.attempted = attempted


def official(page):
    address = urlsplit(page.url)
    return (
        address.scheme == "https"
        and address.netloc == "jwxt.xjtu.edu.cn"
        and address.path.startswith("/jwapp/")
    )


def read_personal(
    page,
    cohort,
    notify,
    stopped,
    term=DEFAULT_TERM,
    *,
    credentials=None,
    headless=False,
    already_attempted=False,
):
    script = Path(__file__).with_name("academic.js").read_text("utf-8-sig")

    def read(action, query_term=None):
        if stopped.is_set() or not official(page):
            raise RuntimeError
        return page.evaluate(script, {"action": action, "term": query_term})

    def role():
        try:
            return official(page) and read("role")
        except BrowserError:
            return None

    if not role():
        notify(
            "正在使用本地登录态后台连接教务系统…"
            if headless
            else "请在独立 Edge 窗口完成交大统一身份认证，进入教务系统后自动同步。"
        )
        page.goto(HOME, wait_until="commit", timeout=45000)
        attempted = already_attempted
        submitted_at = None
        notified_human = False
        deadline = time.monotonic() + (14 if headless else 300)
        while not stopped.is_set() and time.monotonic() < deadline:
            page.wait_for_timeout(400)
            if official(page):
                student = role()
                if student:
                    break
                if student is False:
                    if headless:
                        raise NeedsInteractiveLogin(
                            "需要在教务系统切换到学生身份，正在打开官方窗口…",
                            attempted,
                        )
                    notify("请在教务系统切换到学生身份，应用会自动继续。")
                continue
            if is_auth_page(page.url):
                waiting = bool(submitted_at and time.monotonic() - submitted_at < 10.0)
                status, msg = try_auto_login(
                    page,
                    credentials,
                    already_attempted=attempted,
                    wait_for_redirect=waiting,
                )
                if status == "submitted":
                    attempted = True
                    submitted_at = time.monotonic()
                    if headless:
                        deadline = max(deadline, submitted_at + 12)
                    notify(msg)
                elif status == "needs_human":
                    if headless:
                        raise NeedsInteractiveLogin(msg, attempted)
                    if not notified_human and msg:
                        notified_human = True
                        notify(msg)
        else:
            if headless and not stopped.is_set():
                raise NeedsInteractiveLogin(
                    "后台自动登录超时，正在打开交大官方窗口…", attempted
                )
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
    def __init__(self, auth: CredentialStore | None = None):
        self.auth = auth
        self.events = queue.Queue()
        self.thread = None
        self._closing = []
        self.online = False
        self.visible = False

    def _ensure_worker(self):
        self._closing = [t for t in self._closing if t.is_alive()]
        if self.auth and self.auth.clear_pending.exists():
            raise OSError("上次清除尚未完成，请到账号管理中重试清除。")
        if self._closing:
            raise OSError("上一个登录窗口正在退出，请稍后重试。")
        if not self.thread or not self.thread.is_alive():
            self.online = False
            self.visible = False
            self.tasks = queue.Queue()
            self.stopped = threading.Event()
            self.events = queue.Queue()
            self.thread = threading.Thread(
                target=self._worker,
                args=(self.tasks, self.stopped, self.events),
                daemon=True,
            )
            self.thread.start()

    def refresh(self, cohort, term=DEFAULT_TERM):
        self._ensure_worker()
        self.tasks.put(("personal", cohort, term))

    def submit_catalog(self, job):
        self._ensure_worker()
        self.tasks.put(("catalog", job))
        return self.thread

    def close(self, wait=False):
        thread = self.thread
        if thread:
            self.stopped.set()
            self.tasks.put(None)
            self.thread = None
            self._closing.append(thread)
        if wait:
            for retiring in self._closing:
                retiring.join(timeout=4)
        self._closing = [t for t in self._closing if t.is_alive()]
        self.events = queue.Queue()
        self.online = False
        self.visible = False

    def clear_auth(self, *, session_only=False):
        if self.auth:
            self.auth.folder.mkdir(parents=True, exist_ok=True)
            self.auth.clear_pending.touch()
        self.close(wait=True)
        if self._closing:
            raise OSError("独立浏览器尚未完全退出")
        if self.auth:
            if session_only:
                self.auth.clear_session()
            else:
                self.auth.clear_all()

    def _save_cookies(self, context):
        if self.auth is None or context is None or self.auth.clear_pending.exists():
            return
        with suppress(BrowserError, OSError, ValueError):
            self.auth.save_cookies(context.cookies(list(COOKIE_URLS)))

    def _restore_cookies(self, context):
        if self.auth is None or context is None:
            return
        with suppress(BrowserError, OSError, ValueError):
            saved = self.auth.load_cookies()
            if saved:
                context.add_cookies(saved)

    def _launch(self, pw, *, headless: bool):
        if self.auth is not None:
            self.auth.profile_dir.mkdir(parents=True, exist_ok=True)
            for attempt in range(3):
                try:
                    context = pw.chromium.launch_persistent_context(
                        str(self.auth.profile_dir),
                        channel="msedge",
                        headless=headless,
                        no_viewport=True,
                        accept_downloads=False,
                    )
                    self._restore_cookies(context)
                    page = context.pages[0] if context.pages else context.new_page()
                    return None, context, page
                except BrowserError:
                    if attempt == 2:
                        raise
                    time.sleep(0.35)
        browser = pw.chromium.launch(channel="msedge", headless=headless)
        context = browser.new_context(no_viewport=True, accept_downloads=False)
        return browser, context, context.new_page()

    @staticmethod
    def _shutdown(browser, context):
        with suppress(BrowserError, OSError):
            if context is not None:
                context.close()
        with suppress(BrowserError, OSError):
            if browser is not None and browser.is_connected():
                browser.close()

    def _worker(self, tasks, stopped, events):
        def status(message):
            events.put(("status", message))

        browser = context = page = None
        is_headless = False

        def drop_context():
            nonlocal browser, context, page, is_headless
            self._save_cookies(context)
            self._shutdown(browser, context)
            browser = context = page = None
            is_headless = False
            self.visible = False

        pw = None
        try:
            with ExitStack() as drivers:
                while not stopped.is_set():
                    try:
                        item = tasks.get(timeout=0.25)
                    except queue.Empty:
                        if context is not None:
                            try:
                                page.wait_for_timeout(30)
                                alive = not page.is_closed() and bool(context.pages)
                            except BrowserError:
                                alive = False
                            if not alive:
                                drop_context()
                                self.online = False
                                events.put(("closed", None))
                        if context is None and pw is not None:
                            drivers.close()
                            pw = None
                        continue
                    if item is None:
                        return
                    kind = item[0]
                    if kind == "catalog" and item[1].get("cancelled"):
                        desktop_sync.update(item[1], finished=True)
                        continue
                    if pw is None:
                        try:
                            pw = drivers.enter_context(
                                browser_driver(self.auth.folder if self.auth else None)
                            )
                            drivers.callback(drop_context)
                        except Exception:  # noqa: BLE001 - report driver startup failure to both callers
                            message = (
                                "同步组件启动失败，请检查便携包完整性及本机可用空间。"
                            )
                            if kind == "catalog":
                                desktop_sync.update(
                                    item[1],
                                    state="error",
                                    message=message,
                                    finished=True,
                                )
                            else:
                                events.put(("error", message))
                            continue
                    if stopped.is_set():
                        return
                    if kind == "catalog" and item[1].get("cancelled"):
                        desktop_sync.update(item[1], finished=True)
                        continue
                    creds = self.auth.load() if self.auth is not None else None
                    can_headless = (
                        context is None
                        and self.auth is not None
                        and (self.auth.has_session() or creds is not None)
                    )
                    if kind == "personal":
                        _, cohort, term = item
                        try:
                            attempted = False
                            if context is None:
                                is_headless = can_headless
                                browser, context, page = self._launch(
                                    pw, headless=is_headless
                                )
                                self.visible = not is_headless
                            try:
                                data = read_personal(
                                    page,
                                    cohort,
                                    status,
                                    stopped,
                                    term,
                                    credentials=creds,
                                    headless=is_headless,
                                    already_attempted=attempted,
                                )
                            except NeedsInteractiveLogin as exc:
                                if stopped.is_set():
                                    return
                                status(exc.reason)
                                attempted = exc.attempted
                                drop_context()
                                time.sleep(0.25)
                                is_headless = False
                                browser, context, page = self._launch(
                                    pw, headless=False
                                )
                                self.visible = True
                                data = read_personal(
                                    page,
                                    cohort,
                                    status,
                                    stopped,
                                    term,
                                    credentials=creds,
                                    headless=False,
                                    already_attempted=attempted,
                                )
                            self._save_cookies(context)
                            if is_headless:
                                drop_context()
                                self.online = False
                            else:
                                self.online = True
                            if not stopped.is_set():
                                events.put(("done", data))
                        except Exception:  # noqa: BLE001 - no page contents or URLs
                            if is_headless:
                                drop_context()
                            if not stopped.is_set():
                                events.put(
                                    (
                                        "error",
                                        "教务读取未完成，原记录已保留。请检查网络、Edge 和学生身份，保持登录窗口打开后重试。",
                                    )
                                )
                    elif kind == "catalog":
                        _, job = item
                        if job.get("silent") and not (can_headless or self.online):
                            desktop_sync.update(
                                job, state="needs_interactive", finished=True
                            )
                            continue

                        def auth_cb(p, tried, waiting=False, creds=creds):
                            return try_auto_login(
                                p,
                                creds,
                                already_attempted=tried,
                                wait_for_redirect=waiting,
                            )

                        try:
                            if context is None:
                                is_headless = can_headless
                                browser, context, page = self._launch(
                                    pw, headless=is_headless
                                )
                                self.visible = not is_headless
                            if job.get("cancelled") or stopped.is_set():
                                if not self.online:
                                    drop_context()
                                continue
                            desktop_sync.run_browser_tasks(
                                job,
                                shared_context=context,
                                auth_fn=auth_cb,
                                headless=is_headless,
                            )
                            if (
                                is_headless
                                and job.get("state") == "needs_interactive"
                                and not job.get("cancelled")
                                and not stopped.is_set()
                                and not job.get("silent")
                            ):
                                tried = bool(job.get("auth_failed"))
                                drop_context()
                                if stopped.wait(0.25) or job.get("cancelled"):
                                    continue
                                is_headless = False
                                browser, context, page = self._launch(
                                    pw, headless=False
                                )
                                self.visible = True
                                desktop_sync.run_browser_tasks(
                                    job,
                                    shared_context=context,
                                    auth_fn=auth_cb,
                                    headless=False,
                                    already_attempted=tried,
                                )
                            self._save_cookies(context)
                            if is_headless or (
                                not self.online and job.get("state") != "done"
                            ):
                                drop_context()
                                self.online = False
                            elif job.get("state") == "done":
                                self.online = True
                        except Exception:  # noqa: BLE001
                            if is_headless or not self.online:
                                drop_context()
                            if job.get("state") != "done":
                                desktop_sync.update(
                                    job,
                                    state="error",
                                    message="无法完成同步，请检查 Edge 和网络连接。",
                                )
                        finally:
                            desktop_sync.update(job, finished=True)
        finally:
            self.online = False
            events.put(("closed", None))
