"""Parameters: defaults + the two small load/save functions (JSON)."""
import copy
import json
import os

from .gestures.gesture_config import DEFAULT_GESTURE_CONFIG

PARAMS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "user_params.json")

GESTURES = [
    "one", "two", "three", "four", "five", "fist",
    "thumbs_up", "thumbs_down", "ok_sign", "pinch", "pinch_zoom", "rock", "call_me",
    "swipe_left", "swipe_right", "swipe_up", "swipe_down",
    "wave", "push", "pull",
]
INITIAL_GESTURES = (
    "one", "two", "three", "four", "five", "fist", "thumbs_up",
)
SWITCH_GESTURES = (
    "one", "two", "three", "four", "five", "fist",
    "thumbs_up", "thumbs_down", "ok_sign", "rock", "call_me",
)
GESTURE_NAMES = {
    "one": "One finger", "two": "Two fingers", "three": "Three fingers",
    "four": "Four fingers", "five": "Five fingers", "fist": "Closed palm",
    "thumbs_up": "Thumbs up", "thumbs_down": "Thumbs down",
    "ok_sign": "OK sign", "rock": "Rock / horns", "call_me": "Call me",
    "pinch": "Pinch", "pinch_zoom": "Pinch-to-zoom",
    "swipe_left": "Swipe left", "swipe_right": "Swipe right",
    "swipe_up": "Swipe up", "swipe_down": "Swipe down",
    "wave": "Wave", "push": "Push", "pull": "Pull",
}

DEFAULTS = {
    "general": {
        "show_confirmation": True,
        "hide_camera": False,
        "lock_windows": False,
        "show_gesture_map": True,
        "auto_video_mode": False,
        "active_mode": "system_actions",
        "mode_switch_gesture": "thumbs_up",
        "screenshot_dir": "screenshots",
        "volume_step": 5,
        "zoom_modifier": "ctrl",
    },
    # Mouse movement (General mode only)
    "input": {
        "cursor_margin": 0.12,
        "cursor_smoothing": 0.35,
    },
    "windows": {"hud_pos": None, "camera_pos": None, "map_pos": None},
    # Applications mode (from katkoot branch): gesture -> open program
    "applications": [
        {"gesture": "two",   "name": "Telegram",       "path": ""},
        {"gesture": "three", "name": "Steam",          "path": ""},
        {"gesture": "four",  "name": "Firefox",        "path": ""},
        {"gesture": "five",  "name": "Chrome",         "path": ""},
        {"gesture": "fist",  "name": "Microsoft Edge", "path": ""},
    ],
    # Video player mode (from katkoot branch): gesture -> key shortcut
    "video_player": [
        {"gesture": "two",   "key": "←",     "action": "Seek back 10s"},
        {"gesture": "three", "key": "↑",     "action": "Volume up"},
        {"gesture": "four",  "key": "↓",     "action": "Volume down"},
        {"gesture": "five",  "key": "Space", "action": "Play / Pause"},
        {"gesture": "fist",  "key": "F",     "action": "Fullscreen"},
    ],
    "system_actions": [
        {"gesture": "one", "action": "move_mouse"},
        {"gesture": "two", "action": "left_click"},
        {"gesture": "three", "action": "right_click"},
        {"gesture": "four", "action": "scroll_up"},
        {"gesture": "five", "action": "take_screenshot"},
        {"gesture": "fist", "action": "none"},
    ],
    "camera": {
        "index": 0,
        "width": 640,
        "height": 480,
        "auto_white_balance": False,
        "auto_exposure": False,
        "show_fps": True,
        "show_landmarks": True,
        "show_hand_box": True,
        "show_classic_points": True,
        "show_classic_outline": True,
    },
    "tracking": {
        "blur_kernel": 5,
        "motion_history": 500,
        "motion_var_threshold": 5,
        "seed_dilate": 3,
        "skin_close": 1,
        "join_k": 5,
        "outline_sigma": 3,
        "min_area": 600,
    },
    "model": {
        "enabled": True,
        "model_path": "models/hand_landmarker.task",
        "num_hands": 2,
        "min_detection_confidence": 0.65,
        "min_hand_presence_confidence": 0.65,
        "min_tracking_confidence": 0.6,
        "gate_enabled": True,
        "gate_active_seconds": 3.0,
        "gesture_stable_frames": 3,
        "action_hold_seconds": 2.0,
        "applications_hold_seconds": 3.0,
        "video_player_hold_seconds": 3.0,
        "mode_switch_hold_seconds": 3.0,
        "scroll_interval": 0.15,
        "absent_reset_frames": 5,
    },
    "skin": {
        "rebuild_interval": 100,
        "coverage": 0.07,
        "cov_min": 0.05,
        "cov_max": 0.40,
        "step": 0.15,
        "frac_lo": 0.20,
        "frac_hi": 0.70,
        "pct_lo": 4,
        "pct_hi": 94,
    },
    "gestures": copy.deepcopy(DEFAULT_GESTURE_CONFIG),
}


