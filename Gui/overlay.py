"""On-screen overlay windows: menu + gesture list (HUD), camera preview, confirmation toast."""
from __future__ import annotations

import math

from PySide6.QtCore import QRectF, Qt, Signal, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QFrame, QHBoxLayout, QLabel, QLayout,
    QMenu, QPushButton, QVBoxLayout, QWidget,
)

from Gui import theme
from Src.params import GESTURE_NAMES
from Src.action_dispatcher import ActionDispatcher
from Gui.widgets import CameraView, OverlayWindow, gesture_pixmap


class HamburgerButton(QAbstractButton):
    def __init__(self):
        super().__init__()
        self.setFixedSize(52, 52)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setBrush(QColor("#000"))
        p.setPen(QPen(QColor("white"), 3))
        p.drawEllipse(r)
        p.setPen(QPen(QColor("white"), 3, Qt.SolidLine, Qt.RoundCap))
        c = r.center()
        for dy in (-8, 0, 8):
            p.drawLine(
                int(c.x() - 10), int(c.y() + dy),
                int(c.x() + 10), int(c.y() + dy),
            )


class HudWindow(OverlayWindow):
    """Hamburger menu only: User settings / Developer settings / Quit."""

    userSettingsRequested = Signal()
    developerSettingsRequested = Signal()
    quitRequested = Signal()

    def __init__(self):
        super().__init__()
        self.mode = "system_actions"
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSizeConstraint(QLayout.SetFixedSize)

        self.menu = QFrame()
        self.menu.setObjectName("menuPanel")
        mh = QHBoxLayout(self.menu)
        mh.setContentsMargins(10, 10, 10, 10)
        mh.setSpacing(12)

        self.burger = HamburgerButton()
        self.burger.clicked.connect(
            lambda: self.set_menu_open(not self._open)
        )

        self.sep = QFrame()
        self.sep.setObjectName("vline")
        self.sep.setFixedWidth(1)

        self.items = QWidget()
        iv = QVBoxLayout(self.items)
        iv.setContentsMargins(0, 0, 0, 0)
        iv.setSpacing(4)

        self.btn_user = self._item("⚙   User settings")
        self.btn_dev = self._item("🛠   Developer settings")
        self.btn_quit = self._item("⏻   Quit")

        self.btn_user.clicked.connect(self.userSettingsRequested)
        self.btn_dev.clicked.connect(self.developerSettingsRequested)
        self.btn_quit.clicked.connect(self.quitRequested)

        for b in (self.btn_user, self.btn_dev, self.btn_quit):
            iv.addWidget(b)

        mh.addWidget(self.burger)
        mh.addWidget(self.sep)
        mh.addWidget(self.items)
        root.addWidget(self.menu, 0, Qt.AlignLeft)
        self.set_menu_open(False)

    def _item(self, text):
        b = QPushButton(text)
        b.setObjectName("menuItem")
        b.setCursor(Qt.PointingHandCursor)
        return b

    _open = False

    def set_menu_open(self, on):
        self._open = on
        self.sep.setVisible(on)
        self.items.setVisible(on)
        self.menu.setProperty("collapsed", "false" if on else "true")
        self.menu.style().unpolish(self.menu)
        self.menu.style().polish(self.menu)
        self.adjustSize()
        if not on:
            self.set_active_item(None)

    def set_active_item(self, which):
        for b, k in ((self.btn_user, "user"), (self.btn_dev, "dev")):
            b.setProperty("active", "true" if which == k else "false")
            b.style().unpolish(b)
            b.style().polish(b)

    def contextMenuEvent(self, e):
        m = QMenu(self)
        m.addAction("Quit").triggered.connect(self.quitRequested)
        m.exec(e.globalPos())


