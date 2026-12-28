"""Cached Fluent-aligned geometric SVG icons for desktop widgets."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

PATHS: dict[str, str] = {
    "book": "M12 6Q7 3 2 5V19Q7 17 12 20Q17 17 22 19V5Q17 3 12 6V20",
    "chart": "M4 19V11M11 19V5M18 19V9",
    "guide": "M22 12A10 10 0 1 1 2 12A10 10 0 1 1 22 12M9 9A3 3 0 1 1 13 12L12 13V14M12 17h.1",
    "search": "M18 10.5A7.5 7.5 0 1 1 3 10.5A7.5 7.5 0 1 1 18 10.5M16 16L21 21",
    "next": "M4 12H20M14 6L20 12L14 18",
    "back": "M20 12H4M10 6L4 12L10 18",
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
    "sun": "M12 7A5 5 0 1 0 12 17A5 5 0 1 0 12 7M12 2V4M12 20V22M4.9 4.9L6.3 6.3M17.7 17.7L19.1 19.1M2 12H4M20 12H22M4.9 19.1L6.3 17.7M17.7 6.3L19.1 4.9",
    "moon": "M20 14.5A8 8 0 1 1 9.5 4A6.5 6.5 0 0 0 20 14.5Z",
    "palette": "M12 3A9 9 0 1 0 12 21H13.5A2.5 2.5 0 0 0 16 18.5A1.5 1.5 0 0 1 17.5 17H19A2 2 0 0 0 21 15A9 9 0 0 0 12 3M7.5 11.5h.1M10 8.5h.1M14 8.5h.1M16.5 11.5h.1",
    "info": "M12 2A10 10 0 1 0 12 22A10 10 0 1 0 12 2M12 11V16M12 8h.1",
    "success": "M12 2A10 10 0 1 0 12 22A10 10 0 1 0 12 2M8 12.5L10.8 15.2L16.2 9.4",
    "warning": "M12 3L21.5 19.5H2.5ZM12 9.5V13.8M12 16.8h.1",
    "error": "M12 2A10 10 0 1 0 12 22A10 10 0 1 0 12 2M9 9L15 15M15 9L9 15",
    "close": "M6 6L18 18M18 6L6 18",
}

_SVG_CACHE: dict[tuple[str, int, int, int], QPixmap] = {}
_ICON_CACHE: dict[tuple[str, str, int, int], QIcon] = {}
_NUM_CACHE: dict[tuple[int, bool, bool, str, str, str, int], QIcon] = {}


def _dpr_bucket() -> int:
    app = QApplication.instance()
    if app is not None and app.primaryScreen() is not None:
        dpr = max(1.0, float(app.primaryScreen().devicePixelRatio()))
        return max(2, round(dpr * 2))
    return 2


def clear_icon_cache() -> None:
    _SVG_CACHE.clear()
    _ICON_CACHE.clear()
    _NUM_CACHE.clear()


def svg(source: str, width: int, height: int) -> QPixmap:
    scale = _dpr_bucket()
    key = (source, width, height, scale)
    cached = _SVG_CACHE.get(key)
    if cached is not None:
        return cached
    factor = scale / 2.0
    pw = max(1, round(width * factor))
    ph = max(1, round(height * factor))
    pix = QPixmap(pw, ph)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    QSvgRenderer(source.encode("utf-8")).render(painter)
    painter.end()
    pix.setDevicePixelRatio(factor)
    if len(_SVG_CACHE) > 256:
        _SVG_CACHE.clear()
    _SVG_CACHE[key] = pix
    return pix


def icon(key: str, color: str = "#575F6B", size: int = 24) -> QIcon:
    scale = _dpr_bucket()
    cache_key = (key, color, size, scale)
    cached = _ICON_CACHE.get(cache_key)
    if cached is not None:
        return cached
    path_d = PATHS.get(key, PATHS["info"])
    stroke = (
        f'<path d="{path_d}" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
    )
    pix = svg(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{stroke}</svg>',
        size,
        size,
    )
    result = QIcon(pix)
    if len(_ICON_CACHE) > 256:
        _ICON_CACHE.clear()
    _ICON_CACHE[cache_key] = result
    return result


def step_badge_icon(
    n: int,
    *,
    active: bool = False,
    checked: bool = False,
    accent: str = "#D52318",
    ink: str = "#1F2329",
    mute: str = "#575F6B",
    success: str = "#1E7E54",
    surface: str = "#FFFFFF",
) -> QIcon:
    scale = _dpr_bucket()
    cache_key = (n, active, checked, accent, ink, mute, scale)
    cached = _NUM_CACHE.get(cache_key)
    if cached is not None:
        return cached
    factor = scale / 2.0
    px = round(24 * factor)
    pix = QPixmap(px, px)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(factor, factor)
    if checked and not active:
        p.setPen(Qt.NoPen)
        bg = QColor(success)
        bg.setAlpha(30)
        p.setBrush(bg)
        p.drawEllipse(2, 2, 20, 20)
        tick_pix = icon("tick", success, 14).pixmap(14, 14)
        p.drawPixmap(5, 5, 14, 14, tick_pix)
    else:
        if active:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(accent))
            p.drawRoundedRect(2, 2, 20, 20, 6, 6)
            p.setPen(QColor("#FFFFFF"))
        else:
            p.setPen(QColor(mute))
        font = QFont("Segoe UI")
        font.setPixelSize(11 if active else 12)
        font.setBold(True)
        p.setFont(font)
        p.drawText(pix.rect().x(), pix.rect().y(), 24, 24, Qt.AlignCenter, f"{n:02}")
    p.end()
    pix.setDevicePixelRatio(factor)
    if len(_NUM_CACHE) > 128:
        _NUM_CACHE.clear()
    _NUM_CACHE[cache_key] = QIcon(pix)
    return _NUM_CACHE[cache_key]
