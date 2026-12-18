"""Unit tests for temporal history and dynamic gestures."""
import unittest
import numpy as np

from Src.gestures.dynamic_gestures import DynamicGestureRecognizer
from Src.gestures.gesture_history import GestureHistory
from Src.hand_landmark import HandLandmarks


def hand_at(cx: float, cy: float, scale: float = 1.0) -> HandLandmarks:
    pts = np.zeros((21, 3), dtype=np.float32)
    pts[0] = [0.0, 0.0, 0.0]
    pts[5] = [-0.07, -0.15, 0.0]
    pts[9] = [-0.02, -0.16, 0.0]
    pts[13] = [0.03, -0.15, 0.0]
    pts[17] = [0.08, -0.13, 0.0]
    pts[:, 0] = pts[:, 0] * scale + cx
    pts[:, 1] = pts[:, 1] * scale + cy
    return HandLandmarks(points=pts, world_points=pts.copy(), score=0.95)


class TestDynamicGestures(unittest.TestCase):
    def setUp(self):
        self.history = GestureHistory(max_frames=30, window_seconds=1.0)
        self.rec = DynamicGestureRecognizer()

    def _feed(self, coords, dt=0.03, scale_fn=None):
        t = 10.0
        for i, (x, y) in enumerate(coords):
            s = scale_fn(i) if scale_fn else 1.0
            self.history.push(hand_at(x, y, scale=s), t, hand_id=0)
            t += dt
        return t - dt

    def test_swipes_four_directions(self):
        for name, dx, dy in [
            ("swipe_right", 0.35, 0.0),
            ("swipe_left", -0.35, 0.0),
            ("swipe_down", 0.0, 0.35),
            ("swipe_up", 0.0, -0.35),
        ]:
            self.history.clear()
            self.rec.reset()
            coords = [(0.5 + dx * i / 7.0, 0.5 + dy * i / 7.0) for i in range(8)]
            now = self._feed(coords)
            ev = self.rec.recognize(self.history, now, hand_id=0)
            self.assertIsNotNone(ev, f"Expected {name}")
            self.assertEqual(ev.name, name)

    def test_wave(self):
        xs = [0.5, 0.62, 0.42, 0.62, 0.42, 0.62, 0.42, 0.62, 0.42]
        now = self._feed([(x, 0.5) for x in xs], dt=0.05)
        ev = self.rec.recognize(self.history, now, hand_id=0)
        self.assertIsNotNone(ev)
        self.assertEqual(ev.name, "wave")

    def test_push_and_pull(self):
        now = self._feed([(0.5, 0.5)] * 8, dt=0.04, scale_fn=lambda i: 0.7 + 0.08 * i)
        ev_push = self.rec.recognize(self.history, now, hand_id=0)
        self.assertIsNotNone(ev_push)
        self.assertEqual(ev_push.name, "push")

        self.history.clear()
        self.rec.reset()
        now = self._feed([(0.5, 0.5)] * 8, dt=0.04, scale_fn=lambda i: 1.4 - 0.10 * i)
        ev_pull = self.rec.recognize(self.history, now, hand_id=0)
        self.assertIsNotNone(ev_pull)
        self.assertEqual(ev_pull.name, "pull")


if __name__ == "__main__":
    unittest.main()
