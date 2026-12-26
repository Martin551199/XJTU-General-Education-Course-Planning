from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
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

ACCENT = "#d52318"
INK = "#121212"
MUTE = "#595959"

STYLE = """
QWidget {font-family:"Arial","Microsoft YaHei UI"; font-size:14px; color:#121212;}
QWidget#main, QDialog, QFrame#paper {background:#fff;}
QWidget#rail {background:#fafafa; border-right:1px solid #cacaca;}
QFrame#guide {background:#f2f2f2; border-left:3px solid #d52318;}
QFrame#quiet {background:#f5f5f5;}
QFrame#line {background:#d7d7d7; max-height:1px; min-height:1px;}
QFrame#rule {background:#151515; max-height:2px; min-height:2px;}
QLabel {background:transparent;}
QPushButton {background:#eaeaea; color:#121212; border:1px solid #eaeaea; font-weight:700; padding:9px 14px;}
QPushButton:hover {background:#ddd; border-color:#ccc;}
QPushButton:pressed {background:#cfcfcf;}
QPushButton#primary {background:#d52318; color:white; border-color:#d52318; padding:12px 22px;}
QPushButton#primary:hover {background:#b11910; border-color:#b11910;}
QPushButton#primary:pressed {background:#97170f;}
QPushButton#add {background:#191919; color:white; border-color:#191919; padding:10px 13px;}
QPushButton#add:hover {background:#383838; border-color:#383838;}
QPushButton#link {padding:8px 12px;}
QPushButton#dismiss {background:white; border-color:#ccc; padding:6px 11px;}
QPushButton#dismiss:hover {border-color:#333;}
QPushButton#remove {background:#e7e7e7; color:#ae2118; border-color:#e7e7e7; padding:5px 9px;}
QPushButton#remove:hover {background:#fbe4e2; border-color:#e7c3c0;}
QPushButton#courseTitle {text-align:left; background:transparent; color:#121212; border:none; padding:2px 0px; font-size:17px; font-weight:700;}
QPushButton#courseTitle:hover {color:#d52318;}
QPushButton#courseTitle:focus {color:#d52318;}
QPushButton#chip {background:#fff; color:#121212; border:1px solid #cfcfcf; font-size:12px; font-weight:400; padding:4px 9px;}
QPushButton#chip:hover {background:#fbe4e2; color:#ae2118; border-color:#e7c3c0;}
QPushButton#nav {text-align:left; color:#1a1a1a; background:#efefef; border:1px solid #efefef; font-size:15px; padding:11px 13px; font-weight:400;}
QPushButton#nav:hover {background:#e2e2e2; border-color:#e2e2e2; border-left-color:#d52318;}
QPushButton#nav:checked {background:#151515; border-color:#151515; color:white; font-weight:700;}
QPushButton#account {text-align:left; background:#efefef; border:1px solid #d7d7d7; border-left:3px solid #151515; padding:0px;}
QPushButton#account[active="true"] {border-left:3px solid #d52318;}
QPushButton#account:hover {background:#e4e4e4; border-color:#c6c6c6; border-left-color:#d52318;}
QPushButton#account:pressed {background:#d8d8d8;}
QPushButton#help {background:#f3f3f3; color:#444; border:1px solid #d7d7d7; font-size:12px; font-weight:400; padding:5px 10px;}
QPushButton#help:hover {background:#e6e6e6; color:#121212; border-color:#bdbdbd;}
QPushButton#help:pressed {background:#d8d8d8;}
QPushButton#update {background:#fdf2f1; color:#d52318; border:1px solid #e8b4b0; font-size:12px; font-weight:700; padding:5px 10px;}
QPushButton#update:hover {background:#fae2df; border-color:#d52318;}
QPushButton#update:pressed {background:#f3cdc8;}
QPushButton#tab {padding:8px 12px; background:#efefef; border:1px solid #efefef; font-weight:400;}
QPushButton#tab:hover {background:#ddd; border-color:#ddd;}
QPushButton#tab:checked {background:#151515; border-color:#151515; color:white; font-weight:700;}
QPushButton:focus,QPushButton#nav:focus,QPushButton#account:focus,QPushButton#help:focus,QPushButton#update:focus,QPushButton#tab:focus,QPushButton#link:focus,QPushButton#add:focus,QPushButton#dismiss:focus,QPushButton#remove:focus {border-color:#d52318;}
QPushButton#primary:focus {border-color:#171717;}
QPushButton:disabled,QPushButton#tab:disabled,QPushButton#link:disabled,QPushButton#primary:disabled {background:#f2f2f2; color:#838383; border-color:#f2f2f2;}
QLineEdit,QComboBox,QAbstractSpinBox,QTextEdit {background:#fff; border:1px solid #bbb; padding:8px 10px; selection-background-color:#171717; selection-color:white;}
QLineEdit:focus,QComboBox:focus,QAbstractSpinBox:focus,QTextEdit:focus {border-color:#151515;}
QComboBox {padding-right:24px;}
QComboBox QAbstractItemView {background:white; selection-background-color:#171717; selection-color:white; outline:0;}
QCheckBox {spacing:10px; padding:5px 0px;}
QCheckBox::indicator {width:16px; height:16px; border:1px solid #777; background:white;}
QCheckBox::indicator:checked {background:#151515; border-color:#151515; image:url("@icons/check.svg");}
QComboBox::drop-down {width:24px; border:0;}
QComboBox::down-arrow {width:14px; height:14px; image:url("@icons/drop.svg");}
QAbstractSpinBox {padding-right:26px;}
QAbstractSpinBox::up-button,QAbstractSpinBox::down-button {background:#ededed; width:21px; border:none; subcontrol-origin:padding;}
QAbstractSpinBox::up-button {subcontrol-position:top right;}
QAbstractSpinBox::down-button {subcontrol-position:bottom right;}
QAbstractSpinBox::up-button:hover,QAbstractSpinBox::down-button:hover {background:#ddd;}
QAbstractSpinBox::up-arrow {image:url("@icons/up.svg");width:13px; height:13px;}
QAbstractSpinBox::down-arrow {image:url("@icons/drop.svg");width:13px; height:13px;}
QMenu,QComboBox QAbstractItemView,QMessageBox {background:white; color:#121212;}
QTableWidget {background:white; alternate-background-color:#f6f6f6; border:0; gridline-color:#ddd; selection-background-color:#f9e3e0; selection-color:#121212;}
QTableWidget::item {padding:5px;}
QHeaderView::section {background:#1b1b1b; color:white; border:none; padding:10px 6px; font-weight:700;}
QScrollArea,QScrollArea>QWidget>QWidget {border:none; background:transparent;}
QScrollBar:vertical {width:8px; background:transparent;}
QScrollBar::handle:vertical {background:#aaa; min-height:32px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QProgressBar {background:#e4e4e4; border:none; height:6px; max-height:6px;}
QProgressBar::chunk {background:#171717;}
QFrame#rail QProgressBar::chunk {background:#d52318;}
QToolTip {background:#171717; color:white; padding:6px;}
"""

