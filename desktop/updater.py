"""GitHub Releases update checker and Windows portable self-updater."""

from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QMessageBox,
    QProgressBar,
    QTextEdit,
    QVBoxLayout,
)

from .ui import ACCENT, MUTE, box, button, label, muted, row

APP_VERSION = "2.1.0"
REPO = "Martin551199/XJTU-General-Education-Course-Planning"
RELEASES_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
ASSET_NAME = "西交通识选课规划-Windows-x64.zip"
EXE_NAME = "西交通识选课规划.exe"
INTERNAL_DIR = "_internal"
CHECK_TIMEOUT = 8
DOWNLOAD_TIMEOUT = 30
CHUNK_SIZE = 64 * 1024
MAX_ZIP_BYTES = 350 * 1024 * 1024

_SEMVER_RE = re.compile(
    r"^\s*[vV]?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?"
)

_APPLY_PS1 = r"""param([Parameter(Mandatory=$true)][string]$PlanPath)
$ErrorActionPreference = 'Stop'

function Write-Log([string]$msg) {
    if ($script:LogPath) {
        $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
        Add-Content -Path $script:LogPath -Value "[$ts] $msg" -Encoding UTF8 -ErrorAction SilentlyContinue
    }
}

$plan = Get-Content -Path $PlanPath -Raw -Encoding UTF8 | ConvertFrom-Json
$script:LogPath = [string]$plan.logPath
$targetPid = [int]$plan.pid
$installDir = [string]$plan.installDir
$payloadDir = [string]$plan.payloadDir
$stageDir = [string]$plan.stageDir
$exeName = [string]$plan.exeName
$internalDir = [string]$plan.internalDir
$zipPath = [string]$plan.zipPath
$relaunch = [bool]$plan.relaunch
$silentOnError = [bool]$plan.silentOnError

Write-Log "Updater started for PID $targetPid -> $installDir"

if ($targetPid -gt 0) {
    for ($i = 0; $i -lt 60; $i++) {
        if (-not (Get-Process -Id $targetPid -ErrorAction SilentlyContinue)) {
            break
        }
        Start-Sleep -Milliseconds 500
    }
}
Start-Sleep -Milliseconds 400

$backupDir = Join-Path $installDir ("_update_backup_" + (Get-Date -Format 'yyyyMMddHHmmss'))
$exeDest = Join-Path $installDir $exeName
$internalDest = Join-Path $installDir $internalDir
$exeSrc = Join-Path $payloadDir $exeName
$internalSrc = Join-Path $payloadDir $internalDir
$movedExe = $false
$movedInternal = $false

try {
    if (-not (Test-Path -LiteralPath $exeSrc) -or -not (Test-Path -LiteralPath $internalSrc)) {
        throw "Extracted update payload is incomplete."
    }
    New-Item -ItemType Directory -Path $backupDir -Force | Out-Null

    if (Test-Path -LiteralPath $exeDest) {
        for ($try = 0; $try -lt 15; $try++) {
            try {
                Move-Item -LiteralPath $exeDest -Destination (Join-Path $backupDir $exeName) -Force
                $movedExe = $true
                break
            } catch {
                if ($try -eq 14) { throw }
                Start-Sleep -Milliseconds 500
            }
        }
    }

    if (Test-Path -LiteralPath $internalDest) {
        for ($try = 0; $try -lt 15; $try++) {
            try {
                Move-Item -LiteralPath $internalDest -Destination (Join-Path $backupDir $internalDir) -Force
                $movedInternal = $true
                break
            } catch {
                if ($try -eq 14) { throw }
                Start-Sleep -Milliseconds 500
            }
        }
    }

    Copy-Item -LiteralPath $exeSrc -Destination $exeDest -Force
    Copy-Item -LiteralPath $internalSrc -Destination $internalDest -Recurse -Force
    Write-Log "Replacement completed successfully."

    Remove-Item -LiteralPath $backupDir -Recurse -Force -ErrorAction SilentlyContinue
    if ($stageDir -and (Test-Path -LiteralPath $stageDir)) {
        Remove-Item -LiteralPath $stageDir -Recurse -Force -ErrorAction SilentlyContinue
    } else {
        Remove-Item -LiteralPath $payloadDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    if ($zipPath -and (Test-Path -LiteralPath $zipPath)) {
        Remove-Item -LiteralPath $zipPath -Force -ErrorAction SilentlyContinue
    }
    if ($relaunch -and (Test-Path -LiteralPath $exeDest)) {
        Start-Process -FilePath $exeDest -WorkingDirectory $installDir
        Write-Log "Relaunched $exeDest"
    }
} catch {
    $errMsg = $_.Exception.Message
    Write-Log "Update failed: $errMsg; rolling back."
    if ($movedExe -and (Test-Path -LiteralPath (Join-Path $backupDir $exeName))) {
        Remove-Item -LiteralPath $exeDest -Force -ErrorAction SilentlyContinue
        Move-Item -LiteralPath (Join-Path $backupDir $exeName) -Destination $exeDest -Force -ErrorAction SilentlyContinue
    }
    if ($movedInternal -and (Test-Path -LiteralPath (Join-Path $backupDir $internalDir))) {
        Remove-Item -LiteralPath $internalDest -Recurse -Force -ErrorAction SilentlyContinue
        Move-Item -LiteralPath (Join-Path $backupDir $internalDir) -Destination $internalDest -Force -ErrorAction SilentlyContinue
    }
    Remove-Item -LiteralPath $backupDir -Recurse -Force -ErrorAction SilentlyContinue
    if (-not $silentOnError) {
        try {
            $wshell = New-Object -ComObject WScript.Shell
            $null = $wshell.Popup("自动更新失败，已自动回滚到原版本。`n原因：$errMsg`n详情见日志：$($script:LogPath)", 0, "西交通识选课规划 · 更新失败", 48)
        } catch {}
    }
    exit 1
} finally {
    Remove-Item -LiteralPath $PlanPath -Force -ErrorAction SilentlyContinue
}
"""


