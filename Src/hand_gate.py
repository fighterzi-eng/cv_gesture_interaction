"""Classic detector and time-window gate for the MediaPipe stage.

The detector and gate are independent of Qt. The GUI only consumes observations
and pipeline results; it does not own vision or timing logic.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import List, Tuple

import cv2
import numpy as np

from .hand_utils import clean_hand_mask, elliptical_kernel
from .skinDetect import SkinDetector

Point = Tuple[float, float]


@dataclass
class HandObservation:
    skin: np.ndarray
    seed: np.ndarray
    mask: np.ndarray
    contours: List[List[Point]] = field(default_factory=list)
    lines: List[Tuple[Point, Point]] = field(default_factory=list)
    points: List[Tuple[Point, str]] = field(default_factory=list)
    found: int = 0
    biggest: float = 0.0
    min_area: float = 0.0

    @property
    def present(self) -> bool:
        return self.found > 0

    def describe(self) -> str:
        if self.present:
            return f"{self.found} hand blob(s) found"
        return f"no hand: biggest blob {int(self.biggest)} < MIN_AREA {int(self.min_area)}"


class ClassicHandDetector:
    """Skin colour + motion detection; emits a GUI-neutral HandObservation."""

    def __init__(self, params: dict):
        self.reconfigure(params)

    def reconfigure(self, params: dict) -> None:
        tracking = params["tracking"]
        self._skin = SkinDetector(config=params.get("skin"))
        self._k_seed = elliptical_kernel(int(tracking["seed_dilate"]))
        self._k_skin = elliptical_kernel(int(tracking["skin_close"]))
        self._k_join = elliptical_kernel(int(tracking["join_k"]))
        self._min_area = float(tracking["min_area"])
        self._outline_sigma = float(tracking["outline_sigma"])
        self._blur = max(1, int(tracking["blur_kernel"]))
        if self._blur % 2 == 0:
            self._blur += 1

        self._bg = cv2.createBackgroundSubtractorMOG2(
            history=max(1, int(tracking["motion_history"])),
            varThreshold=max(10, int(tracking["motion_var_threshold"]) * 3),
            detectShadows=False,
        )

        self._last_mask = None

    def observe(self, frame: np.ndarray, compute_visuals: bool = True) -> HandObservation:
        from .classic_detector import smooth_contour

        orig_h, orig_w = frame.shape[:2]
        if orig_w > 320:
            scale = 320.0 / orig_w
            w, h = 320, max(1, int(round(orig_h * scale)))
            work = cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA)
            area_scale = (w * h) / float(orig_w * orig_h)
        else:
            w, h = orig_w, orig_h
            work = frame
            area_scale = 1.0

        blur = cv2.GaussianBlur(work, (self._blur, self._blur), 0)
        skin, _ = self._skin.process(blur)

        motion = self._bg.apply(blur)
        protected = np.zeros_like(motion)

        seed = cv2.dilate(motion, self._k_seed)
        if self._last_mask is not None:
            seed = cv2.bitwise_or(seed, protected)

        skin = cv2.morphologyEx(skin, cv2.MORPH_CLOSE, self._k_skin)
        combined = cv2.morphologyEx(
            cv2.bitwise_and(skin, seed),
            cv2.MORPH_CLOSE,
            self._k_skin,
        )
        mask = clean_hand_mask(combined, join_kernel=self._k_join, blur_k=3)

        obs = HandObservation(
            skin=skin,
            seed=seed,
            mask=mask,
            min_area=self._min_area,
        )

        min_area_scaled = self._min_area * area_scale
        contours, _ = cv2.findContours(
            mask,
            cv2.RETR_EXTERNAL,
            cv2.CHAIN_APPROX_NONE,
        )

        for contour in contours:
            area = cv2.contourArea(contour)
            obs.biggest = max(obs.biggest, area / area_scale)

            if area < min_area_scaled:
                continue

            obs.found += 1

            if not compute_visuals:
                continue

            contour = smooth_contour(contour, self._outline_sigma)
            obs.contours.append([
                (float(p[0][0]) / w, float(p[0][1]) / h)
                for p in contour
            ])

            moments = cv2.moments(contour)
            if moments["m00"] <= 0:
                continue

            cx = int(moments["m10"] / moments["m00"])
            cy = int(moments["m01"] / moments["m00"])
            obs.points.append(((cx / w, cy / h), "centroid"))

            hull = cv2.convexHull(contour, returnPoints=False)

            try:
                defects = cv2.convexityDefects(contour, hull) if len(hull) > 3 else None
            except cv2.error:
                defects = None

            if defects is None:
                continue

            for start_i, end_i, far_i, depth in defects.reshape(-1, 4):
                if depth / 256.0 < 5:
                    continue

                start, end, far = (
                    contour[start_i][0],
                    contour[end_i][0],
                    contour[far_i][0],
                )

                a = (float(start[0]) / w, float(start[1]) / h)
                b = (float(end[0]) / w, float(end[1]) / h)
                f = (float(far[0]) / w, float(far[1]) / h)

                obs.lines.append((a, b))
                obs.points.extend([
                    (f, "far"),
                    (a, "tip"),
                    (b, "tip"),
                ])

        self._last_mask = mask if obs.present else None
        return obs


class HandGate:
    """Opens a timed model-activation window after classic hand presence."""

    def __init__(self, enabled: bool = True, active_seconds: float = 3.0):
        self.configure(enabled, active_seconds)

    def configure(self, enabled: bool, active_seconds: float) -> None:
        self.enabled = bool(enabled)
        self.active_seconds = max(0.0, float(active_seconds))
        self._active_until = 0.0

    def update(self, hand_present: bool, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now

        if not self.enabled:
            return True

        if hand_present:
            self._active_until = now + self.active_seconds

        return now < self._active_until

    @property
    def active(self) -> bool:
        return not self.enabled or time.monotonic() < self._active_until

    def reset(self) -> None:
        self._active_until = 0.0