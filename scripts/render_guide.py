"""Render offline help examples from a throwaway desktop session, never a user's profile."""

import tempfile

from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

from desktop.account import Account
from desktop.app import Window
from desktop.model import ROOT, Model
from desktop.personal import snapshot
from desktop.ui import STYLE


def main():
    app = QApplication([])
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    folder = ROOT / "desktop/examples"
    folder.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        model = Model(temp)
        win = Window(model)
        win.setAttribute(Qt.WA_DontShowOnScreen)
        win.resize(1040, 720)
        win.show()

        def capture(num, height):
            QTest.qWait(80)
            panel = win.content
            image = panel.grab(QRect(0, 0, panel.width(), min(height, panel.height())))
            if not image.save(str(folder / f"{num}.png")):
                raise RuntimeError("Cannot save example")

        for day, start, end, count in [(1, 1, 4, 16), (3, 3, 4, 8)]:
            win.grid.weeks = set(range(1, count + 1))
            win.grid.start((day, start))
            win.grid.drag((day, end))
            win.grid.commit()
        win.grid.weeks = set(range(1, 17))
        win.grid.update()
        QTest.qWait(80)
        capture(1, round(win.grid.y() + win.grid.cell(1, 4).bottom() + 4))
        model.add(model.by_id["CORE100101[01]"])
        model.add(model.by_id["CORE100102[01]"], True)
        win.go(1)
        capture(2, 287)
        win.go(2)
        capture(3, 281)
        win.go(3)
        for _ in range(400):
            if not win.pending:
                break
            QTest.qWait(50)
        assert win.result and win.result["plans"]
        capture(4, 256)
        win.go(4)
        win.content.findChild(QLineEdit).setText("CORE100103")
        capture(5, 282)
        win.go(5)
        capture(6, 250)
        win.go(6)
        capture(7, 215)
        win.go(7)
        capture(8, 355)
        sample = snapshot(
            [
                {
                    "KCM": "高等数学",
                    "KCH": "MATH101",
                    "KCXZDM_DISPLAY": "必修",
                    "XF": "5",
                    "SKZC": "1" * 16,
                    "SKXQ": "1",
                    "KSJC": "1",
                    "JSJC": "2",
                    "SKJS": "示例教师",
                    "JASMC": "主楼 A301",
                },
                {
                    "KCM": "3D打印.材料之光",
                    "KCH": "CORE100102",
                    "KXH": "1",
                    "XF": "2",
                    "SKZC": "1" * 8,
                    "SKXQ": "2",
                    "KSJC": "9",
                    "JSJC": "10",
                    "SKJS": "示例教师",
                    "JASMC": "中3-2358",
                },
            ],
            [],
            {},
        )
        sample["updated"] = "2026-12-26 17:35"
        win.session.online = True
        account = Account(win)
        account.setAttribute(Qt.WA_DontShowOnScreen)
        account.apply_snapshot(sample)
        account.show()
        QTest.qWait(100)
        if not account.grab(QRect(0, 0, account.width(), 410)).save(
            str(folder / "9.png")
        ):
            raise RuntimeError("Cannot save account example")
        account.accept()
        win.close()


if __name__ == "__main__":
    main()
