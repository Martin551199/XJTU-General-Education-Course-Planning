from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QToolTip, QWidget

from .design import LIGHT_PALETTE, MOTION, MOTION_CTRL, THEME
from .personal import norm
from .ui import MUTE, box, button, label, palette, row
from .ui import tooltip_text as plain_tooltip

DAYS = "一二三四五六日"

# Backwards-compatible light-theme style tables (live paint uses THEME.palette.schedule).
COURSE_STYLES = {
    "general": LIGHT_PALETTE.schedule.general,
    "required": LIGHT_PALETTE.schedule.required,
    "other": LIGHT_PALETTE.schedule.other,
}
PARTIAL_COURSE_STYLES = {
    "general": LIGHT_PALETTE.schedule.partial_general,
    "required": LIGHT_PALETTE.schedule.partial_required,
    "other": LIGHT_PALETTE.schedule.partial_other,
}
_CATEGORY_PRIORITY = {"general": 0, "required": 1, "other": 2}
_LAB_LOCATION_TOKENS = ("实验室", "实验中心", "实验楼", "实验机房")
_FONT_CACHE: dict[tuple[int, bool], tuple[QFont, QFontMetrics]] = {}


def _font_metrics(size: int, bold: bool = False):
    key = (size, bold)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(size)
    font.setBold(bold)
    pair = (font, QFontMetrics(font))
    _FONT_CACHE[key] = pair
    return pair


def _sched():
    return THEME.palette.schedule


def _course_style(category: str, *, partial: bool = False):
    sp = _sched()
    if partial:
        return {
            "general": sp.partial_general,
            "required": sp.partial_required,
            "other": sp.partial_other,
        }[category]
    return {
        "general": sp.general,
        "required": sp.required,
        "other": sp.other,
    }[category]


def is_lab_session(session):
    if session.get("lab") or session.get("detail"):
        return True
    location = str(session.get("location") or "")
    return any(token in location for token in _LAB_LOCATION_TOKENS)


def session_display_name(course, session):
    base = str(course["name"]).strip()
    if is_lab_session(session) and "实验" not in base:
        return f"{base}实验"
    return base


def course_category(course, *, default_general=False, default_required=False):
    if default_general or course.get("type") in ("core", "elective", "unknown"):
        return "general"
    nature = str(course.get("nature") or "")
    if "通识" in nature:
        return "general"
    if "必修" in nature:
        return "required"
    if default_required and not nature.strip():
        return "required"
    return "other"


def course_tag(course, *, is_fixed=False, is_lab=False):
    kind = course.get("type") or ""
    nature = str(course.get("nature") or "").strip()
    if is_fixed:
        if kind == "core":
            tag = "在修通识 · 核心"
        elif kind == "elective":
            tag = "在修通识 · 选修"
        else:
            tag = "在修通识"
    elif kind == "core":
        tag = "通识核心 · 必修" if "必修" in nature else "通识核心"
    elif kind == "elective":
        tag = "通识选修 · 必修" if "必修" in nature else "通识选修"
    elif kind == "unknown" or "通识" in nature:
        tag = "通识 · 必修" if "必修" in nature else "通识"
    elif "必修" in nature:
        tag = "必修"
    else:
        tag = nature or "课表"
    if is_lab and "实验" not in tag:
        return "实验" if tag == "课表" else f"{tag} · 实验"
    return tag


def _weeks_text(values):
    spans = []
    for v in values:
        if spans and spans[-1][1] + 1 == v:
            spans[-1][1] = v
        else:
            spans.append([v, v])
    return "、".join(str(a) if a == b else f"{a}–{b}" for a, b in spans)


def timetable(courses):
    result = {}
    for course in courses:
        for session in course["sessions"]:
            display = session_display_name(course, session)
            for week in session["weeks"]:
                for period in range(session["start"], session["end"] + 1):
                    result[f"{week}-{session['day']}-{period}"] = display
    return result


def _slot_entries(
    courses, *, default_general=False, is_fixed=False, default_required=False
):
    result = {}
    for course in courses:
        category = course_category(
            course,
            default_general=default_general,
            default_required=default_required,
        )
        for session in course["sessions"]:
            lab = is_lab_session(session)
            entry = (
                session_display_name(course, session),
                category,
                course_tag(course, is_fixed=is_fixed, is_lab=lab),
            )
            for week in session["weeks"]:
                for period in range(session["start"], session["end"] + 1):
                    items = result.setdefault(f"{week}-{session['day']}-{period}", [])
                    if entry not in items:
                        items.append(entry)
    return result


