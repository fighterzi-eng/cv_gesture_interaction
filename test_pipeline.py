import os
import sys
import unittest
import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(__file__))

from Src.skinDetect import SkinDetector
from Src.params import load_parameters
from Src.hand_gate import ClassicHandDetector
from Src.gesture_classifier import GestureClassifier as SrcGestureClassifier
from Src.gesture_pipeline import GesturePipeline
from Src.hand_landmark import HandLandmarks
from bgsub import FrozenBackground
from Src.hand_utils import (
    fill_enclosed,
    grow_from_seed,
    clean_hand_mask,
    largest_contour,
    find_fingertips,
    find_convexity_defects,
)
from gesture import GestureClassifier
from experiments import HandPipeline


def make_synthetic_hand(num_fingers: int, size=(240, 240)) -> np.ndarray:
    """Create a synthetic binary hand mask with a palm circle and 0..5 finger rays."""
    mask = np.zeros(size, dtype=np.uint8)
    cx, cy = size[1] // 2, int(size[0] * 0.62)
    palm_r = 32
    cv2.circle(mask, (cx, cy), palm_r, 255, thickness=cv2.FILLED)

    angles = np.linspace(-135, -45, num_fingers) if num_fingers > 1 else [-90]
    if num_fingers == 0:
        angles = []
    for deg in angles:
        rad = np.deg2rad(deg)
        tip_x = int(cx + np.cos(rad) * 85)
        tip_y = int(cy + np.sin(rad) * 85)
        cv2.line(mask, (cx, cy), (tip_x, tip_y), 255, thickness=12)
    return mask


class TestSkinDetector(unittest.TestCase):
    def test_freeze_method_not_shadowed(self):
        det = SkinDetector()
        self.assertFalse(det.is_frozen)
        det.freeze(True)
        self.assertTrue(det.is_frozen)
        det.freeze(False)
        self.assertFalse(det.is_frozen)

    def test_params_blending_preserved(self):
        det = SkinDetector(rebuild_interval=1)
        # First frame: dark-ish skin-like frame
        f1 = np.full((60, 60, 3), (90, 130, 185), dtype=np.uint8)
        _, p1 = det.process(f1)
        # Second frame: different color; blended params should not equal raw new params
        f2 = np.full((60, 60, 3), (120, 110, 160), dtype=np.uint8)
        raw_new = det._build_params(cv2.cvtColor(f2, cv2.COLOR_BGR2YCrCb))
        _, p2 = det.process(f2)
        expected_cr = int(round(0.2 * raw_new["cr_max"] + 0.8 * p1["cr_max"]))
        self.assertEqual(p2["cr_max"], expected_cr)

    def test_invalid_rebuild_interval_raises(self):
        with self.assertRaises(ValueError):
            SkinDetector(rebuild_interval=0)

    def test_invalid_skin_config_raises(self):
        with self.assertRaises(ValueError):
            SkinDetector(pct_lo=95, pct_hi=10)
        with self.assertRaises(ValueError):
            SkinDetector(cov_min=0.5, coverage=0.2, cov_max=0.6)

    def test_small_skin_region_does_not_saturate_bounds(self):
        # 3% skin-like pixels in frame should not jump cr_max to 183 / cb_min to 128
        frame = np.full((100, 100, 3), (20, 20, 20), dtype=np.uint8)
        frame[40:58, 40:57] = (90, 130, 175)  # ~3% skin-like region
        det = SkinDetector(rebuild_interval=10, coverage=0.07)
        _, p = det.process(frame)
        self.assertLess(p["cr_max"], 183)
        self.assertGreater(p["cb_min"], 77)


