"""Toast must follow the gesture: hold -> countdown, done -> brief confirmation, release -> gone."""
import os
import sys
import threading
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from PySide6.QtWidgets import QApplication

from Gui.controller import GestureGui
from Src.params import load_parameters

_app = QApplication.instance() or QApplication([])


def payload(**kw):
    base = dict(frame_img=None, masks=None, shapes=None, detection=None, fps=30.0, status="",
                active_mode="system_actions", mode_switched=False, video_suggestion=False,
                gesture=None, pending_gesture=None, action_text=None, action_done=False,
                confirm_remaining=0.0, confirm_total=0.0)
    base.update(kw)
    return base


class TestToast(unittest.TestCase):
    def setUp(self):
        self.gui = GestureGui(load_parameters(os.devnull))
        self.gui._backend = {"last_toast": None}

    def test_hold_then_release_hides_toast(self):
        g = self.gui
        g._on_frame_ready(payload(gesture="five", pending_gesture="five", action_text="Take screenshot",
                                  confirm_remaining=1.5, confirm_total=2.0))
        self.assertTrue(g.toast.isVisible())
        # user changes pose: new gesture not confirmed yet, nothing pending -> old toast must go
        g._on_frame_ready(payload(gesture="two", action_text=""))
        self.assertFalse(g.toast.isVisible())

    def test_release_hides_toast(self):
        g = self.gui
        g._on_frame_ready(payload(gesture="five", pending_gesture="five", action_text="x",
                                  confirm_remaining=1.0, confirm_total=2.0))
        self.assertTrue(g.toast.isVisible())
        g._on_frame_ready(payload())
        self.assertFalse(g.toast.isVisible())

    def test_done_toast_then_cleared(self):
        g = self.gui
        g._on_frame_ready(payload(gesture="five", action_text="Take screenshot", action_done=True))
        self.assertTrue(g.toast.isVisible())
        self.assertTrue(g.toast.done_active)
        g._on_frame_ready(payload())                      # still showing its short confirmation
        self.assertTrue(g.toast.isVisible())
        g.toast.hide_toast()                              # what its timer does after ~1 s
        self.assertFalse(g.toast.isVisible())

    def test_unknown_gesture_name_does_not_crash(self):
        self.gui.toast.show_gesture("not_a_gesture_id", "text", 1.0)

    def test_only_newest_payload_is_processed_but_events_survive(self):
        g = self.gui
        seen = []
        g._on_frame_ready = lambda d: seen.append(d)
        def vision_thread():                              # the real producer lives on another thread
            g._post_payload(payload(gesture="five", action_text="Do it", action_done=True, fps=1.0))
            g._post_payload(payload(fps=2.0))
            g._post_payload(payload(fps=3.0))

        t = threading.Thread(target=vision_thread)
        t.start()
        t.join()
        _app.processEvents()
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["fps"], 3.0)
        self.assertTrue(seen[0]["action_done"])           # one-shot event kept from the dropped frame
        self.assertEqual(seen[0]["gesture"], "five")


if __name__ == "__main__":
    unittest.main()