@dataclass(frozen=True)
class ReleaseInfo:
    tag: str
    version: str
    title: str
    notes: str
    html_url: str
    published_at: str
    asset_name: str
    download_url: str
    size: int
    sha256: str = ""


class UpdateCancelled(Exception):
    """Raised when the user cancels an in-progress update download."""


def normalize_version(text: str) -> str:
    text = (text or "").strip()
    if text[:1] in ("v", "V"):
        text = text[1:].strip()
    return text


def parse_version(text: str) -> tuple[tuple[int, ...], int, str]:
    """Return a sortable key: (numeric_parts, is_stable, prerelease)."""
    match = _SEMVER_RE.match(text or "")
    if not match:
        raise ValueError(f"无法解析版本号：{text!r}")
    parts = [int(g) for g in match.groups()[:4] if g is not None]
    while len(parts) < 3:
        parts.append(0)
    pre = match.group(5) or ""
    return (tuple(parts), 0 if pre else 1, pre)


def is_newer(remote_tag: str, current: str = APP_VERSION) -> bool:
    try:
        return parse_version(remote_tag) > parse_version(current)
    except ValueError:
        return False


def format_size(num_bytes: int) -> str:
    if num_bytes <= 0:
        return "未知大小"
    mb = num_bytes / (1024 * 1024)
    if mb >= 1:
        return f"{mb:.1f} MB"
    kb = num_bytes / 1024
    return f"{kb:.0f} KB"


def format_date(iso_text: str) -> str:
    if not iso_text:
        return ""
    try:
        return datetime.fromisoformat(iso_text).astimezone().strftime("%Y-%m-%d")
    except ValueError:
        return iso_text[:10]


def is_allowed_github_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url or "")
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    return host in ("github.com", "api.github.com") or host.endswith(
        ".githubusercontent.com"
    )


def _pick_asset(assets: list[dict]) -> dict | None:
    zips = [
        a
        for a in assets
        if isinstance(a, dict)
        and str(a.get("name") or "").lower().endswith(".zip")
        and a.get("browser_download_url")
    ]
    for asset in zips:
        if asset.get("name") == ASSET_NAME:
            return asset
    for asset in zips:
        name = str(asset.get("name") or "").lower()
        if "windows" in name or name.endswith("-x64.zip"):
            return asset
    return zips[0] if len(zips) == 1 else None