class TestFrozenBackground(unittest.TestCase):
    def test_median_k_removes_isolated_specks(self):
        bg = FrozenBackground(alpha=0.01, diff_thresh=20, protect_k=15, median_k=5)
        base = np.zeros((100, 100, 3), dtype=np.uint8)
        bg.apply(base)

        noisy = base.copy()
        noisy[50, 50] = (255, 255, 255)  # single-pixel speck
        motion, _ = bg.apply(noisy)
        self.assertEqual(np.count_nonzero(motion), 0)

    def test_protected_region_freezes_background(self):
        bg = FrozenBackground(alpha=0.5, diff_thresh=20, protect_k=15, median_k=3)
        base = np.zeros((80, 80, 3), dtype=np.uint8)
        bg.apply(base)

        protect = np.zeros((80, 80), dtype=np.uint8)
        cv2.circle(protect, (40, 40), 10, 255, -1)

        bright = np.full((80, 80, 3), 200, dtype=np.uint8)
        bg.apply(bright, hand_mask=protect)
        # Inside protected circle, background should stay near 0
        self.assertLess(bg._bg[40, 40].mean(), 1.0)
        # Outside protected circle, background should adapt toward 200
        self.assertGreater(bg._bg[5, 5].mean(), 50.0)

    def test_resolution_change_resets_background(self):
        bg = FrozenBackground()
        bg.apply(np.zeros((80, 80, 3), dtype=np.uint8))
        motion, protected = bg.apply(np.zeros((120, 160, 3), dtype=np.uint8))
        self.assertEqual(motion.shape, (120, 160))
        self.assertEqual(protected.shape, (120, 160))


