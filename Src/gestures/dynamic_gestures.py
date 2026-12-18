"""Rule-based dynamic gesture recognition over GestureHistory."""
from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np

from .gesture_config import GestureConfig, GestureEvent
from .gesture_history import GestureFrame, GestureHistory


class DynamicGestureRecognizer:
    """Detects swipe, wave, and push/pull from landmark trajectories."""

    def __init__(self, config: GestureConfig | dict | None = None):
        self.config = config if isinstance(config, GestureConfig) else GestureConfig(config)
        self._cooldown_until: Dict[int, float] = {}

    def configure(self, config: GestureConfig | dict | None) -> None:
        self.config = config if isinstance(config, GestureConfig) else GestureConfig(config)

    def reset(self) -> None:
        self._cooldown_until.clear()

    def recognize(
        self, history: GestureHistory, now: float, hand_id: int = 0
    ) -> Optional[GestureEvent]:
        if not self.config.get("dynamic_enabled", True):
            return None
        if now < self._cooldown_until.get(hand_id, 0.0):
            return None

        frames = history.frames(hand_id=hand_id, now=now)
        if len(frames) < 5:
            return None

        cooldown = float(self.config.get("dynamic_cooldown_s", 0.45))
        event = (
            self._detect_wave(frames, hand_id)
            or self._detect_swipe(frames, hand_id)
            or self._detect_push_pull(frames, hand_id)
        )
        if event is not None:
            self._cooldown_until[hand_id] = now + cooldown
            history.clear(hand_id)
        return event

    def _detect_swipe(self, frames: List[GestureFrame], hand_id: int) -> Optional[GestureEvent]:
        if not self.config.get("swipe_enabled", True):
            return None
        dt = frames[-1].timestamp - frames[0].timestamp
        if dt < 0.06:
            return None

        mean_palm = max(float(np.mean([f.palm_scale for f in frames])), 1e-4)
        dx = (frames[-1].center[0] - frames[0].center[0]) / mean_palm
        dy = (frames[-1].center[1] - frames[0].center[1]) / mean_palm
        dist = math.hypot(dx, dy)
        vel = dist / dt

        min_disp = float(self.config.get("swipe_min_disp", 1.4))
        min_vel = float(self.config.get("swipe_min_velocity", 1.8))
        dominance = float(self.config.get("swipe_dominance", 1.6))

        if dist < min_disp or vel < min_vel:
            return None

        ax, ay = abs(dx), abs(dy)
        if ax > ay * dominance:
            name = "swipe_right" if dx > 0 else "swipe_left"
        elif ay > ax * dominance:
            name = "swipe_down" if dy > 0 else "swipe_up"
        else:
            return None

        return GestureEvent(
            name=name,
            confidence=min(1.0, frames[-1].score),
            hand_id=hand_id,
            phase="instant",
            value=vel,
            metadata={"dx": dx, "dy": dy, "dt": dt},
        )

    def _detect_wave(self, frames: List[GestureFrame], hand_id: int) -> Optional[GestureEvent]:
        if len(frames) < 8:
            return None
        mean_palm = max(float(np.mean([f.palm_scale for f in frames])), 1e-4)
        xs = [f.center[0] / mean_palm for f in frames]

        min_amp = float(self.config.get("wave_min_amp", 0.45))
        min_rev = int(self.config.get("wave_min_reversals", 3))

        # Extract significant turning points along X.
        direction = 0
        last_extreme = xs[0]
        reversals = 0
        for x in xs[1:]:
            delta = x - last_extreme
            if direction >= 0 and delta < -min_amp:
                if direction == 1:
                    reversals += 1
                direction = -1
                last_extreme = x
            elif direction <= 0 and delta > min_amp:
                if direction == -1:
                    reversals += 1
                direction = 1
                last_extreme = x
            elif (direction == 1 and x > last_extreme) or (direction == -1 and x < last_extreme):
                last_extreme = x

        if reversals >= min_rev:
            return GestureEvent(
                name="wave",
                confidence=min(1.0, frames[-1].score),
                hand_id=hand_id,
                phase="instant",
                value=float(reversals),
            )
        return None

    def _detect_push_pull(self, frames: List[GestureFrame], hand_id: int) -> Optional[GestureEvent]:
        if len(frames) < 6:
            return None
        s0 = max(float(np.mean([f.palm_scale for f in frames[:3]])), 1e-4)
        s1 = float(np.mean([f.palm_scale for f in frames[-3:]]))
        rel_change = (s1 - s0) / s0
        thresh = float(self.config.get("push_pull_scale_delta", 0.32))
        if rel_change >= thresh:
            return GestureEvent(
                name="push",
                confidence=min(1.0, frames[-1].score),
                hand_id=hand_id,
                phase="instant",
                value=rel_change,
            )
        if rel_change <= -thresh:
            return GestureEvent(
                name="pull",
                confidence=min(1.0, frames[-1].score),
                hand_id=hand_id,
                phase="instant",
                value=rel_change,
            )
        return None