def parse_release(payload: dict) -> ReleaseInfo:
    if not isinstance(payload, dict):
        raise TypeError("GitHub 返回的数据格式无效")
    if payload.get("draft") or payload.get("prerelease"):
        raise ValueError("最新条目不是正式发布版本")
    tag = str(payload.get("tag_name") or "").strip()
    if not tag:
        raise ValueError("GitHub Release 缺少版本号")
    parse_version(tag)
    version = normalize_version(tag)
    title = str(payload.get("name") or tag).strip()
    notes = str(payload.get("body") or "").strip()
    html_url = str(payload.get("html_url") or RELEASES_PAGE).strip()
    if not is_allowed_github_url(html_url):
        html_url = RELEASES_PAGE
    published_at = str(payload.get("published_at") or "").strip()
    asset = _pick_asset(payload.get("assets") or [])
    download_url = ""
    asset_name = ""
    size = 0
    sha256 = ""
    if asset:
        asset_name = str(asset.get("name") or "")
        download_url = str(asset.get("browser_download_url") or "").strip()
        size = int(asset.get("size") or 0)
        digest = str(asset.get("digest") or "").strip()
        if digest.lower().startswith("sha256:"):
            sha256 = digest.split(":", 1)[1].strip().lower()
    return ReleaseInfo(
        tag=tag,
        version=version,
        title=title,
        notes=notes,
        html_url=html_url,
        published_at=published_at,
        asset_name=asset_name,
        download_url=download_url,
        size=size,
        sha256=sha256,
    )