class TestHandUtils(unittest.TestCase):
    def test_fill_enclosed_and_grow_from_seed(self):
        skin = np.zeros((100, 100), dtype=np.uint8)
        cv2.rectangle(skin, (10, 10), (40, 40), 255, -1)
        cv2.rectangle(skin, (60, 60), (90, 90), 255, -1)
        # Punch a hole in the first blob
        skin[20:25, 20:25] = 0
        filled = fill_enclosed(skin)
        self.assertEqual(filled[22, 22], 255)

        seed = np.zeros_like(skin)
        seed[15:25, 15:25] = 255  # 100 px inside first blob only
        grown = grow_from_seed(filled, seed, min_seed=20)
        self.assertEqual(grown[15, 15], 255)
        self.assertEqual(grown[75, 75], 0)

    def test_find_fingertips_synthetic_hands(self):
        for n in (0, 1, 2, 5):
            mask = clean_hand_mask(make_synthetic_hand(n))
            cnt = largest_contour(mask, min_area=500)
            self.assertIsNotNone(cnt)
            tips, center, radius = find_fingertips(
                cnt, mask, smooth_sigma=3, min_reach=1.5, prominence=0.4,
                min_distance=max(5, len(cnt) // 20),
            )
            self.assertEqual(len(tips), n, f"Expected {n} tips, got {len(tips)}")
            self.assertGreater(radius, 10.0)

    def test_find_convexity_defects_handles_small_or_convex_contour(self):
        # Strictly convex circle -> convexityDefects returns None
        mask = np.zeros((100, 100), dtype=np.uint8)
        cv2.circle(mask, (50, 50), 25, 255, -1)
        cnt = largest_contour(mask, min_area=100)
        self.assertEqual(find_convexity_defects(cnt, cy=50), [])

    def test_find_convexity_defects_works_when_upside_down(self):
        # Upside-down 2-finger mask (fingers pointing down below cy)
        mask = np.flipud(make_synthetic_hand(2))
        cnt = largest_contour(mask, min_area=500)
        self.assertIsNotNone(cnt)
        defects = find_convexity_defects(cnt, min_depth=5.0)
        self.assertGreater(len(defects), 0)


class TestGestureClassifier(unittest.TestCase):
    def test_debounce_and_static_mapping(self):
        clf = GestureClassifier(stable_frames=3)
        cnt = np.array([[[10, 10]], [[20, 10]], [[20, 20]], [[10, 20]]])
        tips_2 = np.array([[10, 5], [20, 5]])

        s1 = clf.update(cnt, tips_2, (15, 15), (100, 100, 3))
        self.assertEqual(s1.raw_gesture, "PEACE")
        self.assertEqual(s1.gesture, "NONE")  # not yet debounced

        clf.update(cnt, tips_2, (15, 15), (100, 100, 3))
        s3 = clf.update(cnt, tips_2, (15, 15), (100, 100, 3))
        self.assertEqual(s3.gesture, "PEACE")

    def test_swipe_detection_requires_activation_gesture(self):
        clf = GestureClassifier(stable_frames=1, swipe_window=4, swipe_thresh=0.2, swipe_cooldown=5)
        cnt = np.array([[[10, 10]], [[20, 10]], [[20, 20]], [[10, 20]]])
        # FIST (0 tips) should not trigger swipe
        fist_tips = np.empty((0, 2))
        for x in (20, 35, 50, 65):
            state = clf.update(cnt, fist_tips, (x, 50), (100, 100, 3))
            self.assertIsNone(state.swipe)

        # PEACE (2 tips) should trigger swipe
        peace_tips = np.array([[10, 5], [20, 5]])
        swipes = []
        for x in (20, 35, 50, 65):
            state = clf.update(cnt, peace_tips, (x, 50), (100, 100, 3))
            if state.swipe:
                swipes.append(state.swipe)
        self.assertEqual(swipes, ["RIGHT"])


class TestOfflinePipeline(unittest.TestCase):
    def test_pipeline_runs_on_synthetic_frame(self):
        img = np.zeros((240, 240, 3), dtype=np.uint8)
        cv2.circle(img, (120, 120), 40, (90, 130, 185), -1)
        pipe = HandPipeline(use_bgsub=False)
        out, masks, state = pipe.step(img)
        self.assertEqual(out.shape, img.shape)
        self.assertIn("hand_mask", masks)
        self.assertIsNotNone(state.gesture)

    def test_empty_frame_raises_value_error(self):
        pipe = HandPipeline(use_bgsub=False)
        with self.assertRaises(ValueError):
            pipe.step(np.empty((0, 0, 3), dtype=np.uint8))


class TestSrcPipeline(unittest.TestCase):
    def test_camera_index_is_int(self):
        params = load_parameters()
        self.assertIsInstance(params["camera"]["index"], int)

    def test_load_parameters_non_dict_json_returns_defaults(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            tf.write("[]")
            path = tf.name
        try:
            params = load_parameters(path)
            self.assertIsInstance(params, dict)
            self.assertIn("camera", params)
            self.assertEqual(params["camera"]["index"], 0)
        finally:
            os.remove(path)

    def test_load_parameters_clamps_invalid_tracking_values(self):
        import json
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump({"tracking": {"blur_kernel": 0, "seed_dilate": -3, "min_area": -10}}, tf)
            path = tf.name
        try:
            params = load_parameters(path)
            self.assertGreaterEqual(params["tracking"]["blur_kernel"], 1)
            self.assertGreaterEqual(params["tracking"]["seed_dilate"], 1)
            self.assertGreaterEqual(params["tracking"]["min_area"], 0.0)
        finally:
            os.remove(path)

    def test_classic_hand_detector_observe_detects_moving_and_still_hand(self):
        params = load_parameters()
        detector = ClassicHandDetector(params)
        bg = np.full((120, 160, 3), (20, 20, 20), dtype=np.uint8)
        detector.observe(bg)

        # Introduce a skin-colored blob; should be detected while moving
        for i in range(10):
            with_hand = bg.copy()
            cv2.circle(with_hand, (40 + i * 8, 60), 25, (90, 130, 185), -1)
            obs = detector.observe(with_hand)
        self.assertTrue(obs.present)
        self.assertGreaterEqual(obs.found, 1)
        self.assertGreaterEqual(np.count_nonzero(obs.mask), 600)

    def test_detector_exception_and_invalid_frame_do_not_escape_pipeline(self):
        params = load_parameters()
        pipe = GesturePipeline(params)

        res_none = pipe.process(None)
        self.assertIn("Invalid input frame", res_none.error)

        pipe.detector.observe = lambda f, compute_visuals=False: (_ for _ in ()).throw(RuntimeError("boom"))
        res_err = pipe.process(np.zeros((100, 100, 3), dtype=np.uint8))
        self.assertIn("boom", res_err.error)
        self.assertFalse(res_err.gate_active)

    def test_failed_dispatch_does_not_mark_dispatched_and_pending_progress(self):
        params = load_parameters()
        params["model"]["gate_enabled"] = False
        params["model"]["gesture_stable_frames"] = 2
        params["model"]["action_hold_seconds"] = 0.4

        pipe = GesturePipeline(params)
        attempts = []
        pipe.dispatcher.dispatch = lambda g: attempts.append(g) or (len(attempts) > 1)

        class StubTracker:
            def process_all(self, frame, timestamp_ms=None):
                return ["two"]

            def close(self):
                pass

        pipe.tracker = StubTracker()
        pipe.classifier.classify = lambda g: g
        pipe.history.push = lambda *a, **k: None
        pipe.pinch.update = lambda *a, **k: None
        pipe.zoom.update = lambda *a, **k: None
        pipe.interactions.handle_drag = lambda *a, **k: None
        pipe.dynamic.recognize = lambda *a, **k: None
        frame = np.zeros((100, 100, 3), dtype=np.uint8)

        # At t=0.2s (< 0.4s hold): should report pending_gesture and ~0.5 progress, no dispatch
        pipe.process(frame, now=0.0)
        res_pending = pipe.process(frame, now=0.2)
        self.assertEqual(res_pending.pending_gesture, "two")
        self.assertAlmostEqual(res_pending.confirm_progress, 0.5, places=2)
        self.assertEqual(attempts, [])

        # At t=0.5s (>= 0.4s hold): first dispatch returns False -> should retry on next frame
        pipe.process(frame, now=0.5)
        self.assertEqual(len(attempts), 1)
        self.assertIsNone(pipe._last_dispatched)
        pipe.process(frame, now=0.55)
        self.assertEqual(len(attempts), 2)
        self.assertAlmostEqual(pipe._gesture_since, 0.55)

    def test_rotation_invariant_landmark_classifier(self):
        # Build an upright "two" hand (index + middle extended, thumb/ring/pinky curled)
        pts = np.zeros((21, 3), dtype=np.float32)
        pts[0] = [0.5, 0.8, 0.0]   # wrist
        pts[17] = [0.6, 0.6, 0.0]  # pinky MCP
        pts[3] = [0.45, 0.72, 0.0]
        pts[4] = [0.47, 0.74, 0.0]  # thumb curled
        for pip, tip in ((6, 8), (10, 12)):  # index & middle extended
            pts[pip] = [0.5, 0.5, 0.0]
            pts[tip] = [0.5, 0.2, 0.0]
        for pip, tip in ((14, 16), (18, 20)):  # ring & pinky curled
            pts[pip] = [0.55, 0.55, 0.0]
            pts[tip] = [0.55, 0.65, 0.0]

        clf = SrcGestureClassifier()
        self.assertEqual(clf.classify(HandLandmarks(pts, pts)), "two")

        # Rotate 90 degrees around (0.5, 0.5)
        rot90 = pts.copy()
        rot90[:, 0] = 0.5 - (pts[:, 1] - 0.5)
        rot90[:, 1] = 0.5 + (pts[:, 0] - 0.5)
        self.assertEqual(clf.classify(HandLandmarks(rot90, rot90)), "two")

        # Rotate 180 degrees (upside-down)
        rot180 = pts.copy()
        rot180[:, 0] = 1.0 - pts[:, 0]
        rot180[:, 1] = 1.0 - pts[:, 1]
        self.assertEqual(clf.classify(HandLandmarks(rot180, rot180)), "two")

    def test_one_frame_glitch_and_dropout_do_not_double_dispatch(self):
        params = load_parameters()
        params["model"]["gate_enabled"] = False
        params["model"]["gesture_stable_frames"] = 2
        params["model"]["action_hold_seconds"] = 0.05
        params["model"]["absent_reset_frames"] = 5

        pipe = GesturePipeline(params)
        dispatched = []
        pipe.dispatcher.dispatch = lambda g: dispatched.append(g) or True

        class StubTracker:
            def __init__(self):
                # 3 frames "two" (fires once at t=0.066), 1-frame glitch "three", 1-frame dropout None, then "two"
                self.seq = ["two", "two", "two", "three", None, "two", "two"]
                self.i = 0

            def process_all(self, frame, timestamp_ms=None):
                self.i += 1
                val = self.seq[self.i - 1]
                return [val] if val else []

            def close(self):
                pass

        pipe.tracker = StubTracker()
        pipe.classifier.classify = lambda g: g
        pipe.history.push = lambda *a, **k: None
        pipe.pinch.update = lambda *a, **k: None
        pipe.zoom.update = lambda *a, **k: None
        pipe.interactions.handle_drag = lambda *a, **k: None
        pipe.dynamic.recognize = lambda *a, **k: None
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        for idx in range(7):
            pipe.process(frame, now=idx * 0.033)
        self.assertEqual(dispatched, ["two"])

    def test_transition_gestures_do_not_fire_before_hold_time(self):
        params = load_parameters()
        params["model"]["gate_enabled"] = False
        params["model"]["gesture_stable_frames"] = 2
        params["model"]["action_hold_seconds"] = 0.4

        pipe = GesturePipeline(params)
        dispatched = []
        pipe.dispatcher.dispatch = lambda g: dispatched.append(g) or True

        # Opening fist -> five: each intermediate pose lasts 3 frames (~0.1s < 0.4s), then five held 0.5s
        seq = (["fist"] * 3 + ["two"] * 3 + ["three"] * 3 + ["four"] * 3 + ["five"] * 16)
        idx = {"i": 0}

        class StubTracker:
            def process_all(self, frame, timestamp_ms=None):
                val = seq[idx["i"]]
                idx["i"] += 1
                return [val]

            def close(self):
                pass

        pipe.tracker = StubTracker()
        pipe.classifier.classify = lambda g: g
        pipe.history.push = lambda *a, **k: None
        pipe.pinch.update = lambda *a, **k: None
        pipe.zoom.update = lambda *a, **k: None
        pipe.interactions.handle_drag = lambda *a, **k: None
        pipe.dynamic.recognize = lambda *a, **k: None
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        for step in range(len(seq)):
            pipe.process(frame, now=step * 0.033)
        self.assertEqual(dispatched, ["five"])

    def test_scroll_is_rate_limited(self):
        params = load_parameters()
        params["model"]["gate_enabled"] = False
        params["model"]["gesture_stable_frames"] = 2
        params["model"]["action_hold_seconds"] = 0.0
        params["model"]["scroll_interval"] = 0.15

        pipe = GesturePipeline(params)
        dispatched = []
        pipe.dispatcher.dispatch = lambda g: dispatched.append(g) or True

        class StubTracker:
            def process_all(self, frame, timestamp_ms=None):
                return ["four"]  # mapped to scroll_up

            def close(self):
                pass

        pipe.tracker = StubTracker()
        pipe.classifier.classify = lambda g: g
        pipe.history.push = lambda *a, **k: None
        pipe.pinch.update = lambda *a, **k: None
        pipe.zoom.update = lambda *a, **k: None
        pipe.interactions.handle_drag = lambda *a, **k: None
        pipe.dynamic.recognize = lambda *a, **k: None
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        # 30 frames at ~30 fps (~1 second total)
        for step in range(30):
            pipe.process(frame, now=1.0 + step * 0.033)
        self.assertLessEqual(len(dispatched), 7)
        self.assertGreaterEqual(len(dispatched), 5)

    def test_cursor_margin_smoothing_and_failsafe_clamp(self):
        params = load_parameters()
        pipe = GesturePipeline(params)
        moves = []

        class StubPG:
            def size(self):
                return (1000, 800)

            def moveTo(self, x, y, duration=0):
                moves.append((x, y))

        pipe.dispatcher._pyautogui = StubPG()
        pts = np.zeros((21, 3), dtype=np.float32)
        # Landmark 8 at (0.0, 0.0) should clamp to (1, 1), never (0, 0) failsafe
        pts[8] = [0.0, 0.0, 0.0]
        hand = HandLandmarks(pts, pts)
        pipe.dispatcher.move_cursor(hand, (640, 480))
        self.assertEqual(moves[-1], (1, 1))

        # Moving to (1.0, 1.0) should smooth instead of jumping straight to (998, 798)
        pts2 = pts.copy()
        pts2[8] = [1.0, 1.0, 0.0]
        pipe.dispatcher.move_cursor(HandLandmarks(pts2, pts2), (640, 480))
        x2, y2 = moves[-1]
        self.assertGreater(x2, 1)
        self.assertLess(x2, 998)


if __name__ == "__main__":
    unittest.main()
