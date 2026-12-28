"""Unit and integration tests for GitHub Releases auto-update and self-replacement."""

import hashlib
import json
import random
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import zipfile
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from desktop.app import Window
from desktop.guide import Guide
from desktop.model import Model
from desktop.ui import STYLE
from desktop.updater import (
    APP_VERSION,
    ASSET_NAME,
    EXE_NAME,
    INTERNAL_DIR,
    ReleaseInfo,
    UpdateCancelled,
    UpdateDialog,
    build_download_candidates,
    download_release_asset,
    extract_portable_zip,
    fetch_latest_release,
    format_network_error,
    is_allowed_github_url,
    is_newer,
    is_valid_sha256,
    parse_release,
    prepare_apply_script,
)


def make_portable_zip(path: Path, *, nested=True, exe_bytes=b"NEW_EXE", inner="new"):
    prefix = "西交通识选课规划/" if nested else ""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{prefix}{EXE_NAME}", exe_bytes)
        zf.writestr(f"{prefix}{INTERNAL_DIR}/runtime.txt", inner)
        zf.writestr(f"{prefix}{INTERNAL_DIR}/sub/data.json", '{"ok": true}')
    return hashlib.sha256(path.read_bytes()).hexdigest()


class UpdaterLogicTests(unittest.TestCase):
    def test_version_comparison_and_url_allowlist(self):
        self.assertEqual(APP_VERSION, "2.2.4")
        self.assertFalse(is_newer("v2.2.1", "2.2.1"))
        self.assertFalse(is_newer("2.2.0", "2.2.1"))
        self.assertFalse(is_newer("v2.2.1-beta.1", "2.2.1"))
        self.assertTrue(is_newer("v2.2.2", "2.2.1"))
        self.assertTrue(is_newer("2.3.0", "2.2.1"))
        self.assertTrue(is_newer("v2.10.0", "2.3.0"))
        self.assertTrue(is_newer("v2.3.0-rc.1", "2.2.1"))
        self.assertFalse(is_newer("invalid-tag", "2.2.1"))

        self.assertTrue(
            is_allowed_github_url("https://api.github.com/repos/a/b/releases/latest")
        )
        self.assertTrue(is_allowed_github_url("https://github.com/a/b/releases"))
        self.assertTrue(
            is_allowed_github_url("https://objects.githubusercontent.com/file.zip")
        )
        self.assertFalse(is_allowed_github_url("http://github.com/a/b/releases"))
        self.assertFalse(is_allowed_github_url("https://evil.example/file.zip"))
        self.assertFalse(
            is_allowed_github_url("https://github.com.evil.example/file.zip")
        )

    def test_parse_release_asset_selection_and_guards(self):
        payload = {
            "tag_name": "v2.2.0",
            "name": "v2.2.0 正式版",
            "body": "1. 优化性能\n2. 新增自动更新",
            "html_url": "https://github.com/Martin551199/XJTU-General-Education-Course-Planning/releases/tag/v2.2.0",
            "published_at": "2026-12-27T08:00:00Z",
            "assets": [
                {
                    "name": "source-extra.zip",
                    "browser_download_url": "https://github.com/a/b/source-extra.zip",
                    "size": 100,
                },
                {
                    "name": ASSET_NAME,
                    "browser_download_url": f"https://github.com/a/b/{ASSET_NAME}",
                    "size": 85_000_000,
                    "digest": "sha256:abcdef0123456789",
                },
            ],
        }
        info = parse_release(payload)
        self.assertEqual(info.version, "2.2.0")
        self.assertEqual(info.asset_name, ASSET_NAME)
        self.assertEqual(info.sha256, "abcdef0123456789")
        with self.assertRaises(ValueError):
            parse_release({**payload, "draft": True})
        with self.assertRaises(ValueError):
            parse_release({**payload, "prerelease": True})

    def test_fetch_download_verify_cancel_and_extract(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zip_src = tmp_path / "release.zip"
            digest = make_portable_zip(zip_src, nested=True, exe_bytes=b"EXE_V220")
            zip_bytes = zip_src.read_bytes()

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def do_GET(self):
                    if self.path == "/latest":
                        body = json.dumps(
                            {
                                "tag_name": "v2.2.0",
                                "name": "v2.2.0",
                                "body": "更新测试",
                                "html_url": "https://github.com/Martin551199/XJTU-General-Education-Course-Planning/releases/tag/v2.2.0",
                                "assets": [
                                    {
                                        "name": ASSET_NAME,
                                        "browser_download_url": f"http://127.0.0.1:{server.server_port}/asset.zip",
                                        "size": len(zip_bytes),
                                        "digest": f"sha256:{digest}",
                                    }
                                ],
                            }
                        ).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                    elif self.path == "/asset.zip":
                        self.send_response(200)
                        self.send_header("Content-Length", str(len(zip_bytes)))
                        self.end_headers()
                        self.wfile.write(zip_bytes)
                    else:
                        self.send_response(404)
                        self.end_headers()

            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

            base = f"http://127.0.0.1:{server.server_port}"
            release = fetch_latest_release(f"{base}/latest", allow_any_host=True)
            self.assertEqual(release.version, "2.2.0")

            with self.assertRaisesRegex(ValueError, "尚未发布"):
                fetch_latest_release(f"{base}/missing", allow_any_host=True)

            progress_ticks = []
            dest = tmp_path / "downloaded.zip"
            download_release_asset(
                release,
                dest,
                on_progress=lambda d, t: progress_ticks.append((d, t)),
                allow_any_host=True,
            )
            self.assertTrue(dest.is_file())
            self.assertEqual(progress_ticks[-1], (len(zip_bytes), len(zip_bytes)))

            # Digest mismatch must fail and clean up partial file.
            bad_release = ReleaseInfo(**{**release.__dict__, "sha256": "0" * 64})
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                download_release_asset(
                    bad_release, tmp_path / "bad.zip", allow_any_host=True
                )
            self.assertFalse((tmp_path / "bad.zip").exists())

            # Cancel before first chunk aborts cleanly.
            cancel = threading.Event()
            cancel.set()
            with self.assertRaises(UpdateCancelled):
                download_release_asset(
                    release,
                    tmp_path / "cancelled.zip",
                    cancel_event=cancel,
                    allow_any_host=True,
                )
            self.assertFalse((tmp_path / "cancelled.zip").exists())

            # Nested extraction succeeds.
            payload = extract_portable_zip(dest, tmp_path / "stage1")
            self.assertEqual((payload / EXE_NAME).read_bytes(), b"EXE_V220")
            self.assertTrue((payload / INTERNAL_DIR / "sub/data.json").is_file())

            # Flat extraction also succeeds.
            flat_zip = tmp_path / "flat.zip"
            make_portable_zip(flat_zip, nested=False, exe_bytes=b"FLAT_EXE")
            payload2 = extract_portable_zip(flat_zip, tmp_path / "stage2")
            self.assertEqual((payload2 / EXE_NAME).read_bytes(), b"FLAT_EXE")

            # Zip-slip traversal is rejected.
            evil_zip = tmp_path / "evil.zip"
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../escape.txt", "boom")
            with self.assertRaisesRegex(ValueError, "越界"):
                extract_portable_zip(evil_zip, tmp_path / "stage3")

            # Missing required EXE is rejected.
            incomplete_zip = tmp_path / "incomplete.zip"
            with zipfile.ZipFile(incomplete_zip, "w") as zf:
                zf.writestr("readme.txt", "no exe here")
            with self.assertRaisesRegex(ValueError, EXE_NAME):
                extract_portable_zip(incomplete_zip, tmp_path / "stage4")

    @unittest.skipUnless(sys.platform == "win32", "Windows PowerShell self-update test")
    def test_powershell_apply_script_replaces_and_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "中文路径测试"
            install_dir = root / "西交通识选课规划"
            (install_dir / INTERNAL_DIR).mkdir(parents=True)
            (install_dir / EXE_NAME).write_bytes(b"OLD_EXE_210")
            (install_dir / INTERNAL_DIR / "core.txt").write_text(
                "old-runtime", encoding="utf-8"
            )
            (install_dir / "README.md").write_text("user-readme", encoding="utf-8")

            updates_dir = root / "updates"
            zip_path = updates_dir / "update-2.2.0.zip"
            updates_dir.mkdir(parents=True)
            make_portable_zip(
                zip_path, nested=True, exe_bytes=b"NEW_EXE_220", inner="new-runtime"
            )
            stage_dir = updates_dir / "stage-2.2.0"
            payload_dir = extract_portable_zip(zip_path, stage_dir)
            script, plan = prepare_apply_script(
                updates_dir,
                install_dir,
                payload_dir,
                stage_dir=stage_dir,
                zip_path=zip_path,
                pid=0,
                relaunch=False,
                silent_on_error=True,
            )
            res = subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script),
                    "-PlanPath",
                    str(plan),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertEqual((install_dir / EXE_NAME).read_bytes(), b"NEW_EXE_220")
            self.assertEqual(
                (install_dir / INTERNAL_DIR / "runtime.txt").read_text("utf-8"),
                "new-runtime",
            )
            self.assertFalse((install_dir / INTERNAL_DIR / "core.txt").exists())
            self.assertEqual(
                (install_dir / "README.md").read_text("utf-8"), "user-readme"
            )
            self.assertFalse(stage_dir.exists())
            self.assertFalse(zip_path.exists())
            self.assertFalse(plan.exists())

            # Rollback test when payload is missing _internal.
            bad_payload = updates_dir / "broken_payload"
            bad_payload.mkdir(parents=True)
            (bad_payload / EXE_NAME).write_bytes(b"BROKEN")
            script2, plan2 = prepare_apply_script(
                updates_dir,
                install_dir,
                bad_payload,
                pid=0,
                relaunch=False,
                silent_on_error=True,
            )
            res2 = subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script2),
                    "-PlanPath",
                    str(plan2),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertNotEqual(res2.returncode, 0)
            self.assertEqual((install_dir / EXE_NAME).read_bytes(), b"NEW_EXE_220")
            self.assertTrue((install_dir / INTERNAL_DIR / "runtime.txt").is_file())

    @unittest.skipUnless(sys.platform == "win32", "Windows installer")
    def test_update_after_moving_original_files(self):
        # Run only against disposable files. A mock launch never runs an EXE.
        for fault in ("copy", "restart", "restore", "ready", "busy"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as temp:
                root = Path(temp).resolve()
                install, stage = root / "install", root / "updates" / "stage"
                for folder, label in ((install, "old"), (stage, "new")):
                    (folder / INTERNAL_DIR).mkdir(parents=True)
                    (folder / EXE_NAME).write_text(label, encoding="ascii")
                    (folder / INTERNAL_DIR / "marker").write_text(
                        label, encoding="ascii"
                    )
                script, plan = prepare_apply_script(
                    root / "updates",
                    install,
                    stage,
                    pid=123 if fault == "busy" else 0,
                    relaunch=True,
                    silent_on_error=True,
                )
                result = subprocess.run(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-NonInteractive",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(Path(__file__).with_name("update_fixture.ps1")),
                        "-Fault",
                        fault,
                        "-Directory",
                        str(root),
                    ],
                    capture_output=True,
                    timeout=20,
                    check=False,
                )
                self.assertEqual(
                    result.returncode, 0 if fault == "ready" else 1, result.stderr
                )
                self.assertTrue(script.is_file())
                self.assertFalse(plan.exists())
                log = (root / "updates/last-update.log").read_text(encoding="utf-8-sig")
                self.assertIn(
                    {
                        "copy": "Simulated partial copy",
                        "restart": "Simulated launch failure",
                        "ready": "Replacement verified.",
                        "busy": "Application did not exit in time",
                        "restore": "Rollback incomplete",
                    }[fault],
                    log,
                )
                if fault == "restore":
                    backup = next(install.glob("_update_backup_*"))
                    self.assertEqual((backup / EXE_NAME).read_text(), "old")
                    self.assertIn(
                        "Rollback incomplete",
                        (root / "updates/last-update.log").read_text(
                            encoding="utf-8-sig"
                        ),
                    )
                else:
                    expected = "new" if fault == "ready" else "old"
                    self.assertEqual((install / EXE_NAME).read_text(), expected)
                    self.assertEqual(
                        (install / INTERNAL_DIR / "marker").read_text(), expected
                    )
                if fault == "ready":
                    self.assertFalse(list(install.glob("_update_backup_*")))

    def test_archive_limits_and_existing_stage(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            z = root / "sample.zip"
            make_portable_zip(z)
            for key in ["MAX_MEMBERS", "MAX_EXPANDED_BYTES"]:
                with (
                    patch("desktop.updater." + key, 1),
                    self.assertRaisesRegex(ValueError, "超出限制"),
                ):
                    extract_portable_zip(z, root / "stage")
            with self.assertRaises(FileExistsError):
                extract_portable_zip(z, root)
            self.assertTrue(z.exists())

    def test_mirror_candidates_security_gate_and_error_formatting(self):
        valid_sha = "a" * 64
        url = f"https://github.com/Martin551199/XJTU-General-Education-Course-Planning/releases/download/v2.2.0/{ASSET_NAME}"
        rel_with_sha = ReleaseInfo(
            tag="v2.2.0",
            version="2.2.0",
            title="v2.2.0",
            notes="",
            html_url="https://github.com/Martin551199/XJTU-General-Education-Course-Planning/releases/tag/v2.2.0",
            published_at="",
            asset_name=ASSET_NAME,
            download_url=url,
            size=1024,
            sha256=valid_sha,
        )
        rel_no_sha = ReleaseInfo(**{**rel_with_sha.__dict__, "sha256": ""})
        self.assertTrue(is_valid_sha256(valid_sha))
        self.assertFalse(is_valid_sha256("not-a-sha"))

        # Security gate: without valid SHA-256, third-party mirrors must NEVER be used.
        for mode in ("auto", "mirror", "direct"):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                build_download_candidates(rel_no_sha, mode=mode)

        # Direct mode always uses only GitHub official URL.
        direct_cands = build_download_candidates(rel_with_sha, mode="direct")
        self.assertEqual(len(direct_cands), 1)
        self.assertEqual(direct_cands[0][1], url)

        # Auto mode prefers mirrors when no proxy, and official first when proxy exists.
        mirror_first = build_download_candidates(
            rel_with_sha, mode="auto", prefer_mirrors=True
        )
        self.assertTrue(mirror_first[0][2])
        self.assertFalse(mirror_first[-1][2])
        direct_first = build_download_candidates(
            rel_with_sha, mode="auto", prefer_mirrors=False
        )
        self.assertFalse(direct_first[0][2])
        self.assertTrue(direct_first[1][2])

        # Friendly Chinese error formatting for Windows socket errors.
        err_10060 = urllib.error.URLError(
            TimeoutError(
                "[WinError 10060] 由于连接方在一段时间后没有正确答复或连接的主机没有反应，连接尝试失败。"
            )
        )
        self.assertIn("连接超时", format_network_error(err_10060))
        err_10061 = urllib.error.URLError(OSError("[WinError 10061] actively refused"))
        self.assertIn("代理", format_network_error(err_10061))
        err_dns = urllib.error.URLError(OSError("[Errno 11001] getaddrinfo failed"))
        self.assertIn("域名解析", format_network_error(err_dns))

    def test_mirror_fallback_fake_200_tampered_zip_and_range_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            good_zip = tmp_path / "good.zip"
            # Deterministic incompressible payload ensures ZIP exceeds CHUNK_SIZE.
            payload = random.Random(42).randbytes(150_000)
            digest = make_portable_zip(
                good_zip,
                nested=True,
                exe_bytes=payload,
                inner="ok-runtime",
            )
            good_bytes = good_zip.read_bytes()
            # Same-size, valid PK\x03\x04 header, single flipped byte -> only SHA-256 catches it.
            tampered_bytes = bytearray(good_bytes)
            tampered_bytes[-10] ^= 0xFF
            tampered_bytes = bytes(tampered_bytes)
            range_hits = {"flaky_calls": 0, "got_range": False}

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def do_GET(self):
                    if self.path.startswith("/html-mirror/"):
                        body = b"<html><body>Rate limited mirror page</body></html>"
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                    elif self.path.startswith("/nonzip-mirror/"):
                        body = b"NOT_A_ZIP_BINARY" + b"0" * (len(good_bytes) - 16)
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                    elif self.path.startswith("/tampered-mirror/"):
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(len(tampered_bytes)))
                        self.end_headers()
                        self.wfile.write(tampered_bytes)
                    elif self.path.startswith("/flaky-resume/"):
                        range_hits["flaky_calls"] += 1
                        rng = self.headers.get("Range", "")
                        split = len(good_bytes) // 2
                        if rng.startswith("bytes="):
                            start = int(rng.split("=", 1)[1].split("-", 1)[0])
                            part = good_bytes[start:]
                            range_hits["got_range"] = True
                            self.send_response(206)
                            self.send_header("Content-Type", "application/octet-stream")
                            self.send_header(
                                "Content-Range",
                                f"bytes {start}-{len(good_bytes) - 1}/{len(good_bytes)}",
                            )
                            self.send_header("Content-Length", str(len(part)))
                            self.end_headers()
                            self.wfile.write(part)
                        else:
                            # Claim full length but drop connection halfway through.
                            self.send_response(200)
                            self.send_header("Content-Type", "application/octet-stream")
                            self.send_header("Content-Length", str(len(good_bytes)))
                            self.end_headers()
                            self.wfile.write(good_bytes[:split])
                            self.wfile.flush()
                    elif self.path == "/direct-503":
                        self.send_response(503)
                        self.end_headers()
                    else:
                        self.send_response(404)
                        self.end_headers()

            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

            base = f"http://127.0.0.1:{server.server_port}"
            release = ReleaseInfo(
                tag="v2.2.1",
                version="2.2.1",
                title="v2.2.1",
                notes="",
                html_url="https://github.com/Martin551199/XJTU-General-Education-Course-Planning/releases/tag/v2.2.1",
                published_at="",
                asset_name=ASSET_NAME,
                download_url=f"{base}/direct-503",
                size=len(good_bytes),
                sha256=digest,
            )
            statuses: list[str] = []
            dest = tmp_path / "resumed.zip"
            download_release_asset(
                release,
                dest,
                on_status=statuses.append,
                allow_any_host=True,
                mode="mirror",
                mirrors=[
                    ("坏镜像-HTML", f"{base}/html-mirror"),
                    ("坏镜像-非ZIP", f"{base}/nonzip-mirror"),
                    ("坏镜像-篡改包", f"{base}/tampered-mirror"),
                    ("可续传镜像", f"{base}/flaky-resume"),
                ],
                min_speed_bytes=0,
            )
            self.assertTrue(dest.is_file())
            self.assertEqual(dest.read_bytes(), good_bytes)
            self.assertTrue(range_hits["got_range"])
            self.assertGreaterEqual(range_hits["flaky_calls"], 2)
            self.assertTrue(any("断点续传" in s for s in statuses))
            self.assertTrue(any("SHA-256" in s for s in statuses))
            self.assertTrue(any("切换" in s for s in statuses))

    def test_slow_source_switches_to_fast_fallback_and_web_403_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            good_zip = tmp_path / "fast.zip"
            payload = random.Random(99).randbytes(160_000)
            digest = make_portable_zip(
                good_zip,
                nested=True,
                exe_bytes=payload,
            )
            good_bytes = good_zip.read_bytes()

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def do_GET(self):
                    if self.path == "/api-403":
                        self.send_response(403)
                        self.end_headers()
                    elif self.path == "/web-latest":
                        body = json.dumps({"tag_name": "v2.3.1"}).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                    elif self.path.startswith("/slow.zip/"):
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(len(good_bytes)))
                        self.end_headers()
                        pos = 0
                        try:
                            while pos < len(good_bytes):
                                self.wfile.write(good_bytes[pos : pos + 8192])
                                self.wfile.flush()
                                pos += 8192
                                time.sleep(0.03)
                        except OSError:
                            pass
                    elif self.path == "/fast.zip":
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(len(good_bytes)))
                        self.end_headers()
                        self.wfile.write(good_bytes)
                    else:
                        self.send_response(404)
                        self.end_headers()

            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

            base = f"http://127.0.0.1:{server.server_port}"
            web_rel = fetch_latest_release(
                f"{base}/api-403",
                allow_any_host=True,
                web_fallback_url=f"{base}/web-latest",
            )
            self.assertEqual(web_rel.version, "2.3.1")
            self.assertEqual(web_rel.download_url, "")

            release = ReleaseInfo(
                tag="v2.3.1",
                version="2.3.1",
                title="v2.3.1",
                notes="",
                html_url="https://github.com/Martin551199/XJTU-General-Education-Course-Planning/releases/tag/v2.3.1",
                published_at="",
                asset_name=ASSET_NAME,
                download_url=f"{base}/fast.zip",
                size=len(good_bytes),
                sha256=digest,
            )
            statuses: list[str] = []
            dest = tmp_path / "switched.zip"
            download_release_asset(
                release,
                dest,
                on_status=statuses.append,
                allow_any_host=True,
                mode="mirror",
                mirrors=[("慢速镜像", f"{base}/slow.zip")],
                min_speed_bytes=512 * 1024,
                slow_grace_seconds=0.18,
            )
            self.assertEqual(dest.read_bytes(), good_bytes)
            self.assertTrue(any("速度过慢" in s for s in statuses))


