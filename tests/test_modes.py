import os
import sys
import unittest
from unittest.mock import patch
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from Src.mode_detector import is_video_player_title, VideoModeDetector
from Src.action_dispatcher import ActionDispatcher
from Src.gesture_pipeline import GesturePipeline
from Src.params import INITIAL_GESTURES, load_parameters


class TestVideoModeAndAppShortcuts(unittest.TestCase):
    def test_video_player_title_matching(self):
        self.assertTrue(is_video_player_title("Lecture 04 - VLC media player", "VLC"))
        self.assertTrue(is_video_player_title("YouTube - Google Chrome", "Google Chrome"))
        self.assertFalse(is_video_player_title("Stranger Things - Netflix", "Safari"))
        self.assertFalse(is_video_player_title("Live stream - Twitch", "Chrome"))
        self.assertTrue(is_video_player_title("", "IINA"))
        self.assertFalse(is_video_player_title("main.py - Visual Studio Code", "Code"))
        self.assertFalse(is_video_player_title("", "Finder"))

    def test_video_mode_detector_throttles_polls(self):
        calls = []

        def fake_win():
            calls.append(1)
            return ("VLC", "video.mp4")

        det = VideoModeDetector(poll_interval=1.0, window_fn=fake_win)
        self.assertTrue(det.is_video_active(now=0.0))
        self.assertTrue(det.is_video_active(now=0.4))
        self.assertEqual(len(calls), 1)
        self.assertTrue(det.is_video_active(now=1.1))
        self.assertEqual(len(calls), 2)

    def test_params_include_katkoot_modes(self):
        params = load_parameters()
        self.assertIn("applications", params)
        self.assertIn("video_player", params)
        self.assertFalse(params["general"]["auto_video_mode"])
        self.assertEqual(params["general"]["active_mode"], "system_actions")
        self.assertEqual(params["model"]["action_hold_seconds"], 2.0)
        self.assertEqual(params["model"]["applications_hold_seconds"], 3.0)
        self.assertEqual(params["model"]["video_player_hold_seconds"], 3.0)
        self.assertEqual(params["model"]["mode_switch_hold_seconds"], 3.0)
        self.assertEqual(params["general"]["move_mouse_gesture"], "one")
        self.assertEqual(params["general"]["mode_switch_gesture"], "thumbs_up")
        for mode in ("system_actions", "applications", "video_player"):
            self.assertEqual(
                [item["gesture"] for item in params[mode]],
                [g for g in INITIAL_GESTURES if g not in ("thumbs_up", "one")],
            )

    def test_dispatcher_video_player_keys(self):
        params = load_parameters()
        disp = ActionDispatcher(params)
        pressed = []

        class StubPG:
            def press(self, key):
                pressed.append(key)

        disp._pyautogui = StubPG()
        self.assertTrue(disp.dispatch_mode("five", "video_player"))
        self.assertTrue(disp.dispatch_mode("four", "video_player"))
        self.assertTrue(disp.dispatch_mode("fist", "video_player"))
        self.assertEqual(pressed, ["space", "down", "f"])

    def test_dispatcher_video_player_modifier_shortcut(self):
        params = load_parameters()
        next(item for item in params["video_player"] if item["gesture"] == "fist")[
            "key"
        ] = "Ctrl+F"
        disp = ActionDispatcher(params)
        shortcuts = []

        class StubPG:
            def hotkey(self, *keys):
                shortcuts.append(keys)

        disp._pyautogui = StubPG()
        self.assertTrue(disp.dispatch_mode("fist", "video_player"))
        self.assertEqual(shortcuts, [("ctrl", "f")])

    @patch("Src.action_dispatcher.subprocess.Popen")
    def test_dispatcher_applications_launch(self, mock_popen):
        params = load_parameters()
        disp = ActionDispatcher(params)
        with patch("Src.action_dispatcher.sys.platform", "darwin"):
            ok = disp.dispatch_mode("five", "applications")
            self.assertTrue(ok)
            mock_popen.assert_called_once_with(["open", "-a", "Chrome"])

    def test_pipeline_uses_selected_mode_without_video_auto_detection(self):
        params = load_parameters()
        params["model"]["gate_enabled"] = False
        params["model"]["gesture_stable_frames"] = 1
        params["model"]["action_hold_seconds"] = 0.0
        params["model"]["video_player_hold_seconds"] = 0.0

        pipe = GesturePipeline(params)
        pipe.mode_detector = VideoModeDetector(
            poll_interval=0.1,
            window_fn=lambda: ("VLC", "clip.mp4"),
        )

        dispatched = []
        pipe.dispatcher.dispatch_mode = lambda g, m: dispatched.append((g, m)) or True

        class StubTracker:
            def process_all(self, frame, timestamp_ms=None):
                return ["five"]

            def close(self):
                pass

        pipe.tracker = StubTracker()
        pipe.classifier.classify = lambda h: "five"
        pipe.history.push = lambda *a, **k: None
        pipe.pinch.update = lambda *a, **k: None
        pipe.zoom.update = lambda *a, **k: None
        pipe.interactions.handle_drag = lambda *a, **k: None
        pipe.dynamic.recognize = lambda *a, **k: None

        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        r1 = pipe.process(frame, now=1.0)
        self.assertEqual(r1.active_mode, "system_actions")
        self.assertTrue(r1.video_suggestion)
        self.assertEqual(dispatched, [("five", "system_actions")])

        params["general"]["active_mode"] = "video_player"
        pipe.params["general"]["active_mode"] = "video_player"
        r2 = pipe.process(frame, now=1.5)
        self.assertEqual(r2.active_mode, "video_player")
        self.assertFalse(r2.mode_switched)
        self.assertEqual(dispatched[-1], ("five", "video_player"))

    def test_reserved_gesture_cycles_modes_after_3s_hold(self):
        params = load_parameters()
        params["model"]["gate_enabled"] = False
        params["model"]["gesture_stable_frames"] = 2
        params["model"]["mode_switch_hold_seconds"] = 3.0
        pipe = GesturePipeline(params)
        pipe.mode_detector = VideoModeDetector(
            poll_interval=0.1,
            window_fn=lambda: ("Code", "main.py"),
        )

        class StubTracker:
            def process_all(self, frame, timestamp_ms=None):
                return ["thumbs_up"]

            def close(self):
                pass

        pipe.tracker = StubTracker()
        pipe.classifier.classify = lambda hand: hand
        pipe.history.push = lambda *a, **k: None
        pipe.pinch.update = lambda *a, **k: None
        pipe.zoom.update = lambda *a, **k: None
        pipe.interactions.handle_drag = lambda *a, **k: None
        pipe.dynamic.recognize = lambda *a, **k: None
        frame = np.zeros((100, 100, 3), dtype=np.uint8)

        first = pipe.process(frame, now=1.0)
        pending = pipe.process(frame, now=2.5)
        switched = pipe.process(frame, now=4.0)
        next_pending = pipe.process(frame, now=5.5)
        switched_again = pipe.process(frame, now=7.0)

        self.assertFalse(first.mode_switched)
        self.assertFalse(pending.mode_switched)
        self.assertEqual(pending.pending_gesture, "thumbs_up")
        self.assertEqual(pending.confirm_total, 3.0)
        self.assertAlmostEqual(pending.confirm_remaining, 1.5)
        self.assertTrue(switched.mode_switched)
        self.assertEqual(switched.active_mode, "applications")
        self.assertFalse(next_pending.mode_switched)
        self.assertEqual(next_pending.pending_gesture, "thumbs_up")
        self.assertAlmostEqual(next_pending.confirm_remaining, 1.5)
        self.assertTrue(switched_again.mode_switched)
        self.assertEqual(switched_again.active_mode, "video_player")

    def test_switch_gesture_rejects_used_gestures(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from Gui.user_settings import UserSettingsDialog

        app = QApplication.instance() or QApplication([])
        params = load_parameters()
        dlg = UserSettingsDialog(params)
        dlg._change_switch_gesture("two")  # already used
        self.assertEqual(dlg._switch_gesture, "thumbs_up")
        dlg._change_switch_gesture("one")  # used by permanent move_mouse
        self.assertEqual(dlg._switch_gesture, "thumbs_up")
        dlg._change_switch_gesture("rock")  # unused
        self.assertEqual(dlg._switch_gesture, "rock")
        dlg._change_move_gesture("rock")  # used by permanent switch
        self.assertEqual(dlg._move_gesture, "one")
        dlg._change_move_gesture("call_me")  # unused
        self.assertEqual(dlg._move_gesture, "call_me")

    def test_general_mode_does_not_fall_back_to_app_shortcuts(self):
        params = load_parameters()
        params["model"]["gate_enabled"] = False
        params["model"]["gesture_stable_frames"] = 1
        params["model"]["action_hold_seconds"] = 0.0
        params["system_actions"] = [{"gesture": "fist", "action": "none"}]
        params["applications"] = [{"gesture": "fist", "name": "Browser", "path": ""}]

        pipe = GesturePipeline(params)
        pipe.mode_detector = VideoModeDetector(
            poll_interval=0.1,
            window_fn=lambda: ("Desktop", ""),
        )
        dispatched = []
        pipe.dispatcher.dispatch_mode = lambda g, m: dispatched.append((g, m)) or True

        class StubTracker:
            def process_all(self, frame, timestamp_ms=None):
                return ["fist"]

            def close(self):
                pass

        pipe.tracker = StubTracker()
        pipe.classifier.classify = lambda hand: "fist"
        pipe.history.push = lambda *a, **k: None
        pipe.pinch.update = lambda *a, **k: None
        pipe.zoom.update = lambda *a, **k: None
        pipe.interactions.handle_drag = lambda *a, **k: None
        pipe.dynamic.recognize = lambda *a, **k: None

        result = pipe.process(np.zeros((100, 100, 3), dtype=np.uint8), now=1.0)

        self.assertEqual(result.active_mode, "system_actions")
        self.assertEqual(dispatched, [])


if __name__ == "__main__":
    unittest.main()
