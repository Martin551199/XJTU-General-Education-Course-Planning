"""GitHub Releases update checker and Windows portable self-updater."""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import inspect
import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QMessageBox,
    QTextEdit,
    QVBoxLayout,
)

from .design import AnimatedProgressBar, apply_window_dwm
from .ui import ACCENT, MUTE, box, button, combo, label, muted, palette, row

APP_VERSION = "2.3.0"
REPO = "Martin551199/XJTU-General-Education-Course-Planning"
RELEASES_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_LATEST_WEB = f"https://github.com/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
ASSET_NAME = "西交通识选课规划-Windows-x64.zip"
EXE_NAME = "西交通识选课规划.exe"
INTERNAL_DIR = "_internal"
CHECK_TIMEOUT = 10
DOWNLOAD_TIMEOUT = 15
CHUNK_SIZE = 64 * 1024
MAX_ZIP_BYTES = 350 * 1024 * 1024
MAX_EXPANDED_BYTES = 1024 * 1024 * 1024
MAX_MEMBERS = 5000
MAX_SAME_SOURCE_RETRIES = 2
SLOW_SPEED_GRACE_SECONDS = 12.0
SLOW_SPEED_MIN_BYTES_PER_SEC = 64 * 1024
ZIP_MAGIC = b"PK\x03\x04"

# Verified HTTPS GitHub Release acceleration mirrors.
# Security invariant: mirrors are ONLY used when an authoritative 64-hex SHA-256
# digest was obtained from GitHub Releases API, and the downloaded ZIP must match it.
DOWNLOAD_MIRRORS: tuple[tuple[str, str], ...] = (
    ("加速镜像 1 (hk.gh-proxy.org)", "https://hk.gh-proxy.org/{url}"),
    ("加速镜像 2 (gh-proxy.org)", "https://gh-proxy.org/{url}"),
    ("加速镜像 3 (ghproxy.net)", "https://ghproxy.net/{url}"),
    ("加速镜像 4 (gh-proxy.com)", "https://gh-proxy.com/{url}"),
    ("加速镜像 5 (v6.gh-proxy.org)", "https://v6.gh-proxy.org/{url}"),
)
CUSTOM_UPDATE_MIRROR = os.environ.get("XJTU_UPDATE_MIRROR", "").strip()
SOURCE_MODE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("自动选择（推荐）", "auto"),
    ("优先国内加速镜像", "mirror"),
    ("仅 GitHub 官方源", "direct"),
)

_SEMVER_RE = re.compile(
    r"^\s*[vV]?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?\s*$"
)
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_CONTENT_RANGE_RE = re.compile(r"^bytes\s+(\d+)-(\d+)/(\d+|\*)$", re.IGNORECASE)