def _wrap_two_lines(fm, text, max_w):
    if fm.horizontalAdvance(text) <= max_w:
        return [text]
    if len(text) <= 1:
        return [fm.elidedText(text, Qt.ElideRight, max_w)]
    if fm.horizontalAdvance(text) <= max_w * 2:
        best = None
        for i in range(1, len(text)):
            left, right = text[:i].rstrip(), text[i:].lstrip()
            if not left or not right:
                continue
            lw, rw = fm.horizontalAdvance(left), fm.horizontalAdvance(right)
            if lw <= max_w and rw <= max_w:
                score = abs(lw - rw)
                if (
                    text[i - 1].isascii()
                    and text[i - 1].isalnum()
                    and text[i].isascii()
                    and text[i].isalnum()
                ):
                    score += 18
                if text[i - 1] in " ·.-/()（）:：" or text[i] in "(（":
                    score -= 10
                if best is None or score < best[0]:
                    best = (score, left, right)
        if best is not None:
            return [best[1], best[2]]
    cut = 1
    while cut < len(text) and fm.horizontalAdvance(text[: cut + 1]) <= max_w:
        cut += 1
    left = text[:cut].rstrip() or text[:cut]
    right = fm.elidedText(text[cut:].lstrip(), Qt.ElideRight, max_w)
    return [left, right] if right else [left]


def _fit_course_lines(names, rect):
    max_w = max(8, int(rect.width()))
    max_h = rect.height()

    if len(names) == 1:
        name = names[0]
        for size in (12, 11) if max_h >= 27 else (11,):
            font, fm = _font_metrics(size)
            if fm.horizontalAdvance(name) <= max_w:
                return font, [name]
        if max_h >= 29:
            size = 11 if max_h >= 34 else 10
            font, fm = _font_metrics(size)
            return font, _wrap_two_lines(fm, name, max_w)
        font, fm = _font_metrics(11 if max_h >= 21 else 10)
        return font, [fm.elidedText(name, Qt.ElideRight, max_w)]

    if max_h >= 29:
        size = 11 if max_h >= 34 else 10
        font, fm = _font_metrics(size)
        second = names[1] if len(names) == 2 else f"{names[1]} +{len(names) - 2}"
        return font, [
            fm.elidedText(names[0], Qt.ElideRight, max_w),
            fm.elidedText(second, Qt.ElideRight, max_w),
        ]
    font, fm = _font_metrics(10)
    suffix = f" +{len(names) - 1}"
    avail = max(8, max_w - fm.horizontalAdvance(suffix))
    return font, [fm.elidedText(names[0], Qt.ElideRight, avail) + suffix]


class Swatch(QWidget):
    def __init__(self, bg, bar=None, stripes=None):
        super().__init__()
        self.bg, self.bar, self.stripes = bg, bar, stripes
        self.setFixedSize(16, 12)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(0, 0, self.width(), self.height())
        clip = QPainterPath()
        clip.addRoundedRect(rect, 3, 3)
        painter.setClipPath(clip)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(self.bg))
        painter.drawRect(rect)
        if self.bar:
            painter.setBrush(QColor(self.bar))
            painter.drawRect(QRectF(0, 0, 3, self.height()))
        if self.stripes:
            painter.setPen(QPen(QColor(self.stripes), 1.6))
            for x in range(0, self.width() + self.height(), 6):
                painter.drawLine(x, 0, x - self.height(), self.height())
        painter.end()


def legend_item(text, bg, bar=None, stripes=None, color=None):
    return row(
        Swatch(bg, bar, stripes),
        label(text, 12, color or palette().text_secondary),
        gap=5,
    )