def _headers(accept: str) -> dict[str, str]:
    return {
        "User-Agent": f"XJTUCoursePlanner/{APP_VERSION}",
        "Accept": accept,
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _open_url(url: str, *, accept: str, timeout: int, allow_any_host: bool = False):
    if not allow_any_host and not is_allowed_github_url(url):
        raise ValueError("更新地址不在受信任的 GitHub 域名范围内")
    request = urllib.request.Request(url, headers=_headers(accept))
    response = urllib.request.urlopen(request, timeout=timeout)
    final_url = getattr(response, "geturl", lambda: url)()
    if not allow_any_host and not is_allowed_github_url(final_url):
        response.close()
        raise ValueError("更新跳转到了不受信任的域名")
    return response


def fetch_latest_release(
    api_url: str = RELEASES_API,
    *,
    timeout: int = CHECK_TIMEOUT,
    allow_any_host: bool = False,
) -> ReleaseInfo:
    try:
        with _open_url(
            api_url,
            accept="application/vnd.github+json",
            timeout=timeout,
            allow_any_host=allow_any_host,
        ) as response:
            data = json.loads(response.read(2 * 1024 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise ValueError("GitHub 仓库尚未发布正式 Release") from exc
        if exc.code == 403:
            raise ValueError(
                "GitHub 接口访问受限（可能触发频率限制），请稍后再试"
            ) from exc
        raise ValueError(f"检查更新失败（HTTP {exc.code}）") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ValueError(f"无法连接 GitHub：{exc}") from exc
    return parse_release(data)


def download_release_asset(
    release: ReleaseInfo,
    dest_path: Path,
    *,
    on_progress=None,
    cancel_event: threading.Event | None = None,
    timeout: int = DOWNLOAD_TIMEOUT,
    allow_any_host: bool = False,
) -> Path:
    if not release.download_url:
        raise ValueError("当前版本未附带 Windows 便携包（ZIP），请前往网页手动下载")
    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part = dest_path.with_suffix(dest_path.suffix + ".part")
    hasher = hashlib.sha256()
    downloaded = 0
    try:
        with _open_url(
            release.download_url,
            accept="application/octet-stream",
            timeout=timeout,
            allow_any_host=allow_any_host,
        ) as response:
            header_len = response.headers.get("Content-Length")
            total = (
                int(header_len) if header_len and header_len.isdigit() else release.size
            )
            if total and total > MAX_ZIP_BYTES:
                raise ValueError("更新包体积异常，已中止下载")
            with part.open("wb") as out:
                while True:
                    if cancel_event and cancel_event.is_set():
                        raise UpdateCancelled("已取消下载")
                    chunk = response.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    downloaded += len(chunk)
                    if downloaded > MAX_ZIP_BYTES:
                        raise ValueError("更新包体积超出限制，已中止下载")
                    out.write(chunk)
                    hasher.update(chunk)
                    if on_progress:
                        on_progress(downloaded, total)
        if release.sha256 and hasher.hexdigest().lower() != release.sha256.lower():
            raise ValueError("更新包 SHA-256 校验失败，文件可能已损坏")
        os.replace(part, dest_path)
        return dest_path
    except Exception:
        part.unlink(missing_ok=True)
        raise


def extract_portable_zip(zip_path: Path, stage_dir: Path) -> Path:
    """Safely extract a portable release ZIP and return the directory holding EXE + _internal."""
    zip_path = Path(zip_path)
    stage_dir = Path(stage_dir)
    if stage_dir.exists():
        shutil.rmtree(stage_dir, ignore_errors=True)
    stage_dir.mkdir(parents=True, exist_ok=True)
    resolved_root = stage_dir.resolve()

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                raise ValueError(f"压缩包已损坏：{bad}")
            for info in zf.infolist():
                raw_name = info.filename.replace("\\", "/")
                if not raw_name or raw_name.startswith("/") or ":" in raw_name:
                    raise ValueError(f"压缩包包含非法路径：{info.filename}")
                parts = Path(raw_name).parts
                if any(p in ("", "..") for p in parts):
                    raise ValueError(f"压缩包包含越界路径：{info.filename}")
                mode = info.external_attr >> 16
                if (mode & 0o170000) == 0o120000:
                    raise ValueError(f"压缩包包含不允许的符号链接：{info.filename}")
                target = (resolved_root / Path(*parts)).resolve()
                if resolved_root != target and resolved_root not in target.parents:
                    raise ValueError(f"压缩包路径越界：{info.filename}")
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst, length=CHUNK_SIZE)
    except zipfile.BadZipFile as exc:
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise ValueError("下载的文件不是有效的 ZIP 压缩包") from exc
    except Exception:
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise

    candidates = [resolved_root] + [
        child for child in resolved_root.iterdir() if child.is_dir()
    ]
    for candidate in candidates:
        exe = candidate / EXE_NAME
        internal = candidate / INTERNAL_DIR
        if exe.is_file() and exe.stat().st_size > 0 and internal.is_dir():
            return candidate
    shutil.rmtree(stage_dir, ignore_errors=True)
    raise ValueError(f"更新包中未找到 {EXE_NAME} 与 {INTERNAL_DIR} 目录")


def portable_install_dir() -> Path | None:
    """Return the writable portable app directory when running as frozen EXE, else None."""
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve()
    install_dir = exe.parent
    if not (install_dir / INTERNAL_DIR).is_dir():
        return None
    return install_dir


def is_dir_writable(folder: Path) -> bool:
    probe = Path(folder) / f".update_write_test_{os.getpid()}.tmp"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        probe.unlink(missing_ok=True)
        return False


def prepare_apply_script(
    updates_dir: Path,
    install_dir: Path,
    payload_dir: Path,
    *,
    stage_dir: Path | None = None,
    zip_path: Path | None = None,
    pid: int | None = None,
    relaunch: bool = True,
    silent_on_error: bool = False,
) -> tuple[Path, Path]:
    """Write the UTF-8 BOM PowerShell updater script and UTF-8 JSON plan."""
    updates_dir = Path(updates_dir)
    updates_dir.mkdir(parents=True, exist_ok=True)
    script_path = updates_dir / "apply_update.ps1"
    plan_path = updates_dir / "update-plan.json"
    log_path = updates_dir / "last-update.log"
    script_path.write_text(_APPLY_PS1, encoding="utf-8-sig")
    plan = {
        "pid": os.getpid() if pid is None else int(pid),
        "installDir": str(Path(install_dir).resolve()),
        "payloadDir": str(Path(payload_dir).resolve()),
        "stageDir": str(Path(stage_dir or payload_dir).resolve()),
        "exeName": EXE_NAME,
        "internalDir": INTERNAL_DIR,
        "zipPath": str(Path(zip_path).resolve()) if zip_path else "",
        "logPath": str(log_path.resolve()),
        "relaunch": bool(relaunch),
        "silentOnError": bool(silent_on_error),
    }
    plan_path.write_text(
        json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return script_path, plan_path


def launch_apply_script(script_path: Path, plan_path: Path) -> None:
    flags = 0
    if sys.platform == "win32":
        flags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_path),
            "-PlanPath",
            str(plan_path),
        ],
        close_fds=True,
        creationflags=flags,
    )


def cleanup_stale_updates(updates_dir: Path) -> None:
    updates_dir = Path(updates_dir)
    if not updates_dir.is_dir():
        return
    for item in updates_dir.iterdir():
        if item.name == "last-update.log":
            continue
        try:
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
            else:
                item.unlink(missing_ok=True)
        except OSError:
            pass