_APPLY_PS1 = r"""param([Parameter(Mandatory=$true)][string]$PlanPath)
$ErrorActionPreference = 'Stop'

function Write-Log([string]$msg) {
    if ($script:LogPath) {
        $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
        Add-Content -LiteralPath $script:LogPath -Value "[$ts] $msg" -Encoding UTF8 -ErrorAction SilentlyContinue
    }
}

$plan = Get-Content -LiteralPath $PlanPath -Raw -Encoding UTF8 | ConvertFrom-Json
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
$sessionId = [string]$plan.sessionId
if ($sessionId -notmatch '^[0-9a-f]{32}$') { throw "Invalid update session." }
$updateRoot = Split-Path -Parent ([IO.Path]::GetFullPath($PlanPath))
$readyPath = Join-Path $updateRoot ("ready-" + $sessionId)
if ($exeName -ne '西交通识选课规划.exe' -or $internalDir -ne '_internal' -or
    (Split-Path -Parent ([IO.Path]::GetFullPath($stageDir))) -ne $updateRoot -or
    ($payloadDir -ne $stageDir -and (Split-Path -Parent ([IO.Path]::GetFullPath($payloadDir))) -ne $stageDir) -or
    ($zipPath -and (Split-Path -Parent ([IO.Path]::GetFullPath($zipPath))) -ne $updateRoot) -or
    $installDir -eq $stageDir -or $installDir -eq $payloadDir) {
    throw "Invalid portable update directories."
}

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

$backupDir = Join-Path $installDir ("_update_backup_" + $sessionId)
$exeDest = Join-Path $installDir $exeName
$internalDest = Join-Path $installDir $internalDir
$exeSrc = Join-Path $payloadDir $exeName
$internalSrc = Join-Path $payloadDir $internalDir
$movedExe = $false
$movedInternal = $false
$replacementStarted = $false
$process = $null

try {
    if ($targetPid -gt 0 -and (Get-Process -Id $targetPid -ErrorAction SilentlyContinue)) {
        throw "Application did not exit in time. No files were changed."
    }
    if (-not (Test-Path -LiteralPath $exeSrc -PathType Leaf) -or -not (Test-Path -LiteralPath $internalSrc -PathType Container)) {
        throw "Extracted update payload is incomplete."
    }
    if (-not (Test-Path -LiteralPath $exeDest -PathType Leaf) -or -not (Test-Path -LiteralPath $internalDest -PathType Container)) {
        throw "The existing portable installation is incomplete."
    }
    New-Item -ItemType Directory -Path $backupDir | Out-Null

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

    $replacementStarted = $true
    Copy-Item -LiteralPath $exeSrc -Destination $exeDest -Force
    Copy-Item -LiteralPath $internalSrc -Destination $internalDest -Recurse -Force
    if ($relaunch) {
        $env:PYINSTALLER_RESET_ENVIRONMENT = '1'
        $process = Start-Process -FilePath $exeDest -WorkingDirectory $installDir -ArgumentList "--update-ready=$sessionId" -PassThru
        for ($i = 0; $i -lt 120; $i++) {
            if ($process.HasExited) { throw "New application exited during startup." }
            if (Test-Path -LiteralPath $readyPath -PathType Leaf) { break }
            Start-Sleep -Milliseconds 500
        }
        if (-not (Test-Path -LiteralPath $readyPath -PathType Leaf)) {
            throw "Application did not confirm successful startup."
        }
    }
    Write-Log "Replacement verified."

    Remove-Item -LiteralPath $backupDir -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $stageDir -Recurse -Force -ErrorAction SilentlyContinue
    if ($zipPath) {
        Remove-Item -LiteralPath $zipPath -Force -ErrorAction SilentlyContinue
    }
} catch {
    $errMsg = $_.Exception.Message
    Write-Log "Update failed: $errMsg; rolling back."
    $outcome = "原程序未变更。"
    try {
        if ($process -and -not $process.HasExited) {
            throw "New process still active. Backup retained."
        }
        if ($replacementStarted) {
            if (Test-Path -LiteralPath $exeDest) {
                Move-Item -LiteralPath $exeDest -Destination (Join-Path $backupDir 'failed.exe')
            }
            if (Test-Path -LiteralPath $internalDest) {
                Move-Item -LiteralPath $internalDest -Destination (Join-Path $backupDir 'failed-runtime')
            }
        }
        if ($movedInternal) {
            Move-Item -LiteralPath (Join-Path $backupDir $internalDir) -Destination $internalDest
        }
        if ($movedExe) {
            Move-Item -LiteralPath (Join-Path $backupDir $exeName) -Destination $exeDest
        }
        if ($movedExe -or $movedInternal) {
            if (-not (Test-Path -LiteralPath $exeDest -PathType Leaf) -or -not (Test-Path -LiteralPath $internalDest -PathType Container)) {
                throw "Cannot verify the restored files."
            }
            $outcome = "已恢复原程序。"
            Write-Log "Rollback verified."
        }
    } catch {
        $outcome = "无法确认恢复成功，请关闭应用并检查备份目录 $backupDir"
        Write-Log "Rollback incomplete: $($_.Exception.Message). Backup: $backupDir"
    }
    if (-not $silentOnError) {
        try {
            $wshell = New-Object -ComObject WScript.Shell
            $null = $wshell.Popup("自动更新失败。$outcome`n$errMsg`n日志 $($script:LogPath)", 0, "西交通识选课规划 · 更新失败", 48)
        } catch {}
    }
    exit 1
} finally {
    Remove-Item -LiteralPath $readyPath -Force -ErrorAction SilentlyContinue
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


def is_valid_sha256(value: str) -> bool:
    return bool(_SHA256_RE.fullmatch((value or "").strip().lower()))


def has_system_proxy() -> bool:
    try:
        proxies = urllib.request.getproxies()
    except OSError:
        return False
    return bool(proxies.get("https") or proxies.get("http"))


def _default_mirrors() -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    custom = (
        os.environ.get("XJTU_UPDATE_MIRROR", "").strip() or CUSTOM_UPDATE_MIRROR
    ).strip()
    if custom:
        template = custom if "{url}" in custom else custom.rstrip("/") + "/{url}"
        parsed = urllib.parse.urlparse(template.replace("{url}", "https://github.com/"))
        if parsed.scheme == "https" and parsed.hostname:
            items.append((f"自定义镜像 ({parsed.hostname})", template))
    items.extend(DOWNLOAD_MIRRORS)
    return items


def _apply_mirror_template(template: str, target_url: str) -> str:
    if "{url}" in template:
        return template.format(url=target_url)
    return template.rstrip("/") + "/" + target_url


def _require_digest(release: ReleaseInfo) -> str:
    if not is_valid_sha256(release.sha256):
        raise ValueError("缺少有效的官方 SHA-256，已停止自动更新。")
    return release.sha256.strip().lower()


def _check_cancel(cancel_event):
    if cancel_event and cancel_event.is_set():
        raise UpdateCancelled("已取消更新")


def build_download_candidates(
    release: ReleaseInfo,
    *,
    mode: str = "auto",
    mirrors: tuple[tuple[str, str], ...] | list[tuple[str, str]] | None = None,
    prefer_mirrors: bool | None = None,
    allow_any_host: bool = False,
) -> list[tuple[str, str, bool]]:
    """Return ordered (label, url, is_mirror) candidates for downloading a release ZIP."""
    _require_digest(release)
    target = (release.download_url or "").strip()
    if not target:
        raise ValueError("当前版本未附带 Windows 便携包（ZIP），请前往网页手动下载")
    if not allow_any_host and not is_allowed_github_url(target):
        raise ValueError("更新地址不在受信任的 GitHub 域名范围内")

    direct = ("GitHub 官方源", target, False)
    if mode == "direct":
        return [direct]

    if mirrors is not None:
        raw_mirrors = list(mirrors)
    elif is_allowed_github_url(target):
        raw_mirrors = _default_mirrors()
    else:
        raw_mirrors = []
    mirror_entries: list[tuple[str, str, bool]] = []
    seen_urls: set[str] = {target}
    for name, template in raw_mirrors:
        if not template:
            continue
        url = _apply_mirror_template(str(template).strip(), target)
        parsed = urllib.parse.urlparse(url)
        if not allow_any_host and (parsed.scheme != "https" or not parsed.hostname):
            continue
        if url in seen_urls:
            continue
        seen_urls.add(url)
        mirror_entries.append((str(name or parsed.hostname or "加速镜像"), url, True))

    if not mirror_entries:
        return [direct]
    if mode == "mirror":
        return [*mirror_entries, direct]
    use_mirrors_first = (
        prefer_mirrors if prefer_mirrors is not None else not has_system_proxy()
    )
    return [*mirror_entries, direct] if use_mirrors_first else [direct, *mirror_entries]


def format_network_error(exc: Exception) -> str:
    """Turn low-level urllib/socket exceptions into concise Chinese diagnostics."""
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 404:
            return "资源不存在（HTTP 404）"
        if exc.code == 403:
            return "访问受限或触发频率限制（HTTP 403）"
        if exc.code == 429:
            return "请求过于频繁（HTTP 429）"
        if exc.code >= 500:
            return f"服务端暂不可用（HTTP {exc.code}）"
        return f"HTTP {exc.code}"

    reason = getattr(exc, "reason", exc)
    text = str(reason or exc)
    low = text.lower()
    if (
        isinstance(reason, (TimeoutError, socket.timeout))
        or "10060" in text
        or "timed out" in low
    ):
        return "连接超时（目标主机无响应，常见于国内直连或校园网访问 GitHub）"
    if "10061" in text or "actively refused" in low:
        return "连接被拒绝（如开启了系统代理，请确认代理客户端已运行）"
    if (
        isinstance(
            reason,
            (ConnectionResetError, ConnectionAbortedError, http.client.IncompleteRead),
        )
        or "10054" in text
        or "unexpected_eof" in low
        or "eof occurred" in low
    ):
        return "连接被重置或中途断开"
    if "11001" in text or "getaddrinfo" in low or "name or service not known" in low:
        return "域名解析失败，请检查网络连接或 DNS"
    if "certificate_verify_failed" in low or "ssl" in low:
        return "HTTPS 安全连接失败（请检查系统时间或网络代理）"
    return text or exc.__class__.__name__


def format_speed(bytes_per_sec: float) -> str:
    if bytes_per_sec <= 0:
        return ""
    mb = bytes_per_sec / (1024 * 1024)
    if mb >= 1:
        return f"{mb:.1f} MB/s"
    kb = bytes_per_sec / 1024
    return f"{kb:.0f} KB/s"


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


def _headers(
    accept: str,
    *,
    github_api: bool = False,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    headers = {
        "User-Agent": f"XJTUCoursePlanner/{APP_VERSION}",
        "Accept": accept,
    }
    if github_api:
        headers["X-GitHub-Api-Version"] = "2022-11-28"
    if extra:
        headers.update(extra)
    return headers


def _open_url(
    url: str,
    *,
    accept: str,
    timeout: int,
    allow_any_host: bool = False,
    is_mirror: bool = False,
    github_api: bool = False,
    extra_headers: dict[str, str] | None = None,
):
    parsed = urllib.parse.urlparse(url or "")
    if not allow_any_host:
        if is_mirror:
            if parsed.scheme != "https" or not parsed.hostname:
                raise ValueError("加速镜像地址必须为有效的 HTTPS 地址")
        elif not is_allowed_github_url(url):
            raise ValueError("更新地址不在受信任的 GitHub 域名范围内")
    request = urllib.request.Request(
        url,
        headers=_headers(accept, github_api=github_api, extra=extra_headers),
    )
    response = urllib.request.urlopen(request, timeout=timeout)
    final_url = getattr(response, "geturl", lambda: url)()
    if not allow_any_host:
        if is_mirror:
            if urllib.parse.urlparse(final_url or "").scheme != "https":
                response.close()
                raise ValueError("加速镜像跳转到了非 HTTPS 地址")
        elif not is_allowed_github_url(final_url):
            response.close()
            raise ValueError("更新跳转到了不受信任的域名")
    return response


def _fetch_latest_release_web(
    web_url: str = RELEASES_LATEST_WEB,
    *,
    timeout: int = CHECK_TIMEOUT,
    allow_any_host: bool = False,
) -> ReleaseInfo:
    """Fallback release tag check via GitHub web JSON (avoids api.github.com 60/hr IP limit)."""
    with _open_url(
        web_url,
        accept="application/json",
        timeout=timeout,
        allow_any_host=allow_any_host,
    ) as response:
        final_url = getattr(response, "geturl", lambda: RELEASES_PAGE)()
        data = json.loads(response.read(512 * 1024).decode("utf-8"))
    if not isinstance(data, dict) or not data.get("tag_name"):
        raise ValueError("无法解析 GitHub 发布页版本信息")
    tag = str(data["tag_name"]).strip()
    parse_version(tag)
    html_url = final_url if is_allowed_github_url(final_url) else RELEASES_PAGE
    return ReleaseInfo(
        tag=tag,
        version=normalize_version(tag),
        title=tag,
        notes=(
            "当前通过 GitHub 网页通道检测到新版本（API 可能触发校园网共享 IP 频率限制或超时），"
            "暂未拉取更新包校验信息，请点击下方「打开 GitHub 发布页」查看更新说明并手动下载。"
        ),
        html_url=html_url,
        published_at="",
        asset_name="",
        download_url="",
        size=0,
        sha256="",
    )


def fetch_latest_release(
    api_url: str = RELEASES_API,
    *,
    timeout: int = CHECK_TIMEOUT,
    allow_any_host: bool = False,
    web_fallback_url: str | None = None,
) -> ReleaseInfo:
    fallback_url = (
        web_fallback_url
        if web_fallback_url is not None
        else (RELEASES_LATEST_WEB if api_url == RELEASES_API else "")
    )
    last_exc: Exception | None = None
    max_attempts = 2
    for attempt in range(max_attempts):
        try:
            with _open_url(
                api_url,
                accept="application/vnd.github+json",
                timeout=timeout,
                allow_any_host=allow_any_host,
                github_api=True,
            ) as response:
                data = json.loads(response.read(2 * 1024 * 1024).decode("utf-8"))
            return parse_release(data)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise ValueError("GitHub 仓库尚未发布正式 Release") from exc
            last_exc = exc
            if exc.code in (403, 429) and fallback_url:
                with contextlib.suppress(
                    urllib.error.URLError,
                    TimeoutError,
                    OSError,
                    ValueError,
                    TypeError,
                    http.client.HTTPException,
                ):
                    return _fetch_latest_release_web(
                        fallback_url, timeout=timeout, allow_any_host=allow_any_host
                    )
            if exc.code == 403:
                raise ValueError(
                    "GitHub 接口访问受限（可能触发校园网共享 IP 频率限制），请稍后再试"
                ) from exc
            raise ValueError(f"检查更新失败（HTTP {exc.code}）") from exc
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            http.client.HTTPException,
        ) as exc:
            last_exc = exc
            if attempt + 1 < max_attempts:
                time.sleep(0.4)
                continue
            if fallback_url:
                with contextlib.suppress(
                    urllib.error.URLError,
                    TimeoutError,
                    OSError,
                    ValueError,
                    TypeError,
                    http.client.HTTPException,
                ):
                    return _fetch_latest_release_web(
                        fallback_url, timeout=timeout, allow_any_host=allow_any_host
                    )
            raise ValueError(f"无法连接 GitHub：{format_network_error(exc)}") from exc
    raise ValueError(
        f"无法连接 GitHub：{format_network_error(last_exc or OSError('未知错误'))}"
    )


def _parse_content_range(header: str) -> tuple[int, int, int | None] | None:
    match = _CONTENT_RANGE_RE.match((header or "").strip())
    if not match:
        return None
    start, end, total_raw = match.groups()
    total = int(total_raw) if total_raw.isdigit() else None
    return int(start), int(end), total


def _download_single_source(
    source_label: str,
    url: str,
    is_mirror: bool,
    release: ReleaseInfo,
    part: Path,
    *,
    on_progress=None,
    on_status=None,
    cancel_event: threading.Event | None = None,
    timeout: int = DOWNLOAD_TIMEOUT,
    allow_any_host: bool = False,
    has_fallback: bool = False,
    min_speed_bytes: int = SLOW_SPEED_MIN_BYTES_PER_SEC,
    slow_grace_seconds: float = SLOW_SPEED_GRACE_SECONDS,
    max_retries: int = MAX_SAME_SOURCE_RETRIES,
) -> None:
    """Download from one candidate URL with HTTP Range resume and integrity checks."""
    digest = _require_digest(release)
    part.unlink(missing_ok=True)
    hasher = hashlib.sha256()
    downloaded = 0
    expected_total = max(0, release.size)
    retries_used = 0

    while True:
        if cancel_event and cancel_event.is_set():
            raise UpdateCancelled("已取消下载")
        extra_headers = {"Range": f"bytes={downloaded}-"} if downloaded > 0 else None
        try:
            with _open_url(
                url,
                accept="*/*",
                timeout=timeout,
                allow_any_host=allow_any_host,
                is_mirror=is_mirror,
                extra_headers=extra_headers,
            ) as response:
                status = getattr(response, "status", 200) or 200
                ctype = str(response.headers.get("Content-Type") or "").lower()
                if (
                    ctype.startswith("text/")
                    or "application/json" in ctype
                    or "application/xml" in ctype
                ):
                    raise ValueError(f"返回了非安装包内容（{ctype.split(';', 1)[0]}）")

                resumed = False
                if downloaded > 0:
                    cr = _parse_content_range(
                        str(response.headers.get("Content-Range") or "")
                    )
                    if (
                        status == 206
                        and cr is not None
                        and cr[0] == downloaded
                        and (
                            expected_total <= 0
                            or cr[2] is None
                            or cr[2] == expected_total
                        )
                    ):
                        resumed = True
                        if cr[2] and cr[2] > 0:
                            expected_total = cr[2]
                    elif status == 200:
                        # Server ignored Range; restart cleanly from 0 on this source.
                        downloaded = 0
                        hasher = hashlib.sha256()
                    else:
                        raise ValueError(f"断点续传响应异常（HTTP {status}）")

                if not resumed:
                    header_len = response.headers.get("Content-Length")
                    resp_len = (
                        int(header_len) if header_len and header_len.isdigit() else 0
                    )
                    if release.size > 0 and resp_len > 0 and resp_len != release.size:
                        raise ValueError(
                            f"文件大小与官方不一致（收到 {format_size(resp_len)}，"
                            f"应为 {format_size(release.size)}）"
                        )
                    total = resp_len or release.size
                    if total and total > MAX_ZIP_BYTES:
                        raise ValueError("更新包体积异常，已中止下载")
                    if total > 0:
                        expected_total = total

                mode = "ab" if resumed else "wb"
                samples = deque([(time.monotonic(), downloaded)])
                magic_buf = bytearray() if not resumed else bytearray(ZIP_MAGIC)

                with part.open(mode) as out:
                    while True:
                        if cancel_event and cancel_event.is_set():
                            raise UpdateCancelled("已取消下载")
                        chunk = response.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        if len(magic_buf) < len(ZIP_MAGIC):
                            need = len(ZIP_MAGIC) - len(magic_buf)
                            magic_buf.extend(chunk[:need])
                            if (
                                len(magic_buf) == len(ZIP_MAGIC)
                                and bytes(magic_buf) != ZIP_MAGIC
                            ):
                                raise ValueError("下载内容不是有效的 ZIP 安装包")
                        if expected_total and downloaded + len(chunk) > expected_total:
                            raise ValueError("更新包超过标明的文件大小")
                        if downloaded + len(chunk) > MAX_ZIP_BYTES:
                            raise ValueError("更新包体积超出限制，已中止下载")
                        out.write(chunk)
                        downloaded += len(chunk)
                        hasher.update(chunk)
                        if on_progress:
                            on_progress(downloaded, expected_total)

                        if (
                            has_fallback
                            and min_speed_bytes > 0
                            and expected_total > 0
                            and downloaded < expected_total
                        ):
                            now = time.monotonic()
                            samples.append((now, downloaded))
                            while (
                                len(samples) > 1
                                and samples[1][0] <= now - slow_grace_seconds
                            ):
                                samples.popleft()
                            elapsed = now - samples[0][0]
                            if elapsed >= slow_grace_seconds and elapsed > 0:
                                avg_speed = (downloaded - samples[0][1]) / elapsed
                                remaining = expected_total - downloaded
                                if (
                                    avg_speed < min_speed_bytes
                                    and remaining
                                    > avg_speed * min(3, slow_grace_seconds)
                                ):
                                    raise ValueError(
                                        f"下载速度过慢（约 {format_speed(avg_speed)}）"
                                    )

            if downloaded < len(ZIP_MAGIC) or bytes(magic_buf) != ZIP_MAGIC:
                raise ValueError("下载内容不完整，不是有效的 ZIP 安装包")
            if expected_total > 0 and downloaded < expected_total:
                raise http.client.IncompleteRead(b"", expected_total - downloaded)
            _check_cancel(cancel_event)
            if hasher.hexdigest() != digest:
                raise ValueError("更新包 SHA-256 校验失败，文件可能已损坏")
            return
        except UpdateCancelled:
            raise
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            http.client.HTTPException,
        ) as exc:
            if cancel_event and cancel_event.is_set():
                raise UpdateCancelled("已取消下载") from exc
            if (
                downloaded > 0
                and (expected_total <= 0 or downloaded < expected_total)
                and retries_used < max_retries
            ):
                retries_used += 1
                if on_status:
                    on_status(
                        f"{source_label} 连接中断，正在断点续传（第 {retries_used}/{max_retries} 次重试）…"
                    )
                time.sleep(0.5)
                continue
            raise


def download_release_asset(
    release: ReleaseInfo,
    dest_path: Path,
    *,
    on_progress=None,
    on_status=None,
    cancel_event: threading.Event | None = None,
    timeout: int = DOWNLOAD_TIMEOUT,
    allow_any_host: bool = False,
    mode: str = "auto",
    mirrors: tuple[tuple[str, str], ...] | list[tuple[str, str]] | None = None,
    prefer_mirrors: bool | None = None,
    min_speed_bytes: int = SLOW_SPEED_MIN_BYTES_PER_SEC,
    slow_grace_seconds: float = SLOW_SPEED_GRACE_SECONDS,
) -> Path:
    candidates = build_download_candidates(
        release,
        mode=mode,
        mirrors=mirrors,
        prefer_mirrors=prefer_mirrors,
        allow_any_host=allow_any_host,
    )
    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part = dest_path.with_suffix(dest_path.suffix + ".part")
    errors: list[tuple[str, str]] = []

    try:
        for index, (source_label, url, is_mirror) in enumerate(candidates):
            if cancel_event and cancel_event.is_set():
                raise UpdateCancelled("已取消下载")
            has_fallback = index + 1 < len(candidates)
            if on_status:
                on_status(f"正在连接 {source_label}…")
            try:
                _download_single_source(
                    source_label,
                    url,
                    is_mirror,
                    release,
                    part,
                    on_progress=on_progress,
                    on_status=on_status,
                    cancel_event=cancel_event,
                    timeout=timeout,
                    allow_any_host=allow_any_host,
                    has_fallback=has_fallback,
                    min_speed_bytes=min_speed_bytes,
                    slow_grace_seconds=slow_grace_seconds,
                )
                _check_cancel(cancel_event)
                os.replace(part, dest_path)
                return dest_path
            except UpdateCancelled:
                raise
            except Exception as exc:
                part.unlink(missing_ok=True)
                if cancel_event and cancel_event.is_set():
                    raise UpdateCancelled("已取消下载") from exc
                reason = (
                    str(exc)
                    if isinstance(exc, ValueError)
                    else format_network_error(exc)
                )
                errors.append((source_label, reason))
                if has_fallback and on_status:
                    next_label = candidates[index + 1][0]
                    on_status(f"{source_label}失败（{reason}），正在切换 {next_label}…")
                    if on_progress:
                        on_progress(0, release.size)
        if len(errors) == 1:
            raise ValueError(errors[0][1])
        summary = "；".join(f"{name}：{reason}" for name, reason in errors[:3])
        if len(errors) > 3:
            summary += f"；其余 {len(errors) - 3} 条线路亦不可用"
        raise ValueError(f"已自动尝试 {len(errors)} 条下载线路均失败（{summary}）")
    except Exception:
        part.unlink(missing_ok=True)
        raise


def extract_portable_zip(zip_path: Path, stage_dir: Path, *, cancel_event=None) -> Path:
    """Safely extract a portable release ZIP and return the directory holding EXE + _internal."""
    zip_path = Path(zip_path)
    stage_dir = Path(stage_dir)
    _check_cancel(cancel_event)
    if zip_path.stat().st_size > MAX_ZIP_BYTES:
        raise ValueError("压缩包体积超出限制")
    # Each update owns a new directory. Never erase a pre-existing directory.
    stage_dir.mkdir(parents=True, exist_ok=False)
    resolved_root = stage_dir.resolve()
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            members = zf.infolist()
            expanded = sum(m.file_size for m in members)
            if len(members) > MAX_MEMBERS or expanded > MAX_EXPANDED_BYTES:
                raise ValueError("更新文件数量或解压体积超出限制")
            if shutil.disk_usage(stage_dir).free < expanded + 16 * 1024**2:
                raise ValueError("暂存目录空间不足，请清理磁盘后重试")
            seen = set()
            for info in members:
                _check_cancel(cancel_event)
                raw_name = info.filename.replace("\\", "/")
                parts = raw_name.removesuffix("/").split("/")
                if (
                    not raw_name
                    or ":" in raw_name
                    or any(
                        not x
                        or x in (".", "..")
                        or x.endswith((" ", "."))
                        or re.fullmatch(
                            r"(?:CON|AUX|NUL|PRN|COM\d|LPT\d)(?:\..*)?",
                            x,
                            re.IGNORECASE,
                        )
                        for x in parts
                    )
                ):
                    raise ValueError(f"压缩包包含越界路径或非法名称：{info.filename}")
                if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                    raise ValueError(f"压缩包包含不允许的符号链接：{info.filename}")
                target = resolved_root.joinpath(*parts).resolve()
                key = str(target).casefold()
                if resolved_root not in target.parents or key in seen:
                    raise ValueError(f"压缩包路径越界或重复：{info.filename}")
                seen.add(key)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, target.open("xb") as dst:
                    # Reading to EOF also verifies the ZIP member CRC.
                    while chunk := src.read(CHUNK_SIZE):
                        _check_cancel(cancel_event)
                        dst.write(chunk)
                if target.stat().st_size != info.file_size:
                    raise ValueError("解压后的文件大小异常")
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
        if (
            exe.is_file()
            and exe.stat().st_size > 0
            and internal.is_dir()
            and any(internal.iterdir())
        ):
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
        "sessionId": uuid.uuid4().hex,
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
            str(
                Path(os.environ.get("SystemRoot", r"C:\Windows"))
                / "System32/WindowsPowerShell/v1.0/powershell.exe"
            ),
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
        if not re.fullmatch(
            r"(?:stage-[0-9a-f]{32}|update-[0-9a-f]{32}\.zip(?:\.part)?|ready-[0-9a-f]{32}|apply_update\.ps1|update-plan\.json)",
            item.name,
        ):
            continue
        try:
            if time.time() - item.stat().st_mtime < 86400:
                continue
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
        self._active_source = ""
        self._speed_anchor_time = 0.0
        self._speed_anchor_bytes = 0
        self._current_speed = 0.0
        self.applied = False

        self.setWindowTitle("发现新版本 · 西交通识选课规划")
        self.resize(590, 480)
        self.setMinimumSize(500, 390)
        apply_window_dwm(self, dark=palette().is_dark)

        layout = QVBoxLayout(self)
        layout.setSpacing(13)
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
        elif not is_valid_sha256(release.sha256) or not is_allowed_github_url(
            release.download_url
        ):
            self.mode_hint.setText(
                "缺少有效的官方校验信息或下载地址，已禁用自动安装。请前往 GitHub 发布页核对。"
            )
        elif not is_dir_writable(self.install_dir):
            self.mode_hint.setText(
                "程序所在目录没有写入权限，请点击「打开 GitHub 发布页」手动下载替换。"
            )
        else:
            self.can_auto_apply = True
            self.mode_hint.setText(
                "点击「立即更新」将自动优选可用线路下载并校验 SHA-256 后替换重启，不会影响个人课表、修读记录与已存账号。"
            )
        layout.addWidget(self.mode_hint)

        self.source_mode = combo([title for title, _ in SOURCE_MODE_OPTIONS])
        self.source_row = row(
            label("下载线路", 13, MUTE, True),
            self.source_mode,
            None,
            gap=10,
        )
        self._supports_mirrors = self.can_auto_apply and is_valid_sha256(release.sha256)
        self.source_row.setVisible(self._supports_mirrors)
        layout.addWidget(self.source_row)

        self.progress_box, p_layout = box(gap=6)
        self.status_label = label("", 13, MUTE, wrap=True)
        self.progress = AnimatedProgressBar(accent_color=palette().accent, height=6)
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

    def selected_mode(self) -> str:
        if not self._supports_mirrors:
            return "direct" if not is_valid_sha256(self.release.sha256) else "auto"
        idx = self.source_mode.currentIndex()
        if 0 <= idx < len(SOURCE_MODE_OPTIONS):
            return SOURCE_MODE_OPTIONS[idx][1]
        return "auto"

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
            self.status_label.setText("正在取消更新…")
            self.later_btn.setEnabled(False)
        else:
            self.reject()

    def _call_downloader(self, zip_path: Path, mode: str):
        kwargs: dict = {
            "on_progress": lambda done, total: self._events.put(
                ("progress", done, total)
            ),
            "cancel_event": self._cancel,
        }
        try:
            params = inspect.signature(self._downloader).parameters
            has_var_kw = any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
            )
            if has_var_kw or "on_status" in params:
                kwargs["on_status"] = lambda msg: self._events.put(("status", msg))
            if has_var_kw or "mode" in params:
                kwargs["mode"] = mode
        except (TypeError, ValueError):
            pass
        return self._downloader(self.release, zip_path, **kwargs)

    def start_download(self):
        if not self.can_auto_apply or self._downloading:
            return
        self._downloading = True
        self._cancel.clear()
        self._active_source = ""
        self._speed_anchor_time = time.monotonic()
        self._speed_anchor_bytes = 0
        self._current_speed = 0.0
        self.progress_box.show()
        self.progress.setRange(0, 100 if self.release.size else 0)
        self.progress.setValue(0)
        self.status_label.setText("正在连接更新下载源…")
        self.update_btn.setEnabled(False)
        self.skip_btn.setEnabled(False)
        self.source_mode.setEnabled(False)
        self.later_btn.setText("取消下载")

        updates_dir = self.win.model.folder / "updates"
        attempt_id = uuid.uuid4().hex
        zip_path = updates_dir / f"update-{attempt_id}.zip"
        stage_dir = updates_dir / f"stage-{attempt_id}"
        install_dir = self.install_dir
        chosen_mode = self.selected_mode()

        def worker():
            try:
                expected = _require_digest(self.release)
                updates_dir.mkdir(parents=True, exist_ok=True)
                self._call_downloader(zip_path, chosen_mode)
                _check_cancel(self._cancel)
                self._events.put(("stage", "正在校验并解压更新包…"))
                # Recheck the file on disk, independent of the download transport.
                if self.release.size and zip_path.stat().st_size != self.release.size:
                    raise ValueError("安装包大小与官方信息不符")
                with zip_path.open("rb") as source:
                    actual = hashlib.file_digest(source, "sha256").hexdigest()
                if actual != expected:
                    raise ValueError("安装前 SHA-256 校验失败")
                _check_cancel(self._cancel)
                if self._extractor is extract_portable_zip:
                    payload_dir = self._extractor(
                        zip_path, stage_dir, cancel_event=self._cancel
                    )
                else:
                    payload_dir = self._extractor(zip_path, stage_dir)
                _check_cancel(self._cancel)
                expanded = sum(
                    f.stat().st_size for f in payload_dir.rglob("*") if f.is_file()
                )
                if shutil.disk_usage(install_dir).free < expanded + 16 * 1024**2:
                    raise ValueError("安装目录空间不足，原程序保持不变")
                _check_cancel(self._cancel)
                self._events.put(("stage", "准备替换程序并重启…"))
                script_path, plan_path = prepare_apply_script(
                    updates_dir,
                    install_dir,
                    payload_dir,
                    stage_dir=stage_dir,
                    zip_path=zip_path,
                )
                _check_cancel(self._cancel)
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
            if self._cancel.is_set():
                if kind in ("cancelled", "error", "ready"):
                    self.timer.stop()
                    self._reset_ui("已取消更新，原程序保持不变。")
                    return
                continue
            if kind == "status":
                msg = str(item[1])
                if msg.startswith("正在连接 ") and msg.endswith("…"):
                    self._active_source = msg[len("正在连接 ") : -1]
                    self._speed_anchor_time = time.monotonic()
                    self._speed_anchor_bytes = 0
                    self._current_speed = 0.0
                self.status_label.setText(msg)
            elif kind == "progress":
                _, done, total = item
                now = time.monotonic()
                if done < self._speed_anchor_bytes:
                    self._speed_anchor_bytes = done
                    self._speed_anchor_time = now
                    self._current_speed = 0.0
                elif now - self._speed_anchor_time >= 0.45:
                    delta = done - self._speed_anchor_bytes
                    self._current_speed = delta / max(
                        now - self._speed_anchor_time, 0.001
                    )
                    self._speed_anchor_bytes = done
                    self._speed_anchor_time = now
                speed_txt = format_speed(self._current_speed)
                speed_part = f"  ·  {speed_txt}" if speed_txt else ""
                prefix = (
                    f"{self._active_source} 下载中…"
                    if self._active_source
                    else "正在下载更新包…"
                )
                if total > 0:
                    pct = min(100, round(100 * done / total))
                    self.progress.setRange(0, 100)
                    self.progress.setValue(pct)
                    self.status_label.setText(
                        f"{prefix}  {format_size(done)} / {format_size(total)}  ({pct}%){speed_part}"
                    )
                else:
                    self.progress.setRange(0, 0)
                    self.status_label.setText(
                        f"{prefix}  {format_size(done)}{speed_part}"
                    )
            elif kind == "stage":
                self.progress.setRange(0, 0)
                self.status_label.setText(item[1])
            elif kind == "ready":
                _, script_path, plan_path = item
                self.timer.stop()
                if (
                    self.win.failed
                    and QMessageBox.question(
                        self,
                        "尚未保存",
                        "个人记录未保存，仍要退出并更新吗？",
                        QMessageBox.Yes | QMessageBox.No,
                        QMessageBox.No,
                    )
                    != QMessageBox.Yes
                ):
                    self._reset_ui("已停止更新，请先保存个人记录。")
                    return
                if self._cancel.is_set() or not is_valid_sha256(self.release.sha256):
                    self._reset_ui("已停止更新，原程序保持不变。")
                    return
                self.later_btn.setEnabled(False)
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
                self._show_error_dialog(item[1])
                return

    def _show_error_dialog(self, message: str):
        QMessageBox.warning(
            self, "更新失败", f"{message}\n\n可重试或打开 GitHub 官方发布页核对。"
        )

    def _reset_ui(self, message: str):
        self._downloading = False
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.status_label.setText(message)
        self.update_btn.setEnabled(self.can_auto_apply)
        self.skip_btn.setEnabled(True)
        self.source_mode.setEnabled(True)
        self.later_btn.setEnabled(True)
        self.later_btn.setText("稍后提醒")

    def reject(self):
        if self._downloading:
            self.cancel_or_close()
            return
        super().reject()

    def closeEvent(self, event):
        if self._downloading:
            self.cancel_or_close()
            event.ignore()
            return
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
