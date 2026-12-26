"""Loopback-only companion. Official authentication stays in an isolated browser."""
from contextlib import nullcontext
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit
import hashlib, hmac, json, queue, re, secrets, threading, time, urllib.error, urllib.request, webbrowser

ROOT = Path(__file__).resolve().parent
PORT = 8768
ORIGIN = f'http://127.0.0.1:{PORT}'
ALLOWED_PARENTS = {'https://xjtu-general-course-planner.martin090519.chatgpt.site',
                   'http://127.0.0.1:8766', 'http://localhost:8766', 'http://127.0.0.1:8767'}
JOBS = {}
LOCK = threading.Lock()
TASKS = queue.Queue()
TTL = 20 * 60
COURSE_PAGES = ('/grablessons.do', '/curriculavariable.do')
CLOUD_SYNC_URL = 'https://xjtu-general-course-planner.martin090519.chatgpt.site/api/sync/latest'
CLOUD_SYNC_KEY = ROOT / 'data' / 'cloud-sync.key'
DETAIL_CACHE = ROOT / 'data' / 'sync-detail-cache.json'


def load_detail_cache():
    cache = {}
    sources = [ROOT / 'data' / 'catalog.json', DETAIL_CACHE]
    for path in sources:
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
            rows = raw.get('courses', []) if isinstance(raw, dict) and isinstance(raw.get('courses'), list) else []
            if path == DETAIL_CACHE and isinstance(raw, dict) and isinstance(raw.get('details'), dict):
                rows = [dict(value, code=code) for code, value in raw['details'].items() if isinstance(value, dict)]
            for row in rows:
                code = row.get('code', '')
                if not isinstance(code, str) or not re.fullmatch(r'[A-Z]+\d+', code):
                    continue
                cache[code] = {
                    'department': str(row.get('department', ''))[:200],
                    'exam': str(row.get('exam', ''))[:200],
                    'detailText': str(row.get('detailText', ''))[:60000],
                }
        except (OSError, ValueError, TypeError):
            continue
    return cache


def save_detail_cache(payload):
    try:
        details = load_detail_cache()
        for row in payload.get('courses', []):
            code = row.get('code', '') if isinstance(row, dict) else ''
            if re.fullmatch(r'[A-Z]+\d+', code) and any(row.get(key) for key in ('department', 'exam', 'detailText')):
                details[code] = {key: str(row.get(key, ''))[:60000 if key == 'detailText' else 200]
                                 for key in ('department', 'exam', 'detailText')}
        DETAIL_CACHE.parent.mkdir(exist_ok=True)
        temp = DETAIL_CACHE.with_suffix('.tmp')
        temp.write_text(json.dumps({'version': 1, 'details': details}, ensure_ascii=False), encoding='utf-8')
        temp.replace(DETAIL_CACHE)
    except (OSError, ValueError, TypeError):
        pass


def publish_cloud_snapshot(payload):
    try:
        secret = CLOUD_SYNC_KEY.read_text(encoding='utf-8').strip()
        if len(secret) < 32 or len(secret) > 512:
            return False
        body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        timestamp = str(int(time.time()))
        signature = hmac.new(secret.encode('utf-8'), timestamp.encode('ascii') + b'.' + body, hashlib.sha256).hexdigest()
        request = urllib.request.Request(CLOUD_SYNC_URL, data=body, method='POST', headers={
            'Content-Type': 'application/json',
            'X-Sync-Timestamp': timestamp,
            'X-Sync-Signature': signature,
            'User-Agent': 'XJTU-General-Course-Planner/1.4',
        })
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.load(response)
        return result.get('published') is True
    except (OSError, ValueError, TypeError, urllib.error.URLError):
        return False


def update(job, **fields):
    with LOCK:
        job.update(fields)