class UpdateDialog(QDialog):
    """Confirmation and download-progress dialog for a GitHub Release update."""

    def __init__(
        self,
        win,
        release: ReleaseInfo,
        *,
        install_dir: Path | None = None,
        downloader=download_release_asset,
        extractor=extract_portable_zip,
        launcher=launch_apply_script,
    ):
        super().__init__(win)
        self.win = win
        self.release = release
        self.install_dir = (
            portable_install_dir() if install_dir is None else install_dir
        )
        self._downloader = downloader
        self._extractor = extractor
        self._launcher = launcher
        self._events: queue.Queue = queue.Queue()
        self._cancel = threading.Event()
        self._downloading = False
        self.applied = False

        self.setWindowTitle("发现新版本 · 西交通识选课规划")
        self.resize(560, 440)
        self.setMinimumSize(480, 360)

        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.addWidget(label("发现新版本", 21, bold=True))

        summary, s_layout = box(False, 12, (14, 11, 14, 11), "quiet")
        s_layout.addWidget(label(f"当前  v{APP_VERSION}", 14, MUTE, True))
        s_layout.addWidget(label("→", 14, MUTE, True))
        s_layout.addWidget(label(f"最新  v{release.version}", 15, ACCENT, True))
        s_layout.addStretch()
        meta_parts = [
            p
            for p in (format_size(release.size), format_date(release.published_at))
            if p
        ]
        if meta_parts:
            s_layout.addWidget(label("   ·   ".join(meta_parts), 13, MUTE))
        layout.addWidget(summary)

        notes = QTextEdit()
        notes.setReadOnly(True)
        notes.setPlainText(
            release.notes or "本次发布未附带更新说明，可点击下方按钮查看完整发布页。"
        )
        layout.addWidget(notes, 1)

        self.can_auto_apply = False
        self.mode_hint = muted("")
        if not release.download_url:
            self.mode_hint.setText(
                "本次发布未附带 Windows 便携 ZIP 包，请点击「打开 GitHub 发布页」手动下载。"
            )
        elif self.install_dir is None:
            self.mode_hint.setText(
                "当前为源码运行模式，不支持直接覆盖程序文件；可前往 GitHub 发布页下载便携包。"
            )
        elif not is_dir_writable(self.install_dir):
            self.mode_hint.setText(
                "程序所在目录没有写入权限，请点击「打开 GitHub 发布页」手动下载替换。"
            )
        else:
            self.can_auto_apply = True
            self.mode_hint.setText(
                "点击「立即更新」将下载并替换程序本体后自动重启，不会影响个人课表、修读记录与已存账号。"
            )
        layout.addWidget(self.mode_hint)

        self.progress_box, p_layout = box(gap=6)
        self.status_label = label("", 13, MUTE)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        p_layout.addWidget(self.status_label)
        p_layout.addWidget(self.progress)
        self.progress_box.hide()
        layout.addWidget(self.progress_box)

        self.web_btn = button("打开 GitHub 发布页", self.open_web, "link")
        self.skip_btn = button("跳过此版本", self.skip_version, "dismiss")
        self.later_btn = button("稍后提醒", self.cancel_or_close)
        self.update_btn = button("立即更新", self.start_download, "primary")
        self.update_btn.setVisible(self.can_auto_apply)
        layout.addWidget(
            row(self.web_btn, self.skip_btn, None, self.later_btn, self.update_btn)
        )

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)

    def open_web(self):
        QDesktopServices.openUrl(QUrl(self.release.html_url or RELEASES_PAGE))

    def skip_version(self):
        if self._downloading:
            return
        self.win.s["skippedVersion"] = self.release.version
        self.win.save(False)
        self.win.clear_pending_update()
        self.reject()

    def cancel_or_close(self):
        if self._downloading:
            self._cancel.set()
            self.status_label.setText("正在取消下载…")
            self.later_btn.setEnabled(False)
        else:
            self.reject()

    def start_download(self):
        if not self.can_auto_apply or self._downloading:
            return
        self._downloading = True
        self._cancel.clear()
        self.progress_box.show()
        self.progress.setRange(0, 100 if self.release.size else 0)
        self.progress.setValue(0)
        self.status_label.setText("正在连接 GitHub 下载更新包…")
        self.update_btn.setEnabled(False)
        self.skip_btn.setEnabled(False)
        self.later_btn.setText("取消下载")

        updates_dir = self.win.model.folder / "updates"
        updates_dir.mkdir(parents=True, exist_ok=True)
        zip_path = updates_dir / f"update-{self.release.version}.zip"
        stage_dir = updates_dir / f"stage-{self.release.version}"
        install_dir = self.install_dir

        def worker():
            try:
                self._downloader(
                    self.release,
                    zip_path,
                    on_progress=lambda done, total: self._events.put(
                        ("progress", done, total)
                    ),
                    cancel_event=self._cancel,
                )
                self._events.put(("stage", "正在校验并解压更新包…"))
                payload_dir = self._extractor(zip_path, stage_dir)
                self._events.put(("stage", "准备替换程序并重启…"))
                script_path, plan_path = prepare_apply_script(
                    updates_dir,
                    install_dir,
                    payload_dir,
                    stage_dir=stage_dir,
                    zip_path=zip_path,
                )
                self._events.put(("ready", script_path, plan_path))
            except UpdateCancelled:
                self._events.put(("cancelled",))
            except Exception as exc:  # noqa: BLE001 - surface cleanly in dialog
                self._events.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()
        self.timer.start(80)

    def _poll(self):
        while not self._events.empty():
            item = self._events.get()
            kind = item[0]
            if kind == "progress":
                _, done, total = item
                if total > 0:
                    pct = min(100, round(100 * done / total))
                    self.progress.setRange(0, 100)
                    self.progress.setValue(pct)
                    self.status_label.setText(
                        f"正在下载更新包…  {format_size(done)} / {format_size(total)}  ({pct}%)"
                    )
                else:
                    self.progress.setRange(0, 0)
                    self.status_label.setText(f"正在下载更新包…  {format_size(done)}")
            elif kind == "stage":
                self.progress.setRange(0, 0)
                self.status_label.setText(item[1])
            elif kind == "ready":
                _, script_path, plan_path = item
                self.timer.stop()
                self._downloading = False
                try:
                    self._launcher(script_path, plan_path)
                except OSError as exc:
                    self._reset_ui(f"无法启动更新脚本：{exc}")
                    return
                self.applied = True
                self.accept()
                return
            elif kind == "cancelled":
                self.timer.stop()
                self._reset_ui("已取消下载，可稍后重试或前往网页手动下载。")
                return
            elif kind == "error":
                self.timer.stop()
                self._reset_ui(item[1])
                QMessageBox.warning(
                    self,
                    "更新失败",
                    f"{item[1]}\n\n你也可以点击「打开 GitHub 发布页」手动下载最新版。",
                )
                return

    def _reset_ui(self, message: str):
        self._downloading = False
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.status_label.setText(message)
        self.update_btn.setEnabled(self.can_auto_apply)
        self.skip_btn.setEnabled(True)
        self.later_btn.setEnabled(True)
        self.later_btn.setText("稍后提醒")

    def closeEvent(self, event):
        if self._downloading:
            self._cancel.set()
            self.timer.stop()
            self._downloading = False
        super().closeEvent(event)