class GestureMapWindow(OverlayWindow):
    """Separate, independently movable gesture-to-system-action list."""

    def __init__(self):
        super().__init__()
        self.mode = "system_actions"
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSizeConstraint(QLayout.SetFixedSize)

        self.legend = QFrame()
        self.legend.setObjectName("legendPanel")
        self._lv = QVBoxLayout(self.legend)
        self._lv.setContentsMargins(8, 8, 8, 8)
        self._lv.setSpacing(6)
        root.addWidget(self.legend, 0, Qt.AlignLeft)

    def set_legend(self, mode, params):
        """Display the current gesture mapping for system_actions, video_player, or applications."""
        if mode not in ("system_actions", "video_player", "applications"):
            mode = "system_actions"
        self.mode = mode

        while self._lv.count():
            w = self._lv.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        items = list(params.get(mode, []))
        for item in items:
            self._add_legend_row(item["gesture"], self._mode_text(mode, item))

        permanent_rows = []
        switch_gesture = params.get("general", {}).get("mode_switch_gesture")
        if switch_gesture:
            permanent_rows.append((switch_gesture, "Switch mode (3s)"))

        if permanent_rows:
            if items:
                line = QFrame()
                line.setFixedHeight(1)
                line.setStyleSheet("background:#2e2e36;")
                self._lv.addWidget(line)
            perm_lbl = QLabel("PERMANENT (ALL MODES)")
            perm_lbl.setStyleSheet(f"color:{theme.MUTED};font-size:10px;font-weight:700;padding-left:4px;")
            self._lv.addWidget(perm_lbl)
            for gid, text in permanent_rows:
                self._add_legend_row(gid, text)

        self.legend.setVisible(bool(items or permanent_rows))
        self.legend.adjustSize()
        self.adjustSize()
        self.update()
        self.refresh_drag()

    @staticmethod
    def _mode_text(mode, item):
        if mode == "video_player":
            return f"{item.get('key', '')}  {item.get('action', '')}".strip()
        if mode == "applications":
            return item.get("name", "App")
        return ActionDispatcher.ACTIONS.get(item.get("action", "none"), "No action")

    def _add_legend_row(self, gid, text):
        row = QFrame()
        row.setObjectName("legendRow")
        h = QHBoxLayout(row)
        h.setContentsMargins(8, 4, 8, 4)
        h.setSpacing(10)

        gesture = QLabel()
        gesture.setPixmap(gesture_pixmap(gid, 28))
        gesture.setToolTip(GESTURE_NAMES.get(gid, gid))
        h.addWidget(gesture)

        action = QLabel(text)
        action.setObjectName("legendKey")
        h.addWidget(action)
        self._lv.addWidget(row)


class CameraPreviewWindow(OverlayWindow):
    """Small LIVE preview, top-right."""

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.view = CameraView(radius=14, scale=0.8)
        self.view.setFixedSize(210, 208)
        v.addWidget(self.view)


