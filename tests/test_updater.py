"""Unit and integration tests for GitHub Releases auto-update and self-replacement."""

import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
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
    download_release_asset,
    extract_portable_zip,
    fetch_latest_release,
    is_allowed_github_url,
    is_newer,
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
        self.assertEqual(APP_VERSION, "2.2.0")
        self.assertFalse(is_newer("v2.2.0", "2.2.0"))
        self.assertFalse(is_newer("2.1.9", "2.2.0"))
        self.assertFalse(is_newer("v2.2.0-beta.1", "2.2.0"))
        self.assertTrue(is_newer("v2.2.1", "2.2.0"))
        self.assertTrue(is_newer("2.3.0", "2.2.0"))
        self.assertTrue(is_newer("v2.10.0", "2.3.0"))
        self.assertTrue(is_newer("v2.3.0-rc.1", "2.2.0"))
        self.assertFalse(is_newer("invalid-tag", "2.2.0"))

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

        def fake_download(rel, dest, *, on_progress=None, cancel_event=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            make_portable_zip(dest, nested=True, exe_bytes=b"NEW_EXE")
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
