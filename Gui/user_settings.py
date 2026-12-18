"""User settings: persistent gesture-to-system-action mappings."""

from __future__ import annotations

import copy
from functools import partial

from PySide6.QtCore import Qt, Signal, QTimer

from PySide6.QtWidgets import (
    QComboBox,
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

from Src.params import DEFAULTS, GESTURES, save_parameters
from Gui.widgets import DialogWindow, GestureCombo, Toggle


ACTIONS = {
    "move_mouse": "Move mouse (index finger)",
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
    "none": "No action",
}


class UserSettingsDialog(DialogWindow):

    applied = Signal(dict)
    modeChanged = Signal(str)

    W, H = 760, 700
    MIN = (650, 500)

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
        self._mode = "system_actions"

        self._load_working()
        self._build()
        self._rebuild()

    def _load_working(self):
        self._general = dict(self._params["general"])

        self._actions = copy.deepcopy(
            self._params.get(
                "system_actions",
                DEFAULTS["system_actions"],
            )
        )
        self._apps = copy.deepcopy(
            self._params.get(
                "applications",
                DEFAULTS["applications"],
            )
        )

    def open_dialog(self):
        self._load_working()

        for key, toggle in self._toggles.items():
            toggle.setChecked(self._general[key])

        self._rebuild()
        self.show_centered()

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        panel = QFrame()
        panel.setObjectName("panel")
        outer.addWidget(panel)

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(10)

        title = QLabel("User settings — System actions")
        title.setObjectName("title")
        layout.addWidget(title)

        for key, label in self.TOGGLES:
            row = QHBoxLayout()

            text = QLabel(label)
            text.setObjectName("settingLabel")

            toggle = Toggle(self._general[key])

            toggle.toggled.connect(
                lambda on, k=key: self._general.__setitem__(k, on)
            )

            self._toggles[key] = toggle

            row.addWidget(text, 1)
            row.addWidget(toggle)

            layout.addLayout(row)

        mode_row = QHBoxLayout()
        mode_lbl = QLabel("Gesture set")
        mode_lbl.setObjectName("settingLabel")
        self._mode_combo = QComboBox()
        self._mode_combo.setObjectName("cell")
        self._mode_combo.addItem("System actions", "system_actions")
        self._mode_combo.addItem("Launch apps (desktop only)", "applications")
        self._mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        mode_row.addWidget(mode_lbl, 1)
        mode_row.addWidget(self._mode_combo, 1)
        layout.addLayout(mode_row)

        self._note = QLabel(
            "Assign a system function to each gesture. "
            "Mouse movement follows the index-finger tip "
            "while its gesture is active."
        )

        self._note.setObjectName("note")
        self._note.setWordWrap(True)

        layout.addWidget(self._note)

        self._heads = QHBoxLayout()
        layout.addLayout(self._heads)
        self._update_heads()

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)

        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff
        )

        self.rows = QWidget()

        self.rv = QVBoxLayout(self.rows)
        self.rv.setContentsMargins(0, 0, 6, 0)
        self.rv.setSpacing(8)

        self.scroll.setWidget(self.rows)

        layout.addWidget(self.scroll, 1)

        foot = QHBoxLayout()

        msg = QLabel("Changes take effect after Apply")
        msg.setObjectName("note")

        foot.addWidget(msg)
        foot.addStretch()

        for label, slot in (
            ("Reset", self._reset),
            ("Close", self.close),
            ("Apply", self._apply),
        ):
            button = QPushButton(label)

            button.setObjectName(
                "primary" if label == "Apply" else "pill"
            )

            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(slot)

            foot.addWidget(button)

        layout.addLayout(foot)

    def _on_mode_changed(self):
        self._mode = self._mode_combo.currentData()
        if self._mode == "applications":
            self._note.setText(
                "Assign an application to launch for each gesture. "
                "App shortcuts only trigger while you are on the desktop."
            )
        else:
            self._note.setText(
                "Assign a system function to each gesture. "
                "Mouse movement follows the index-finger tip "
                "while its gesture is active."
            )
        self._update_heads()
        self.modeChanged.emit(self._mode)
        self._rebuild()

    def _update_heads(self):
        while self._heads.count():
            item = self._heads.takeAt(0).widget()
            if item:
                item.deleteLater()

        cols = (
            (("GESTURE", 210), ("APPLICATION", 1), ("PATH (OPTIONAL)", 1))
            if self._mode == "applications"
            else (("GESTURE", 210), ("SYSTEM FUNCTION", 1))
        )
        for label, width in cols:
            item = QLabel(label)
            item.setObjectName("colHead")
            if width != 1:
                item.setFixedWidth(width)
            self._heads.addWidget(item, 0 if width != 1 else 1)

    def _current_list(self):
        return self._apps if self._mode == "applications" else self._actions

    def _rebuild(self):
        while self.rv.count():
            item = self.rv.takeAt(0).widget()

            if item:
                item.deleteLater()

        items = self._current_list()
        for i in range(len(items)):
            self.rv.addWidget(self._make_row(i))

        used = {item["gesture"] for item in items}

        if len(used) < len(GESTURES):
            self.rv.addWidget(self._make_row(None))

        self.rv.addStretch()

    def _make_row(self, index):
        items = self._current_list()
        item = items[index] if index is not None else None

        row = QFrame()
        row.setObjectName("row")
        row.setFixedHeight(54)

        h = QHBoxLayout(row)
        h.setContentsMargins(14, 0, 10, 0)
        h.setSpacing(12)

        gesture = GestureCombo(
            item["gesture"] if item else None,
            lambda: {x["gesture"] for x in self._current_list()},
        )

        gesture.setFixedSize(196, 38)

        gesture.gestureChosen.connect(
            partial(self._on_gesture, index)
        )

        h.addWidget(gesture)

        if self._mode == "applications":
            name_edit = QLineEdit(item.get("name", "") if item else "")
            name_edit.setObjectName("cell")
            name_edit.setPlaceholderText("App name (e.g. Chrome)")
            name_edit.setEnabled(item is not None)
            if item is not None:
                name_edit.textChanged.connect(
                    lambda text, i=index: self._apps[i].__setitem__("name", text)
                )
            h.addWidget(name_edit, 1)

            path_edit = QLineEdit(item.get("path", "") if item else "")
            path_edit.setObjectName("cell")
            path_edit.setPlaceholderText("Optional path")
            path_edit.setEnabled(item is not None)
            if item is not None:
                path_edit.textChanged.connect(
                    lambda text, i=index: self._apps[i].__setitem__("path", text)
                )
            h.addWidget(path_edit, 1)
        else:
            action = QComboBox()
            action.setObjectName("cell")

            for key, label in ACTIONS.items():
                action.addItem(label, key)

            if item:
                pos = action.findData(
                    item.get("action", "none")
                )

                action.setCurrentIndex(max(0, pos))

                action.currentIndexChanged.connect(
                    lambda _, i=index, combo=action:
                    self._actions[i].__setitem__(
                        "action",
                        combo.currentData(),
                    )
                )

            else:
                action.setEnabled(False)

            h.addWidget(action, 1)

        if item:
            remove = QToolButton()

            remove.setObjectName("removeBtn")
            remove.setText("✕")
            remove.setToolTip("Remove mapping")

            remove.clicked.connect(
                partial(self._remove, index)
            )

            h.addWidget(remove)

        return row

    def _on_gesture(self, index, gesture):
        items = self._current_list()
        if index is None:
            if self._mode == "applications":
                items.append({
                    "gesture": gesture,
                    "name": "",
                    "path": "",
                })
            else:
                items.append({
                    "gesture": gesture,
                    "action": "none",
                })

        else:
            old = items[index]["gesture"]

            other = next(
                (
                    x for x in items
                    if x["gesture"] == gesture
                    and x is not items[index]
                ),
                None,
            )

            if other:
                other["gesture"] = old

            items[index]["gesture"] = gesture

        QTimer.singleShot(0, self._rebuild)

    def _remove(self, index):
        del self._current_list()[index]

        QTimer.singleShot(0, self._rebuild)

    def _commit(self):
        self._params["general"].update(self._general)

        self._params["system_actions"] = copy.deepcopy(
            self._actions
        )
        self._params["applications"] = copy.deepcopy(
            self._apps
        )

        save_parameters(self._params)

        self.applied.emit(self._params)

    def _apply(self):
        self._commit()

    def _reset(self):
        defaults = copy.deepcopy(DEFAULTS)

        self._general = defaults["general"]
        self._actions = defaults["system_actions"]
        self._apps = defaults["applications"]

        for key, toggle in self._toggles.items():
            toggle.setChecked(self._general[key])

        self._rebuild()