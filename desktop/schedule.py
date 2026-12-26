from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QButtonGroup, QToolTip, QWidget

from .ui import MUTE, box, button, label, row

DAYS = "一二三四五六日"


def timetable(courses):
    result = {}
    for course in courses:
        for session in course["sessions"]:
            for week in session["weeks"]:
                for period in range(session["start"], session["end"] + 1):
                    result[f"{week}-{session['day']}-{period}"] = course["name"]
    return result


class Grid(QWidget):
    changed = Signal()

    def __init__(self, state, fixed, preview=None, school=None):
        super().__init__()
        self.state = state
        self.busy = set(state["busy"])
        self.school = timetable(
            state.get("school", {}).get("current", []) if school is None else school
        )
        self.fixed = timetable(fixed)
        self.preview = None if preview is None else [timetable([c]) for c in preview]
        self.weeks = set(range(1, 17))
        self.history = []
        self.cursor_cell = (1, 1)
        self.anchor = self.hover = None
        self.setMouseTracking(True)
        self.setMinimumSize(550, 332)
        self.setAccessibleName("每周课表，方向键移动，空格切换忙时")
        if preview is None:
            self.setFocusPolicy(Qt.StrongFocus)
            self.setCursor(Qt.PointingHandCursor)

    def cell(self, day, period):
        w = (self.width() - 76) / 7
        h = (self.height() - 45) / 12
        return QRectF(
            76 + (day - 1) * w + 2,
            32 + (period - 1) * h + 6 * ((period - 1) // 4) + 2,
            w - 4,
            h - 4,
        )

    def keys(self, d, p):
        return {f"{w}-{d}-{p}" for w in self.weeks}

    def locate(self, pos):
        for d in range(1, 8):
            for p in range(1, 13):
                if self.cell(d, p).adjusted(-2, -2, 2, 2).contains(pos):
                    return d, p

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        def text(rect, s, color=MUTE, bold=False, size=13):
            painter.setPen(QColor(color))
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(size)
            font.setBold(bold)
            painter.setFont(font)
            painter.drawText(rect, Qt.AlignCenter, s)

        text(QRectF(0, 0, 75, 30), "节次")
        for i, name in enumerate(["上\n午", "下\n午", "晚\n上"]):
            a, b = self.cell(1, 1 + i * 4), self.cell(1, 4 + i * 4)
            block = QRectF(0, a.top(), 31, b.bottom() - a.top())
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#ebebeb"))
            painter.drawRect(block)
            text(block, name, "#333333", True)
        for d in range(1, 8):
            r = self.cell(d, 1)
            text(
                QRectF(r.left(), 0, r.width(), 29),
                "周" + DAYS[d - 1],
                MUTE if d > 5 else "#111111",
                True,
                14,
            )
            for p in range(1, 13):
                r = self.cell(d, p)
                if d == 1:
                    text(QRectF(32, r.top(), 42, r.height()), str(p))
                keys = self.keys(d, p)
                busy = keys & self.busy
                fixed = bool(keys & self.fixed.keys())
                picks = [
                    str(i + 1)
                    for i, c in enumerate(self.preview or [])
                    if keys & c.keys()
                ]
                bg, fg, title = ("#f3f3f3" if d < 6 else "#eaeaea"), MUTE, ""
                partial = False
                if picks:
                    bg, fg, title = "#171717", "white", "志愿" + "/".join(picks)
                elif fixed:
                    bg, fg, title = "#cfcfcf", "#151515", "在修"
                    if busy:
                        bg, fg, title = "#b51c13", "#ffffff", "请核对"
                elif keys & self.school.keys():
                    bg, fg, title = "#dedede", "#151515", "课表"
                elif busy:
                    partial = len(busy) < len(keys)
                    bg, fg, title = "#f9dfdd", "#ae1b12", "部分" if partial else "忙"
                focused = (d, p) == self.hover or (
                    self.hasFocus() and (d, p) == self.cursor_cell
                )
                painter.setPen(QPen(QColor("#d52318"), 1.6) if focused else Qt.NoPen)
                painter.setBrush(QColor(bg))
                painter.drawRect(r)
                if partial:
                    painter.save()
                    painter.setClipRect(r.adjusted(3, 2, -3, -2))
                    painter.setPen(QPen(QColor("#f0bdb9"), 3))
                    for x in range(int(r.left()), int(r.right() + r.height()), 10):
                        painter.drawLine(
                            x, int(r.top()), x - int(r.height()), int(r.bottom())
                        )
                    painter.restore()
                text(r, title, fg, True, 12)
        painter.end()

    def start(self, cell):
        self.anchor = self.cursor_cell = cell
        self.original = self.busy.copy()
        self.erasing = self.keys(*cell) <= self.busy
        self.drag(cell)

    def drag(self, cell):
        left, right = sorted([self.anchor[0], cell[0]])
        top, bottom = sorted([self.anchor[1], cell[1]])
        selected = set()
        for d in range(left, right + 1):
            for p in range(top, bottom + 1):
                selected.update(self.keys(d, p))
        self.busy = (
            self.original - selected if self.erasing else self.original | selected
        )
        self.update()

    def commit(self):
        self.anchor = None
        if self.original != self.busy:
            self.history = self.history[-29:] + [self.original]
            self.changed.emit()
        self.update()

    def clear(self):
        self.original = self.busy
        self.busy = {k for k in self.busy if int(k.split("-")[0]) not in self.weeks}
        self.commit()

    def undo(self):
        if self.history:
            self.busy = self.history.pop()
            self.changed.emit()
            self.update()

    def mousePressEvent(self, e):
        cell = self.locate(e.position())
        if cell and self.preview is None and e.button() == Qt.LeftButton:
            QToolTip.hideText()
            self.start(cell)

    def mouseMoveEvent(self, e):
        cell = self.locate(e.position())
        if cell == self.hover:
            return
        self.hover = cell
        self.update()
        if cell and self.anchor:
            self.drag(cell)
        elif cell:
            keys = self.keys(*cell)
            courses = {
                c[k]
                for c in [self.fixed, self.school, *(self.preview or [])]
                for k in keys
                if k in c
            }
            weeks = sorted(int(k.split("-")[0]) for k in self.busy & keys)
            self.setToolTip(
                "\n".join(
                    [
                        f"周{DAYS[cell[0] - 1]} · 第 {cell[1]} 节",
                        *courses,
                        "忙时周次  " + ", ".join(map(str, weeks)) if weeks else "",
                    ]
                )
            )

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def mouseReleaseEvent(self, e):
        if self.anchor and e.button() == Qt.LeftButton:
            cell = self.locate(e.position())
            if cell:
                self.drag(cell)
            self.commit()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Space:
            self.start(self.cursor_cell)
            self.commit()
        elif e.key() == Qt.Key_Z and e.modifiers() & Qt.ControlModifier:
            self.undo()
        else:
            d, p = self.cursor_cell
            d += int(e.key() == Qt.Key_Right) - int(e.key() == Qt.Key_Left)
            p += int(e.key() == Qt.Key_Down) - int(e.key() == Qt.Key_Up)
            self.cursor_cell = max(1, min(7, d)), max(1, min(12, p))
            self.update()


def schedule(win):
    w, l = box(gap=8, pad=(0, 4, 0, 4), kind="paper")
    grid = win.grid = Grid(win.s, win.model.fixed, school=win.model.academic.current)
    tabs = QButtonGroup(w)
    choices = []
    for i, name in enumerate(["全学期", "前 8 周", "后 8 周", "自选周次"]):
        b = button(name, kind="tab")
        b.setCheckable(True)
        b.setChecked(i == 0)
        tabs.addButton(b, i)
        choices.append(b)
    win.week_buttons = choices
    l.addWidget(
        row(
            *choices,
            None,
            label("■  忙时", 13, "#ae1b12"),
            label("◩  部分周", 13, "#ae1b12"),
            label("■  在修 / 课表" if grid.school else "■  在修", 13, "#191919"),
            gap=7,
        )
    )
    weeks = []

    def toggle(i):
        if i in grid.weeks:
            if len(grid.weeks) == 1:
                weeks[i - 1].setChecked(True)
                return
            grid.weeks.remove(i)
        else:
            grid.weeks.add(i)
        grid.update()
        status()

    for i in range(1, 17):
        b = button(str(i), lambda i=i: toggle(i), "tab")
        b.setStyleSheet("padding:5px 2px;")
        b.setCheckable(True)
        weeks.append(b)
    custom = row(*weeks, gap=4)
    custom.hide()
    l.addWidget(custom)

    def select(i):
        custom.setVisible(i == 3)
        if i != 3:
            grid.weeks = set([range(1, 17), range(1, 9), range(9, 17)][i])
        for n, b in enumerate(weeks, 1):
            b.setChecked(n in grid.weeks)
        grid.update()
        status()

    tabs.idClicked.connect(select)
    l.addWidget(grid, 1)
    count = label("", 13, MUTE)
    undo = button("撤销", grid.undo, "link", "undo")
    clear = button("清空所选周", grid.clear, "link")
    l.addWidget(row(count, None, undo, clear, gap=5))

    def status():
        cells = sum(
            bool(grid.keys(d, p) & grid.busy) for d in range(1, 8) for p in range(1, 13)
        )
        count.setText(
            f"已选 {len(grid.weeks)} 周    ·    {cells} 个忙时格"
            + ("    ·    与在修课有冲突" if grid.busy & grid.fixed.keys() else "")
            + (
                "    ·    旧学期教务课表未应用，请更新个人信息"
                if win.model.academic.term_mismatch
                else ""
            )
        )
        undo.setEnabled(bool(grid.history))
        clear.setEnabled(bool(cells))

    def save():
        win.s["busy"] = sorted(grid.busy)
        status()
        win.save()

    grid.changed.connect(save)
    status()
    return w
