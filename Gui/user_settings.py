"""User settings: general actions, application shortcuts, and video shortcuts."""
from __future__ import annotations

import copy
import os
from functools import partial

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from Gui.widgets import (
    DialogWindow,
    GestureCombo,
    KeyCaptureButton,
    Toggle,
    app_pixmap,
)
from Src.params import DEFAULTS, GESTURES, SWITCH_GESTURES, save_parameters


ACTIONS = {
    "move_mouse": "Move mouse",
    "left_click": "Left click",
    "right_click": "Right click",
    "double_click": "Double click",
    "scroll_up": "Scroll up",
    "scroll_down": "Scroll down",
    "take_screenshot": "Take screenshot",
    "press_enter": "Press Enter",
    "press_escape": "Press Escape",
    "press_space": "Press Space",
    "copy": "Copy (Ctrl+C)",
    "paste": "Paste (Ctrl+V)",
    "volume_up": "Volume up",
    "volume_down": "Volume down",
    "drag": "Drag & drop",
    "zoom": "Pinch zoom",
    "none": "No action",
}

COL1, COL2 = 210, 230
MODE_LABELS = {
    "system_actions": "General",
    "applications": "App shortcuts",
    "video_player": "Video player",
}


class UserSettingsDialog(DialogWindow):
    applied = Signal(dict)
    modeChanged = Signal(str)

    W, H = 880, 740
    MIN = (760, 520)

    TOGGLES = [
        ("show_confirmation", "Show gesture confirmation message"),
        ("show_gesture_map", "Show gesture map"),
        ("hide_camera", "Hide camera"),
        ("lock_windows", "Lock windows in place"),
    ]

    def __init__(self, params):
        super().__init__()
        self._params = params
        self._toggles = {}
        self._load_working()
        self._build()
        self._rebuild()

    def _load_working(self):
        self._general = dict(self._params["general"])
        self._actions = copy.deepcopy(
            self._params.get("system_actions", DEFAULTS["system_actions"])
        )
        self._apps = copy.deepcopy(
            self._params.get("applications", DEFAULTS["applications"])
        )
        self._video = copy.deepcopy(
            self._params.get("video_player", DEFAULTS["video_player"])
        )
        self._switch_gesture = self._general.get(
            "mode_switch_gesture", "thumbs_up"
        )
        if self._switch_gesture not in SWITCH_GESTURES:
            self._switch_gesture = "thumbs_up"
        self._move_gesture = self._general.get(
            "move_mouse_gesture", "one"
        )
        if self._move_gesture not in SWITCH_GESTURES or self._move_gesture == self._switch_gesture:
            self._move_gesture = next(
                g for g in SWITCH_GESTURES if g != self._switch_gesture
            )
        self._mode = self._general.get("active_mode", "system_actions")
        if self._mode not in MODE_LABELS:
            self._mode = "system_actions"

    def _items(self):
        return {
            "system_actions": self._actions,
            "applications": self._apps,
            "video_player": self._video,
        }[self._mode]

    def open_dialog(self):
        self._load_working()
        self._sync_toggles()
        self._sync_mode_tabs()
        self._sync_move_gesture()
        self._sync_switch_gesture()
        self._rebuild()
        self.show_centered()

    def _sync_toggles(self):
        for key, toggle in self._toggles.items():
            toggle.setChecked(bool(self._general[key]))

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        panel = QFrame()
        panel.setObjectName("panel")
        outer.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(14)
        title = QLabel("User settings")
        title.setObjectName("title")
        head.addWidget(title)
        head.addSpacing(20)

        self._mode_buttons = {}
        self._mode_group = QButtonGroup(self)
        for mode, label in MODE_LABELS.items():
            button = QPushButton(label)
            button.setObjectName("tab")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            self._mode_group.addButton(button)
            button.clicked.connect(partial(self._set_mode, mode))
            self._mode_buttons[mode] = button
            head.addWidget(button)
        head.addStretch()
        layout.addLayout(head)
        self._sync_mode_tabs()
        layout.addSpacing(8)

        for key, text in self.TOGGLES:
            row = QHBoxLayout()
            row.setContentsMargins(0, 2, 16, 2)
            label = QLabel(text)
            label.setObjectName("settingLabel")
            toggle = Toggle(bool(self._general.get(key, False)))
            toggle.toggled.connect(
                lambda on, setting=key: self._general.__setitem__(setting, on)
            )
            self._toggles[key] = toggle
            row.addWidget(label, 1)
            row.addWidget(toggle)
            layout.addLayout(row)
        move_row = QHBoxLayout()
        move_label = QLabel("Permanent move mouse gesture")
        move_label.setObjectName("settingLabel")
        self._move_combo = GestureCombo(
            self._move_gesture,
            self._permanent_used_gestures,
            choices=SWITCH_GESTURES,
            disabled_provider=lambda: self._mapped_gestures() | {self._switch_gesture},
        )
        self._move_combo.setFixedSize(220, 38)
        self._move_combo.gestureChosen.connect(self._change_move_gesture)
        move_row.addWidget(move_label, 1)
        move_row.addWidget(self._move_combo)
        move_action = QLabel("Move mouse (all modes)")
        move_action.setObjectName("note")
        move_row.addWidget(move_action)
        layout.addLayout(move_row)

        switch_row = QHBoxLayout()
        switch_label = QLabel("Permanent mode switch gesture")
        switch_label.setObjectName("settingLabel")
        self._switch_combo = GestureCombo(
            self._permanent_used_gestures,
            self._switch_gesture,
            choices=SWITCH_GESTURES,
            disabled_provider=lambda: self._mapped_gestures() | {self._move_gesture},        )
        self._switch_combo.setFixedSize(220, 38)
        self._switch_combo.gestureChosen.connect(self._change_switch_gesture)
        switch_row.addWidget(switch_label, 1)
        switch_row.addWidget(self._switch_combo)
        switch_action = QLabel("Hold 3s: General → Apps → Video")
        switch_action.setObjectName("note")
        switch_row.addWidget(switch_action)
        layout.addLayout(switch_row)

        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet("background:#2e2e36;")
        layout.addWidget(divider)

        self._note = QLabel()
        self._note.setObjectName("note")
        layout.addWidget(self._note)
        lock_note = QLabel(
            "Lock off: drag the menu, camera preview, or gesture map to move them."
        )
        lock_note.setObjectName("note")
        layout.addWidget(lock_note)
        layout.addSpacing(4)

        self._headers = QHBoxLayout()
        self._headers.setContentsMargins(14, 4, 12, 0)
        self._headers.setSpacing(0)
        self._h1, self._h2, self._h3 = QLabel(), QLabel(), QLabel()
        for label in (self._h1, self._h2, self._h3):
            label.setObjectName("colHead")
        self._h1.setFixedWidth(COL1)
        self._h2.setFixedWidth(COL2)
        self._headers.addWidget(self._h1)
        self._headers.addWidget(self._h2)
        self._headers.addWidget(self._h3, 1)
        layout.addLayout(self._headers)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.viewport().setAutoFillBackground(False)
        self.rows = QWidget()
        self.rows.setAutoFillBackground(False)
        self.rv = QVBoxLayout(self.rows)
        self.rv.setContentsMargins(0, 0, 6, 0)
        self.rv.setSpacing(8)
        self.scroll.setWidget(self.rows)
        layout.addWidget(self.scroll, 1)

        footer = QHBoxLayout()
        footer.setSpacing(14)
        message = QLabel("Changes take effect after Apply")
        message.setObjectName("note")
        footer.addWidget(message)
        footer.addStretch()
        for text, object_name, slot in (
            ("Reset", "pill", self._reset),
            ("Close", "pill", self.close),
            ("Apply", "primary", self._apply),
        ):
            button = QPushButton(text)
            button.setObjectName(object_name)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(slot)
            footer.addWidget(button)
        layout.addLayout(footer)

    def _sync_mode_tabs(self):
        for mode, button in self._mode_buttons.items():
            button.setChecked(mode == self._mode)

    def _sync_move_gesture(self):
        if hasattr(self, "_move_combo"):
            self._move_combo.setCurrentIndex(
                SWITCH_GESTURES.index(self._move_gesture)
            )

    def _sync_switch_gesture(self):
        if hasattr(self, "_switch_combo"):
            self._switch_combo.setCurrentIndex(
                SWITCH_GESTURES.index(self._switch_gesture)
            )

    def _mapped_gestures(self):
        return {
            item["gesture"]
            for items in (self._actions, self._apps, self._video)
            for item in items
        }

    def _permanent_used_gestures(self):
        return self._mapped_gestures() | {self._switch_gesture, self._move_gesture}

    def _change_move_gesture(self, gesture):
        if (
            gesture not in SWITCH_GESTURES
            or gesture == self._move_gesture
            or gesture == self._switch_gesture
            or gesture in self._mapped_gestures()
        ):
            self._sync_move_gesture()
            return

        self._move_gesture = gesture
        self._general["move_mouse_gesture"] = gesture
        self._sync_move_gesture()
        self._rebuild()

    def _change_switch_gesture(self, gesture):
        if (
            gesture not in SWITCH_GESTURES
            or gesture == self._switch_gesture
            or gesture == self._move_gesture
            or gesture in self._mapped_gestures()
        ):
            self._sync_switch_gesture()
            return

        self._switch_gesture = gesture
        self._general["mode_switch_gesture"] = gesture
        self._sync_switch_gesture()
        self._rebuild()

    def set_active_mode(self, mode):
        if mode not in MODE_LABELS:
            return
        self._mode = mode
        self._general["active_mode"] = mode
        self._sync_mode_tabs()
        if self.isVisible():
            self._rebuild()

    def _set_mode(self, mode):
        self._mode = mode
        self._sync_mode_tabs()
        self._rebuild()
        self.modeChanged.emit(mode)

    def _update_headers(self):
        if self._mode == "system_actions":
            self._note.setText(
                "General mode: control the mouse and use system shortcuts."
            )
            self._h1.setText("GESTURE")
            self._h2.setText("SYSTEM FUNCTION")
            self._h3.setText("")
        elif self._mode == "applications":
            self._note.setText(
                "App shortcuts launch the selected application while you are on the desktop."
            )
            self._h1.setText("GESTURE")
            self._h2.setText("APPLICATION")
            self._h3.setText("NAME")
        else:
            self._note.setText(
                "Video player mode sends the selected key to the active application."
            )
            self._h1.setText("GESTURE")
            self._h2.setText("KEY SHORTCUT")
            self._h3.setText("ACTION")

    @staticmethod
    def _cell(widget, width):
        cell = QWidget()
        cell.setFixedWidth(width)
        row = QHBoxLayout(cell)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(widget, 0, Qt.AlignLeft | Qt.AlignVCenter)
        return cell

    def _rebuild(self):
        self._update_headers()
        while self.rv.count():
            item = self.rv.takeAt(0).widget()
            if item:
                item.deleteLater()

        items = self._items()
        for index in range(len(items)):
            self.rv.addWidget(self._make_row(index))

        used = {item["gesture"] for item in items}
        if len(used) < len(GESTURES):
            self.rv.addWidget(self._make_row(None))
        self.rv.addStretch()

    def _make_row(self, index):
        items = self._items()
        item = items[index] if index is not None else None
        row = QFrame()
        row.setObjectName("row")
        row.setFixedHeight(52)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(14, 0, 10, 0)
        layout.setSpacing(0)

        gesture = GestureCombo(
            item["gesture"] if item else None,
            lambda: (
                {entry["gesture"] for entry in self._items()}
                | {self._switch_gesture, self._move_gesture}
            ),
            disabled_provider=lambda: {self._switch_gesture, self._move_gesture},
        )
        gesture.setProperty("slot", "filled" if item else "empty")
        gesture.setFixedSize(186, 38)
        gesture.gestureChosen.connect(partial(self._on_gesture, index))
        layout.addWidget(self._cell(gesture, COL1))

        if self._mode == "system_actions":
            action = self._action_combo(item, index)
            layout.addWidget(self._cell(action, COL2))
            layout.addWidget(QWidget(), 1)
        elif self._mode == "applications":
            app_button = QPushButton()
            app_button.setObjectName("appBtn")
            app_button.setCursor(Qt.PointingHandCursor)
            app_button.setFixedWidth(186)
            app_button.setProperty("empty", "false" if item else "true")
            if item:
                app_button.setIcon(
                    QIcon(app_pixmap(item.get("name", ""), item.get("path", ""), 30))
                )
                app_button.setIconSize(QSize(30, 30))
                app_button.setToolTip(item.get("path") or "Click to choose the program")
            else:
                app_button.setText("Choose app")
                app_button.setEnabled(False)
            app_button.clicked.connect(partial(self._choose_app, index))
            layout.addWidget(self._cell(app_button, COL2))

            name = QLineEdit(item.get("name", "") if item else "")
            name.setObjectName("cell")
            name.setPlaceholderText("Application name")
            name.setEnabled(item is not None)
            if item is not None:
                name.textEdited.connect(
                    lambda text, i=index: self._apps[i].__setitem__("name", text)
                )
            layout.addWidget(name, 1)
        else:
            if item:
                key = KeyCaptureButton(item.get("key", ""))
                key.changed.connect(
                    lambda text, i=index: self._video[i].__setitem__("key", text)
                )
            else:
                key = QPushButton("Set key")
                key.setObjectName("keyBadge")
                key.setEnabled(False)
            layout.addWidget(self._cell(key, COL2))

            action = QLineEdit(item.get("action", "") if item else "")
            action.setObjectName("cell")
            action.setPlaceholderText("Action description")
            action.setEnabled(item is not None)
            if item is not None:
                action.textEdited.connect(
                    lambda text, i=index: self._video[i].__setitem__("action", text)
                )
            layout.addWidget(action, 1)

        if item:
            remove = QToolButton()
            remove.setObjectName("removeBtn")
            remove.setText("✕")
            remove.setToolTip("Remove mapping")
            remove.setCursor(Qt.PointingHandCursor)
            remove.clicked.connect(partial(self._remove, index))
            layout.addWidget(remove)
        return row

    def _action_combo(self, item, index):
        combo = QComboBox()
        combo.setObjectName("cell")
        for key, label in ACTIONS.items():
            combo.addItem(label, key)
        if item:
            pos = combo.findData(item.get("action", "none"))
            combo.setCurrentIndex(max(0, pos))
            combo.currentIndexChanged.connect(
                lambda _, i=index, widget=combo: self._actions[i].__setitem__(
                    "action", widget.currentData()
                )
            )
        else:
            combo.setEnabled(False)
        return combo

    def _on_gesture(self, index, gesture):
        if gesture in (self._switch_gesture, self._move_gesture):
            QTimer.singleShot(0, self._rebuild)
            return

        items = self._items()
        if index is None:
            if self._mode == "system_actions":
                items.append({"gesture": gesture, "action": "none"})
            elif self._mode == "applications":
                items.append({"gesture": gesture, "name": "", "path": ""})
            else:
                items.append({"gesture": gesture, "key": "", "action": ""})
        else:
            old = items[index]["gesture"]
            other = next(
                (
                    entry for entry in items
                    if entry["gesture"] == gesture and entry is not items[index]
                ),
                None,
            )
            if other:
                other["gesture"] = old
            items[index]["gesture"] = gesture
        QTimer.singleShot(0, self._rebuild)

    def _remove(self, index):
        del self._items()[index]
        QTimer.singleShot(0, self._rebuild)

    def _choose_app(self, index):
        if index is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose application",
            "",
            "Applications (*.exe *.lnk *.app *.desktop *.sh);;All files (*)",
        )
        if path:
            item = self._apps[index]
            item["path"] = path
            if not item["name"]:
                item["name"] = os.path.splitext(os.path.basename(path))[0]
            app_pixmap.cache_clear()
            QTimer.singleShot(0, self._rebuild)

    def _commit(self):
        self._general["active_mode"] = self._mode
        self._general["auto_video_mode"] = False
        self._general["move_mouse_gesture"] = self._move_gesture
        self._general["mode_switch_gesture"] = self._switch_gesture
        self._params["general"].update(self._general)
        self._params["system_actions"] = copy.deepcopy(self._actions)
        self._params["applications"] = copy.deepcopy(self._apps)
        self._params["video_player"] = copy.deepcopy(self._video)
        save_parameters(self._params)
        self.applied.emit(self._params)

    def _apply(self):
        self._commit()

    def _reset(self):
        defaults = copy.deepcopy(DEFAULTS)
        self._general = defaults["general"]       
        self._move_gesture = defaults["general"]["move_mouse_gesture"]
        self._switch_gesture = defaults["general"]["mode_switch_gesture"]
        self._actions = defaults["system_actions"]
        self._apps = defaults["applications"]
        self._video = defaults["video_player"]
        self._mode = "system_actions"
        self._sync_toggles()
        self._sync_mode_tabs()
        self._sync_move_gesture()
        self._sync_switch_gesture()
        self._rebuild()
        self.modeChanged.emit(self._mode)
