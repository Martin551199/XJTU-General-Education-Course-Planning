"""Windows DPAPI credential storage, persistent Edge profile, and XJTU CAS auto-login."""

import base64
import ctypes
import json
import os
import shutil
import tempfile
from ctypes import wintypes
from pathlib import Path
from urllib.parse import urlsplit

AUTH_HOSTS = ("login.xjtu.edu.cn", "org.xjtu.edu.cn")
COOKIE_URLS = (
    "https://login.xjtu.edu.cn",
    "https://org.xjtu.edu.cn",
    "https://jwxt.xjtu.edu.cn",
    "https://xkfw.xjtu.edu.cn",
)
CRED_FORMAT = "xjtu-planner-cred-dpapi"
SESSION_FORMAT = "xjtu-planner-session-dpapi"
CRED_VERSION = 1
_ENTROPY = b"XJTUCoursePlanner-Credentials-v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _make_blob(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data))
    return _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _dpapi_protect(data: bytes) -> bytes:
    if os.name != "nt":
        raise OSError("仅支持在 Windows 上使用 DPAPI 加密保存凭据")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _in_buf = _make_blob(data)
    ent_blob, _ent_buf = _make_blob(_ENTROPY)
    out_blob = _DataBlob()
    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "XJTUCoursePlanner",
        ctypes.byref(ent_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    ):
        raise OSError("Windows 凭据加密失败")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    if os.name != "nt":
        raise OSError("仅支持在 Windows 上解密 DPAPI 凭据")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _in_buf = _make_blob(data)
    ent_blob, _ent_buf = _make_blob(_ENTROPY)
    out_blob = _DataBlob()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    ):
        raise ValueError("无法解密本机保存的凭据")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(text.encode("utf-8"))
            f.close()
            os.replace(tmp, path)
        finally:
            f.close()
            tmp.unlink(missing_ok=True)


def mask_username(username: str) -> str:
    text = username.strip()
    if len(text) <= 2:
        return text[:1] + "***"
    if len(text) <= 5:
        return text[:1] + "***" + text[-1:]
    return text[:3] + "***" + text[-2:]


