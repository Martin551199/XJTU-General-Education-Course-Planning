"""Non-blocking page transition host for smooth cross-page navigation."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QVBoxLayout, QWidget
from shiboken6 import isValid

from .motion import MOTION_CTRL
from .tokens import MOTION


class _SnapshotOverlay(QWidget):
    """Transparent-for-mouse overlay rendering an outgoing page snapshot fade/slide."""

    def __init__(self, parent: QWidget, pixmap: QPixmap):
        super().__init__(parent)
        self._pixmap = pixmap
        self._alpha = 1.0
        self._offset_x = 0.0
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setGeometry(parent.rect())
        self.show()
        self.raise_()

    def set_progress(self, progress: float, slide_dx: float) -> None:
        self._alpha = max(0.0, 1.0 - progress)
        self._offset_x = -slide_dx * progress
        self.update()

    def paintEvent(self, _event) -> None:
        if self._pixmap.isNull() or self._alpha <= 0.01:
            return
        painter = QPainter(self)
        painter.setOpacity(self._alpha)
        painter.drawPixmap(QPointF(self._offset_x, 0.0), self._pixmap)
        painter.end()


class TransitionHost(QWidget):
    """Container swapping page widgets immediately while softly animating visual exit."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self._current: QWidget | None = None
        self._overlay: _SnapshotOverlay | None = None
        self.setObjectName("transitionHost")

    @property
    def current(self) -> QWidget | None:
        return self._current

    def cancel_transition(self) -> None:
        MOTION_CTRL.stop(self, "page_transition")
        if self._overlay is not None:
            if isValid(self._overlay):
                self._overlay.hide()
                self._overlay.deleteLater()
            self._overlay = None

    def set_page(
        self,
        widget: QWidget,
        *,
        animate: bool = False,
        direction: int = 0,
    ) -> None:
        self.cancel_transition()
        snapshot: QPixmap | None = None
        if (
            animate
            and self._current is not None
            and isValid(self._current)
            and self.isVisible()
            and not self.window().testAttribute(Qt.WA_DontShowOnScreen)
            and MOTION_CTRL.enabled()
            and self.width() > 20
            and self.height() > 20
        ):
            snapshot = self._current.grab()

        if self._current is not None:
            old = self._current
            self._current = None
            if isValid(old):
                self._layout.removeWidget(old)
                old.hide()
                old.deleteLater()

        self._current = widget
        self._layout.addWidget(widget)
        widget.show()

        if snapshot is not None and not snapshot.isNull():
            overlay = _SnapshotOverlay(self, snapshot)
            self._overlay = overlay
            slide = (
                float(direction * MOTION.page_offset_px)
                if MOTION_CTRL.effective_mode() == "standard"
                else 0.0
            )

            def step(progress: float):
                if isValid(overlay):
                    overlay.set_progress(float(progress), slide)

            def finish():
                if self._overlay is overlay:
                    self._overlay = None
                if isValid(overlay):
                    overlay.hide()
                    overlay.deleteLater()

            MOTION_CTRL.animate_value(
                self,
                "page_transition",
                0.0,
                1.0,
                MOTION.page_leave_ms,
                step,
                essential=True,
                on_finished=finish,
            )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._overlay is not None and isValid(self._overlay):
            self._overlay.setGeometry(self.rect())

    def event(self, ev):
        if ev.type() == QEvent.Hide:
            self.cancel_transition()
        return super().event(ev)
