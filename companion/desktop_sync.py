"""Loopback-only companion. Official authentication stays in an isolated browser."""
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


def run_browser_tasks():
    # All Playwright operations live on one thread. No browser profile/cookies are imported.
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        while True:
            job = TASKS.get()
            update(job, state='error', message='请运行“启动同步助手.cmd”安装本地同步组件，再重新启动助手。')
    with sync_playwright() as pw:
        browser = context = page = None
        active = [None]

        def emit(source, event):
            job = active[0]
            if not job or job['cancelled']:
                return
            # Only the official course page may deliver allowlisted course results.
            address = urlsplit(source['frame'].url)
            if address.scheme != 'https' or address.hostname != 'xkfw.xjtu.edu.cn' or not address.path.endswith('/grablessons.do'):
                return
            if not isinstance(event, dict):
                return
            kind = event.get('type')
            if kind == 'progress':
                update(job, state='reading', message=str(event.get('message', ''))[:500])
            elif kind == 'result':
                payload = event.get('payload')
                if isinstance(payload, dict) and payload.get('complete') is True and len(json.dumps(payload)) < 12000000:
                    save_detail_cache(payload)
                    shared = publish_cloud_snapshot(payload)
                    update(job, state='done', message='课程已读取完成并已共享到所有网页设备。' if shared else '课程已读取完成；公共快照发布暂未成功，当前电脑仍可使用本次结果。', payload=payload, cloudPublished=shared)
            elif kind == 'error':
                update(job, state='error', message=str(event.get('message', '同步失败'))[:500])

        while True:
            try:
                job = TASKS.get(timeout=15 * 60)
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
                if not browser or not browser.is_connected():
                    update(job, state='opening', message='正在打开交大官方登录窗口…')
                    browser = pw.chromium.launch(channel='msedge', headless=False)
                    context = browser.new_context(no_viewport=True)
                    context.expose_binding('__xjtuPlannerEmit', emit)
                if page is None or page.is_closed():
                    page = context.new_page()
                    page.goto('https://xkfw.xjtu.edu.cn/', wait_until='domcontentloaded', timeout=60000)
                page.bring_to_front()
                update(job, state='login', message='请在交大官方窗口完成登录；如出现批次或校区选择，请选本学期兴庆校区。验证完成后自动同步。')
                injected = False
                tab_clicked = False
                deadline = time.monotonic() + TTL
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
                    official = address.scheme == 'https' and address.hostname == 'xkfw.xjtu.edu.cn' and address.path.endswith('/grablessons.do')
                    if official and not injected:
                        ready = page.evaluate("""() => {
                            if(typeof buildQueryTCParam!=='function'||typeof queryPublicCourse!=='function'||!document.getElementById('publicBody')) return false;
                            try {return JSON.parse(buildQueryTCParam('').querySetting).data.teachingClassType==='XGXK' && !!document.getElementById('publicSpan')?.innerText.trim();} catch {return false;}
                        }""")
                        if ready:
                            helper = (ROOT / 'school-helper.js').read_text(encoding='utf-8')
                            cache = json.dumps(load_detail_cache(), ensure_ascii=False)
                            page.evaluate('window.__xjtuPlannerDetailCache=' + cache + ';\n' + helper + '\n; xjtuSyncHelper("", true);')
                            injected = True
                        elif not tab_clicked:
                            # Choose a visible course-list navigation tab, never a course/action button.
                            tab = page.locator('a,li[role="tab"],button[role="tab"]').filter(has_text=re.compile(r'^\s*基础通识类[（(]核心[/／]选修[）)]\s*$'))
                            if tab.count() == 1 and tab.is_visible():
                                tab.click()
                                tab_clicked = True
                    if job['state'] in {'done', 'error'}:
                        # Remove only our panel. Keep the official session in memory for the next sync.
                        if injected:
                            page.evaluate("document.getElementById('xjtu-planner-sync-panel')?.remove()")
                        break
                    page.wait_for_timeout(500)
                else:
                    update(job, state='error', message='等待官方验证或读取课程超时，请重试。现有数据未改变。')
                    page.close()
                    page = None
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
