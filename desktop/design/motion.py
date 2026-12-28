"""Interruptible, lifecycle-safe motion controller built on Qt Animation Framework."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QObject,
    QPropertyAnimation,
    QVariantAnimation,
    Signal,
)
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget
from shiboken6 import isValid

from .theme import detect_system_reduced_motion
from .tokens import MOTION_MODES


class MotionController(QObject):
    """Central registry for interruptible UI animations with safe cleanup."""

    mode_changed = Signal(str)

    def __init__(self, mode: str = "standard"):
        super().__init__()
        self._mode = mode if mode in MOTION_MODES else "standard"
        self._active: dict[tuple[int, str], tuple[QAbstractAnimation, int]] = {}
        self._gen = 0

    @property
    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> str:
        clean = mode if mode in MOTION_MODES else "standard"
        if clean != self._mode:
            self._mode = clean
            if clean == "off":
                # Finish overlays, progress indicators and opacity effects before
                # stopping timers. stop() alone leaves their visual state frozen.
                for anim, _ in list(self._active.values()):
                    if isValid(anim) and anim.state() == QAbstractAnimation.Running:
                        anim.setCurrentTime(anim.duration())
                self.stop_all()
            self.mode_changed.emit(clean)
        return self._mode

    def effective_mode(self) -> str:
        if self._mode == "standard" and detect_system_reduced_motion():
            return "reduced"
        return self._mode

    def enabled(self) -> bool:
        return self.effective_mode() != "off"

    def scale_duration(self, duration_ms: int, *, essential: bool = False) -> int:
        mode = self.effective_mode()
        if mode == "off" or duration_ms <= 0:
            return 0
        if mode == "reduced":
            return max(60, int(duration_ms * 0.55)) if essential else 0
        return duration_ms

    def _next_gen(self) -> int:
        self._gen += 1
        return self._gen

    def stop(self, target: Any, key: str | None = None) -> None:
        tid = id(target)
        to_remove = [
            k
            for k in list(self._active)
            if k[0] == tid and (key is None or k[1] == key)
        ]
        for k in to_remove:
            anim, _ = self._active.pop(k, (None, 0))
            if anim is not None and isValid(anim):
                anim.stop()
                anim.deleteLater()

    def stop_all(self) -> None:
        for k in list(self._active):
            anim, _ = self._active.pop(k, (None, 0))
            if anim is not None and isValid(anim):
                anim.stop()
                anim.deleteLater()

    def active_count(self) -> int:
        stale = [k for k, (a, _) in self._active.items() if not isValid(a)]
        for k in stale:
            self._active.pop(k, None)
        return len(self._active)

    def animate_value(
        self,
        owner: QObject,
        key: str,
        start: Any,
        end: Any,
        duration_ms: int,
        on_value: Callable[[Any], None],
        *,
        easing: QEasingCurve.Type = QEasingCurve.Type.OutCubic,
        essential: bool = False,
        on_finished: Callable[[], None] | None = None,
    ) -> QVariantAnimation | None:
        if not isValid(owner):
            return None
        slot = (id(owner), key)
        self.stop(owner, key)
        effective_ms = self.scale_duration(duration_ms, essential=essential)
        if effective_ms <= 0 or start == end:
            on_value(end)
            if on_finished is not None:
                on_finished()
            return None

        token = self._next_gen()
        anim = QVariantAnimation(owner)
        anim.setStartValue(start)
        anim.setEndValue(end)
        anim.setDuration(effective_ms)
        anim.setEasingCurve(easing)

        def handle_value(val):
            current = self._active.get(slot)
            if current is None or current[1] != token or not isValid(owner):
                return
            on_value(val)

        def handle_finished():
            current = self._active.get(slot)
            if current is None or current[1] != token:
                return
            self._active.pop(slot, None)
            if isValid(owner):
                on_value(end)
                if on_finished is not None:
                    on_finished()

        def handle_destroyed(*_):
            current = self._active.get(slot)
            if current is not None and current[1] == token:
                self._active.pop(slot, None)

        anim.valueChanged.connect(handle_value)
        anim.finished.connect(handle_finished)
        anim.destroyed.connect(handle_destroyed)
        self._active[slot] = (anim, token)
        anim.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
        return anim

    def animate_property(
        self,
        target: QObject,
        prop_name: bytes,
        end: Any,
        duration_ms: int,
        *,
        start: Any = None,
        easing: QEasingCurve.Type = QEasingCurve.Type.OutCubic,
        essential: bool = False,
        on_finished: Callable[[], None] | None = None,
    ) -> QPropertyAnimation | None:
        if not isValid(target):
            return None
        key = prop_name.decode("ascii", errors="ignore")
        slot = (id(target), key)
        self.stop(target, key)
        cur = target.property(key) if start is None else start
        effective_ms = self.scale_duration(duration_ms, essential=essential)
        if effective_ms <= 0 or cur == end:
            target.setProperty(key, end)
            if on_finished is not None:
                on_finished()
            return None

        token = self._next_gen()
        anim = QPropertyAnimation(target, prop_name, target)
        anim.setStartValue(cur)
        anim.setEndValue(end)
        anim.setDuration(effective_ms)
        anim.setEasingCurve(easing)

        def handle_finished():
            current = self._active.get(slot)
            if current is None or current[1] != token:
                return
            self._active.pop(slot, None)
            if isValid(target):
                target.setProperty(key, end)
                if on_finished is not None:
                    on_finished()

        def handle_destroyed(*_):
            current = self._active.get(slot)
            if current is not None and current[1] == token:
                self._active.pop(slot, None)

        anim.finished.connect(handle_finished)
        anim.destroyed.connect(handle_destroyed)
        self._active[slot] = (anim, token)
        anim.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
        return anim

    def fade_in(
        self,
        widget: QWidget,
        duration_ms: int = 180,
        *,
        start_opacity: float = 0.0,
        essential: bool = True,
        on_finished: Callable[[], None] | None = None,
    ) -> QPropertyAnimation | None:
        if not isValid(widget):
            return None
        effective_ms = self.scale_duration(duration_ms, essential=essential)
        if effective_ms <= 0:
            if isinstance(widget.graphicsEffect(), QGraphicsOpacityEffect):
                widget.setGraphicsEffect(None)
            if on_finished is not None:
                on_finished()
            return None

        effect = widget.graphicsEffect()
        if not isinstance(effect, QGraphicsOpacityEffect):
            effect = QGraphicsOpacityEffect(widget)
            effect.setOpacity(start_opacity)
            widget.setGraphicsEffect(effect)

        def cleanup():
            if isValid(widget) and widget.graphicsEffect() is effect:
                widget.setGraphicsEffect(None)
            if on_finished is not None:
                on_finished()

        return self.animate_property(
            effect,
            b"opacity",
            1.0,
            duration_ms,
            start=effect.opacity(),
            easing=QEasingCurve.Type.OutCubic,
            essential=essential,
            on_finished=cleanup,
        )


MOTION_CTRL = MotionController()
