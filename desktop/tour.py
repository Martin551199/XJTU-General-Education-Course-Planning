"""First-launch interactive spotlight tour overlay."""

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
from shiboken6 import isValid

from .design import MOTION, MOTION_CTRL, THEME
from .ui import ACCENT

CARD_STYLE = """
QWidget#tourCard {background:transparent;}
QLabel#tourTitle {color:#ffffff; font-size:15px; font-weight:700; background:transparent;}
QLabel#tourCount {color:#9e9e9e; font-size:12px; font-weight:700; background:transparent;}
QLabel#tourDesc {color:#d8d8d8; font-size:13px; font-weight:400; background:transparent;}
QPushButton#tourSkip {
    background:transparent; color:#a6a6a6; border:1px solid transparent;
    font-size:13px; font-weight:400; padding:5px 8px;
}
QPushButton#tourSkip:hover {color:#ffffff;}
QPushButton#tourSkip:focus {border-color:#777777; color:#ffffff;}
QPushButton#tourPrev {
    background:#262626; color:#e6e6e6; border:1px solid #3a3a3a;
    font-size:13px; font-weight:700; padding:6px 12px;
}
QPushButton#tourPrev:hover {background:#333333; border-color:#525252;}
QPushButton#tourPrev:focus {border-color:#ffffff;}
QPushButton#tourNext {
    background:#ffffff; color:#d52318; border:1px solid #ffffff;
    font-size:13px; font-weight:700; padding:6px 15px;
}
QPushButton#tourNext:hover {background:#f7ebe9; border-color:#f7ebe9; color:#b11910;}
QPushButton#tourNext:pressed {background:#edd6d3;}
QPushButton#tourNext:focus {border-color:#d52318;}
QPushButton#tourNext[final="true"] {
    background:#d52318; color:#ffffff; border:1px solid #d52318;
}
QPushButton#tourNext[final="true"]:hover {background:#b11910; border-color:#b11910;}
QPushButton#tourNext[final="true"]:pressed {background:#97170f;}
QPushButton#tourNext[final="true"]:focus {border-color:#ffffff;}
"""

ARROW_HALF = 7
ARROW_HEIGHT = 8
CARD_WIDTH = 348
CARD_RADIUS = 6
SPOT_RADIUS = 4
OUTER_MARGIN = 10
SPOT_GAP = 8


@dataclass(frozen=True)
class TourStep:
    title: str
    description: str
    targets: Callable
    preferred: tuple[str, ...]
    pad: tuple[int, int] = (6, 5)


def default_steps(win):
    return [
        TourStep(
            title="四步完成选课规划",
            description="按「安排时段 → 修读记录 → 选课偏好 → 志愿方案」依次操作，改动自动保存到本机。",
            targets=lambda: win.nav[:4],
            preferred=("right", "bottom", "top", "left"),
            pad=(5, 4),
        ),
        TourStep(
            title="交大账号与同步",
            description="点此登录交大账号，自动导入课表、已修通识与最新课程列表；不登录也可手动规划。",
            targets=lambda: [win.account],
            preferred=("right", "top", "bottom", "left"),
            pad=(5, 4),
        ),
        TourStep(
            title="按周次切换视图",
            description="先选「全学期」「前 8 周」「后 8 周」或「自选周次」按单周查看，斜纹代表部分周。",
            targets=lambda: getattr(win, "week_buttons", []),
            preferred=("bottom", "top", "right", "left"),
            pad=(5, 4),
        ),
        TourStep(
            title="点击或拖选课表忙时",
            description="点击或拖动标出没空节次，留白时段参与排课；从标满格子拖动可取消，支持 Ctrl+Z 撤销。",
            targets=lambda: [getattr(win, "grid", None)],
            preferred=("top", "bottom", "left", "right"),
            pad=(4, 4),
        ),
        TourStep(
            title="常用工具与评价反馈",
            description="随时查全校教学班、切换或自定义培养方案、核对学分进度，或在「评价与反馈」查看评价总表与提交反馈。",
            targets=lambda: win.nav[4:],
            preferred=("right", "bottom", "top", "left"),
            pad=(5, 4),
        ),
        TourStep(
            title="随时查阅图文指南",
            description="需要操作示例与截图时点这里或按 F1；在指南左下角点「重看操作指引」可重新播放。",
            targets=lambda: [win.help_button],
            preferred=("bottom", "left", "top", "right"),
            pad=(5, 4),
        ),
    ]