def legend_widgets(grid, *, include_preview=False):
    sp = _sched()
    p = palette()
    items = []
    if include_preview:
        items.append(legend_item("志愿", sp.preview_bg, color=p.text_primary))
    items.append(legend_item("忙时", sp.busy_bg, color=sp.busy_fg))
    if not include_preview:
        items.append(
            legend_item("部分周", sp.busy_bg, stripes=sp.busy_stripe, color=sp.busy_fg)
        )
    if grid.school:
        if "required" in grid.categories or not grid.categories:
            bg, fg, bar = sp.required
            required_label = "必修" if grid.has_explicit_nature else "必修 / 课表"
            items.append(legend_item(required_label, bg, bar, color=fg))
        if "general" in grid.categories or not include_preview:
            bg, fg, bar = sp.general
            items.append(legend_item("通识", bg, bar, color=fg))
        if "other" in grid.categories:
            bg, fg, bar = sp.other
            items.append(legend_item("其他", bg, bar, color=fg))
    elif grid.fixed or not include_preview:
        bg, fg, bar = sp.general
        items.append(legend_item("在修通识", bg, bar, color=fg))
    return items


class Legend(QWidget):
    def __init__(self, grid, include_preview):
        super().__init__()
        self.grid = grid
        self.include_preview = include_preview
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(11)
        self.refresh()
        THEME.changed.connect(self.refresh)

    def refresh(self):
        layout = self.layout()
        while layout.count():
            old = layout.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for item in legend_widgets(self.grid, include_preview=self.include_preview):
            layout.addWidget(item)
            item.show()


def legend_row(grid, *, include_preview=False):
    return Legend(grid, include_preview)


