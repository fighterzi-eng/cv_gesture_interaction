"""Mouse control is gone for good, and slow OS work must never stall the vision loop."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from Src.action_dispatcher import ActionDispatcher
from Src.action_runner import ActionRunner
from Src.gesture_pipeline import GesturePipeline
from Src.hand_landmark import HandLandmarks
from Src.mode_detector import VideoModeDetector
from Src.params import load_parameters

FRAME = np.zeros((100, 100, 3), dtype=np.uint8)


class StubTracker:
    def __init__(self, gesture):
        self.gesture = gesture

    def process_all(self, frame, timestamp_ms=None):
        return [self.gesture] if self.gesture else []

    def close(self):
        pass


def make_pipeline(gesture, mode, async_actions=False, **model):
    params = load_parameters(os.devnull)
    params["general"]["active_mode"] = mode
    params["model"].update(gate_enabled=False, gesture_stable_frames=1, action_hold_seconds=0.0,
                           applications_hold_seconds=0.0, video_player_hold_seconds=0.0, **model)
    pipe = GesturePipeline(params, async_actions=async_actions)
    pipe.tracker = StubTracker(gesture)
    pipe.classifier.classify = lambda g: g
    pipe.history.push = lambda *a, **k: None
    pipe.pinch.update = lambda *a, **k: None
    pipe.zoom.update = lambda *a, **k: None
    pipe.dynamic.recognize = lambda *a, **k: None
    pipe.mode_detector = VideoModeDetector(poll_interval=0.1, window_fn=lambda: ("Desktop", ""))
    return pipe


class TestMouseGeneralModeOnly(unittest.TestCase):
    def test_drag_is_gone_move_mouse_stays(self):
        disp = ActionDispatcher({})
        for name in ("mouse_down", "mouse_up"):
            self.assertFalse(hasattr(disp, name), name)
        self.assertNotIn("drag", ActionDispatcher.ACTIONS)
        self.assertIn("move_mouse", ActionDispatcher.ACTIONS)
        self.assertFalse(disp.execute_action("drag"))
        params = load_parameters(os.devnull)
        self.assertNotIn("drag_enabled", params["gestures"])
        self.assertEqual(params["system_actions"][0], {"gesture": "one", "action": "move_mouse"})
        for mode in ("applications", "video_player"):
            self.assertNotIn("one", [i["gesture"] for i in params[mode]])

    def test_old_saved_drag_settings_are_neutralised(self):
        old = {
            "system_actions": [{"gesture": "one", "action": "move_mouse"},
                               {"gesture": "two", "action": "drag"}],
            "gestures": {"actions": {"ok_sign": "drag", "wave": "none"}},
        }
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(old, f)
        try:
            params = load_parameters(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual({i["gesture"]: i["action"] for i in params["system_actions"]},
                         {"one": "move_mouse", "two": "none"})
        self.assertNotIn("ok_sign", params["gestures"]["actions"])

    def _moves_for(self, mode):
        pipe = make_pipeline("one", mode, async_actions=False)
        moves = []
        pipe.dispatcher.move_normalized = lambda x, y: moves.append((x, y)) or True
        hand = HandLandmarks(np.full((21, 3), 0.5, dtype=np.float32), np.zeros((21, 3), np.float32))
        pipe.tracker = StubTracker(hand)
        pipe.classifier.classify = lambda h: "one"
        for i in range(5):
            res = pipe.process(FRAME, now=1.0 + i * 0.03)
        return moves, res

    def test_cursor_moves_in_general_mode(self):
        moves, res = self._moves_for("system_actions")
        self.assertGreaterEqual(len(moves), 3)
        self.assertEqual(res.action_text, "Move mouse")
        self.assertIsNone(res.pending_gesture)           # continuous: no hold countdown / toast

    def test_cursor_never_moves_in_other_modes(self):
        for mode in ("applications", "video_player"):
            moves, res = self._moves_for(mode)
            self.assertEqual(moves, [], mode)
            self.assertNotEqual(res.action_text, "Move mouse", mode)

    def test_video_mode_ignores_general_mode_actions(self):
        pipe = make_pipeline("two", "video_player")
        pipe.params["system_actions"] = [{"gesture": "two", "action": "left_click"}]
        pipe.params["video_player"] = []
        pipe.dispatcher.update(pipe.params)
        clicks = []
        pipe.dispatcher.execute_action = lambda a: clicks.append(a) or True
        for i in range(4):
            res = pipe.process(FRAME, now=1.0 + i * 0.05)
        self.assertEqual(clicks, [])
        self.assertEqual(res.action_text, "No video shortcut")

    def test_cursor_margin_smoothing_and_failsafe_clamp(self):
        disp = ActionDispatcher(load_parameters(os.devnull))
        moves = []

        class StubPG:
            def size(self):
                return (1000, 800)

            def moveTo(self, x, y, duration=0):
                moves.append((x, y))

        disp._pyautogui = StubPG()
        disp.move_normalized(0.0, 0.0)
        self.assertEqual(moves[-1], (1, 1))                  # never (0, 0): pyautogui failsafe
        disp.move_normalized(1.0, 1.0)
        self.assertGreater(moves[-1][0], 1)
        self.assertLess(moves[-1][0], 998)                   # smoothed, not a jump

    def test_cursor_moves_do_not_pile_up_behind_a_slow_mouse(self):
        runner = ActionRunner(enabled=True, max_pending=4)
        gate, ran = threading.Event(), []
        runner.run(gate.wait)
        time.sleep(0.05)
        for i in range(50):
            runner.run_latest("cursor", ran.append, i)
        gate.set()
        time.sleep(0.2)
        self.assertEqual(ran, [49])                          # only the newest position was executed
        runner.close()


class TestResponsiveness(unittest.TestCase):
    def test_slow_action_does_not_block_vision_loop(self):
        pipe = make_pipeline("five", "system_actions", async_actions=True)
        started = threading.Event()

        def slow(gesture, mode):
            started.set()
            time.sleep(0.6)
            return True

        pipe.dispatcher.dispatch_mode = slow
        t0 = time.monotonic()
        for i in range(6):
            pipe.process(FRAME, now=1.0 + i * 0.05)
        self.assertLess(time.monotonic() - t0, 0.4)
        self.assertTrue(started.wait(1.0))
        pipe.close()

    def test_action_fires_once_per_hold(self):
        pipe = make_pipeline("five", "system_actions")
        fired = []
        pipe.dispatcher.dispatch_mode = lambda g, m: fired.append(g) or True
        done = [pipe.process(FRAME, now=1.0 + i * 0.05).action_done for i in range(40)]
        self.assertEqual(fired, ["five"])          # holding does not re-run the action every few seconds
        self.assertEqual(sum(done), 1)
        pipe.tracker = StubTracker(None)           # release long enough to re-arm
        for i in range(8):
            pipe.process(FRAME, now=4.0 + i * 0.05)
        pipe.tracker = StubTracker("five")
        for i in range(4):
            pipe.process(FRAME, now=5.0 + i * 0.05)
        self.assertEqual(fired, ["five", "five"])

    def test_window_poll_runs_in_background(self):
        def slow_window():
            time.sleep(0.5)
            return ("VLC", "movie.mp4")

        det = VideoModeDetector(poll_interval=0.1, window_fn=slow_window, class_fn=lambda: "", background=True)
        t0 = time.monotonic()
        self.assertFalse(det.is_video_active(now=0.0))
        self.assertFalse(det.is_desktop_active(now=0.0))
        self.assertLess(time.monotonic() - t0, 0.2)
        time.sleep(0.8)
        self.assertTrue(det.is_video_active(now=5.0))

    def test_reconfigure_keeps_model_when_only_actions_change(self):
        pipe = make_pipeline("five", "system_actions")
        tracker = pipe.tracker
        params = load_parameters(os.devnull)
        params["general"]["active_mode"] = "video_player"       # e.g. mode switched from the toast
        pipe.reconfigure(params)
        self.assertIs(pipe.tracker, tracker)                     # no MediaPipe reload
        params["model"]["num_hands"] = 1
        pipe.reconfigure(params)
        self.assertIsNone(pipe.tracker)                          # model setting changed -> reload

    def test_gate_stays_open_while_model_sees_hand(self):
        params = load_parameters(os.devnull)
        params["model"].update(gate_enabled=True, gate_active_seconds=1.0)
        pipe = GesturePipeline(params, async_actions=False)
        pipe.tracker = StubTracker("five")
        pipe.classifier.classify = lambda g: g
        pipe.detector.observe = lambda f, compute_visuals=False: type("O", (), {"present": True})()
        pipe.process(FRAME, now=0.0, need_visuals=True)
        pipe.detector.observe = lambda f, compute_visuals=False: type("O", (), {"present": False})()
        last = None
        for i in range(1, 60):                                   # 3 s with a still hand, classic sees nothing
            last = pipe.process(FRAME, now=i * 0.05)
        self.assertTrue(last.gate_active)
        self.assertEqual(last.gesture, "five")

    def test_runner_drops_instead_of_backing_up(self):
        runner = ActionRunner(enabled=True, max_pending=2)
        gate = threading.Event()
        runner.run(gate.wait)
        time.sleep(0.05)
        results = [runner.run(lambda: None) for _ in range(5)]
        self.assertIn(False, results)
        gate.set()
        runner.close()


if __name__ == "__main__":
    unittest.main()
