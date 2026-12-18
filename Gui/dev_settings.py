"""Developer settings dialog: live camera + test window + collapsible parameter sections."""
from __future__ import annotations

import copy

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QLineEdit,
                               QVBoxLayout, QWidget)

from Src.params import DEFAULTS, save_parameters
from Gui.widgets import (CameraView, CollapsibleSection, DialogWindow, NumField, TestWindow, Toggle, make_spin)

# (group, key, label, type, ...)  type: bool | int lo hi step | float lo hi step dec | choice [options]
# ("#", "Title") is a sub heading.
SECTIONS = [
    ("Camera", True, [
        ("camera", "index", "Camera index (VideoCapture)", "int", 0, 10, 1),
        ("camera", "width", "Frame width", "int", 320, 1920, 160),
        ("camera", "height", "Frame height", "int", 240, 1080, 120),
        ("camera", "auto_white_balance", "Auto white balance (AUTO_WB)", "bool"),
        ("camera", "auto_exposure", "Auto exposure (AUTO_EXPOSURE)", "bool"),
    ]),
    ("Camera view display (GUI only)", True, [
        ("camera", "show_fps", "Show FPS", "bool"),
        ("camera", "show_landmarks", "Show finger landmarks & skeleton", "bool"),
        ("camera", "show_hand_box", "Show recognized hand rectangle & label", "bool"),
        ("camera", "show_classic_points", "Show classic points (centroid, tips, valleys)", "bool"),
        ("camera", "show_classic_outline", "Show classic hand outline & hull lines", "bool"),
        ("@", "test"),                                   # 'Show test window' button
    ]),
    ("Hand detection (classic_detector.py)", False, [
        ("#", "Preprocessing"),
        ("tracking", "blur_kernel", "Blur size (GaussianBlur)", "int", 1, 31, 2),
        ("tracking", "motion_history", "Motion history (MOG2 history)", "int", 1, 5000, 10),
        ("tracking", "motion_var_threshold", "Motion sensitivity (MOG2 varThreshold)", "int", 1, 255, 1),
        ("#", "Mask clean-up"),
        ("tracking", "seed_dilate", "Motion dilate (SEED_DILATE)", "int", 1, 31, 1),
        ("tracking", "skin_close", "Skin close (SKIN_CLOSE)", "int", 1, 31, 1),
        ("tracking", "join_k", "Join gaps (JOIN_K)", "int", 1, 31, 1),
        ("tracking", "outline_sigma", "Outline smoothing (OUTLINE_SIGMA)", "int", 1, 20, 1),
        ("tracking", "min_area", "Smallest hand size, px² (MIN_AREA)", "int", 0, 100000, 50),
    ]),
    ("Skin detection (skinDetect.py)", False, [
        ("skin", "rebuild_interval", "Rebuild every N frames (rebuild_interval)", "int", 1, 1000, 10),
        ("skin", "coverage", "Skin coverage (coverage)", "float", 0.0, 1.0, 0.01, 2),
        ("skin", "cov_min", "Coverage min (cov_min)", "float", 0.0, 1.0, 0.01, 2),
        ("skin", "cov_max", "Coverage max (cov_max)", "float", 0.0, 1.0, 0.01, 2),
        ("skin", "step", "Coverage step (step)", "float", 0.0, 1.0, 0.01, 2),
        ("skin", "frac_lo", "Skin fraction low (frac_lo)", "float", 0.0, 1.0, 0.01, 2),
        ("skin", "frac_hi", "Skin fraction high (frac_hi)", "float", 0.0, 1.0, 0.01, 2),
        ("skin", "pct_lo", "Brightness percentile low (pct_lo)", "int", 0, 100, 1),
        ("skin", "pct_hi", "Brightness percentile high (pct_hi)", "int", 0, 100, 1),
    ]),
    ("Gesture model (MediaPipe)", False, [
        ("model", "enabled", "Enable gesture recognition model", "bool"),
        ("model", "model_path", "Hand landmark model file", "text"),
        ("model", "num_hands", "Maximum hands", "int", 1, 2, 1),
        ("model", "min_detection_confidence", "Detection confidence", "float", 0.0, 1.0, 0.05, 2),
        ("model", "min_hand_presence_confidence", "Hand presence confidence", "float", 0.0, 1.0, 0.05, 2),
        ("model", "min_tracking_confidence", "Tracking confidence", "float", 0.0, 1.0, 0.05, 2),
        ("model", "gesture_stable_frames", "Frames required to confirm gesture", "int", 1, 30, 1),
        ("model", "absent_reset_frames", "Absent frames before gesture reset", "int", 1, 60, 1),
        ("model", "scroll_interval", "Repeated action interval (seconds)", "float", 0.0, 2.0, 0.05, 2),
        ("model", "action_hold_seconds", "General hold time (seconds)", "float", 0.0, 10.0, 0.1, 1),
        ("model", "applications_hold_seconds", "App shortcut hold time (seconds)", "float", 0.0, 10.0, 0.1, 1),
        ("model", "video_player_hold_seconds", "Video shortcut hold time (seconds)", "float", 0.0, 10.0, 0.1, 1),
        ("model", "mode_switch_hold_seconds", "Mode switch hold time (seconds)", "float", 0.0, 15.0, 0.5, 1),
    ]),
    ("Hand activation gate", False, [
        ("model", "gate_enabled", "Enable classic detector as model gate", "bool"),
        ("model", "gate_active_seconds", "Keep model active after hand presence (seconds)", "float", 0.1, 30.0, 0.1, 1),
    ]),
    ("Mouse control", False, [
        ("input", "cursor_margin", "Cursor edge margin", "float", 0.0, 0.4, 0.01, 2),
        ("input", "cursor_smoothing", "Cursor smoothing", "float", 0.05, 1.0, 0.01, 2),
        ("general", "volume_step", "Volume step (%)", "int", 1, 50, 1),
        ("general", "zoom_modifier", "Zoom modifier", "choice", ["ctrl", "alt", "shift"]),
        ("general", "screenshot_dir", "Screenshot directory", "text"),
    ]),
    ("Gesture recognition", False, [
        ("gestures", "static_extended_enabled", "Enable static hand-shape gestures", "bool"),
        ("gestures", "dynamic_enabled", "Enable dynamic gestures", "bool"),
        ("gestures", "pinch_enabled", "Enable pinch gestures", "bool"),
        ("gestures", "two_hand_zoom_enabled", "Enable two-hand zoom", "bool"),
        ("gestures", "drag_enabled", "Enable drag gesture", "bool"),
        ("gestures", "swipe_enabled", "Enable swipe gestures", "bool"),
        ("gestures", "confidence_threshold", "Gesture confidence threshold", "float", 0.0, 1.0, 0.01, 2),
        ("gestures", "finger_extend_ratio", "Finger extension ratio", "float", 0.5, 2.0, 0.01, 2),
        ("gestures", "thumb_extend_ratio", "Thumb extension ratio", "float", 0.5, 2.0, 0.01, 2),
        ("gestures", "ok_pinch_ratio", "OK-sign pinch ratio", "float", 0.1, 0.9, 0.01, 2),
        ("gestures", "thumb_vertical_ratio", "Thumb direction ratio", "float", 0.1, 1.0, 0.01, 2),
        ("gestures", "history_size", "Gesture history frames", "int", 4, 120, 1),
        ("gestures", "history_window_s", "Gesture history window (seconds)", "float", 0.1, 3.0, 0.05, 2),
        ("gestures", "swipe_min_disp", "Minimum swipe distance", "float", 0.1, 5.0, 0.1, 2),
        ("gestures", "swipe_min_velocity", "Minimum swipe velocity", "float", 0.1, 10.0, 0.1, 2),
        ("gestures", "swipe_dominance", "Swipe direction dominance", "float", 1.0, 5.0, 0.1, 2),
        ("gestures", "wave_min_reversals", "Wave direction reversals", "int", 1, 10, 1),
        ("gestures", "wave_min_amp", "Minimum wave amplitude", "float", 0.1, 2.0, 0.05, 2),
        ("gestures", "push_pull_scale_delta", "Push/pull scale change", "float", 0.05, 1.0, 0.01, 2),
        ("gestures", "dynamic_cooldown_s", "Dynamic gesture cooldown (seconds)", "float", 0.0, 3.0, 0.05, 2),
        ("gestures", "pinch_close_ratio", "Pinch close ratio", "float", 0.1, 0.9, 0.01, 2),
        ("gestures", "pinch_open_ratio", "Pinch open ratio", "float", 0.1, 1.0, 0.01, 2),
        ("gestures", "zoom_min_scale", "Minimum zoom scale", "float", 0.1, 1.0, 0.01, 2),
        ("gestures", "zoom_max_scale", "Maximum zoom scale", "float", 1.0, 5.0, 0.1, 2),
        ("gestures", "zoom_smoothing", "Zoom smoothing", "float", 0.05, 1.0, 0.01, 2),
        ("gestures", "zoom_cooldown_s", "Zoom cooldown (seconds)", "float", 0.0, 3.0, 0.05, 2),
        ("gestures", "zoom_step_threshold", "Zoom step threshold", "float", 0.01, 0.5, 0.01, 2),
        ("gestures", "zoom_min_hand_separation", "Minimum hand separation", "float", 0.01, 1.0, 0.01, 2),
        ("gestures", "zoom_confirm_frames", "Zoom confirmation frames", "int", 1, 10, 1),
    ]),
]
LIVE_OPTIONS = {
    ("camera", "show_fps"),
    ("camera", "show_landmarks"),
    ("camera", "show_hand_box"),
    ("camera", "show_classic_points"),
    ("camera", "show_classic_outline"),
}