def show_up_to_date_dialog(parent, release: ReleaseInfo | None = None):
    extra = f"\nGitHub 最新版本：v{release.version}" if release else ""
    QMessageBox.information(
        parent,
        "检查更新",
        f"当前已是最新版本（v{APP_VERSION}）。{extra}",
    )


def show_check_error_dialog(parent, message: str):
    box_dlg = QMessageBox(parent)
    box_dlg.setIcon(QMessageBox.Warning)
    box_dlg.setWindowTitle("检查更新失败")
    box_dlg.setText("暂时无法从 GitHub 获取版本信息。")
    box_dlg.setInformativeText(message)
    open_btn = box_dlg.addButton("打开 GitHub 发布页", QMessageBox.ActionRole)
    box_dlg.addButton("关闭", QMessageBox.RejectRole)
    box_dlg.exec()
    if box_dlg.clickedButton() == open_btn:
        QDesktopServices.openUrl(QUrl(RELEASES_PAGE))


def open_update_dialog(win, release: ReleaseInfo, **kwargs) -> bool:
    """Show the update dialog. Returns True if an update replacement was launched."""
    dlg = dialog_factory(win, release, **kwargs)
    dlg.exec()
    return dlg.applied


def dialog_factory(win, release: ReleaseInfo, **kwargs) -> UpdateDialog:
    return UpdateDialog(win, release, **kwargs)
