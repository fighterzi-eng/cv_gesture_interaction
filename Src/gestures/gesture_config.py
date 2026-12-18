"""Configuration and structured event types for GRASP 2.1 gestures."""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass
class GestureEvent:
    """Structured gesture event emitted by static, dynamic, or pinch recognizers."""

    name: str
    confidence: float = 1.0
    hand_id: int = 0
    phase: str = "instant"  # "instant", "start", "update", "end"
    value: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


DEFAULT_GESTURE_CONFIG: Dict[str, Any] = {
    "static_extended_enabled": True,
    "dynamic_enabled": True,
    "pinch_enabled": True,
    "two_hand_zoom_enabled": True,
    "drag_enabled": True,
    "swipe_enabled": True,
    "confidence_threshold": 0.65,
    # Static gesture thresholds (palm-normalized)
    "finger_extend_ratio": 1.08,
    "thumb_extend_ratio": 1.08,
    "ok_pinch_ratio": 0.45,
    "thumb_vertical_ratio": 0.35,
    # Temporal history
    "history_size": 24,
    "history_window_s": 0.85,
    # Dynamic gestures
    "swipe_min_disp": 1.4,
    "swipe_min_velocity": 1.8,
    "swipe_dominance": 1.6,
    "wave_min_reversals": 3,
    "wave_min_amp": 0.45,
    "push_pull_scale_delta": 0.32,
    "dynamic_cooldown_s": 0.45,
    # Pinch & Zoom
    "pinch_close_ratio": 0.42,
    "pinch_open_ratio": 0.62,
    "zoom_min_scale": 0.5,
    "zoom_max_scale": 3.0,
    "zoom_smoothing": 0.35,
    "zoom_cooldown_s": 0.35,
    "zoom_step_threshold": 0.05,
    "zoom_min_hand_separation": 0.12,
    "zoom_confirm_frames": 2,
    # Action mappings for new gestures
    "actions": {
        "thumbs_up": "volume_up",
        "thumbs_down": "volume_down",
        "ok_sign": "drag",
        "rock": "none",
        "call_me": "none",
        "swipe_left": "none",
        "swipe_right": "none",
        "swipe_up": "scroll_up",
        "swipe_down": "scroll_down",
        "wave": "none",
        "push": "none",
        "pull": "none",
        "pinch_drag": "drag",
        "pinch_zoom": "zoom",
    },
}


class GestureConfig:
    """Typed accessor over the gesture configuration dictionary."""

    def __init__(self, raw: Dict[str, Any] | None = None):
        self.data = copy.deepcopy(DEFAULT_GESTURE_CONFIG)
        if raw:
            for k, v in raw.items():
                if k == "actions" and isinstance(v, dict):
                    self.data["actions"].update(v)
                elif k in self.data:
                    self.data[k] = v

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def action_for(self, gesture_name: str) -> str:
        return str(self.data.get("actions", {}).get(gesture_name, "none"))
