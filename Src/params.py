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
        "auto_video_mode": True,
        "active_mode": "system_actions",
        "screenshot_dir": "screenshots",
    },
    "windows": {"hud_pos": None, "camera_pos": None, "map_pos": None},
    # Applications mode (from katkoot branch): gesture -> open program
    "applications": [
        {"gesture": "five",  "name": "Chrome",         "path": ""},
        {"gesture": "two",   "name": "Telegram",       "path": ""},
        {"gesture": "one",   "name": "Discord",        "path": ""},
        {"gesture": "fist",  "name": "Microsoft Edge", "path": ""},
        {"gesture": "three", "name": "Steam",          "path": ""},
        {"gesture": "four",  "name": "Firefox",        "path": ""},
    ],
    # Video player mode (from katkoot branch): gesture -> key shortcut
    "video_player": [
        {"gesture": "five",  "key": "Space", "action": "Play / Pause"},
        {"gesture": "one",   "key": "→",     "action": "Seek forward 10s"},
        {"gesture": "two",   "key": "←",     "action": "Seek back 10s"},
        {"gesture": "three", "key": "↑",     "action": "Volume up"},
        {"gesture": "four",  "key": "↓",     "action": "Volume down"},
        {"gesture": "fist",  "key": "F",     "action": "Fullscreen"},
    ],
    "system_actions": [
        {"gesture": "one", "action": "move_mouse"},
        {"gesture": "two", "action": "left_click"},
        {"gesture": "three", "action": "right_click"},
        {"gesture": "four", "action": "scroll_up"},
        {"gesture": "five", "action": "take_screenshot"},
        {"gesture": "fist", "action": "none"},
        {"gesture": "thumbs_up", "action": "volume_up"},
        {"gesture": "thumbs_down", "action": "volume_down"},
        {"gesture": "ok_sign", "action": "drag"},
        {"gesture": "pinch", "action": "zoom"},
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


def load_parameters(path=PARAMS_FILE):
    """Return the user's saved parameters, or the defaults if no/invalid file."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            user = json.load(f)
    except (OSError, ValueError):
        return copy.deepcopy(DEFAULTS)
    if not isinstance(user, dict):
        return copy.deepcopy(DEFAULTS)
    merged = _merge(DEFAULTS, user)
    merged["system_actions"] = [
        item for item in merged.get("system_actions", [])
        if isinstance(item, dict) and item.get("gesture") in GESTURES
    ]
    merged["applications"] = [
        item for item in merged.get("applications", [])
        if isinstance(item, dict) and item.get("gesture") in GESTURES
    ]
    merged["video_player"] = [
        item for item in merged.get("video_player", [])
        if isinstance(item, dict) and item.get("gesture") in GESTURES
    ]
    if merged["general"].get("active_mode") not in ("system_actions", "video_player", "applications"):
        merged["general"]["active_mode"] = "system_actions"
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