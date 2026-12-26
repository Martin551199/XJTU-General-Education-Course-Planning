"""Build the portable Windows distribution from the repository root."""

import filecmp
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


def package(output: Path):
    """Package only the runtime and notes, leaving previews and user files alone."""
    for filename in ("修改日志.txt", "README.md"):
        shutil.copy2(ROOT / filename, output / filename)
    archive = output / f"{NAME}-Windows-x64.zip"
    tmp = archive.with_suffix(".zip.tmp")
    with ZipFile(tmp, "w", compression=ZIP_DEFLATED, compresslevel=5) as z:
        for filename in (f"{NAME}.exe", "修改日志.txt", "README.md"):
            z.write(output / filename, Path(NAME) / filename)
        for file in (output / "_internal").rglob("*"):
            if file.is_file():
                z.write(file, Path(NAME) / file.relative_to(output))
    tmp.replace(archive)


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
        "public/资料/基础通识类课程限选要求.jpg",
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
    shutil.copytree(
        work / "dist" / NAME, output, dirs_exist_ok=True, copy_function=copy_changed
    )
    package(output)


if __name__ == "__main__":
    build()
