"""Reusable Fluent 2 native Qt components with smooth, interruptible motion."""

from __future__ import annotations

from PySide6.QtCore import (
    QEvent,
    QPoint,
    QRectF,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from .icons import icon
from .motion import MOTION_CTRL
from .theme import THEME
from .tokens import MOTION


class AnimatedProgressBar(QProgressBar):
    """QProgressBar whose logical value() is immediate while painted progress animates smoothly."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        accent_color: str | None = None,
        height: int = 6,
    ):
        super().__init__(parent)
        self._accent_color = accent_color
        self._bar_height = height
        self._display_value = 0.0
        self._indet_phase = 0.0
        self._indet_timer = QTimer(self)
        self._indet_timer.setInterval(16)
        self._indet_timer.timeout.connect(self._tick_indeterminate)
        MOTION_CTRL.mode_changed.connect(self._sync_timer)
        self.setTextVisible(False)
        self.setFixedHeight(height)

    def set_accent_color(self, color: str | None) -> None:
        self._accent_color = color
        self.update()

    def setRange(self, minimum: int, maximum: int) -> None:
        super().setRange(minimum, maximum)
        self._sync_timer()

    def _sync_timer(self) -> None:
        if (
            self.minimum() == self.maximum() == 0
            and self.isVisible()
            and MOTION_CTRL.enabled()
        ):
            if not self._indet_timer.isActive():
                self._indet_timer.start()
        else:
            self._indet_timer.stop()
        self.update()

    def setValue(self, value: int) -> None:
        prev_visual = self._display_value
        super().setValue(value)
        target = float(self.value())
        if self.maximum() <= self.minimum():
            return
        if not self.isVisible() or abs(target - prev_visual) < 0.01:
            MOTION_CTRL.stop(self, "bar_value")
            self._display_value = target
            self.update()
            return
        MOTION_CTRL.animate_value(
            self,
            "bar_value",
            prev_visual,
            target,
            MOTION.progress_ms,
            self._set_display_value,
            essential=True,
        )

    def set_value_immediate(self, value: int) -> None:
        MOTION_CTRL.stop(self, "bar_value")
        super().setValue(value)
        self._display_value = float(self.value())
        self.update()

    def _set_display_value(self, val: float) -> None:
        self._display_value = float(val)
        self.update()

    def _tick_indeterminate(self) -> None:
        if not self.isVisible() or self.maximum() != 0 or self.minimum() != 0:
            self._indet_timer.stop()
            return
        self._indet_phase = (self._indet_phase + 0.022) % 1.0
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:
        self._indet_timer.stop()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:
        p = THEME.palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w = float(self.width())
        h = float(self.height())
        r = h / 2.0
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(p.progress_track))
        painter.drawRoundedRect(QRectF(0, 0, w, h), r, r)

        chunk_color = self._accent_color or p.strong_bg
        painter.setBrush(QColor(chunk_color))
        if self.minimum() == 0 and self.maximum() == 0:
            pill_w = max(28.0, w * 0.28)
            travel = w + pill_w
            x = (
                self._indet_phase * travel - pill_w
                if MOTION_CTRL.enabled()
                else w * 0.36
            )
            clip_x = max(0.0, x)
            clip_w = min(w, x + pill_w) - clip_x
            if clip_w > 0:
                painter.drawRoundedRect(QRectF(clip_x, 0, clip_w, h), r, r)
        else:
            span = max(1.0, float(self.maximum() - self.minimum()))
            ratio = max(0.0, min(1.0, (self._display_value - self.minimum()) / span))
            fill_w = w * ratio
            if fill_w > 0.5:
                painter.drawRoundedRect(QRectF(0, 0, max(h, fill_w), h), r, r)
        painter.end()


class ProgressRing(QWidget):
    """Antialiased circular progress indicator with smooth value animation."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        size: int = 56,
        thickness: int = 5,
        show_percent: bool = True,
    ):
        super().__init__(parent)
        self._size = size
        self._thickness = thickness
        self._show_percent = show_percent
        self._ratio = 0.0
        self._display_ratio = 0.0
        self._center_text = ""
        self._accent: str | None = None
        self.setFixedSize(size, size)

    @property
    def ratio(self) -> float:
        return self._ratio

    def set_progress(
        self,
        current: float,
        target: float,
        *,
        center_text: str | None = None,
        accent: str | None = None,
        animate: bool = True,
    ) -> None:
        self._accent = accent
        if target > 0:
            new_ratio = max(0.0, min(1.0, float(current) / float(target)))
            self._center_text = (
                center_text
                if center_text is not None
                else f"{min(999, round(100 * float(current) / float(target)))}%"
            )
        else:
            new_ratio = 1.0 if current > 0 else 0.0
            self._center_text = center_text if center_text is not None else "—"
        old_visual = self._display_ratio
        self._ratio = new_ratio
        if not animate or not self.isVisible() or abs(new_ratio - old_visual) < 0.001:
            MOTION_CTRL.stop(self, "ring_ratio")
            self._display_ratio = new_ratio
            self.update()
            return
        MOTION_CTRL.animate_value(
            self,
            "ring_ratio",
            old_visual,
            new_ratio,
            MOTION.progress_ms,
            self._set_display_ratio,
            essential=True,
        )

    def _set_display_ratio(self, val: float) -> None:
        self._display_ratio = float(val)
        self.update()

    def paintEvent(self, _event) -> None:
        p = THEME.palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        pad = self._thickness / 2.0 + 1.5
        rect = QRectF(pad, pad, self.width() - 2 * pad, self.height() - 2 * pad)

        track_pen = QPen(QColor(p.progress_track), self._thickness)
        track_pen.setCapStyle(Qt.RoundCap)
        painter.setPen(track_pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(rect)

        if self._display_ratio > 0.001:
            fg = self._accent or (p.success if self._ratio >= 1.0 else p.accent)
            arc_pen = QPen(QColor(fg), self._thickness)
            arc_pen.setCapStyle(Qt.RoundCap)
            painter.setPen(arc_pen)
            span_angle = round(-360 * 16 * self._display_ratio)
            painter.drawArc(rect, 90 * 16, span_angle)

        if self._show_percent and self._center_text:
            painter.setPen(QColor(p.text_primary))
            font = QFont("Segoe UI")
            font.setPixelSize(max(11, self._size // 4))
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(self.rect(), Qt.AlignCenter, self._center_text)
        painter.end()


class NavIndicator(QWidget):
    """Fluent 2 vertical accent pill that glides smoothly to the active navigation item."""

    def __init__(self, rail: QWidget):
        super().__init__(rail)
        self._rail = rail
        self._target: QWidget | None = None
        self._y = 0.0
        self._height = 18.0
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFixedWidth(4)
        self.hide()
        rail.installEventFilter(self)

    def move_to(self, target: QWidget | None, *, animate: bool = True) -> None:
        self._target = target
        if target is None or not isValid(target) or not target.isVisible():
            self.hide()
            return
        pos = target.mapTo(self._rail, QPoint(0, 0))
        pill_h = max(16.0, min(22.0, target.height() * 0.48))
        dest_y = pos.y() + (target.height() - pill_h) / 2.0
        dest_x = pos.x() + 2
        self._height = pill_h
        self.setFixedHeight(round(pill_h))
        was_hidden = not self.isVisible()
        self.show()
        self.raise_()
        if was_hidden or not animate or not self._rail.isVisible():
            MOTION_CTRL.stop(self, "nav_y")
            self._y = dest_y
            self.move(int(dest_x), round(dest_y))
            self.update()
            return

        start_y = float(self.y())

        def on_y(val: float):
            if isValid(self):
                self._y = float(val)
                self.move(int(dest_x), round(val))

        MOTION_CTRL.animate_value(
            self,
            "nav_y",
            start_y,
            dest_y,
            MOTION.indicator_ms,
            on_y,
            essential=True,
        )

    def sync_position(self) -> None:
        if self._target is not None and isValid(self._target):
            self.move_to(self._target, animate=False)

    def eventFilter(self, watched, event):
        if watched is self._rail and event.type() in (
            QEvent.Resize,
            QEvent.LayoutRequest,
        ):
            QTimer.singleShot(0, self.sync_position)
        return super().eventFilter(watched, event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(THEME.palette.accent))
        painter.drawRoundedRect(QRectF(0, 0, 3.5, self.height()), 1.75, 1.75)
        painter.end()


class ToastItem(QFrame):
    """Single non-blocking Fluent InfoBar toast notification."""

    def __init__(
        self, parent: QWidget, message: str, kind: str = "info", on_close=None
    ):
        super().__init__(parent)
        self.kind = kind
        self.message = message
        self._on_close = on_close
        p = THEME.palette
        styles = {
            "success": (p.success_bg, p.success_border, p.success, "success"),
            "warning": (p.warning_bg, p.warning_border, p.warning, "warning"),
            "error": (p.error_bg, p.error_border, p.error, "error"),
            "info": (p.info_bg, p.info_border, p.info, "info"),
        }
        bg, border, fg, icon_key = styles.get(kind, styles["info"])
        self.setObjectName("toastItem")
        self.setStyleSheet(
            f"QFrame#toastItem {{background:{bg}; border:1px solid {border}; border-radius:8px;}}"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 9, 10, 9)
        layout.setSpacing(8)

        glyph = QLabel()
        glyph.setPixmap(icon(icon_key, fg, 16).pixmap(16, 16))
        glyph.setFixedSize(16, 16)
        layout.addWidget(glyph)

        text = QLabel(message)
        text.setTextFormat(Qt.PlainText)
        text.setWordWrap(True)
        text.setStyleSheet(f"color:{p.text_primary}; font-size:13px; font-weight:500;")
        layout.addWidget(text, 1)

        close_btn = QPushButton()
        close_btn.setAutoDefault(False)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setAccessibleName("关闭通知")
        close_btn.setIcon(icon("close", p.text_secondary, 13))
        close_btn.setFixedSize(22, 22)
        close_btn.setStyleSheet(
            f"QPushButton {{background:transparent; border:none; border-radius:4px; padding:0px;}}"
            f"QPushButton:hover {{background:{p.surface_hover};}}"
        )
        close_btn.clicked.connect(self.dismiss)
        layout.addWidget(close_btn)

    def dismiss(self) -> None:
        if self._on_close is not None:
            cb = self._on_close
            self._on_close = None
            cb(self)


class ToastHost(QWidget):
    """Non-blocking toast stack anchored top-right inside the host window."""

    def __init__(self, host: QWidget):
        super().__init__(host)
        self._host = host
        self._items: list[tuple[ToastItem, QTimer]] = []
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)
        self.setFixedWidth(360)
        self.hide()
        host.installEventFilter(self)

    def show_message(
        self, message: str, *, kind: str = "info", duration_ms: int = 3400
    ) -> ToastItem:
        # Deduplicate identical active notifications.
        for item, timer in list(self._items):
            if isValid(item) and item.message == message and item.kind == kind:
                if duration_ms > 0:
                    timer.start(duration_ms)
                return item
        while len(self._items) >= 3:
            self._remove(self._items[0][0])

        toast = ToastItem(self, message, kind, on_close=self._remove)
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda t=toast: self._remove(t))
        self._items.append((toast, timer))
        self._layout.addWidget(toast)
        self.show()
        self._reposition()
        self.raise_()
        if self._host.isVisible():
            MOTION_CTRL.fade_in(toast, MOTION.overlay_ms, essential=False)
        if duration_ms > 0:
            timer.start(duration_ms)
        return toast

    def _remove(self, toast: ToastItem) -> None:
        pair = next((p for p in self._items if p[0] is toast), None)
        if pair is None:
            return
        self._items.remove(pair)
        _, timer = pair
        timer.stop()
        timer.deleteLater()
        if isValid(toast):
            self._layout.removeWidget(toast)
            toast.hide()
            toast.deleteLater()
        if not self._items:
            self.hide()
        else:
            self._reposition()

    def clear(self) -> None:
        for toast, _ in list(self._items):
            self._remove(toast)

    def _reposition(self) -> None:
        if not isValid(self._host):
            return
        width = min(360, max(240, self._host.width() - 48))
        self.setFixedWidth(width)
        self.adjustSize()
        x = max(16, self._host.width() - self.width() - 24)
        y = 64
        self.move(x, y)

    def eventFilter(self, watched, event):
        if watched is self._host and event.type() == QEvent.Resize and self.isVisible():
            self._reposition()
        return super().eventFilter(watched, event)
