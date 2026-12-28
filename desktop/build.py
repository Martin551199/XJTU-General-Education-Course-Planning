"""Build the portable Windows distribution from the repository root."""

import filecmp
import hashlib
import shutil
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import PyInstaller.__main__
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from desktop.model import ROOT

NAME = "西交通识选课规划"


def copy_changed(source, destination):
    # Loaded Windows DLLs cannot be overwritten, even with identical content.
    if Path(destination).is_file() and filecmp.cmp(source, destination, shallow=False):
        return destination
    return shutil.copy2(source, destination)


def sync_internal(source: Path, destination: Path):
    """Copy built _internal files and remove stale assets no longer present in the build."""
    shutil.copytree(source, destination, dirs_exist_ok=True, copy_function=copy_changed)
    src_internal = source / "_internal"
    dst_internal = destination / "_internal"
    if not dst_internal.is_dir():
        return
    for item in sorted(dst_internal.rglob("*"), reverse=True):
        rel = item.relative_to(dst_internal)
        if not (src_internal / rel).exists():
            if item.is_file() or item.is_symlink():
                item.unlink(missing_ok=True)
            elif item.is_dir():
                try:
                    item.rmdir()
                except OSError:
                    pass


def package(output: Path):
    """Package only the application executable and runtime into the portable ZIP."""
    for filename in ("修改日志.txt", "README.md"):
        shutil.copy2(ROOT / filename, output / filename)
    archive = output / f"{NAME}-Windows-x64.zip"
    tmp = archive.with_suffix(".zip.tmp")
    with ZipFile(tmp, "w", compression=ZIP_DEFLATED, compresslevel=5) as z:
        z.write(output / f"{NAME}.exe", Path(NAME) / f"{NAME}.exe")
        for file in (output / "_internal").rglob("*"):
            if file.is_file():
                z.write(file, Path(NAME) / file.relative_to(output))
    tmp.replace(archive)
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    archive.with_suffix(".zip.sha256").write_text(
        f"{digest}  {archive.name}\n", encoding="utf-8", newline="\n"
    )


def build(output: Path = ROOT / "output"):
    app = QApplication([])
    work = ROOT / "work" / "desktop"
    work.mkdir(parents=True, exist_ok=True)
    icon = work / "app.ico"
    if (
        not QIcon(str(ROOT / "desktop/logo.svg"))
        .pixmap(256, 256)
        .save(str(icon), "ICO")
    ):
        raise RuntimeError("Cannot create Windows icon")
    app.quit()
    assets = [
        "desktop/bridge.js",
        "desktop/academic.js",
        "desktop/*.svg",
        "desktop/examples/*.png",
        "public/engine.js",
        "public/curriculum.js",
        "public/sync-core.js",
        "public/data/catalog.json",
        "public/data/community-reviews.json",
        "public/data/history-courses.json",
        "companion/school-helper.js",
    ]
    args = [
        "--noconfirm",
        "--windowed",
        "--onedir",
        "--noupx",
        "--name",
        NAME,
        "--icon",
        str(icon),
        "--paths",
        str(ROOT),
        "--workpath",
        str(work),
        "--specpath",
        str(work),
        "--distpath",
        str(work / "dist"),
    ]
    for name in assets:
        args.extend(["--add-data", f"{ROOT / name}:{Path(name).parent}"])
    for dependency in (
        "PySide6-Essentials",
        "shiboken6",
        "quickjs-ng",
        "playwright",
        "greenlet",
    ):
        dist = distribution(dependency)
        for file in dist.files or []:
            if ".dist-info/licenses/" in str(file):
                args.extend(
                    ["--add-data", f"{dist.locate_file(file)}:licenses/{dependency}"]
                )
    PyInstaller.__main__.run([*args, str(ROOT / "desktop/app.py")])
    # PyInstaller clears its destination on rebuild. Stage outside the shared output.
    sync_internal(work / "dist" / NAME, output)
    package(output)


if __name__ == "__main__":
    build()
