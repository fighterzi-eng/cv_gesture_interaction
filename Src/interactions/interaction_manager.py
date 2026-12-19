"""Routes GestureEvents to OS-level actions (zoom, swipe, etc.)."""
from __future__ import annotations

from typing import Optional

from Src.gestures.gesture_config import GestureConfig, GestureEvent
from Src.interactions.swipe import SwipeController


class InteractionManager:
    """Decouples gesture recognition from OS input execution."""

    def __init__(self, dispatcher, config: GestureConfig | dict | None = None, runner=None):
        self.dispatcher = dispatcher
        # runner(fn, *args) executes OS actions; the pipeline passes a background one.
        self._run = runner or (lambda fn, *args: bool(fn(*args)))
        self.config = config if isinstance(config, GestureConfig) else GestureConfig(config)
        self.swipe = SwipeController(self.config)
        self._zoom_anchor: Optional[float] = None
        self._last_pinch_zoom_time = 0.0

    def configure(self, config: GestureConfig | dict | None) -> None:
        self.config = config if isinstance(config, GestureConfig) else GestureConfig(config)
        self.swipe.configure(self.config)
        self.reset()

    def reset(self) -> None:
        self._zoom_anchor = None
        self._last_pinch_zoom_time = 0.0

    def handle_handed_pinch_zoom(
        self, hand, reading, now: float, interval: float = 0.15
    ) -> str:
        """Zoom in on physical left-hand pinch, zoom out on physical right-hand pinch."""
        if hand is None or reading is None or not reading.pinching:
            return ""

        handed = (getattr(hand, "handedness", "") or "").strip().lower()
        # Camera frame is mirrored (cv2.flip(frame, 1)), so MediaPipe's "Right" is the user's left hand.
        if handed == "right":
            ticks, label = 1, "Zoom in (left pinch)"
        elif handed == "left":
            ticks, label = -1, "Zoom out (right pinch)"
        else:
            wrist_x = float(hand.points[0][0])
            ticks, label = (1, "Zoom in (left pinch)") if wrist_x < 0.5 else (-1, "Zoom out (right pinch)")

        if (now - self._last_pinch_zoom_time) >= interval:
            self._run(self.dispatcher.zoom_step, ticks)
            self._last_pinch_zoom_time = now
        return label

    def handle_zoom(self, event: Optional[GestureEvent]) -> str:
        """Translate two-hand pinch_zoom events into Ctrl+scroll zoom steps."""
        if event is None:
            return ""
        if event.phase == "start":
            self._zoom_anchor = event.value
            return f"Zoom active ({event.value:.2f}x)"
        if event.phase == "end":
            self._zoom_anchor = None
            return ""
        if event.phase == "update":
            if self._zoom_anchor is None:
                self._zoom_anchor = event.value
                return ""
            step = float(self.config.get("zoom_step_threshold", 0.08))
            diff = event.value - self._zoom_anchor
            if abs(diff) >= step:
                ticks = 1 if diff > 0 else -1
                self._run(self.dispatcher.zoom_step, ticks)
                self._zoom_anchor = event.value
            return f"Zoom {event.value:.2f}x"
        return ""

    def handle_dynamic(self, event: Optional[GestureEvent]) -> str:
        """Dispatch dynamic gesture events (swipe, wave, circle, push, pull)."""
        if event is None:
            return ""
        action = self.swipe.resolve_action(event) or self.config.action_for(event.name)
        if not action or action == "none":
            return ""
        self._run(self.dispatcher.execute_action, action)
        return action