PATHS = {
    "book": "M12 6Q7 3 2 5V19Q7 17 12 20Q17 17 22 19V5Q17 3 12 6V20",
    "chart": "M4 19V11M11 19V5M18 19V9",
    "guide": "M22 12A10 10 0 1 1 2 12A10 10 0 1 1 22 12M9 9A3 3 0 1 1 13 12L12 13V14M12 17h.1",
    "search": "M18 10.5A7.5 7.5 0 1 1 3 10.5A7.5 7.5 0 1 1 18 10.5M16 16L21 21",
    "next": "M4 12H20M14 6L20 12L14 18",
    "undo": "M4 10H15A5 5 0 0 1 15 20H10M9 5L4 10L9 15",
    "tick": "M4 12L9 17L20 6",
    "data": "M3 11A9 9 0 0 1 19 6L21 9M21 4V9H16M21 13A9 9 0 0 1 5 18L3 15M3 20V15H8",
    "save": "M4 3H16L21 8V21H3V3H4M8 3V10H16V4M8 21V15H16V21",
    "edit": "M13 6L18 11M4 16L16 4Q17 3 18 4L20 6Q21 7 20 8L8 20L3 21ZM13 21H21",
    "settings": "M3 7H7M11 7H21M3 17H13M17 17H21M11 7A2 2 0 1 1 7 7A2 2 0 1 1 11 7M17 17A2 2 0 1 1 13 17A2 2 0 1 1 17 17",
    "calendar": "M5 5H19Q21 5 21 7V19Q21 21 19 21H5Q3 21 3 19V7Q3 5 5 5M7 3V7M17 3V7M3 10H21M8 15L11 18L16 13",
    "user": "M20 21V19A4 4 0 0 0 16 15H8A4 4 0 0 0 4 19V21M12 11A4 4 0 1 0 12 3A4 4 0 1 0 12 11",
    "review": "M4 5H20V16H9L4 20V5M8 9H16M8 12.5H13",
    "external": "M14 4H20V10M20 4L11 13M18 14V19H5V6H10",
}


STYLE = STYLE.replace("@icons", Path(__file__).resolve().parent.as_posix())


def svg(source, width, height):
    pix = QPixmap(width * 2, height * 2)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    QSvgRenderer(source.encode()).render(painter)
    painter.end()
    pix.setDevicePixelRatio(2)
    return pix


def icon(key, color=MUTE):
    stroke = f'<path d="{PATHS[key]}" fill="none" stroke="{color}" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"/>'
    return QIcon(
        svg(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{stroke}</svg>',
            24,
            24,
        )
    )


def number(n, active=False, checked=False):
    pix = QPixmap(52, 52)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    if checked and not active:
        p.drawPixmap(4, 4, 44, 44, icon("tick", INK).pixmap(44, 44))
    else:
        p.setPen(QColor("white" if active else MUTE))
        font = QFont("Arial")
        font.setPixelSize(32)
        font.setBold(True)
        p.setFont(font)
        p.drawText(pix.rect(), Qt.AlignCenter, f"{n:02}")
    p.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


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


def label(text, size=14, color=INK, bold=False, wrap=False):
    w = QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setText(str(text))
    w.setStyleSheet(
        f"font-size:{size}px; color:{color}; font-weight:{'bold' if bold else 'normal'};"
    )
    w.setWordWrap(wrap)
    return w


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
        b.setIcon(
            icon(
                symbol,
                "white" if kind in ("primary", "add") else INK,
            )
        )
        b.setIconSize(QSize(18, 18))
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


def fill(t, records):
    t.setUpdatesEnabled(False)
    t.setRowCount(0)
    t.setRowCount(len(records))
    for r, values in enumerate(records):
        for col, v in enumerate(values):
            item = QTableWidgetItem(str(v))
            item.setToolTip(str(v))
            if not col:
                item.setForeground(QColor(INK))
            t.setItem(r, col, item)
    t.setUpdatesEnabled(True)


def dialog(parent, title, width=660, height=510):
    d = QDialog(parent)
    d.setWindowTitle(title)
    d.finished.connect(d.deleteLater)
    d.resize(width, height)
    l = QVBoxLayout(d)
    l.setSpacing(14)
    l.setContentsMargins(22, 20, 22, 20)
    l.addWidget(label(title, 21, bold=True))
    return d, l
