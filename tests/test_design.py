"""Targeted tests for the Fluent 2 design system, motion engine, transitions, and UI polish."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QTextEdit, QWidget

from desktop.app import Window
from desktop.design import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    MOTION_CTRL,
    THEME,
    AnimatedProgressBar,
    MotionController,
    ProgressRing,
    ToastHost,
    TransitionHost,
    build_stylesheet,
)
from desktop.model import ROOT, Model
from desktop.ui import STYLE

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class DesignAndMotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(STYLE)

    def tearDown(self):
        THEME.set_mode("light", apply_app=True)
        MOTION_CTRL.set_mode("standard")
        MOTION_CTRL.stop_all()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QApplication.processEvents()

    def _window(self, folder, *, tour=False):
        model = Model(folder)
        model.state["tour"] = tour
        win = Window(model)
        win.setAttribute(Qt.WA_DontShowOnScreen)
        win.resize(1190, 810)
        win.show()
        QApplication.processEvents()
        return win

    def test_tokens_qss_svg_assets_and_profile_persistence(self):
        light_qss = build_stylesheet(LIGHT_PALETTE)
        dark_qss = build_stylesheet(DARK_PALETTE)
        self.assertIn("drop.svg", light_qss)
        self.assertIn("up.svg", light_qss)
        self.assertIn("drop-dark.svg", dark_qss)
        self.assertIn("up-dark.svg", dark_qss)
        self.assertNotEqual(light_qss, dark_qss)
        for svg_name in (
            "drop.svg",
            "up.svg",
            "drop-dark.svg",
            "up-dark.svg",
            "check.svg",
            "logo.svg",
        ):
            self.assertTrue((ROOT / "desktop" / svg_name).is_file(), svg_name)

        with tempfile.TemporaryDirectory() as tmp:
            # Legacy profile without theme/motion keys loads safely with defaults.
            profile = Path(tmp) / "profile.json"
            profile.write_text(
                json.dumps({"version": 1, "step": 1, "target": 2, "completed": []}),
                encoding="utf-8",
            )
            m = Model(tmp)
            self.assertEqual(m.state["step"], 1)
            self.assertEqual(m.state["theme"], "light")
            self.assertEqual(m.state["motion"], "standard")

            # Invalid values are clamped safely.
            profile.write_text(
                json.dumps({"version": 1, "step": 2, "theme": None, "motion": "turbo"}),
                encoding="utf-8",
            )
            m2 = Model(tmp)
            self.assertEqual(m2.state["step"], 2)
            self.assertEqual(m2.state["theme"], "light")
            self.assertEqual(m2.state["motion"], "standard")

            # Saving theme & motion persists across restarts.
            win = self._window(tmp)
            win.set_theme_mode("dark")
            win.set_motion_mode("reduced")
            win.close()

            reloaded = Model(tmp)
            self.assertEqual(reloaded.state["theme"], "dark")
            self.assertEqual(reloaded.state["motion"], "reduced")

    def test_motion_controller_retarget_modes_and_destroyed_owner_safety(self):
        ctrl = MotionController("standard")
        owner = QObject()
        values = []
        finished = []

        # Retargeting cancels previous animation cleanly; final value wins.
        ctrl.animate_value(
            owner,
            "x",
            0.0,
            100.0,
            140,
            lambda v: values.append(float(v)),
            essential=True,
            on_finished=lambda: finished.append("first"),
        )
        ctrl.animate_value(
            owner,
            "x",
            50.0,
            10.0,
            70,
            lambda v: values.append(float(v)),
            essential=True,
            on_finished=lambda: finished.append("second"),
        )
        QTest.qWait(130)
        QApplication.processEvents()
        self.assertEqual(finished, ["second"])
        self.assertAlmostEqual(values[-1], 10.0, places=3)
        self.assertEqual(ctrl.active_count(), 0)

        # Reduced mode skips non-essential animations immediately and shortens essential ones.
        ctrl.set_mode("reduced")
        self.assertEqual(ctrl.scale_duration(200, essential=False), 0)
        self.assertGreater(ctrl.scale_duration(200, essential=True), 0)
        self.assertLess(ctrl.scale_duration(200, essential=True), 200)

        # Off mode applies final value synchronously with zero active animations.
        ctrl.set_mode("off")
        off_vals = []
        off_done = []
        ctrl.animate_value(
            owner,
            "x",
            0.0,
            42.0,
            200,
            lambda v: off_vals.append(float(v)),
            essential=True,
            on_finished=lambda: off_done.append(True),
        )
        self.assertEqual(off_vals, [42.0])
        self.assertEqual(off_done, [True])
        self.assertEqual(ctrl.active_count(), 0)

        # Destroyed owner during active animation does not crash or leak.
        ctrl.set_mode("standard")
        doomed = QObject()
        ctrl.animate_value(doomed, "y", 0.0, 1.0, 200, lambda _v: None, essential=True)
        self.assertEqual(ctrl.active_count(), 1)
        doomed.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QApplication.processEvents()
        self.assertEqual(ctrl.active_count(), 0)

    def test_system_theme_releases_manual_override_and_updates_legend(self):
        from desktop.schedule import Swatch

        with tempfile.TemporaryDirectory() as tmp:
            win = self._window(tmp)
            self.addCleanup(win.close)
            win.set_theme_mode("dark")
            with patch("desktop.design.theme.detect_system_dark", return_value=False):
                win.set_theme_mode("system")
                self.assertEqual(THEME.palette, LIGHT_PALETTE)
            with patch("desktop.design.theme.detect_system_dark", return_value=True):
                self.app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Dark)
                self.app.processEvents()
                self.assertEqual(THEME.palette, DARK_PALETTE)
                chips = [w for w in win.content.findChildren(Swatch) if w.isVisible()]
                self.assertEqual(len(chips), 3)
                self.assertEqual(chips[0].bg, DARK_PALETTE.schedule.busy_bg)
                self.assertEqual(win.s["theme"], "system")

    def test_review_tooltip_displays_markup_literally(self):
        from desktop.ui import fill, table

        widget = table(["评价"])
        fill(widget, [("<b>示例</b>\n第二行",)])
        self.assertEqual(widget.item(0, 0).text(), "<b>示例</b>\n第二行")
        self.assertEqual(
            widget.item(0, 0).toolTip(),
            "<span>&lt;b&gt;示例&lt;/b&gt;<br>第二行</span>",
        )

    def test_disable_motion_mid_transition_finishes_visual_state(self):
        parent = QWidget()
        parent.setAttribute(Qt.WA_DontShowOnScreen)
        self.addCleanup(parent.close)
        host = TransitionHost(parent)
        host.resize(350, 200)
        host.show()
        parent.show()
        host.set_page(QLabel("first"))
        bar = AnimatedProgressBar(parent)
        bar.show()
        bar.setValue(80)
        busy = AnimatedProgressBar(parent)
        busy.setRange(0, 0)
        busy.show()
        self.assertTrue(busy._indet_timer.isActive())
        # Exercise the real overlay path without showing a window on screen.
        with patch.object(host, "window", return_value=host):
            host.set_page(QLabel("second"), animate=True)
        self.assertIsNotNone(host._overlay)
        MOTION_CTRL.set_mode("off")
        self.assertIsNone(host._overlay)
        self.assertEqual(bar._display_value, 80)
        self.assertFalse(busy._indet_timer.isActive())
        self.assertEqual(MOTION_CTRL.active_count(), 0)
        MOTION_CTRL.set_mode("standard")
        self.assertTrue(busy._indet_timer.isActive())

    def test_transition_host_rapid_swaps_and_no_leftover_overlay(self):
        host = TransitionHost()
        host.setAttribute(Qt.WA_DontShowOnScreen)
        host.resize(640, 480)
        host.show()
        QApplication.processEvents()

        p1 = QLabel("page-1")
        host.set_page(p1, animate=False)
        self.assertIs(host.current, p1)
        self.assertIsNone(host._overlay)

        # Same-page/non-animated swap creates no overlay.
        p2 = QLabel("page-2")
        host.set_page(p2, animate=False)
        self.assertIs(host.current, p2)
        self.assertIsNone(host._overlay)

        # Rapid animated swaps settle cleanly onto the latest widget.
        last = None
        for idx in range(8):
            w = QLabel(f"rapid-{idx}")
            host.set_page(w, animate=True, direction=1 if idx % 2 == 0 else -1)
            last = w
        QTest.qWait(220)
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QApplication.processEvents()
        self.assertIs(host.current, last)
        self.assertTrue(host._overlay is None or not host._overlay.isVisible())
        host.close()

    def test_progress_bar_ring_and_toast_host_edge_cases(self):
        bar = AnimatedProgressBar(height=6)
        bar.setRange(0, 100)
        bar.setValue(65)
        # Logical value is immediately authoritative even before animation finishes.
        self.assertEqual(bar.value(), 65)
        bar.set_value_immediate(100)
        self.assertEqual(bar.value(), 100)
        # Indeterminate timer stops cleanly when switching back to determinate range.
        bar.setRange(0, 0)
        bar.setRange(0, 100)
        self.assertFalse(bar._indet_timer.isActive())

        ring = ProgressRing(size=56, thickness=5)
        for cur, target, expected in [
            (0, 0, 0.0),
            (0, 12, 0.0),
            (3, 12, 0.25),
            (12, 12, 1.0),
            (16, 12, 1.0),
        ]:
            ring.set_progress(cur, target, animate=False)
            self.assertAlmostEqual(ring._display_ratio, expected, places=4)

        parent = QWidget()
        parent.setAttribute(Qt.WA_DontShowOnScreen)
        parent.resize(800, 600)
        parent.show()
        toasts = ToastHost(parent)
        t1 = toasts.show_message("保存成功", kind="success", duration_ms=5000)
        # Deduplication keeps single toast for identical active message.
        t1_dup = toasts.show_message("保存成功", kind="success", duration_ms=5000)
        self.assertIs(t1, t1_dup)
        self.assertEqual(len(toasts._items), 1)
        # Queue caps at 3 visible items.
        toasts.show_message("提示 2", kind="info", duration_ms=5000)
        toasts.show_message("提示 3", kind="warning", duration_ms=5000)
        toasts.show_message("提示 4", kind="error", duration_ms=5000)
        self.assertEqual(len(toasts._items), 3)
        toasts.clear()
        self.assertEqual(len(toasts._items), 0)
        self.assertFalse(toasts.isVisible())
        parent.close()

    def test_live_theme_switch_preserves_review_draft_and_avoids_deleted_grid_error(
        self,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            win = self._window(tmp)
            # Navigate away from schedule so original Grid is destroyed.
            win.go(6)
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            QApplication.processEvents()
            # Switching theme must not touch deleted Grid object.
            win.set_theme_mode("dark")
            QApplication.processEvents()
            self.assertTrue(THEME.palette.is_dark)

            # Open review submission tab and type a draft.
            win.open_review_form()
            QApplication.processEvents()
            editor = win.content.findChild(QTextEdit)
            self.assertIsNotNone(editor)
            draft_text = "老师讲课很生动，期末论文给分友好"
            editor.setPlainText(draft_text)

            # Toggle theme Dark -> Light -> Dark while editing draft.
            win.set_theme_mode("light")
            win.set_theme_mode("dark")
            QApplication.processEvents()
            self.assertEqual(editor.toPlainText(), draft_text)
            win.close()

    def test_debounced_catalog_search_and_motion_off_tour(self):
        with tempfile.TemporaryDirectory() as tmp:
            win = self._window(tmp)
            # Verify tour completes cleanly under motion=off and survives window resize.
            win.set_motion_mode("off")
            win.start_tour(force=True)
            QApplication.processEvents()
            self.assertTrue(win.tour.active)
            win.resize(980, 700)
            QApplication.processEvents()
            self.assertFalse(win.tour.spot_rect.isEmpty())
            win.tour.abort()
            self.assertFalse(win.tour.active)

            # Verify catalog search textEdited debounce accurately filters results.
            win.go(4)
            QApplication.processEvents()
            search = win.content.findChild(QLineEdit)
            self.assertIsNotNone(search)
            search.setFocus()
            QTest.keyClicks(search, "CORE100103")
            QTest.qWait(180)
            QApplication.processEvents()
            summary = next(
                (
                    lbl.text()
                    for lbl in win.content.findChildren(QLabel)
                    if "个教学班" in lbl.text()
                ),
                "",
            )
            self.assertTrue(summary)
            self.assertNotIn("共 379 个教学班", summary)
            win.close()


if __name__ == "__main__":
    unittest.main()