class CredentialStore:
    """Stores encrypted credentials and an isolated Edge profile in LOCALAPPDATA."""

    def __init__(self, folder: Path | str):
        self.folder = Path(folder)
        self.path = self.folder / "credentials.bin"
        self.session_path = self.folder / "session.bin"
        self.profile_dir = self.folder / "edge-profile"
        self.clear_pending = self.folder / "clear-session.pending"

    def hint(self) -> str:
        try:
            raw = json.loads(self.path.read_bytes())
            if (
                isinstance(raw, dict)
                and raw.get("format") == CRED_FORMAT
                and raw.get("version") == CRED_VERSION
                and isinstance(raw.get("blob"), str)
                and isinstance(raw.get("hint"), str)
                and raw["hint"].strip()
            ):
                return raw["hint"].strip()
        except (OSError, ValueError, TypeError):
            pass
        return ""

    def has_credentials(self) -> bool:
        return bool(self.hint())

    def has_session(self) -> bool:
        try:
            return self.session_path.is_file() or (
                self.profile_dir.is_dir() and any(self.profile_dir.iterdir())
            )
        except OSError:
            return False

    def save(self, username: str, password: str) -> None:
        u = username.strip()
        p = password
        if not u or not p:
            raise ValueError("请输入完整的 NetID/学号 和密码。")
        if len(u) > 200 or len(p) > 200:
            raise ValueError("账号或密码长度超出限制。")
        payload = json.dumps({"u": u, "p": p}, ensure_ascii=False).encode("utf-8")
        encrypted = _dpapi_protect(payload)
        envelope = {
            "format": CRED_FORMAT,
            "version": CRED_VERSION,
            "hint": mask_username(u),
            "blob": base64.b64encode(encrypted).decode("ascii"),
        }
        _atomic_write(self.path, json.dumps(envelope, ensure_ascii=False))

    def load(self) -> tuple[str, str] | None:
        try:
            raw = json.loads(self.path.read_bytes())
            if (
                not isinstance(raw, dict)
                or raw.get("format") != CRED_FORMAT
                or raw.get("version") != CRED_VERSION
                or not isinstance(raw.get("blob"), str)
            ):
                return None
            blob = base64.b64decode(raw["blob"], validate=True)
            data = json.loads(_dpapi_unprotect(blob).decode("utf-8"))
            u = data.get("u", "")
            p = data.get("p", "")
            if isinstance(u, str) and isinstance(p, str) and u and p:
                return u, p
        except (OSError, ValueError, TypeError):
            return None
        return None

    def save_cookies(self, cookies: list[dict]) -> None:
        kept = []
        for c in cookies:
            if not isinstance(c, dict):
                continue
            domain = str(c.get("domain", "")).lstrip(".").lower()
            if not (domain == "xjtu.edu.cn" or domain.endswith(".xjtu.edu.cn")):
                continue
            name, value = c.get("name"), c.get("value")
            if not isinstance(name, str) or not isinstance(value, str) or not name:
                continue
            item = {
                "name": name,
                "value": value,
                "domain": c["domain"],
                "path": c.get("path") or "/",
                "httpOnly": bool(c.get("httpOnly")),
                "secure": bool(c.get("secure")),
            }
            if isinstance(c.get("expires"), (int, float)) and c["expires"] > 0:
                item["expires"] = c["expires"]
            if c.get("sameSite") in ("Strict", "Lax", "None"):
                item["sameSite"] = c["sameSite"]
            kept.append(item)
        if not kept:
            return
        payload = json.dumps(kept, ensure_ascii=False).encode("utf-8")
        encrypted = _dpapi_protect(payload)
        envelope = {
            "format": SESSION_FORMAT,
            "version": CRED_VERSION,
            "blob": base64.b64encode(encrypted).decode("ascii"),
        }
        _atomic_write(self.session_path, json.dumps(envelope, ensure_ascii=False))

    def load_cookies(self) -> list[dict]:
        try:
            raw = json.loads(self.session_path.read_bytes())
            if (
                not isinstance(raw, dict)
                or raw.get("format") != SESSION_FORMAT
                or raw.get("version") != CRED_VERSION
                or not isinstance(raw.get("blob"), str)
            ):
                return []
            blob = base64.b64decode(raw["blob"], validate=True)
            data = json.loads(_dpapi_unprotect(blob).decode("utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, ValueError, TypeError):
            return []

    def clear_credentials(self) -> None:
        self.path.unlink(missing_ok=True)

    def clear_session(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.clear_pending.touch()
        self.session_path.unlink(missing_ok=True)
        if self.profile_dir.exists():
            shutil.rmtree(self.profile_dir)
        if self.session_path.exists() or self.profile_dir.exists():
            raise OSError("浏览器登录态尚未清除")
        self.clear_pending.unlink(missing_ok=True)

    def clear_all(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.clear_pending.touch()
        self.clear_credentials()
        if self.path.exists():
            raise OSError("登录账号尚未清除")
        self.clear_session()


def is_auth_page(url: str) -> bool:
    address = urlsplit(url)
    return address.scheme == "https" and address.netloc in AUTH_HOSTS


def inspect_auth_page(page) -> str:
    """Classify the current XJTU CAS page without touching non-XJTU hosts."""
    if not is_auth_page(page.url):
        return "other"
    try:
        return page.evaluate(
            """() => {
              const vis = el => !!(el && (el.offsetWidth || el.offsetHeight));
              const body = (document.body?.innerText || '').trim();
              if (document.querySelector('input[name="secState"]') || /选择安全认证|二次认证|Safety Verify/i.test(document.title + ' ' + body)) {
                return 'mfa';
              }
              if ([...document.querySelectorAll('.account-wrap')].some(vis)) {
                return 'account_choice';
              }
              if ([...document.querySelectorAll('.el-alert--error, .el-message--error, [role="alert"]')].some(el => vis(el) && (el.innerText || '').trim())) {
                return 'error';
              }
              const captchaInputs = [...document.querySelectorAll('input')].filter(el => vis(el) && /验证码|captcha/i.test((el.placeholder || '') + ' ' + (el.name || '') + ' ' + (el.id || '')));
              const dialogs = [...document.querySelectorAll('.el-dialog')].filter(el => vis(el) && /验证|安全|滑块|拼图/.test(el.innerText || ''));
              if (captchaInputs.length || dialogs.length) {
                return 'captcha';
              }
              const hasPwd = [...document.querySelectorAll('input[type="password"]')].length > 0;
              const hasPwdTab = [...document.querySelectorAll('li.el-menu-item, [role="tab"], a, span')].some(el => vis(el) && /账号密码登录/.test((el.innerText || '').trim()));
              return (hasPwd || hasPwdTab) ? 'login' : 'loading';
            }"""
        )
    except Exception:  # noqa: BLE001 - page may be mid-navigation
        return "loading"


def try_auto_login(
    page,
    credentials: tuple[str, str] | None,
    *,
    already_attempted: bool = False,
    wait_for_redirect: bool = False,
) -> tuple[str, str]:
    """Attempt at most one password login on official XJTU CAS pages.

    Returns (status, message) where status is one of:
    - "not_auth": page is not on XJTU CAS
    - "loading": CAS page still loading or redirecting after submit
    - "submitted": filled credentials and clicked login once
    - "needs_human": requires manual action (no creds, captcha, MFA, error, or timed out)
    """
    state = inspect_auth_page(page)
    if state == "other":
        return "not_auth", ""
    if state == "loading":
        return "loading", ""
    if state == "mfa":
        return "needs_human", "交大统一认证需要二次验证，请在官方窗口手动完成。"
    if state == "account_choice":
        return "needs_human", "检测到多个交大身份账号，请在官方窗口手动选择。"
    if state == "captcha":
        return "needs_human", "交大统一认证需要验证码验证，请在官方窗口手动完成。"
    if state == "error":
        return (
            "needs_human",
            "自动登录未通过（账号或密码可能已变更），请在官方窗口核对后手动登录。",
        )
    if not credentials:
        return "needs_human", "请在交大官方窗口完成登录。"
    if already_attempted:
        if wait_for_redirect:
            return "loading", ""
        return (
            "needs_human",
            "已尝试自动登录；如需验证码、二次验证或重新核对密码，请在官方窗口手动完成。",
        )
    username, password = credentials
    try:
        pwd_visible = page.locator("input[type='password']:visible")
        if pwd_visible.count() == 0:
            tab = page.locator("li.el-menu-item:visible", has_text="账号密码登录")
            if tab.count() > 0:
                tab.first.click(timeout=2000)
                page.wait_for_timeout(250)
        if inspect_auth_page(page) != "login":
            return "needs_human", "需要验证码或额外安全验证，请在官方窗口手动完成。"
        if page.locator("input[type='password']:visible").count() == 0:
            return "loading", ""
        form = page.locator("form").filter(
            has=page.locator("input[type='password']:visible")
        )
        scope = form.first if form.count() > 0 else page
        user_input = scope.locator(
            "input[type='text']:visible, input:not([type]):visible"
        ).first
        pwd_input = scope.locator("input[type='password']:visible").first
        submit = scope.locator(
            "button.login-btn:visible, button[type='submit']:visible, input[type='submit']:visible"
        )
        if submit.count() == 0:
            submit = scope.locator("button:visible", has_text="登录")
        if user_input.count() == 0 or pwd_input.count() == 0 or submit.count() == 0:
            return "needs_human", "未识别到登录表单，请在官方窗口手动登录。"
        user_input.fill(username, timeout=3000)
        pwd_input.fill(password, timeout=3000)
        page.wait_for_timeout(120)
        if inspect_auth_page(page) != "login":
            return "needs_human", "需要验证码或额外安全验证，请在官方窗口手动完成。"
        submit.first.click(timeout=3000)
        return "submitted", "已使用本机加密保存的账号自动提交登录，正在等待交大认证…"
    except Exception:  # noqa: BLE001 - never leak credentials in error strings
        return "needs_human", "自动填表未完成，请在官方窗口手动登录。"