def _advance_xkfw_entry(page, *, batch_confirmed=False, course_btn_clicked=False):
    """Auto-select a theory batch and click #courseBtn on xkfw.xjtu.edu.cn/index.do."""
    try:
        return page.evaluate(
            """([batchConfirmed, courseClicked]) => {
              const vis = el => !!(el && (el.offsetWidth || el.offsetHeight));
              const radios = [...document.querySelectorAll('input.cv-electiveBatch-select')].filter(vis);
              if (radios.length) {
                if (batchConfirmed) return 'waiting_modal';
                const parsed = radios.map(r => {
                  try { return {el: r, data: JSON.parse(r.getAttribute('data-value') || '{}')}; }
                  catch { return {el: r, data: {}}; }
                });
                const theory = parsed.filter(x => String(x.data.batchType || '') !== '02');
                const target = theory[0] || parsed[0];
                if (!target.el.checked) {
                  target.el.click();
                  return 'selected_radio';
                }
                const notice = document.querySelector('.electiveBatchXznr.cv-show');
                if (notice && vis(notice)) {
                  const agreed = document.querySelector('.electiveBatchXznr #tyxz-input');
                  if (!agreed || !agreed.checked) return 'needs_notice';
                }
                const okBtn =
                  [...document.querySelectorAll('.bh-btn-primary')].find(el => vis(el) && (el.innerText || '').trim() === '确定') ||
                  [...document.querySelectorAll('button, a, .bh-btn')].find(el => vis(el) && (el.innerText || '').trim() === '确定');
                if (okBtn) {
                  okBtn.click();
                  return 'confirmed_batch';
                }
                return 'waiting_modal';
              }
              if (courseClicked) return 'idle';
              const btn = document.getElementById('courseBtn');
              if (btn && vis(btn) && !btn.disabled && !btn.getAttribute('disabled')) {
                const text = (btn.innerText || '').trim();
                if (text === '开始选课' || text === '查看选课') {
                  btn.click();
                  return 'clicked_course_btn';
                }
              }
              return 'idle';
            }""",
            [batch_confirmed, course_btn_clicked],
        )
    except Exception:
        return 'idle'


