"""Portable runtime startup, error and cleanup paths with a disposable profile."""

import hashlib
import lzma
import os
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from desktop import runtime
from desktop.jwxt import Session


class RuntimeTests(unittest.TestCase):
    def test_portable_driver_is_verified_scoped_and_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            archive = folder / "playwright/driver/node.exe.xz"
            archive.parent.mkdir(parents=True)
            sample = b"driver fixture"
            archive.write_bytes(lzma.compress(sample))
            started = []

            @contextmanager
            def fake_start():
                node = Path(os.environ["PLAYWRIGHT_NODEJS_PATH"])
                self.assertEqual(node.read_bytes(), sample)
                started.append(node)
                yield "ready"
                self.assertTrue(node.exists())

            with (
                patch.object(sys, "frozen", True, create=True),
                patch.object(sys, "_MEIPASS", str(folder), create=True),
                patch.object(runtime, "NODE_SIZE", len(sample)),
                patch.object(
                    runtime, "NODE_SHA256", hashlib.sha256(sample).hexdigest()
                ),
                patch.object(runtime, "sync_playwright", fake_start),
                patch.dict(os.environ, PLAYWRIGHT_NODEJS_PATH="original"),
            ):
                with runtime.browser_driver(folder) as driver:
                    self.assertEqual(driver, "ready")
                    self.assertEqual(os.environ["PLAYWRIGHT_NODEJS_PATH"], "original")
                self.assertFalse(started[0].exists())
                for bad in (b"x" * len(sample), sample + b"x", sample[:1]):
                    archive.write_bytes(lzma.compress(bad))
                    with self.assertRaises(ValueError), runtime.browser_driver(folder):
                        self.fail("invalid runtime was started")
                self.assertEqual(len(started), 1)
                self.assertEqual(list(folder.glob("sync-runtime-*")), [])

    def test_clean_only_owned_node_when_starting_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            interrupted = folder / "sync-runtime-abcdefgh"
            interrupted.mkdir()
            (interrupted / "node.exe").touch()
            (folder / "node.exe").touch()
            runtime.clean_runtime(folder)
            self.assertFalse(interrupted.exists())
            self.assertTrue((folder / "node.exe").exists())

    def test_startup_failure_reaches_both_request_types(self):
        session = Session()
        self.addCleanup(session.close, wait=True)
        with patch("desktop.jwxt.browser_driver", side_effect=OSError):
            job = {"cancelled": False}
            session.submit_catalog(job)
            session.refresh(2026)
            kind, message = session.events.get(timeout=5)
            self.assertEqual(kind, "error")
            self.assertIn("同步组件", message)
            self.assertEqual(job["state"], "error")
            self.assertTrue(job["finished"])

    def test_cancel_during_driver_start_avoids_browser_launch(self):
        session = Session()
        self.addCleanup(session.close, wait=True)
        job = {"cancelled": False}

        @contextmanager
        def cancel_on_start(_folder):
            job["cancelled"] = True
            yield object()

        with (
            patch("desktop.jwxt.browser_driver", cancel_on_start),
            patch.object(session, "_launch") as launch,
        ):
            session.submit_catalog(job)
            limit = time.monotonic() + 5
            while not job.get("finished") and time.monotonic() < limit:
                time.sleep(0.01)
            self.assertTrue(job.get("finished"))
            launch.assert_not_called()