class DeveloperSettingsDialog(DialogWindow):
    applied = Signal(dict)
    W, H = 1400, 690
    MIN = (940, 500)

    def __init__(self, params):
        super().__init__()
        self._params = params
        self._w = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        panel = QFrame()
        panel.setObjectName("panel")
        outer.addWidget(panel)
        h = QHBoxLayout(panel)
        h.setContentsMargins(14, 14, 24, 20)
        h.setSpacing(14)

        self.view = CameraView(radius=12, scale=1.1)
        self.view.setMinimumWidth(360)
        self.test = TestWindow()
        self.test.hide()
        self.test.closed.connect(self._test_closed)
        h.addWidget(self.view, 1)
        sep = QFrame()
        sep.setObjectName("vline")
        sep.setFixedWidth(1)
        h.addWidget(sep)

        right = QVBoxLayout()
        right.setSpacing(10)
        title = QLabel("Developer settings")
        title.setObjectName("devTitle")
        right.addWidget(title)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        body = QWidget()
        body.setAutoFillBackground(False)
        bv = QVBoxLayout(body)
        bv.setContentsMargins(0, 0, 14, 0)
        bv.setSpacing(8)
        for name, expanded, fields in SECTIONS:
            bv.addWidget(self._section(name, expanded, fields))
        bv.addStretch()
        scroll.setWidget(body)
        right.addWidget(scroll, 1)

        foot = QHBoxLayout()
        foot.setSpacing(14)
        foot.addStretch()
        for text, name, slot in (("Reset", "pill", self._reset), ("Close", "pill", self.close),
                                 ("Apply", "primary", self._apply)):
            b = QPushButton(text)
            b.setObjectName(name)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(slot)
            foot.addWidget(b)
        right.addLayout(foot)
        rw = QWidget()
        rw.setFixedWidth(540)
        rw.setLayout(right)
        right.setContentsMargins(10, 0, 0, 0)
        h.addWidget(rw)
        self._load()

    # ---------------------------------------------------------------- build
    def _section(self, name, expanded, fields):
        sec = CollapsibleSection(name, expanded)
        for f in fields:
            if f[0] == "#":
                sec.add_sub(f[1])
                continue
            if f[0] == "@":
                self.btn_test = QPushButton("Show test window")
                self.btn_test.setObjectName("outlineBtn")
                self.btn_test.setCursor(Qt.PointingHandCursor)
                self.btn_test.clicked.connect(self._toggle_test)
                row = QHBoxLayout()
                row.addStretch()
                row.addWidget(self.btn_test)
                sec.form.addLayout(row)
                continue
            group, key, label, kind = f[:4]
            if kind == "bool":
                w = Toggle()
            elif kind == "choice":
                w = QComboBox()
                w.setObjectName("plainCombo")
                w.addItems(f[4])
                w.setFixedSize(120, 30)
            elif kind == "text":
                w = QLineEdit()
                w.setObjectName("field")
                w.setMinimumWidth(190)
            else:
                w = make_spin(kind, *f[4:])
            self._w[(group, key)] = w
            if (group, key) in LIVE_OPTIONS:
                w.toggled.connect(lambda _=None: self._preview_options())
            sec.add_row(label, w)
        return sec

    # ---------------------------------------------------------------- values
    def _load(self):
        for (g, k), w in self._w.items():
            v = self._params[g][k]
            if isinstance(w, Toggle):
                w.setChecked(bool(v))
            elif isinstance(w, QComboBox):
                w.setCurrentText(str(v))
            elif isinstance(w, NumField):
                w.setValue(float(v))
            elif isinstance(w, QLineEdit):
                w.setText(str(v))
            else:
                w.setValue(v)

    def _collect(self):
        for (g, k), w in self._w.items():
            if isinstance(w, Toggle):
                v = w.isChecked()
            elif isinstance(w, QComboBox):
                v = w.currentText()
            elif isinstance(w, NumField):
                v = w.value()
            elif isinstance(w, QLineEdit):
                v = w.text().strip()
            else:
                v = w.value()
            if (g, k) == ("tracking", "blur_kernel"):
                v = int(v)
                v += 1 - v % 2                  # GaussianBlur needs an odd size
            elif (g, k) == ("camera", "index"):
                v = int(v)
            self._params[g][k] = v

    def _preview_options(self):
        g = lambda a, b: self._w[(a, b)].isChecked()
        self.view.set_options(
            g("camera", "show_fps"),
            g("camera", "show_landmarks"),
            g("camera", "show_hand_box"),
            g("camera", "show_classic_points"),
            g("camera", "show_classic_outline"),
        )

    def open_dialog(self):
        self._load()
        self._preview_options()
        self.show_centered()

    def hideEvent(self, e):
        super().hideEvent(e)
        if self.test.isVisible():          # test window follows the developer dialog
            self.test.close()

    # ---------------------------------------------------------------- test window
    def _toggle_test(self):
        if self.test.isVisible():
            self.test.hide()
            self._test_closed()
        else:
            if not self.test.isVisible() and not getattr(self, "_test_placed", False):
                self._test_placed = True
                self.test.move(self.x() + 40, self.y() + self.height() - self.test.height() - 40)
            self.test.show()
            self.test.raise_()                 # opens above the dialog; later clicks reorder them normally
            self.test.activateWindow()
            self.btn_test.setText("Hide test window")

    def _test_closed(self):
        self.btn_test.setText("Show test window")

    # ---------------------------------------------------------------- apply / reset
    def _apply(self):
        self._collect()
        save_parameters(self._params)
        self.applied.emit(self._params)

    def _reset(self):
        for g in ("camera", "tracking", "skin", "model", "input", "gestures"):
            self._params[g] = copy.deepcopy(DEFAULTS[g])
        for key in ("volume_step", "zoom_modifier", "screenshot_dir"):
            self._params["general"][key] = DEFAULTS["general"][key]
        self._load()
        save_parameters(self._params)       # defaults written to the json straight away
        self.applied.emit(self._params)
