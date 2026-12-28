"""Keep the bundled Edge automation runtime compressed between sessions."""

import hashlib
import lzma
import os
import sys
import tempfile
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path

from playwright.sync_api import sync_playwright

# Windows x64 node.exe shipped in the pinned Playwright 1.66.1 wheel.
NODE_SHA256 = "b1ace379282a421fdd144e7b4b6870bec23daba268f8919e3405b307d7c5500e"
NODE_SIZE = 100523336


def unpack_node(archive, target):
    digest = hashlib.sha256()
    size = 0
    with lzma.open(archive, "rb") as source, target.open("xb") as dest:
        while chunk := source.read(1024 * 1024):
            size += len(chunk)
            if size > NODE_SIZE:
                raise ValueError("同步组件大小异常")
            digest.update(chunk)
            dest.write(chunk)
    if size != NODE_SIZE or digest.hexdigest() != NODE_SHA256:
        raise ValueError("同步组件校验失败")


def clean_runtime(folder):
    # Only after acquiring the single-instance lock. Ignore files still in use.
    for directory in Path(folder).glob("sync-runtime-????????"):
        with suppress(OSError):
            if (
                directory.is_dir()
                and not directory.is_symlink()
                and not directory.is_junction()
            ):
                (directory / "node.exe").unlink(missing_ok=True)
                directory.rmdir()


@contextmanager
def browser_driver(folder):
    with ExitStack() as stack:
        if not getattr(sys, "frozen", False):
            yield stack.enter_context(sync_playwright())
            return
        directory = stack.enter_context(
            tempfile.TemporaryDirectory(
                dir=folder, prefix="sync-runtime-", ignore_cleanup_errors=True
            )
        )
        target = Path(directory) / "node.exe"
        archive = Path(sys._MEIPASS) / "playwright/driver/node.exe.xz"
        unpack_node(archive, target)
        # Only the session worker starts drivers. Restore the environment as soon
        # as Playwright has spawned its child, even if startup fails.
        key = "PLAYWRIGHT_NODEJS_PATH"
        previous = os.environ.get(key)
        os.environ[key] = str(target)
        try:
            driver = stack.enter_context(sync_playwright())
        finally:
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous
        yield driver
