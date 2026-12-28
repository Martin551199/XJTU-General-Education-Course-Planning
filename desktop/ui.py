"""Stable widget factory facade backed by desktop.design Fluent 2 tokens."""

from html import escape

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .design import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    PATHS,
    THEME,
    AnimatedProgressBar,
    ProgressRing,
    apply_window_dwm,
    build_stylesheet,
    step_badge_icon,
    svg,
)
from .design import icon as _design_icon

# Backwards-compatible light-theme constants (call palette() for live theme colors).
ACCENT = LIGHT_PALETTE.accent
INK = LIGHT_PALETTE.text_primary
MUTE = LIGHT_PALETTE.text_secondary
STYLE = build_stylesheet(LIGHT_PALETTE)


def palette():
    return THEME.palette


def icon(key, color=None):
    return _design_icon(key, color or palette().text_secondary)


def number(n, active=False, checked=False):
    p = palette()
    return step_badge_icon(
        n,
        active=active,
        checked=checked,
        accent=p.accent,
        ink=p.text_primary,
        mute=p.text_secondary,
        success=p.success,
        surface=p.surface,
    )


def box(vertical=True, gap=10, pad=0, kind=""):
    w = QFrame()
    w.setObjectName(kind)
    layout = (QVBoxLayout if vertical else QHBoxLayout)(w)
    layout.setSpacing(gap)
    layout.setContentsMargins(*([pad] * 4 if isinstance(pad, int) else pad))
    return w, layout


def row(*widgets, gap=10):
    w, l = box(False, gap)
    for a in widgets:
        if a is None:
            l.addStretch()
        elif isinstance(a, tuple):
            l.addWidget(*a)
        else:
            l.addWidget(a)
    return w


def _color_role(color):
    if color is None or color in (INK, DARK_PALETTE.text_primary):
        return "primary"
    if color in (MUTE, DARK_PALETTE.text_secondary):
        return "secondary"
    if color in (ACCENT, DARK_PALETTE.accent):
        return "accent"
    if color in (LIGHT_PALETTE.info, DARK_PALETTE.info):
        return "info"
    if color in (LIGHT_PALETTE.success, DARK_PALETTE.success):
        return "success"
    if color in (LIGHT_PALETTE.warning, DARK_PALETTE.warning):
        return "warning"
    if color in (LIGHT_PALETTE.error, DARK_PALETTE.error):
        return "error"
    return None


def _resolve_color(color, role=None):
    p = palette()
    resolved_role = role or _color_role(color)
    if resolved_role == "primary":
        return p.text_primary
    if resolved_role == "secondary":
        return p.text_secondary
    if resolved_role == "accent":
        return p.accent
    if resolved_role == "info":
        return p.info
    if resolved_role == "success":
        return p.success
    if resolved_role == "warning":
        return p.warning
    if resolved_role == "error":
        return p.error
    return color or p.text_primary


def label(text, size=14, color=None, bold=False, wrap=False):
    w = QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setText(str(text))
    role = _color_role(color)
    w.setProperty("_ui_size", size)
    w.setProperty("_ui_bold", bool(bold))
    w.setProperty("_ui_role", role or "")
    w.setProperty("_ui_color", "" if role else str(color or ""))
    resolved = _resolve_color(color, role)
    w.setStyleSheet(
        f"font-size:{size}px; color:{resolved}; font-weight:{'700' if bold else '400'};"
    )
    w.setWordWrap(wrap)
    return w