class CountdownRing(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(66, 66)
        self._rem, self._tot = 3.0, 3.0

    def set_value(self, remaining, total):
        self._rem, self._tot = remaining, max(total, 0.001)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(5, 5, -5, -5)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#2e2e36"), 5))
        p.drawEllipse(r)
        p.setPen(QPen(QColor(theme.ORANGE2), 5, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(
            r, 90 * 16,
            int(-360 * 16 * max(0.0, min(1.0, self._rem / self._tot))),
        )

        f = QFont("Segoe UI")
        f.setPixelSize(24)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("white"))
        p.drawText(
            QRectF(0, 12, self.width(), 30),
            Qt.AlignCenter,
            str(max(0, math.ceil(self._rem))),
        )

        f.setPixelSize(9)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(theme.MUTED))
        p.drawText(
            QRectF(0, 40, self.width(), 14),
            Qt.AlignCenter,
            "sec",
        )


class ToastWindow(OverlayWindow):
    """Gesture confirmation toast with countdown ring."""

    switchModeRequested = Signal(str)

    def __init__(self):
        super().__init__()
        self.setFixedSize(700, 110)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        panel = QFrame()
        panel.setObjectName("toastPanel")
        outer.addWidget(panel)

        h = QHBoxLayout(panel)
        h.setContentsMargins(18, 14, 24, 14)
        h.setSpacing(18)

        self.icon = QLabel()
        self.icon.setFixedSize(80, 80)
        self.icon.setAlignment(Qt.AlignCenter)
        self.icon.setStyleSheet(
            "background:#1c1c22;border:1px solid #2e2e36;border-radius:14px;"
        )
        h.addWidget(self.icon)

        col = QVBoxLayout()
        col.setSpacing(2)

        self.head = QLabel()
        self.head.setStyleSheet(
            f"color:{theme.AMBER};font-size:11px;font-weight:700;"
        )

        self.title = QLabel()
        self.title.setStyleSheet("font-size:21px;font-weight:700;")

        self.pills = QWidget()
        pills = QHBoxLayout(self.pills)
        pills.setContentsMargins(0, 0, 0, 0)
        pills.setSpacing(10)

        for text, bg, bd in (
            ("HOLD: confirm", "#0f3a24", theme.GREEN),
            ("RELEASE: cancel", "#4a1512", "#b3342b"),
        ):
            label = QLabel(text)
            label.setStyleSheet(
                f"background:{bg};border:2px solid {bd};border-radius:14px;"
                "padding:3px 16px;font-weight:700;font-size:13px;"
            )
            pills.addWidget(label)

        pills.addStretch()
        col.addWidget(self.head)
        col.addWidget(self.title)
        col.addWidget(self.pills)
        self.notice_button = QPushButton("Switch to Video Player")
        self.notice_button.setObjectName("primary")
        self.notice_button.setCursor(Qt.PointingHandCursor)
        self.notice_button.clicked.connect(self._request_video_mode)
        self.notice_button.hide()
        col.addWidget(self.notice_button)
        h.addLayout(col, 1)

        self.ring = CountdownRing()
        h.addWidget(self.ring)
        self._total = 3.0
        self.video_suggestion_active = False
        self.done_active = False
        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.timeout.connect(self.hide_toast)

    def show_gesture(self, gid, action_text, total_seconds):
        self._notice_timer.stop()
        self.video_suggestion_active = False
        self.done_active = False
        self.icon.show()
        self.pills.show()
        self.notice_button.hide()
        self.ring.show()
        self._total = float(total_seconds)
        self.icon.setPixmap(gesture_pixmap(gid, 54))
        self.head.setText(
            "GESTURE DETECTED: " + GESTURE_NAMES.get(gid, gid).upper()
        )
        self.title.setText(action_text)
        self.ring.set_value(self._total, self._total)

        self._place_and_show()

    def show_video_suggestion(self):
        self.video_suggestion_active = True
        self.done_active = False
        self.icon.hide()
        self.pills.hide()
        self.ring.hide()
        self.head.setText("VIDEO PLAYER DETECTED")
        self.title.setText("Switch to Video Player mode?")
        self.notice_button.show()
        scr = QGuiApplication.primaryScreen().availableGeometry()
        self.move(
            scr.center().x() - self.width() // 2,
            scr.bottom() - self.height() - 20,
        )
        self.show()
        self.raise_()
        self._notice_timer.start(8000)

    def _request_video_mode(self):
        self._notice_timer.stop()
        self.hide()
        self.switchModeRequested.emit("video_player")

    def set_remaining(self, remaining):
        self.ring.set_value(remaining, self._total)

    def show_done(self, gid, action_text, linger_ms=900):
        """Short 'action triggered' toast that hides itself (no hold / release pills, no ring)."""
        self.video_suggestion_active = False
        self.done_active = True
        self.icon.show()
        self.icon.setPixmap(gesture_pixmap(gid, 54))
        self.pills.hide()
        self.ring.hide()
        self.notice_button.hide()
        self.head.setText("DONE: " + GESTURE_NAMES.get(gid, gid).upper())
        self.title.setText(action_text)
        self._place_and_show()
        self._notice_timer.start(linger_ms)

    def _place_and_show(self):
        scr = QGuiApplication.primaryScreen().availableGeometry()
        self.move(scr.center().x() - self.width() // 2, scr.bottom() - self.height() - 20)
        if not self.isVisible():
            self.show()
        self.raise_()

    def hide_toast(self):
        self._notice_timer.stop()
        self.video_suggestion_active = False
        self.done_active = False
        self.hide()