class UpdaterGuiTests(unittest.TestCase):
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

    def _sample_release(self, version="2.3.0"):
        return ReleaseInfo(
            tag=f"v{version}",
            version=version,
            title=f"v{version}",
            notes="1. 新增自动更新\n2. 修复若干问题",
            html_url=f"https://github.com/Martin551199/XJTU-General-Education-Course-Planning/releases/tag/v{version}",
            published_at="2026-12-27T08:00:00Z",
            asset_name=ASSET_NAME,
            download_url=f"https://github.com/Martin551199/XJTU-General-Education-Course-Planning/releases/download/v{version}/{ASSET_NAME}",
            size=85_000_000,
        )

    def _wait_update_done(self):
        limit = time.monotonic() + 5
        while self.win._update_busy and time.monotonic() < limit:
            QTest.qWait(30)
        self.app.processEvents()

    def test_auto_check_defers_for_tour_and_respects_skipped_version(self):
        release = self._sample_release("2.3.0")
        prompted = []
        with patch.object(
            self.win,
            "prompt_update",
            side_effect=lambda r, **kw: prompted.append(r.version) or False,
        ):
            self.assertTrue(self.win.tour.active)
            self.win.check_updates(manual=False, fetcher=lambda: release)
            self._wait_update_done()
            # Deferred while tour is open; header badge is already available.
            self.assertEqual(prompted, [])
            self.assertTrue(self.win.update_button.isVisible())
            self.assertEqual(self.win.update_button.text(), "更新 v2.3.0")

            # Finishing tour triggers the deferred update prompt.
            self.win.tour.skip_btn.click()
            QTest.qWait(220)
            self.assertEqual(prompted, ["2.3.0"])

            # Skipping this version persists to profile.json and suppresses auto prompts.
            dlg = UpdateDialog(self.win, release, install_dir=None)
            dlg.skip_btn.click()
            self.assertEqual(Model(self.tmp.name).state["skippedVersion"], "2.3.0")
            self.assertFalse(self.win.update_button.isVisible())

            prompted.clear()
            self.win.check_updates(manual=False, fetcher=lambda: release)
            self._wait_update_done()
            self.assertEqual(prompted, [])

            # Manual check still surfaces the skipped version.
            self.win.check_updates(manual=True, fetcher=lambda: release)
            self._wait_update_done()
            self.assertEqual(prompted, ["2.3.0"])

    def test_manual_up_to_date_and_error_handling(self):
        same = self._sample_release(APP_VERSION)
        with (
            patch("desktop.app.show_up_to_date_dialog") as up_to_date,
            patch("desktop.app.show_check_error_dialog") as err_dlg,
        ):
            self.win.tour.skip_btn.click()
            self.win.check_updates(manual=True, fetcher=lambda: same)
            self._wait_update_done()
            up_to_date.assert_called_once()
            err_dlg.assert_not_called()

            # Auto-check errors stay completely silent.
            self.win.check_updates(
                manual=False,
                fetcher=lambda: (_ for _ in ()).throw(ValueError("offline")),
            )
            self._wait_update_done()
            err_dlg.assert_not_called()

            # Manual-check errors notify the user.
            self.win.check_updates(
                manual=True,
                fetcher=lambda: (_ for _ in ()).throw(ValueError("offline")),
            )
            self._wait_update_done()
            err_dlg.assert_called_once()

    def test_update_dialog_downloads_stages_and_launches_script(self):
        release = self._sample_release("2.2.0")
        install_dir = Path(self.tmp.name) / "app_dir"
        (install_dir / INTERNAL_DIR).mkdir(parents=True)
        (install_dir / EXE_NAME).write_bytes(b"OLD")

        launched = []
        sample = Path(self.tmp.name) / "sample.zip"
        digest = make_portable_zip(sample, nested=True, exe_bytes=b"NEW_EXE")
        release = replace(release, size=sample.stat().st_size, sha256=digest)

        def fake_download(rel, dest, *, on_progress=None, cancel_event=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(sample.read_bytes())
            if on_progress:
                size = dest.stat().st_size
                on_progress(size, size)
            return dest

        with patch("desktop.updater.QMessageBox.warning") as warn_box:
            dlg = UpdateDialog(
                self.win,
                release,
                install_dir=install_dir,
                downloader=fake_download,
                launcher=lambda s, p: launched.append((s, p)),
            )
            dlg.setAttribute(Qt.WA_DontShowOnScreen)
            dlg.show()
            self.app.processEvents()
            self.assertTrue(dlg.can_auto_apply)
            self.assertTrue(dlg.update_btn.isVisible())

            dlg.update_btn.click()
            limit = time.monotonic() + 5
            while not dlg.applied and time.monotonic() < limit:
                QTest.qWait(30)
            warn_box.assert_not_called()
        self.assertTrue(dlg.applied)
        self.assertEqual(len(launched), 1)
        script, plan = launched[0]
        self.assertTrue(script.is_file())
        self.assertTrue(plan.is_file())
        plan_data = json.loads(plan.read_text("utf-8"))
        self.assertEqual(Path(plan_data["installDir"]), install_dir.resolve())
        self.assertTrue((Path(plan_data["payloadDir"]) / EXE_NAME).is_file())

    def test_late_cancel_esc_and_close_never_launch(self):
        root = Path(self.tmp.name)
        sample = root / "demo.zip"
        sha = make_portable_zip(sample)
        release = replace(
            self._sample_release(), size=sample.stat().st_size, sha256=sha
        )

        def download(rel, dest, **kwargs):
            dest.write_bytes(sample.read_bytes())

        for action in ("cancel", "esc", "close"):
            with self.subTest(action=action):
                started, finish = threading.Event(), threading.Event()
                launched = []

                def extract(path, stage, started=started, finish=finish):
                    started.set()
                    finish.wait(3)
                    return stage

                dlg = UpdateDialog(
                    self.win,
                    release,
                    install_dir=root,
                    downloader=download,
                    extractor=extract,
                    launcher=lambda *args, out=launched: out.append(args),
                )
                dlg.setAttribute(Qt.WA_DontShowOnScreen)
                dlg.show()
                dlg.start_download()
                self.assertTrue(started.wait(2))
                if action == "cancel":
                    dlg.later_btn.click()
                elif action == "esc":
                    QTest.keyClick(dlg, Qt.Key_Escape)
                else:
                    dlg.close()
                self.assertTrue(dlg._cancel.is_set())
                finish.set()
                for _ in range(80):
                    if not dlg._downloading:
                        break
                    QTest.qWait(20)
                self.assertFalse(dlg._downloading)
                self.assertFalse(launched)
                dlg.close()

    def test_on_disk_digest_and_ready_cancel(self):
        root = Path(self.tmp.name)
        launched = []
        release = replace(self._sample_release(), size=3, sha256="a" * 64)

        def download(rel, dest, **kwargs):
            dest.write_bytes(b"abc")

        dlg = UpdateDialog(
            self.win,
            release,
            install_dir=root,
            downloader=download,
            launcher=lambda *args: launched.append(args),
        )
        with patch.object(dlg, "_show_error_dialog") as err:
            dlg.start_download()
            for _ in range(80):
                if err.called:
                    break
                QTest.qWait(20)
            self.assertIn("SHA-256", err.call_args.args[0])
        dlg._downloading = True
        dlg._events.put(("ready", root, root))
        dlg.cancel_or_close()
        dlg._poll()
        self.assertFalse(launched)
        dlg.close()

    def test_source_mode_hides_auto_apply_and_guide_button_exists(self):
        release = self._sample_release("2.2.0")
        dlg = UpdateDialog(self.win, release, install_dir=None)
        dlg.setAttribute(Qt.WA_DontShowOnScreen)
        dlg.show()
        self.app.processEvents()
        self.assertFalse(dlg.can_auto_apply)
        self.assertFalse(dlg.update_btn.isVisible())
        self.assertIn("源码运行模式", dlg.mode_hint.text())
        dlg.close()

        guide = Guide(self.win)
        guide.setAttribute(Qt.WA_DontShowOnScreen)
        guide.show()
        self.app.processEvents()
        self.assertEqual(guide.check_update.text(), "检查更新")
        guide.close()

    def test_legacy_profile_without_skipped_version_loads_cleanly(self):
        raw = json.loads(self.m.profile.read_text("utf-8"))
        raw.pop("skippedVersion", None)
        self.m.profile.write_text(json.dumps(raw), encoding="utf-8")
        reloaded = Model(self.tmp.name)
        self.assertFalse(reloaded.warnings)
        self.assertEqual(reloaded.state["skippedVersion"], "")

    def test_update_dialog_progress_style_source_selector_and_wrapped_error(self):
        install_dir = Path(self.tmp.name) / "app_dir_ui"
        (install_dir / INTERNAL_DIR).mkdir(parents=True)
        (install_dir / EXE_NAME).write_bytes(b"OLD")

        rel_with_sha = ReleaseInfo(
            **{**self._sample_release("2.3.0").__dict__, "sha256": "b" * 64}
        )
        seen_modes = []

        def fake_download(
            rel,
            dest,
            *,
            on_progress=None,
            on_status=None,
            cancel_event=None,
            mode="auto",
        ):
            seen_modes.append(mode)
            if on_status:
                on_status("正在连接 GitHub 官方源…")
            raise ValueError(
                "已自动尝试 6 条下载线路均失败（加速镜像 1：连接超时；GitHub 官方源：连接超时）"
            )

        with patch.object(UpdateDialog, "_show_error_dialog") as err_box:
            dlg = UpdateDialog(
                self.win,
                rel_with_sha,
                install_dir=install_dir,
                downloader=fake_download,
            )
            dlg.setAttribute(Qt.WA_DontShowOnScreen)
            dlg.show()
            self.app.processEvents()

            self.assertFalse(dlg.progress.isTextVisible())
            self.assertTrue(dlg.status_label.wordWrap())
            self.assertTrue(dlg.source_row.isVisible())
            dlg.source_mode.setCurrentIndex(2)  # 仅 GitHub 官方源
            self.assertEqual(dlg.selected_mode(), "direct")

            dlg.update_btn.click()
            limit = time.monotonic() + 5
            while not err_box.called and time.monotonic() < limit:
                QTest.qWait(30)
            self.app.processEvents()

            self.assertEqual(seen_modes, ["direct"])
            err_box.assert_called_once()
            self.assertIn("已自动尝试 6 条下载线路", dlg.status_label.text())
            self.assertTrue(dlg.source_mode.isEnabled())
            dlg.close()

        # Without SHA-256, mirror selector stays hidden and mode falls back to direct.
        rel_no_sha = self._sample_release("2.3.0")
        dlg2 = UpdateDialog(self.win, rel_no_sha, install_dir=install_dir)
        dlg2.setAttribute(Qt.WA_DontShowOnScreen)
        dlg2.show()
        self.app.processEvents()
        self.assertFalse(dlg2.can_auto_apply)
        self.assertFalse(dlg2.source_row.isVisible())
        self.assertEqual(dlg2.selected_mode(), "direct")
        dlg2.close()