class _Dots(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._total = 0
        self._index = 0
        self.setFixedHeight(10)

    def set_progress(self, index, total):
        self._index = index
        self._total = total
        width = max(0, total * 6 + 10 + max(0, total - 1) * 5)
        self.setFixedWidth(width)
        self.update()

    def paintEvent(self, _):
        if self._total <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        x = 0
        y = 3
        for i in range(self._total):
            active = i == self._index
            w = 16 if active else 6
            painter.setBrush(QColor(ACCENT if active else "#4a4a4a"))
            painter.drawRoundedRect(QRectF(x, y, w, 4), 2, 2)
            x += w + 5
        painter.end()


class TourOverlay(QWidget):
    """Full-window dimmed spotlight mask with an anchored dark popover card."""

    def __init__(self, win, steps=None, on_finish=None):
        super().__init__(win)
        self.win = win
        self._all_steps = list(steps if steps is not None else default_steps(win))
        self.steps = list(self._all_steps)
        self.on_finish = on_finish
        self.index = 0
        self.spot_rect = QRect()
        self._display_spot = QRectF()
        self.card_rect = QRect()
        self.arrow_side = None
        self.arrow_tip = QPointF()
        self._active = False

        self.setObjectName("tourOverlay")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setAttribute(Qt.WA_TranslucentBackground)

        self.card = QWidget(self)
        self.card.setObjectName("tourCard")
        self.card.setStyleSheet(CARD_STYLE)
        self.card.setFixedWidth(CARD_WIDTH)

        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        self.title_label = QLabel()
        self.title_label.setObjectName("tourTitle")
        self.count_label = QLabel()
        self.count_label.setObjectName("tourCount")
        header.addWidget(self.title_label, 1)
        header.addWidget(self.count_label)
        layout.addLayout(header)

        self.desc_label = QLabel()
        self.desc_label.setObjectName("tourDesc")
        self.desc_label.setWordWrap(True)
        layout.addWidget(self.desc_label)
        layout.addSpacing(4)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(6)
        self.dots = _Dots(self.card)
        footer.addWidget(self.dots)
        footer.addStretch()

        self.skip_btn = QPushButton("跳过", self.card)
        self.skip_btn.setObjectName("tourSkip")
        self.skip_btn.setAutoDefault(False)
        self.skip_btn.setCursor(Qt.PointingHandCursor)
        self.skip_btn.clicked.connect(self.skip)

        self.prev_btn = QPushButton("上一步", self.card)
        self.prev_btn.setObjectName("tourPrev")
        self.prev_btn.setAutoDefault(False)
        self.prev_btn.setCursor(Qt.PointingHandCursor)
        self.prev_btn.clicked.connect(self.prev_step)

        self.next_btn = QPushButton("下一步", self.card)
        self.next_btn.setObjectName("tourNext")
        self.next_btn.setAutoDefault(False)
        self.next_btn.setCursor(Qt.PointingHandCursor)
        self.next_btn.clicked.connect(self.next_step)

        footer.addWidget(self.skip_btn)
        footer.addWidget(self.prev_btn)
        footer.addWidget(self.next_btn)
        layout.addLayout(footer)

        self.hide()

    @property
    def active(self):
        return self._active and self.isVisible()

    def start(self, index=0):
        available = [
            step
            for step in self._all_steps
            if any(
                w is not None and isValid(w) and w.isVisible() for w in step.targets()
            )
        ]
        self.steps = available or list(self._all_steps)
        if not self.steps:
            return
        self.index = max(0, min(index, len(self.steps) - 1))
        if not self._active:
            self.win.installEventFilter(self)
            self._active = True
        self.setGeometry(self.win.rect())
        self._apply_step()
        self.show()
        self.raise_()
        self.next_btn.setFocus(Qt.OtherFocusReason)
        QTimer.singleShot(0, self.reposition)

    def abort(self):
        """Hide the overlay without marking onboarding as completed."""
        MOTION_CTRL.stop(self, "tour_spot")
        if self._active:
            self.win.removeEventFilter(self)
            self._active = False
        self.hide()

    def finish(self):
        self.abort()
        if self.on_finish:
            self.on_finish()

    def skip(self):
        self.finish()

    def prev_step(self):
        if self.index > 0:
            self.index -= 1
            self._apply_step(animate=True)

    def next_step(self):
        if self.index + 1 < len(self.steps):
            self.index += 1
            self._apply_step(animate=True)
        else:
            self.finish()

    def _set_display_spot(self, rect):
        self._display_spot = QRectF(rect)
        self.update()

    def _apply_step(self, *, animate: bool = False):
        step = self.steps[self.index]
        total = len(self.steps)
        final = self.index + 1 == total
        self.title_label.setText(step.title)
        self.count_label.setText(f"{self.index + 1:02} / {total:02}")
        self.desc_label.setText(step.description)
        self.dots.set_progress(self.index, total)
        self.prev_btn.setVisible(self.index > 0)
        self.skip_btn.setVisible(not final)
        self.next_btn.setText("开始规划" if final else "下一步")
        flag = "true" if final else "false"
        if self.next_btn.property("final") != flag:
            self.next_btn.setProperty("final", flag)
            self.next_btn.style().unpolish(self.next_btn)
            self.next_btn.style().polish(self.next_btn)
        self.card.adjustSize()
        self.reposition(animate=animate)

    def _resolve_spot(self, step):
        rects = []
        for widget in step.targets():
            if widget is None or not isValid(widget) or not widget.isVisible():
                continue
            origin = widget.mapTo(self.win, QPoint(0, 0))
            rect = QRect(origin, widget.size())
            if not rect.isEmpty():
                rects.append(rect)
        if not rects:
            return QRect()
        merged = rects[0]
        for rect in rects[1:]:
            merged = merged.united(rect)
        px, py = step.pad
        bounds = self.rect().adjusted(4, 4, -4, -4)
        return merged.adjusted(-px, -py, px, py).intersected(bounds)

    def reposition(self, *, animate: bool = False):
        if not self._active:
            return
        self.setGeometry(self.win.rect())
        step = self.steps[self.index]
        prev_spot = QRectF(self._display_spot)
        self.spot_rect = self._resolve_spot(step)
        self.card.setFixedWidth(
            min(CARD_WIDTH, max(240, self.width() - 2 * OUTER_MARGIN))
        )
        self.card.adjustSize()
        card_w = self.card.width()
        card_h = self.card.height()
        w, h = self.width(), self.height()

        # With the top guide hidden, some font metrics leave too little room
        # above the full grid. Highlight its first rows instead of obscuring them.
        if (
            self.spot_rect.width() > w // 2
            and self.spot_rect.height() > h // 2
            and self.spot_rect.top() < card_h + ARROW_HEIGHT + SPOT_GAP + OUTER_MARGIN
        ):
            self.spot_rect.setBottom(
                min(
                    self.spot_rect.bottom(),
                    h - card_h - ARROW_HEIGHT - SPOT_GAP - OUTER_MARGIN - 1,
                )
            )

        target_spot = QRectF(self.spot_rect)
        if (
            animate
            and not prev_spot.isEmpty()
            and not target_spot.isEmpty()
            and self.isVisible()
            and MOTION_CTRL.effective_mode() == "standard"
        ):
            MOTION_CTRL.animate_value(
                self,
                "tour_spot",
                prev_spot,
                target_spot,
                MOTION.spotlight_ms,
                self._set_display_spot,
                easing=QEasingCurve.Type.InOutCubic,
                essential=True,
            )
        else:
            MOTION_CTRL.stop(self, "tour_spot")
            self._display_spot = target_spot

        if self.spot_rect.isEmpty():
            x = (w - card_w) // 2
            y = (h - card_h) // 2
            self.card_rect = QRect(x, y, card_w, card_h)
            self.arrow_side = None
            self.card.move(self.card_rect.topLeft())
            self.update()
            return

        spot = self.spot_rect
        need_v = card_h + ARROW_HEIGHT + SPOT_GAP + OUTER_MARGIN
        need_h = card_w + ARROW_HEIGHT + SPOT_GAP + OUTER_MARGIN
        spaces = {
            "bottom": h - spot.bottom() - 1,
            "top": spot.top(),
            "right": w - spot.right() - 1,
            "left": spot.left(),
        }
        chosen = None
        for side in step.preferred:
            needed = need_v if side in ("top", "bottom") else need_h
            if spaces[side] >= needed:
                chosen = side
                break
        if chosen is None:
            chosen = max(
                step.preferred,
                key=lambda s: (
                    spaces[s] - (need_v if s in ("top", "bottom") else need_h)
                ),
            )

        cx = spot.center().x()
        cy = spot.center().y()
        min_x = OUTER_MARGIN
        max_x = max(min_x, w - card_w - OUTER_MARGIN)
        min_y = OUTER_MARGIN
        max_y = max(min_y, h - card_h - OUTER_MARGIN)

        if chosen == "bottom":
            x = max(min_x, min(max_x, cx - card_w // 2))
            y = min(max_y, spot.bottom() + 1 + SPOT_GAP + ARROW_HEIGHT)
            arrow_side = "top"
        elif chosen == "top":
            x = max(min_x, min(max_x, cx - card_w // 2))
            y = max(min_y, spot.top() - SPOT_GAP - ARROW_HEIGHT - card_h)
            arrow_side = "bottom"
        elif chosen == "right":
            x = min(max_x, spot.right() + 1 + SPOT_GAP + ARROW_HEIGHT)
            y = max(min_y, min(max_y, cy - card_h // 2))
            arrow_side = "left"
        else:
            x = max(min_x, spot.left() - SPOT_GAP - ARROW_HEIGHT - card_w)
            y = max(min_y, min(max_y, cy - card_h // 2))
            arrow_side = "right"

        self.card_rect = QRect(x, y, card_w, card_h)
        if self.card_rect.intersects(spot):
            self.arrow_side = None
        else:
            self.arrow_side = arrow_side
            if arrow_side in ("top", "bottom"):
                ax = max(x + 20, min(x + card_w - 20, cx))
                ay = (
                    y - ARROW_HEIGHT
                    if arrow_side == "top"
                    else y + card_h + ARROW_HEIGHT
                )
            else:
                ax = (
                    x - ARROW_HEIGHT
                    if arrow_side == "left"
                    else x + card_w + ARROW_HEIGHT
                )
                ay = max(y + 20, min(y + card_h - 20, cy))
            self.arrow_tip = QPointF(ax, ay)

        self.card.move(self.card_rect.topLeft())
        self.update()

    def _bubble_path(self):
        r = QRectF(self.card_rect)
        body = QPainterPath()
        body.addRoundedRect(r, CARD_RADIUS, CARD_RADIUS)
        if not self.arrow_side:
            return body

        arrow = QPainterPath()
        tip = self.arrow_tip
        if self.arrow_side == "top":
            base_y = r.top() + 1
            arrow.moveTo(tip.x() - ARROW_HALF, base_y)
            arrow.lineTo(tip.x(), tip.y())
            arrow.lineTo(tip.x() + ARROW_HALF, base_y)
        elif self.arrow_side == "bottom":
            base_y = r.bottom() - 1
            arrow.moveTo(tip.x() - ARROW_HALF, base_y)
            arrow.lineTo(tip.x(), tip.y())
            arrow.lineTo(tip.x() + ARROW_HALF, base_y)
        elif self.arrow_side == "left":
            base_x = r.left() + 1
            arrow.moveTo(base_x, tip.y() - ARROW_HALF)
            arrow.lineTo(tip.x(), tip.y())
            arrow.lineTo(base_x, tip.y() + ARROW_HALF)
        else:
            base_x = r.right() - 1
            arrow.moveTo(base_x, tip.y() - ARROW_HALF)
            arrow.lineTo(tip.x(), tip.y())
            arrow.lineTo(base_x, tip.y() + ARROW_HALF)
        arrow.closeSubpath()
        return body.united(arrow)

    def paintEvent(self, _):
        p = THEME.palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        spot_f = (
            self._display_spot
            if not self._display_spot.isEmpty()
            else QRectF(self.spot_rect)
        )

        # Full-window dimmed backdrop with crisp spotlight cutout.
        mask = QPainterPath()
        mask.setFillRule(Qt.OddEvenFill)
        mask.addRect(QRectF(self.rect()))
        if not spot_f.isEmpty():
            hole = QPainterPath()
            hole.addRoundedRect(spot_f, SPOT_RADIUS + 3, SPOT_RADIUS + 3)
            mask.addPath(hole)
        painter.fillPath(mask, QColor(0, 0, 0, p.tour_mask_alpha))

        # Crisp framing ring around the spotlight cutout.
        if not spot_f.isEmpty():
            ring = spot_f.adjusted(-0.5, -0.5, 0.5, 0.5)
            ring_color = QColor(p.tour_ring)
            ring_color.setAlpha(230)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(ring_color, 2.0))
            painter.drawRoundedRect(ring, SPOT_RADIUS + 4, SPOT_RADIUS + 4)

        # Floating dark popover bubble with seamless pointer triangle and soft shadow.
        if not self.card_rect.isEmpty():
            bubble = self._bubble_path()
            for dy, alpha in ((8, 34), (3, 48)):
                painter.save()
                painter.translate(0, dy)
                painter.fillPath(bubble, QColor(0, 0, 0, alpha))
                painter.restore()
            painter.setBrush(QColor(p.tour_bg))
            painter.setPen(QPen(QColor(p.tour_border), 1.0))
            painter.drawPath(bubble)

        painter.end()

    def eventFilter(self, watched, event):
        if watched is self.win and self._active:
            if event.type() == QEvent.Resize:
                self.reposition()
            elif event.type() == QEvent.LayoutRequest:
                QTimer.singleShot(0, self.reposition)
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape:
            self.skip()
            event.accept()
        elif key in (Qt.Key_Right, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.next_step()
            event.accept()
        elif key == Qt.Key_Left:
            self.prev_step()
            event.accept()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        # Swallow clicks outside the card so underlying widgets cannot be triggered accidentally.
        event.accept()
