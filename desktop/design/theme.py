"""Centralized Fluent 2 theme engine, QSS generator, and Windows DWM integration."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QWidget

from .icons import clear_icon_cache
from .tokens import (
    DARK_PALETTE,
    FONT_FAMILY_CSS,
    LIGHT_PALETTE,
    THEME_MODES,
    Palette,
)

_DESKTOP_DIR = (
    Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2])) / "desktop"
)


def detect_system_dark() -> bool:
    app = QApplication.instance()
    if app is not None:
        try:
            scheme = app.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Dark:
                return True
            if scheme == Qt.ColorScheme.Light:
                return False
        except AttributeError:
            pass
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return int(val) == 0
        except OSError:
            pass
    return False


def detect_system_reduced_motion() -> bool:
    if sys.platform != "win32":
        return False
    try:
        spi_get_client_area_animation = 0x1042
        enabled = ctypes.c_int(1)
        ok = ctypes.windll.user32.SystemParametersInfoW(
            spi_get_client_area_animation, 0, ctypes.byref(enabled), 0
        )
        if ok:
            return enabled.value == 0
    except (AttributeError, OSError):
        pass
    return False


def apply_window_dwm(widget: QWidget, *, dark: bool) -> None:
    """Safely request Windows 11 DWM rounded corners and dark/light titlebar."""
    if sys.platform != "win32":
        return
    if widget.testAttribute(Qt.WA_DontShowOnScreen):
        return
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return
        dwmapi = ctypes.windll.dwmapi
        use_dark = ctypes.c_int(1 if dark else 0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE (20 on Win10 20H1+/Win11, fallback 19)
        hr = dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 20, ctypes.byref(use_dark), ctypes.sizeof(use_dark)
        )
        if hr != 0:
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd),
                19,
                ctypes.byref(use_dark),
                ctypes.sizeof(use_dark),
            )
        # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2
        corner = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 33, ctypes.byref(corner), ctypes.sizeof(corner)
        )
    except (AttributeError, OSError, RuntimeError, ValueError):
        pass


_QSS_CACHE: dict[str, str] = {}


def build_stylesheet(p: Palette) -> str:
    cached = _QSS_CACHE.get(p.name)
    if cached is not None:
        return cached
    icons_dir = _DESKTOP_DIR.as_posix()
    check_bg = p.accent
    drop_icon = f"{icons_dir}/drop-dark.svg" if p.is_dark else f"{icons_dir}/drop.svg"
    up_icon = f"{icons_dir}/up-dark.svg" if p.is_dark else f"{icons_dir}/up.svg"
    qss = f"""
QWidget {{
    font-family: {FONT_FAMILY_CSS};
    font-size: 14px;
    color: {p.text_primary};
}}
QMainWindow, QWidget#main {{
    background: {p.background};
}}
QDialog {{
    background: {p.surface};
    color: {p.text_primary};
}}
QFrame#paper {{
    background: transparent;
    border: none;
}}
QWidget#rail {{
    background: {p.rail};
    border-right: 1px solid {p.border};
}}
QFrame#guide {{
    background: {p.accent_subtle};
    border: 1px solid {p.accent_border};
    border-left: 3px solid {p.accent};
    border-radius: 8px;
}}
QFrame#quiet, QFrame#progress {{
    background: {p.surface};
    border: 1px solid {p.border};
    border-radius: 8px;
}}
QFrame#insetCard {{
    background: {p.surface_secondary};
    border: 1px solid {p.border_subtle};
    border-radius: 8px;
}}
QFrame#statusBanner {{
    background: {p.info_bg};
    border: 1px solid {p.info_border};
    border-radius: 8px;
}}
QFrame#line {{
    background: {p.divider};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}
QFrame#rule {{
    background: {p.divider};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}