# Actions that no longer exist (drag & drop). Old saved files may still contain them.
REMOVED_ACTIONS = {"drag"}


def _merge(base, over):
    """Defaults overlaid with user values (unknown keys ignored, missing keys filled)."""
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if k not in out:
            continue
        if isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _coerce_types(base, data):
    """Coerce scalar values in data to match the types in base."""
    for k, default_val in base.items():
        if k not in data:
            continue
        val = data[k]
        if isinstance(default_val, dict) and isinstance(val, dict):
            _coerce_types(default_val, val)
        elif isinstance(default_val, bool):
            data[k] = bool(val) if not isinstance(val, str) else val.lower() in ("true", "1", "yes")
        elif isinstance(default_val, int):
            try:
                data[k] = int(float(val))
            except (TypeError, ValueError):
                data[k] = default_val
        elif isinstance(default_val, float):
            try:
                data[k] = float(val)
            except (TypeError, ValueError):
                data[k] = default_val


def load_parameters(path=PARAMS_FILE):
    """Return the user's saved parameters, or the defaults if no/invalid file."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            user = json.load(f)
    except (OSError, ValueError):
        user = {}
    if not isinstance(user, dict):
        user = {}
    merged = _merge(DEFAULTS, user)
    _coerce_types(DEFAULTS, merged)
    merged["general"]["auto_video_mode"] = False
    switch_gesture = merged["general"].get("mode_switch_gesture", "thumbs_up")
    if switch_gesture not in SWITCH_GESTURES:
        switch_gesture = "thumbs_up"
    merged["general"]["mode_switch_gesture"] = switch_gesture
    permanent = {switch_gesture}
    for mode in ("system_actions", "applications", "video_player"):
        seen = set()
        items = []
        for item in merged.get(mode, []):
            if not isinstance(item, dict):
                continue
            gesture = item.get("gesture")
            if gesture in GESTURES and gesture not in permanent and gesture not in seen:
                seen.add(gesture)
                item = copy.deepcopy(item)
                if item.get("action") in REMOVED_ACTIONS:      # old mouse mapping -> does nothing now
                    item["action"] = "none"
                items.append(item)
        merged[mode] = items
    if merged["general"].get("active_mode") not in ("system_actions", "video_player", "applications"):
        merged["general"]["active_mode"] = "system_actions"
    acts = merged["gestures"].get("actions", {})
    for name, act in list(acts.items()):
        if act in REMOVED_ACTIONS:
            acts[name] = "none"
    try:
        merged["camera"]["index"] = int(merged["camera"]["index"])
    except (TypeError, ValueError):
        merged["camera"]["index"] = DEFAULTS["camera"]["index"]

    tr = merged["tracking"]
    for key in ("blur_kernel", "seed_dilate", "skin_close", "join_k", "motion_history", "motion_var_threshold"):
        try:
            tr[key] = max(1, int(tr[key]))
        except (TypeError, ValueError):
            tr[key] = DEFAULTS["tracking"][key]
    try:
        tr["min_area"] = max(0.0, float(tr["min_area"]))
    except (TypeError, ValueError):
        tr["min_area"] = DEFAULTS["tracking"]["min_area"]
    return merged


def save_parameters(params, path=PARAMS_FILE):
    """Write the parameters dict to the JSON file."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(params, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)