def run_browser_tasks(
    local_job=None,
    shared_context=None,
    *,
    auth_fn=None,
    headless=False,
    already_attempted=False,
):
    # All Playwright operations live on one thread. No browser profile/cookies are imported.
    try:
        from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
    except ImportError:
        if local_job is not None:
            update(local_job, state='error', message='缺少 Playwright，请安装桌面端依赖。')
            return
        while True:
            job = TASKS.get()
            update(job, state='error', message='请运行“启动同步助手.cmd”安装本地同步组件，再重新启动助手。')
    if shared_context is not None and local_job is None:
        raise ValueError('Shared Edge context is only for local updates')
    with (sync_playwright() if shared_context is None else nullcontext()) as pw:
        browser = context = page = None
        active = [None]

        def emit(source, event):
            job = active[0]
            if not job or job['cancelled']:
                return
            # Only the official course page may deliver allowlisted course results.
            address = urlsplit(source['frame'].url)
            if address.scheme != 'https' or address.netloc != 'xkfw.xjtu.edu.cn' or not address.path.endswith(COURSE_PAGES):
                return
            if not isinstance(event, dict):
                return
            kind = event.get('type')
            if kind == 'progress':
                state = 'details' if event.get('phase') == 'details' else 'reading'
                update(job, state=state, message=str(event.get('message', ''))[:500])
            elif kind == 'result':
                payload = event.get('payload')
                if isinstance(payload, dict) and payload.get('complete') is True and len(json.dumps(payload)) < 12000000:
                    if local_job is not None:
                        update(job, state='done', message='课程读取完成，请核对本机更新。', payload=payload)
                        return
                    save_detail_cache(payload)
                    shared = publish_cloud_snapshot(payload)
                    update(job, state='done', message='课程已读取完成并已共享到所有网页设备。' if shared else '课程已读取完成；公共快照发布暂未成功，当前电脑仍可使用本次结果。', payload=payload, cloudPublished=shared)
            elif kind == 'error':
                update(job, state='error', message=str(event.get('message', '同步失败'))[:500])

        while True:
            try:
                job = local_job if local_job is not None else TASKS.get(timeout=15 * 60)
            except queue.Empty:
                if browser:
                    try:
                        browser.close()
                    except Exception:
                        pass
                browser = context = page = None
                continue
            active[0] = job
            try:
                if shared_context is not None:
                    context = shared_context
                elif not browser or not browser.is_connected():
                    update(job, state='opening', message='正在打开交大官方登录窗口…')
                    browser = pw.chromium.launch(channel='msedge', headless=False)
                    context = browser.new_context(no_viewport=True)
                    context.expose_binding('__xjtuPlannerEmit', emit)
                if page is None or page.is_closed():
                    page = context.new_page()
                    if shared_context is not None:
                        page.expose_binding('__xjtuPlannerEmit', emit)
                    page.goto('https://xkfw.xjtu.edu.cn/', wait_until='domcontentloaded', timeout=60000)
                if not headless:
                    page.bring_to_front()
                update(
                    job,
                    state='login',
                    message=(
                        '正在后台自动登录并打开选课系统…'
                        if headless
                        else '请在交大官方窗口完成登录；如出现批次或校区选择，请选择要规划的学期和兴庆校区。验证完成后自动同步。'
                    ),
                )
                def trim_detail_assets(route):
                    try:
                        req = route.request
                        if req.resource_type in ('image', 'media', 'font') and 'coursedetail.do' in (req.frame.url or ''):
                            route.abort()
                            return
                    except Exception:
                        pass
                    route.fallback()
                route_installed = False
                try:
                    context.route('**/*', trim_detail_assets)
                    route_installed = True
                except Exception:
                    pass
                injected = False
                tab_clicked = False
                skip_sent = False
                auth_attempted = already_attempted
                submitted_at = None
                xkfw_splash_since = None
                batch_confirmed = False
                course_btn_clicked = False
                human_notified = False
                waiting_since = None
                headless_deadline = time.monotonic() + 18
                deadline = time.monotonic() + TTL
                try:
                    while time.monotonic() < deadline:
                        if job['cancelled']:
                            update(job, state='cancelled', message='已取消同步，现有课程未改变。')
                            if not page.is_closed():
                                page.close()
                            page = None
                            break
                        if page.is_closed():
                            raise RuntimeError('window_closed')
                        address = urlsplit(page.url)
                        official = address.scheme == 'https' and address.netloc == 'xkfw.xjtu.edu.cn' and address.path.endswith(COURSE_PAGES)
                        if not official and auth_fn is not None and not injected:
                            waiting = bool(submitted_at and time.monotonic() - submitted_at < 10.0)
                            status_code, msg = auth_fn(page, auth_attempted, waiting)
                            if status_code == 'submitted':
                                auth_attempted = True
                                submitted_at = time.monotonic()
                                headless_deadline = max(headless_deadline, submitted_at + 14)
                                update(job, state='login', message=msg, auth_attempted=True)
                            elif status_code == 'needs_human':
                                if headless:
                                    update(
                                        job,
                                        state='needs_interactive',
                                        message=msg,
                                        auth_attempted=auth_attempted,
                                        auth_failed=auth_attempted,
                                    )
                                    break
                                if not human_notified and msg:
                                    human_notified = True
                                    update(job, state='login', message=msg, auth_attempted=auth_attempted)
                        if not official and not injected and address.scheme == 'https' and address.netloc == 'xkfw.xjtu.edu.cn':
                            if xkfw_splash_since is None:
                                xkfw_splash_since = time.monotonic()
                            entry = _advance_xkfw_entry(
                                page,
                                batch_confirmed=batch_confirmed,
                                course_btn_clicked=course_btn_clicked,
                            )
                            if entry == 'confirmed_batch':
                                batch_confirmed = True
                                xkfw_splash_since = time.monotonic()
                                update(job, state='login', message='已自动选择选课轮次，正在进入选课页面…')
                            elif entry == 'clicked_course_btn':
                                course_btn_clicked = True
                                xkfw_splash_since = time.monotonic()
                                update(job, state='login', message='已自动点击进入选课页面，正在加载通识课列表…')
                            elif entry == 'needs_notice':
                                if headless:
                                    update(
                                        job,
                                        state='needs_interactive',
                                        message='选课系统有待确认的选课须知，正在打开交大官方窗口…',
                                        auth_attempted=auth_attempted,
                                        auth_failed=False,
                                    )
                                    break
                                if not human_notified:
                                    human_notified = True
                                    update(job, state='login', message='请在学校窗口阅读并勾选选课须知，点「确定」后将自动继续。')
                            elif headless and time.monotonic() - xkfw_splash_since > 8:
                                update(
                                    job,
                                    state='needs_interactive',
                                    message='选课系统需要手动确认批次或校区，正在打开交大官方窗口…',
                                    auth_attempted=auth_attempted,
                                    auth_failed=False,
                                )
                                break
                        if headless and not injected and time.monotonic() > headless_deadline:
                            update(
                                job,
                                state='needs_interactive',
                                message='后台自动登录或进入选课超时，正在打开交大官方窗口…',
                                auth_attempted=auth_attempted,
                                auth_failed=False,
                            )
                            break
                        if official and not injected:
                            if waiting_since is None:
                                waiting_since = time.monotonic()
                                update(job, state='category', message='已进入选课系统。请确认顶部「基础通识类（核心/选修）」已选中，列表加载后自动读取，无需点击选课。')
                            ready = page.evaluate("""() => {
                                if(typeof buildQueryTCParam!=='function'||typeof queryPublicCourse!=='function'||!document.getElementById('publicBody')) return false;
                                try {return JSON.parse(buildQueryTCParam('').querySetting).data.teachingClassType==='XGXK' && !!document.getElementById('publicSpan')?.innerText.trim();} catch {return false;}
                            }""")
                            if ready:
                                update(job, state='reading', message='已识别基础通识列表，正在读取全部教学班…')
                                helper = (ROOT / 'school-helper.js').read_text(encoding='utf-8')
                                cache = json.dumps(local_job.get("details", {}) if local_job is not None else load_detail_cache(), ensure_ascii=False)
                                page.evaluate('window.__xjtuPlannerDetailCache=' + cache + ';\n' + helper + '\n; xjtuSyncHelper("", true);')
                                injected = True
                            elif time.monotonic() - waiting_since > 45:
                                update(job, state='error', message='未识别到可读取的通识列表。请确认选课批次已开放并进入「基础通识类（核心/选修）」。若列表可见仍未同步，当前页面的查询方式可能不同，原课程库已保留。')
                            elif not tab_clicked:
                                # Choose a visible course-list navigation tab, never a course/action button.
                                tab = page.get_by_text(re.compile(r'^\s*基础通识类\s*[（(]\s*核心\s*[/／]\s*选修\s*[）)]\s*$'))
                                if tab.count() == 1 and tab.is_visible():
                                    tab_clicked = True
                                    try:
                                        tab.click(timeout=2000)
                                    except PlaywrightTimeout:
                                        update(job, state='category', message='请手动点击顶部「基础通识类（核心/选修）」，加载后将自动读取。')
                        if injected and job.get('skip_details') and not skip_sent:
                            skip_sent = True
                            try:
                                page.evaluate('window.__xjtuPlannerSkipDetails = true;')
                            except Exception:
                                pass
                        if job['state'] in {'done', 'error'}:
                            # Remove only our panel. Keep the official session in memory for the next sync.
                            if injected:
                                page.evaluate("document.getElementById('xjtu-planner-sync-panel')?.remove()")
                            break
                        page.wait_for_timeout(200)
                    else:
                        update(job, state='error', message='等待官方验证或读取课程超时，请重试。现有数据未改变。')
                        page.close()
                        page = None
                finally:
                    if route_installed:
                        try:
                            context.unroute('**/*', trim_detail_assets)
                        except Exception:
                            pass
            except Exception:
                update(job, state='error', message='官方窗口已关闭、网络连接失败或 Edge 无法启动。请保留官方窗口后重试；首次请运行“启动同步助手.cmd”。')
                try:
                    if page and not page.is_closed():
                        page.close()
                except Exception:
                    pass
                page = None
            finally:
                active[0] = None
            if local_job is not None:
                if shared_context is not None and page and not page.is_closed():
                    page.close()
                if browser and browser.is_connected():
                    browser.close()
                return


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, obj, status=200):
        blob = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(blob)

    def valid_host(self):
        return self.headers.get('Host') == f'127.0.0.1:{PORT}'

    def do_GET(self):
        if not self.valid_host():
            self.reply({'error': 'host_not_allowed'}, 403)
            return
        path = urlsplit(self.path).path
        if path == '/health':
            body = b'{"app":"xjtu-planner-sync","version":2}'
            self.send_response(200)
            parent = self.headers.get('Origin')
            if parent in ALLOWED_PARENTS:
                self.send_header('Access-Control-Allow-Origin', parent)
                self.send_header('Vary', 'Origin')
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)
        elif path == '/sync.html':
            body = (ROOT / 'desktop-sync.html').read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.end_headers()
            self.wfile.write(body)
        else:
            self.reply({'error': 'not_found'}, 404)

    def do_POST(self):
        if not self.valid_host() or self.headers.get('Origin') != ORIGIN or self.headers.get('Content-Type') != 'application/json':
            self.reply({'error': 'origin_not_allowed'}, 403)
            return
        try:
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size < 2000:
                raise ValueError()
            obj = json.loads(self.rfile.read(size))
            if not isinstance(obj, dict):
                raise ValueError()
            nonce = obj.get('nonce', '')
            if not isinstance(nonce, str) or not re.fullmatch('[a-f0-9]{32}', nonce):
                raise ValueError()
            path = urlsplit(self.path).path
            with LOCK:
                now = time.monotonic()
                for key in list(JOBS):
                    if now - JOBS[key]['created'] > TTL + 300:
                        del JOBS[key]
                job = JOBS.get(nonce)
                if path == '/start':
                    if obj.get('parent') not in ALLOWED_PARENTS:
                        self.reply({'error': 'parent_not_allowed'}, 403)
                        return
                    if job is None:
                        if any(j['state'] not in {'done', 'error', 'cancelled'} for j in JOBS.values()):
                            self.reply({'error': '另一个同步正在进行，请在原窗口完成或取消。'}, 409)
                            return
                        job = {'state': 'opening', 'message': '正在打开官方窗口…', 'created': now, 'cancelled': False}
                        JOBS[nonce] = job
                        TASKS.put(job)
                elif path == '/cancel' and job:
                    job['cancelled'] = True
                    job.pop('payload', None)
                elif path == '/ack' and job:
                    job.pop('payload', None)
                elif path != '/status':
                    self.reply({'error': 'not_found'}, 404)
                    return
                if not job:
                    self.reply({'error': '任务已过期，请从选课手册重新同步。'}, 404)
                    return
                self.reply({k: job[k] for k in ('state', 'message', 'payload') if k in job})
        except (ValueError, TypeError):
            self.reply({'error': 'invalid_request'}, 400)


def main():
    try:
        server = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    except OSError:
        return
    threading.Thread(target=run_browser_tasks, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