QLabel {{
    background: transparent;
    border: none;
}}
QPushButton {{
    background: {p.control_bg};
    color: {p.text_primary};
    border: 1px solid {p.control_border};
    border-radius: 6px;
    font-weight: 600;
    padding: 8px 14px;
}}
QPushButton:hover {{
    background: {p.control_hover};
    border-color: {p.border_strong};
}}
QPushButton:pressed {{
    background: {p.control_pressed};
}}
QPushButton#primary {{
    background: {p.accent};
    color: {p.accent_text_on};
    border: 1px solid {p.accent};
    border-radius: 6px;
    font-weight: 700;
    padding: 10px 20px;
}}
QPushButton#primary:hover {{
    background: {p.accent_hover};
    border-color: {p.accent_hover};
}}
QPushButton#primary:pressed {{
    background: {p.accent_pressed};
    border-color: {p.accent_pressed};
}}
QPushButton#add {{
    background: {p.strong_bg};
    color: {p.strong_fg};
    border: 1px solid {p.strong_bg};
    border-radius: 6px;
    font-weight: 600;
    padding: 8px 14px;
}}
QPushButton#add:hover {{
    background: {p.strong_hover};
    border-color: {p.strong_hover};
}}
QPushButton#add:pressed {{
    background: {p.strong_pressed};
    border-color: {p.strong_pressed};
}}
QPushButton#link {{
    background: {p.surface_secondary};
    color: {p.text_primary};
    border: 1px solid {p.border};
    border-radius: 6px;
    font-weight: 600;
    padding: 7px 12px;
}}
QPushButton#link:hover {{
    background: {p.surface_hover};
    border-color: {p.border_strong};
}}
QPushButton#link:pressed {{
    background: {p.surface_pressed};
}}
QPushButton#dismiss {{
    background: {p.surface};
    color: {p.text_secondary};
    border: 1px solid {p.border};
    border-radius: 6px;
    font-weight: 600;
    padding: 6px 12px;
}}
QPushButton#dismiss:hover {{
    background: {p.surface_hover};
    color: {p.text_primary};
    border-color: {p.border_strong};
}}
QPushButton#remove {{
    background: {p.error_bg};
    color: {p.error};
    border: 1px solid {p.error_border};
    border-radius: 6px;
    font-weight: 600;
    padding: 6px 10px;
}}
QPushButton#remove:hover {{
    background: {p.accent_subtle_hover};
    border-color: {p.error};
}}
QPushButton#courseTitle {{
    text-align: left;
    background: transparent;
    color: {p.text_primary};
    border: none;
    border-radius: 4px;
    padding: 2px 0px;
    font-size: 16px;
    font-weight: 700;
}}
QPushButton#courseTitle:hover, QPushButton#courseTitle:focus {{
    color: {p.accent};
}}
QPushButton#chip {{
    background: {p.surface};
    color: {p.text_primary};
    border: 1px solid {p.border_strong};
    border-radius: 6px;
    font-size: 12px;
    font-weight: 500;
    padding: 4px 10px;
}}
QPushButton#chip:hover {{
    background: {p.error_bg};
    color: {p.error};
    border-color: {p.error_border};
}}
QPushButton#nav {{
    text-align: left;
    color: {p.text_primary};
    background: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    font-size: 14px;
    padding: 9px 12px;
    font-weight: 500;
}}
QPushButton#nav:hover {{
    background: {p.surface_hover};
}}
QPushButton#nav:pressed {{
    background: {p.surface_pressed};
}}
QPushButton#nav:checked {{
    background: {p.surface};
    border: 1px solid {p.border};
    color: {p.text_primary};
    font-weight: 700;
}}
QPushButton#account {{
    text-align: left;
    background: {p.surface};
    border: 1px solid {p.border};
    border-radius: 8px;
    padding: 0px;
}}
QPushButton#account[active="true"] {{
    border-color: {p.border_strong};
}}
QPushButton#account:hover {{
    background: {p.surface_hover};
    border-color: {p.border_strong};
}}
QPushButton#account:pressed {{
    background: {p.surface_pressed};
}}
QPushButton#help {{
    background: {p.surface};
    color: {p.text_secondary};
    border: 1px solid {p.border};
    border-radius: 6px;
    font-size: 12px;
    font-weight: 600;
    padding: 6px 11px;
}}
QPushButton#help:hover {{
    background: {p.surface_hover};
    color: {p.text_primary};
    border-color: {p.border_strong};
}}
QPushButton#help:pressed {{
    background: {p.surface_pressed};
}}
QPushButton#update {{
    background: {p.accent_subtle};
    color: {p.accent};
    border: 1px solid {p.accent_border};
    border-radius: 6px;
    font-size: 12px;
    font-weight: 700;
    padding: 6px 11px;
}}
QPushButton#update:hover {{
    background: {p.accent_subtle_hover};
    border-color: {p.accent};
}}
QPushButton#tab {{
    padding: 8px 13px;
    background: {p.surface};
    color: {p.text_secondary};
    border: 1px solid {p.border};
    border-radius: 6px;
    font-weight: 500;
}}
QPushButton#tab:hover {{
    background: {p.surface_hover};
    color: {p.text_primary};
}}
QPushButton#tab:checked {{
    background: {p.strong_bg};
    border-color: {p.strong_bg};
    color: {p.strong_fg};
    font-weight: 700;
}}
QPushButton:focus, QPushButton#nav:focus, QPushButton#account:focus,
QPushButton#help:focus, QPushButton#update:focus, QPushButton#tab:focus,
QPushButton#link:focus, QPushButton#add:focus, QPushButton#dismiss:focus,
QPushButton#remove:focus {{
    border: 1px solid {p.accent};
    outline: none;
}}
QPushButton#primary:focus {{
    border: 1px solid {p.text_primary};
}}
QPushButton:disabled, QPushButton#tab:disabled, QPushButton#link:disabled,
QPushButton#primary:disabled, QPushButton#add:disabled {{
    background: {p.control_disabled_bg};
    color: {p.text_disabled};
    border-color: {p.border_subtle};
}}
QLineEdit, QComboBox, QAbstractSpinBox, QTextEdit {{
    background: {p.surface};
    color: {p.text_primary};
    border: 1px solid {p.control_border};
    border-radius: 6px;
    padding: 7px 10px;
    selection-background-color: {p.accent};
    selection-color: #FFFFFF;
}}
QLineEdit:hover, QComboBox:hover, QAbstractSpinBox:hover, QTextEdit:hover {{
    border-color: {p.border_strong};
}}
QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus, QTextEdit:focus {{
    border: 1px solid {p.accent};
}}
QComboBox {{
    padding-right: 26px;
}}
QComboBox QAbstractItemView {{
    background: {p.surface};
    color: {p.text_primary};
    border: 1px solid {p.border_strong};
    border-radius: 6px;
    padding: 3px;
    selection-background-color: {p.surface_hover};
    selection-color: {p.text_primary};
    outline: 0;
}}
QCheckBox {{
    spacing: 10px;
    padding: 5px 0px;
    color: {p.text_primary};
}}
QCheckBox::indicator {{
    width: 17px;
    height: 17px;
    border: 1px solid {p.border_strong};
    border-radius: 4px;
    background: {p.surface};
}}
QCheckBox::indicator:hover {{
    border-color: {p.accent};
}}
QCheckBox::indicator:checked {{
    background: {check_bg};
    border-color: {check_bg};
    image: url("{icons_dir}/check.svg");
}}
QComboBox::drop-down {{
    width: 24px;
    border: 0;
}}
QComboBox::down-arrow {{
    width: 14px;
    height: 14px;
    image: url("{drop_icon}");
}}
QAbstractSpinBox {{
    padding-right: 26px;
}}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
    background: {p.surface_secondary};
    width: 22px;
    border: none;
    subcontrol-origin: padding;
}}
QAbstractSpinBox::up-button {{
    subcontrol-position: top right;
    border-top-right-radius: 5px;
}}
QAbstractSpinBox::down-button {{
    subcontrol-position: bottom right;
    border-bottom-right-radius: 5px;
}}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{
    background: {p.surface_hover};
}}
QAbstractSpinBox::up-arrow {{
    image: url("{up_icon}");
    width: 12px;
    height: 12px;
}}
QAbstractSpinBox::down-arrow {{
    image: url("{drop_icon}");
    width: 12px;
    height: 12px;
}}
QMenu, QMessageBox {{
    background: {p.surface};
    color: {p.text_primary};
}}
QMenu {{
    border: 1px solid {p.border_strong};
    border-radius: 8px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 14px;
    border-radius: 5px;
}}
QMenu::item:selected {{
    background: {p.surface_hover};
}}
QTableWidget, QTableView {{
    background: {p.surface};
    alternate-background-color: {p.table_alt};
    border: 1px solid {p.border};
    border-radius: 8px;
    gridline-color: {p.border_subtle};
    selection-background-color: {p.table_selected_bg};
    selection-color: {p.text_primary};
    outline: 0;
}}
QTableWidget::item, QTableView::item {{
    padding: 6px 8px;
    border-bottom: 1px solid {p.border_subtle};
}}
QHeaderView::section {{
    background: {p.table_header_bg};
    color: {p.table_header_fg};
    border: none;
    border-bottom: 1px solid {p.border};
    padding: 9px 8px;
    font-size: 13px;
    font-weight: 700;
}}
QScrollArea, QScrollArea > QWidget > QWidget {{
    border: none;
    background: transparent;
}}
QScrollBar:vertical {{
    width: 8px;
    background: transparent;
    margin: 2px 1px 2px 1px;
}}
QScrollBar::handle:vertical {{
    background: {p.scrollbar};
    border-radius: 3px;
    min-height: 32px;
}}
QScrollBar::handle:vertical:hover {{
    background: {p.scrollbar_hover};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    height: 0px;
    background: transparent;
}}
QScrollBar:horizontal {{
    height: 8px;
    background: transparent;
    margin: 1px 2px 1px 2px;
}}
QScrollBar::handle:horizontal {{
    background: {p.scrollbar};
    border-radius: 3px;
    min-width: 32px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {p.scrollbar_hover};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    width: 0px;
    background: transparent;
}}
QProgressBar {{
    background: {p.progress_track};
    border: none;
    border-radius: 3px;
    height: 6px;
    max-height: 6px;
}}
QProgressBar::chunk {{
    background: {p.strong_bg};
    border-radius: 3px;
}}
QFrame#rail QProgressBar::chunk {{
    background: {p.accent};
}}
QToolTip {{
    background: {p.tooltip_bg};
    color: {p.tooltip_fg};
    border: 1px solid {p.tooltip_border};
    border-radius: 6px;
    padding: 6px 9px;
    font-size: 12px;
}}
"""
    _QSS_CACHE[p.name] = qss
    return qss


class ThemeManager(QObject):
    changed = Signal(object)

    def __init__(self):
        super().__init__()
        self._mode: str = "light"
        self._palette: Palette = LIGHT_PALETTE

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def palette(self) -> Palette:
        return self._palette

    def resolve_palette(self, mode: str) -> Palette:
        if mode == "dark":
            return DARK_PALETTE
        if mode == "system":
            return DARK_PALETTE if detect_system_dark() else LIGHT_PALETTE
        return LIGHT_PALETTE

    def set_mode(self, mode: str, *, apply_app: bool = True) -> Palette:
        clean = mode if mode in THEME_MODES else "light"
        app = QApplication.instance() if apply_app else None
        self._mode = clean
        if app is not None and clean == "system":
            # Release any manual override before querying Qt's platform theme.
            app.styleHints().unsetColorScheme()
        new_palette = self.resolve_palette(clean)
        changed = new_palette.name != self._palette.name
        self._palette = new_palette
        if changed:
            clear_icon_cache()
        if app is not None:
            if clean != "system":
                scheme = (
                    Qt.ColorScheme.Dark if new_palette.is_dark else Qt.ColorScheme.Light
                )
                if app.styleHints().colorScheme() != scheme:
                    app.styleHints().setColorScheme(scheme)
            qss = build_stylesheet(new_palette)
            if app.styleSheet() != qss:
                app.setStyleSheet(qss)
            for widget in app.topLevelWidgets():
                if widget.isWindow() and widget.isVisible():
                    apply_window_dwm(widget, dark=new_palette.is_dark)
        self.changed.emit(new_palette)
        return new_palette

    def stylesheet(self) -> str:
        return build_stylesheet(self._palette)


THEME = ThemeManager()
