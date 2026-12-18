"""Orchestrates classic detection, gating, landmark inference and action dispatch."""
from __future__ import annotations
import traceback
import time
from dataclasses import dataclass
from typing import Optional

import numpy as np

from .action_dispatcher import ActionDispatcher
from .gestures.dynamic_gestures import DynamicGestureRecognizer
from .gestures.gesture_config import GestureConfig
from .gestures.gesture_history import GestureHistory
from .gesture_classifier import GestureClassifier
from .hand_gate import ClassicHandDetector, HandGate, HandObservation
from .hand_landmark import MediaPipeHandTracker
from .interactions.interaction_manager import InteractionManager
from .interactions.pinch import PinchDetector
from .interactions.zoom import TwoHandZoomController, ZoomState
from .mode_detector import VideoModeDetector


@dataclass
class PipelineResult:
    observation: Optional[HandObservation]
    gate_active: bool
    hand: object = None
    gesture: Optional[str] = None
    action_text: str = ""
    error: str = ""
    pending_gesture: Optional[str] = None
    confirm_progress: float = 0.0
    confirm_remaining: float = 0.0
    confirm_total: float = 0.0
    active_mode: str = "system_actions"
    mode_switched: bool = False
    video_suggestion: bool = False


class GesturePipeline:
    """No Qt dependencies; receives BGR frames and returns plain result data."""

    def __init__(self, params: dict):
        self.params = params
        self.detector = ClassicHandDetector(params)
        model = params["model"]
        self.gate = HandGate(model["gate_enabled"], model["gate_active_seconds"])
        self.tracker = None
        g_cfg = GestureConfig(params.get("gestures"))
        self.classifier = GestureClassifier(g_cfg.data)
        self.dispatcher = ActionDispatcher(params)
        self.history = GestureHistory(
            max_frames=int(g_cfg.get("history_size", 24)),
            window_seconds=float(g_cfg.get("history_window_s", 0.85)),
        )
        self.dynamic = DynamicGestureRecognizer(g_cfg)
        self.pinch = PinchDetector(g_cfg)
        self.zoom = TwoHandZoomController(g_cfg)
        self.interactions = InteractionManager(self.dispatcher, g_cfg)
        self.mode_detector = VideoModeDetector(poll_interval=1.0)
        self._active_mode = self.params.get("general", {}).get("active_mode", "system_actions")
        self._video_title_active = False
        self._last_gesture = None
        self._stable_count = 0
        self._gesture_since = 0.0
        self._absent_frames = 0
        self._last_dispatched = None
        self._last_scroll_time = 0.0
        self._last_gate_check = 0.0
        self._last_observation: Optional[HandObservation] = None
        self._was_gate_active = False

    def reconfigure(self, params: dict) -> None:
        self.params = params
        self.detector.reconfigure(params)
        model = params["model"]
        self.gate.configure(model["gate_enabled"], model["gate_active_seconds"])
        self.dispatcher.update(params)
        g_cfg = GestureConfig(params.get("gestures"))
        self.classifier.configure(g_cfg.data)
        self.history.configure(
            max_frames=int(g_cfg.get("history_size", 24)),
            window_seconds=float(g_cfg.get("history_window_s", 0.85)),
        )
        self.dynamic.configure(g_cfg)
        self.dynamic.reset()
        self.pinch.configure(g_cfg)
        self.pinch.reset()
        self.zoom.configure(g_cfg)
        self.zoom.reset()
        self.interactions.configure(g_cfg)
        self.mode_detector.reset()
        self._video_title_active = False
        self._active_mode = self.params.get("general", {}).get("active_mode", "system_actions")
        if self.tracker:
            self.tracker.close()
            self.tracker = None
        self._reset_stability()
        self.dispatcher.reset_cursor()
        self._last_gate_check = 0.0
        self._last_observation = None
        self._was_gate_active = False

    def _ensure_tracker(self):
        if self.tracker is None:
            from .hand_landmark import MediaPipeHandTracker
            model = self.params["model"]
            from pathlib import Path
            model_path = Path(model["model_path"]).expanduser()
            if not model_path.is_absolute():
                model_path = Path(__file__).resolve().parent.parent / model_path
            self.tracker = MediaPipeHandTracker(
                model_path=str(model_path),
                params=model,
            )
            self.tracker.prepare()

    def process(
        self, frame, now: Optional[float] = None, need_visuals: bool = False
    ) -> PipelineResult:
        if (frame is None or not isinstance(frame, np.ndarray)
                or frame.ndim != 3 or frame.shape[2] != 3 or frame.size == 0):
            self._reset_stability()
            self.dispatcher.reset_cursor()
            return PipelineResult(
                observation=None,
                gate_active=False,
                error="Invalid input frame: expected non-empty HxWx3 BGR ndarray.",
            )

        now = time.monotonic() if now is None else now
        general = self.params.get("general", {})
        base_mode = general.get("active_mode", "system_actions")
        if base_mode not in ("system_actions", "video_player", "applications"):
            base_mode = "system_actions"
        active_mode = base_mode
        if active_mode != self._active_mode:
            self._active_mode = active_mode
            self._reset_stability()
            self.dispatcher.reset_cursor()

        try:
            video_active = self.mode_detector.is_video_active(now=now)
            video_suggestion = (
                video_active
                and not self._video_title_active
                and active_mode != "video_player"
            )
            self._video_title_active = video_active

            if self.params["model"]["gate_enabled"]:
                interval = 0.15 if self._was_gate_active else 0.08
                if need_visuals or self._last_observation is None or (now - self._last_gate_check) >= interval:
                    observation = self.detector.observe(frame, compute_visuals=need_visuals)
                    self._last_gate_check = now
                    self._last_observation = observation
                    active = self.gate.update(observation.present, now=now)
                else:
                    observation = self._last_observation
                    active = self.gate.update(False, now=now)
                self._was_gate_active = active
            else:
                observation = None
                active = True
                self._was_gate_active = True

            result = PipelineResult(
                observation=observation,
                gate_active=active,
                active_mode=active_mode,
                video_suggestion=video_suggestion,
            )
            if not self.params["model"].get("enabled", True) or not active:
                self._reset_stability()
                self.dispatcher.reset_cursor()
                self.history.clear()
                self.pinch.reset()
                self.zoom.reset()
                self.interactions.reset()
                return result

            self._ensure_tracker()
            hands = self.tracker.process_all(frame, timestamp_ms=int(now * 1000))
            hand = hands[0] if hands else None
            result.hand = hand

            gesture = self.classifier.classify(hand)
            if self._handle_mode_switch(gesture, now, result):
                return result
            if self._handle_move_mouse(hand, gesture, frame.shape, now, result):
                return result

            for idx, h in enumerate(hands[:2]):
                self.history.push(h, now, hand_id=idx)

            p0 = self.pinch.update(hands[0] if len(hands) > 0 else None, hand_id=0)
            p1 = self.pinch.update(hands[1] if len(hands) > 1 else None, hand_id=1)
            zoom_event = self.zoom.update(p0, p1, now) if len(hands) >= 2 else self.zoom.update(None, None, now)
            two_hand_zoom_active = (
                len(hands) >= 2
                and (zoom_event is not None or self.zoom.state in (ZoomState.ZOOM_ACTIVE, ZoomState.ZOOMING))
            )
            if zoom_event is not None:
                zoom_text = self.interactions.handle_zoom(zoom_event)
                result.gesture = "pinch_zoom"
                if zoom_text:
                    result.action_text = zoom_text
            if two_hand_zoom_active:
                self.interactions.handle_drag(False, None)
                self.history.clear()
                self._reset_stability()
                return result

            if gesture == "ok_sign" and hand is not None:
                pts = hand.points
                ok_center = (
                    float((pts[4][0] + pts[8][0]) * 0.5),
                    float((pts[4][1] + pts[8][1]) * 0.5),
                )
                drag_text = self.interactions.handle_drag(True, ok_center)
                result.gesture = "ok_sign"
                result.action_text = drag_text or "Drag"
                self.history.clear()
                self._reset_stability()
                return result

            self.interactions.handle_drag(False, None)

            pinch_hand = None
            pinch_reading = None
            if p0 is not None and p0.pinching and len(hands) > 0:
                pinch_hand, pinch_reading = hands[0], p0
            elif p1 is not None and p1.pinching and len(hands) > 1:
                pinch_hand, pinch_reading = hands[1], p1

            if pinch_hand is not None and pinch_reading is not None:
                scroll_interval = max(0.0, float(self.params["model"].get("scroll_interval", 0.15)))
                zoom_text = self.interactions.handle_handed_pinch_zoom(
                    pinch_hand, pinch_reading, now, interval=scroll_interval
                )
                result.gesture = "pinch"
                result.action_text = zoom_text
                self.history.clear()
                self._reset_stability()
                return result

            dyn_event = self.dynamic.recognize(self.history, now, hand_id=0) if hand is not None else None
            if dyn_event is not None:
                dyn_action = self.interactions.handle_dynamic(dyn_event)
                result.gesture = dyn_event.name
                if dyn_action:
                    result.action_text = dyn_action

            model_cfg = self.params["model"]
            required = max(1, int(model_cfg.get("gesture_stable_frames", 3)))
            absent_reset = max(required, int(model_cfg.get("absent_reset_frames", 5)))
            hold_key = {
                "applications": "applications_hold_seconds",
                "video_player": "video_player_hold_seconds",
            }.get(active_mode, "action_hold_seconds")
            hold_seconds = max(0.0, float(model_cfg.get(hold_key, 2.0)))
            scroll_interval = max(0.0, float(model_cfg.get("scroll_interval", 0.15)))

            if gesture is None:
                self._absent_frames += 1
                if self._absent_frames >= absent_reset:
                    self._reset_stability()
                    self.dispatcher.reset_cursor()
                return result

            self._absent_frames = 0
            if gesture == self._last_gesture:
                self._stable_count += 1
            else:
                self._last_gesture = gesture
                self._stable_count = 1
                self._gesture_since = now

            result.gesture = gesture

            if self._stable_count >= required:
                if self._last_dispatched is not None and self._last_dispatched != gesture:
                    self._last_dispatched = None
                effective_mode = active_mode
                result.action_text = self.dispatcher.describe_mode(gesture, effective_mode)
                mapping = self.dispatcher.mapping_for_mode(gesture, effective_mode) or {}
                action = mapping.get("action")

                if effective_mode == "applications" and not self.mode_detector.is_desktop_active(now=now):
                    self.dispatcher.reset_cursor()
                    result.action_text = "Desktop only"
                elif effective_mode in ("system_actions", "video_player") and action == "move_mouse":                    self.dispatcher.move_cursor(
                        hand,
                        (frame.shape[1], frame.shape[0]),
                    )
                else:
                    self.dispatcher.reset_cursor()
                    is_repeat = (
                        (effective_mode == "system_actions" and action in ("scroll_up", "scroll_down", "volume_up", "volume_down"))
                        or (effective_mode == "video_player" and mapping.get("key") in ("↑", "↓", "up", "down"))
                    )
                    if is_repeat:
                        elapsed = now - self._gesture_since
                        if elapsed < hold_seconds:
                            result.pending_gesture = gesture
                            result.confirm_progress = min(1.0, elapsed / max(hold_seconds, 1e-6))
                            result.confirm_remaining = max(0.0, hold_seconds - elapsed)
                            result.confirm_total = hold_seconds
                        elif (now - self._last_scroll_time) >= scroll_interval:
                            if self.dispatcher.dispatch_mode(gesture, effective_mode):
                                self._last_scroll_time = now
                    elif mapping and action != "none" and self._last_dispatched != gesture:
                        elapsed = now - self._gesture_since
                        if elapsed < hold_seconds:
                            result.pending_gesture = gesture
                            result.confirm_progress = min(1.0, elapsed / max(hold_seconds, 1e-6))
                            result.confirm_remaining = max(0.0, hold_seconds - elapsed)
                            result.confirm_total = hold_seconds
                        else:
                            if self.dispatcher.dispatch_mode(gesture, effective_mode):
                                self._gesture_since = now
                                self._last_dispatched = None

        except Exception as exc:
            traceback.print_exc()
            return PipelineResult(observation=None,gate_active=False, error=f"{type(exc).__name__}: {exc}" )

        return result

    def _handle_mode_switch(self, gesture, now: float, result: PipelineResult) -> bool:
        switch_gesture = self.params["general"].get("mode_switch_gesture", "thumbs_up")
        if gesture != switch_gesture:
            return False

        required = max(1, int(self.params["model"].get("gesture_stable_frames", 3)))
        self._absent_frames = 0
        if gesture == self._last_gesture:
            self._stable_count += 1
        else:
            self._last_gesture = gesture
            self._stable_count = 1
            self._gesture_since = now
        result.gesture = gesture

        if self._stable_count < required or self._last_dispatched == gesture:
            return True

        modes = ("system_actions", "applications", "video_player")
        current = result.active_mode
        next_mode = modes[(modes.index(current) + 1) % len(modes)]
        labels = {
            "system_actions": "General",
            "applications": "App shortcuts",
            "video_player": "Video player",
        }
        switch_hold = max(0.0, float(self.params["model"].get("mode_switch_hold_seconds", 3.0)))
        elapsed = now - self._gesture_since
        if elapsed < switch_hold:
            result.action_text = f"Switch to {labels[next_mode]}"
            result.pending_gesture = gesture
            result.confirm_progress = min(1.0, elapsed / max(switch_hold, 1e-6))
            result.confirm_remaining = max(0.0, switch_hold - elapsed)
            result.confirm_total = switch_hold
            return True

        self.params["general"]["active_mode"] = next_mode
        self._active_mode = next_mode
        self.dispatcher.reset_cursor()
        self.interactions.reset()
        self.pinch.reset()
        self.zoom.reset()
        self.history.clear()
        self._gesture_since = now
        self._last_dispatched = None
        result.active_mode = next_mode
        result.mode_switched = True
        result.action_text = f"Switched to {labels[next_mode]}"
        return True
    def _handle_move_mouse(self, hand, gesture, frame_shape, now: float, result: PipelineResult) -> bool:
        move_gesture = self.params["general"].get("move_mouse_gesture", "one")
        if not move_gesture or gesture != move_gesture or hand is None:
            return False

        self.interactions.handle_drag(False, None)
        required = min(2, max(1, int(self.params["model"].get("gesture_stable_frames", 3))))
        self._absent_frames = 0
        if gesture == self._last_gesture:
            self._stable_count += 1
        else:
            self._last_gesture = gesture
            self._stable_count = 1
            self._gesture_since = now
        result.gesture = gesture

        if self._stable_count >= required:
            result.action_text = "Move mouse"
            self.dispatcher.move_cursor(hand, (frame_shape[1], frame_shape[0]))
        return True
    def _reset_stability(self):
        self._last_gesture = None
        self._stable_count = 0
        self._gesture_since = 0.0
        self._absent_frames = 0
        self._last_dispatched = None

    def close(self):
        if self.tracker:
            self.tracker.close()
            self.tracker = None