class Grid(QWidget):
    changed = Signal()

    def __init__(self, state, fixed, preview=None, school=None):
        super().__init__()
        self.state = state
        self.busy = set(state["busy"])
        school_courses = (
            state.get("school", {}).get("current", []) if school is None else school
        )
        self.school = timetable(school_courses)
        self.fixed = timetable(fixed)
        self.preview = None if preview is None else [timetable([c]) for c in preview]
        self.has_explicit_nature = any(
            str(c.get("nature") or "").strip() for c in school_courses
        )
        self._school_entries = _slot_entries(
            school_courses, default_required=not self.has_explicit_nature
        )
        self._fixed_entries = _slot_entries(fixed, default_general=True, is_fixed=True)
        self._preview_entries = (
            None
            if preview is None
            else [_slot_entries([c], default_general=True) for c in preview]
        )
        self.categories = {
            cat
            for mapping in (self._school_entries, self._fixed_entries)
            for entries in mapping.values()
            for _, cat, _ in entries
        }
        self.weeks = set(range(1, 17))
        self.history = []
        self.cursor_cell = (1, 1)
        self.anchor = self.hover = None
        self._flash_cells: set[tuple[int, int]] = set()
        self._flash_alpha = 0.0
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

    def _collect(self, mapping, day, period):
        collected = {}
        for week in sorted(self.weeks):
            for name, category, tag in mapping.get(f"{week}-{day}-{period}", ()):
                key = norm(name) or name
                item = collected.get(key)
                if item is None:
                    collected[key] = [name, category, tag, [week]]
                else:
                    if _CATEGORY_PRIORITY[category] < _CATEGORY_PRIORITY[item[1]]:
                        item[1] = category
                    if week not in item[3]:
                        item[3].append(week)
        return [tuple(v) for v in collected.values()]

    def _merged_courses(self, day, period):
        merged = {}
        for source in (self._fixed_entries, self._school_entries):
            for name, category, tag, weeks in self._collect(source, day, period):
                key = norm(name) or name
                item = merged.get(key)
                if item is None:
                    merged[key] = [name, category, tag, list(weeks)]
                else:
                    if _CATEGORY_PRIORITY[category] < _CATEGORY_PRIORITY[item[1]]:
                        item[1] = category
                    item[3] = sorted(set(item[3]) | set(weeks))
        return sorted((tuple(v) for v in merged.values()), key=lambda item: item[3][0])

    def cell_state(self, day, period):
        sp = _sched()
        keys = self.keys(day, period)
        busy = keys & self.busy
        fixed_keys = keys & self.fixed.keys()
        picks = [
            str(i + 1) for i, c in enumerate(self.preview or []) if keys & c.keys()
        ]
        bg = sp.empty_weekday if day < 6 else sp.empty_weekend
        fg = palette().text_secondary
        bar = None
        partial = False
        if picks:
            return {
                "kind": "preview",
                "bg": sp.preview_bg,
                "fg": sp.preview_fg,
                "bar": None,
                "stripe": None,
                "label": "志愿" + "/".join(picks),
                "names": [],
                "partial": False,
            }
        if fixed_keys and (busy & fixed_keys):
            return {
                "kind": "conflict",
                "bg": sp.conflict_bg,
                "fg": sp.conflict_fg,
                "bar": None,
                "stripe": None,
                "label": "请核对",
                "names": [],
                "partial": False,
            }
        courses = self._merged_courses(day, period)
        if courses:
            category = min(
                (item[1] for item in courses), key=lambda c: _CATEGORY_PRIORITY[c]
            )
            covered = {w for item in courses for w in item[3]}
            partial = len(covered) < len(self.weeks)
            if partial:
                bg, fg, bar, stripe = _course_style(category, partial=True)
            else:
                bg, fg, bar = _course_style(category, partial=False)
                stripe = None
            return {
                "kind": category,
                "bg": bg,
                "fg": fg,
                "bar": bar,
                "stripe": stripe,
                "label": "",
                "names": [item[0] for item in courses],
                "partial": partial,
            }
        if busy:
            partial = len(busy) < len(keys)
            return {
                "kind": "busy",
                "bg": sp.busy_bg,
                "fg": sp.busy_fg,
                "bar": None,
                "stripe": sp.busy_stripe if partial else None,
                "label": "部分" if partial else "忙",
                "names": [],
                "partial": partial,
            }
        return {
            "kind": "empty",
            "bg": bg,
            "fg": fg,
            "bar": bar,
            "stripe": None,
            "label": "",
            "names": [],
            "partial": False,
        }

    def tooltip_text(self, day, period):
        keys = self.keys(day, period)
        lines = [f"周{DAYS[day - 1]} · 第 {period} 节"]
        for i, entries in enumerate(self._preview_entries or (), 1):
            for name, _, tag, weeks in self._collect(entries, day, period):
                lines.append(f"志愿 {i} · {name}（{tag} · {_weeks_text(weeks)} 周）")
        for name, _, tag, weeks in self._merged_courses(day, period):
            lines.append(f"{name}（{tag} · {_weeks_text(weeks)} 周）")
        busy_weeks = sorted(int(k.split("-")[0]) for k in self.busy & keys)
        if busy_weeks:
            conflict = (
                "（与在修课冲突）" if self.busy & keys & self.fixed.keys() else ""
            )
            lines.append(f"忙时周次  {_weeks_text(busy_weeks)} 周{conflict}")
        return "\n".join(lines)

    def locate(self, pos):
        for d in range(1, 8):
            for p in range(1, 13):
                if self.cell(d, p).adjusted(-2, -2, 2, 2).contains(pos):
                    return d, p

    def paintEvent(self, _):
        sp = _sched()
        p_theme = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        def text(rect, s, color=None, bold=False, size=13):
            painter.setPen(QColor(color or p_theme.text_secondary))
            font, _ = _font_metrics(size, bold)
            painter.setFont(font)
            painter.drawText(rect, Qt.AlignCenter, s)

        text(QRectF(0, 0, 75, 30), "节次")
        for i, name in enumerate(["上\n午", "下\n午", "晚\n上"]):
            a, b = self.cell(1, 1 + i * 4), self.cell(1, 4 + i * 4)
            block = QRectF(0, a.top(), 31, b.bottom() - a.top())
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(sp.period_band_bg))
            painter.drawRoundedRect(block, 6, 6)
            text(block, name, sp.period_band_text, True)
        for d in range(1, 8):
            r = self.cell(d, 1)
            text(
                QRectF(r.left(), 0, r.width(), 29),
                "周" + DAYS[d - 1],
                sp.weekend_header if d > 5 else sp.header_text,
                True,
                14,
            )
            for p in range(1, 13):
                r = self.cell(d, p)
                if d == 1:
                    text(QRectF(32, r.top(), 42, r.height()), str(p))
                info = self.cell_state(d, p)
                focused = (d, p) == self.hover or (
                    self.hasFocus() and (d, p) == self.cursor_cell
                )
                radius = 5.0 if r.height() >= 22 else 4.0
                clip = QPainterPath()
                clip.addRoundedRect(r, radius, radius)
                painter.save()
                painter.setClipPath(clip)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(info["bg"]))
                painter.drawRect(r)
                if info["bar"]:
                    painter.setBrush(QColor(info["bar"]))
                    painter.drawRect(QRectF(r.left(), r.top(), 3.2, r.height()))
                if info["stripe"]:
                    if info["kind"] == "busy":
                        painter.setPen(QPen(QColor(info["stripe"]), 2.8))
                        step = 10
                    else:
                        painter.setPen(QPen(QColor(info["stripe"]), 1.15))
                        step = 7
                    for x in range(
                        int(r.left()), int(r.right() + r.height()) + step, step
                    ):
                        painter.drawLine(
                            QPointF(x, r.top()),
                            QPointF(x - r.height(), r.bottom()),
                        )
                if self._flash_alpha > 0.01 and (d, p) in self._flash_cells:
                    glow = QColor(sp.hover_ring)
                    glow.setAlphaF(0.22 * self._flash_alpha)
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(glow)
                    painter.drawRect(r)
                painter.restore()
                if info["kind"] == "empty":
                    painter.setPen(QPen(QColor(sp.empty_border), 1.0))
                    painter.setBrush(Qt.NoBrush)
                    painter.drawRoundedRect(
                        r.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius
                    )
                if info["names"]:
                    inner = r.adjusted(5 if info["bar"] else 3, 1, -3, -1)
                    font, lines = _fit_course_lines(info["names"], inner)
                    painter.setPen(QColor(info["fg"]))
                    painter.setFont(font)
                    painter.drawText(inner, Qt.AlignCenter, "\n".join(lines))
                elif info["label"]:
                    text(
                        r,
                        info["label"],
                        info["fg"],
                        True,
                        12 if r.height() >= 22 else 11,
                    )
                if focused:
                    painter.setPen(QPen(QColor(sp.hover_ring), 1.7))
                    painter.setBrush(Qt.NoBrush)
                    painter.drawRoundedRect(
                        r.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius
                    )
        painter.end()

    def _pulse_cells(self, cells: set[tuple[int, int]]):
        if not cells or not self.isVisible() or not MOTION_CTRL.enabled():
            self._flash_cells.clear()
            self._flash_alpha = 0.0
            return
        self._flash_cells = cells

        def step(val: float):
            self._flash_alpha = float(val)
            self.update()

        def done():
            self._flash_cells.clear()
            self._flash_alpha = 0.0
            self.update()

        MOTION_CTRL.animate_value(
            self,
            "grid_flash",
            1.0,
            0.0,
            MOTION.grid_feedback_ms,
            step,
            essential=False,
            on_finished=done,
        )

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
            delta = self.original ^ self.busy
            touched = {
                (int(parts[1]), int(parts[2]))
                for k in delta
                if len(parts := k.split("-")) == 3
            }
            self.history = self.history[-29:] + [self.original]
            self.changed.emit()
            self._pulse_cells(touched)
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
            self.setToolTip(plain_tooltip(self.tooltip_text(*cell)))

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
            legend_row(grid),
            gap=7,
        )
    )
    week_group = QButtonGroup(w)
    week_group.setExclusive(True)
    weeks = []
    selected_week = [1]

    def pick_week(i):
        selected_week[0] = i
        grid.weeks = {i}
        grid.update()
        status()

    for i in range(1, 17):
        b = button(str(i), kind="tab")
        b.setStyleSheet("padding:5px 2px;")
        b.setCheckable(True)
        week_group.addButton(b, i)
        weeks.append(b)
    week_group.idClicked.connect(pick_week)
    custom = row(*weeks, gap=4)
    custom.hide()
    l.addWidget(custom)

    def select(i):
        custom.setVisible(i == 3)
        if i == 3:
            target = selected_week[0]
            weeks[target - 1].setChecked(True)
            grid.weeks = {target}
        else:
            grid.weeks = set([range(1, 17), range(1, 9), range(9, 17)][i])
            if i == 2 and selected_week[0] < 9:
                selected_week[0] = 9
            elif i == 1 and selected_week[0] > 8:
                selected_week[0] = 1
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
        scope_text = (
            f"第 {next(iter(grid.weeks))} 周"
            if len(grid.weeks) == 1
            else f"已选 {len(grid.weeks)} 周"
        )
        count.setText(
            f"{scope_text}    ·    {cells} 个忙时格"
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