def retheme_tree(root):
    """Refresh semantic label colors, button icons, and custom painters in place."""
    p = palette()
    for lbl in root.findChildren(QLabel):
        size = lbl.property("_ui_size")
        if size is None:
            continue
        role = lbl.property("_ui_role") or None
        raw = lbl.property("_ui_color") or None
        bold = bool(lbl.property("_ui_bold"))
        resolved = _resolve_color(raw, role)
        lbl.setStyleSheet(
            f"font-size:{size}px; color:{resolved}; font-weight:{'700' if bold else '400'};"
        )
    for btn in root.findChildren(QPushButton):
        sym = btn.property("_ui_symbol")
        if not sym:
            continue
        kind = btn.objectName()
        if kind == "primary":
            ic_color = p.accent_text_on
        elif kind == "add":
            ic_color = p.strong_fg
        elif kind == "remove":
            ic_color = p.error
        else:
            ic_color = p.text_primary
        btn.setIcon(_design_icon(sym, ic_color, 18))
    for tbl in root.findChildren(QTableWidget):
        for r in range(tbl.rowCount()):
            it = tbl.item(r, 0)
            if it is not None:
                it.setForeground(QColor(p.text_primary))
    for bar in root.findChildren(QFrame):
        bar.update()
    for bar in root.findChildren(AnimatedProgressBar):
        if bar._accent_color:
            role = _color_role(bar._accent_color)
            if role:
                bar.set_accent_color(_resolve_color(bar._accent_color, role))
            else:
                bar.update()
        else:
            bar.update()
    for ring in root.findChildren(ProgressRing):
        ring.update()
    root.update()


def muted(text):
    return label(text, 13, MUTE, wrap=True)


def button(text, fn=None, kind="", symbol=None):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    if fn:
        b.clicked.connect(lambda: fn())
    if symbol:
        b.setProperty("_ui_symbol", symbol)
        p = palette()
        if kind == "primary":
            ic_color = p.accent_text_on
        elif kind == "add":
            ic_color = p.strong_fg
        elif kind == "remove":
            ic_color = p.error
        else:
            ic_color = p.text_primary
        b.setIcon(_design_icon(symbol, ic_color, 18))
        b.setIconSize(QSize(16, 16))
    return b


def combo(values, selected=None):
    b = QComboBox()
    b.addItems([str(v) for v in values])
    if selected is not None:
        b.setCurrentText(str(selected))
    return b


def scroll(child):
    w = QScrollArea()
    w.setWidgetResizable(True)
    w.setWidget(child)
    return w


def table(headings):
    t = QTableWidget(0, len(headings))
    t.setHorizontalHeaderLabels(headings)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    t.verticalHeader().hide()
    t.verticalHeader().setDefaultSectionSize(53)
    t.setAlternatingRowColors(True)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setShowGrid(False)
    t.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    return t


def tooltip_text(value):
    """Keep imported course and review text literal in Qt's auto-rich tooltips."""
    text = str(value)
    if "<" in text:
        return "<span>" + escape(text).replace("\n", "<br>") + "</span>"
    return text


def fill(t, records):
    p = palette()
    t.setUpdatesEnabled(False)
    t.setRowCount(0)
    t.setRowCount(len(records))
    for r, values in enumerate(records):
        for col, v in enumerate(values):
            item = QTableWidgetItem(str(v))
            item.setToolTip(tooltip_text(v))
            if not col:
                item.setForeground(QColor(p.text_primary))
            t.setItem(r, col, item)
    t.setUpdatesEnabled(True)


def dialog(parent, title, width=660, height=510):
    d = QDialog(parent)
    d.setWindowTitle(title)
    d.finished.connect(d.deleteLater)
    d.resize(width, height)
    apply_window_dwm(d, dark=palette().is_dark)
    l = QVBoxLayout(d)
    l.setSpacing(14)
    l.setContentsMargins(24, 22, 24, 22)
    l.addWidget(label(title, 20, bold=True))
    return d, l


__all__ = [
    "ACCENT",
    "INK",
    "MUTE",
    "PATHS",
    "STYLE",
    "box",
    "button",
    "combo",
    "dialog",
    "fill",
    "icon",
    "label",
    "muted",
    "number",
    "palette",
    "retheme_tree",
    "row",
    "scroll",
    "svg",
    "table",
    "tooltip_text",
]
