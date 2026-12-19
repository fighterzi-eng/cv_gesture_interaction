"""GestureGui: creates all windows and wires them to the parameters.
This is the only object the rest of the project needs to talk to."""
from __future__ import annotations

import copy
import threading
import time
import sys
from PySide6.QtCore import QObject, QPoint, Signal
from PySide6.QtGui import QGuiApplication, QImage

from Gui.dev_settings import DeveloperSettingsDialog
from Gui.overlay import CameraPreviewWindow, GestureMapWindow, HudWindow, ToastWindow
from Src.params import load_parameters, save_parameters
from Gui.user_settings import UserSettingsDialog


class GestureGui(QObject):
    parametersApplied = Signal(dict)
    quitRequested = Signal()
    _frameReady = Signal(object)
    _statusReady = Signal(str)

    def __init__(self, params=None):
        super().__init__()
        self.params = params or load_parameters()
        locked = lambda: self.params["general"]["lock_windows"]

        self.hud, self.gmap = HudWindow(), GestureMapWindow()
        self.preview, self.toast = CameraPreviewWindow(), ToastWindow()
        self.user_dlg = UserSettingsDialog(self.params)
        self.dev_dlg = DeveloperSettingsDialog(self.params)

        for w in (self.hud, self.gmap, self.preview, self.toast):
            w.enable_drag(locked)

        self.hud.userSettingsRequested.connect(lambda: self._open("user"))
        self.hud.developerSettingsRequested.connect(lambda: self._open("dev"))
        self.hud.quitRequested.connect(self.quitRequested)
        self.user_dlg.applied.connect(self._on_applied)
        self.dev_dlg.applied.connect(self._on_applied)
        self.toast.switchModeRequested.connect(self._switch_active_mode)
        self.user_dlg.closed.connect(self._dialog_closed)
        self.dev_dlg.closed.connect(self._dialog_closed)
        self.user_dlg.modeChanged.connect(lambda m: self.gmap.set_legend(m, self.params))
        self.hud.moved.connect(lambda p: self._remember("hud_pos", p))
        self.preview.moved.connect(lambda p: self._remember("camera_pos", p))
        self.gmap.moved.connect(lambda p: self._remember("map_pos", p))
        self._backend = None
        self._payload_lock = threading.Lock()
        self._payload = None          # newest vision result waiting for the GUI thread
        self._payload_posted = False
        self._preview_visible = False
        self._dev_visible = False
        self._frameReady.connect(self._drain_payload)
        self._statusReady.connect(self.set_test_status)
        self._apply_params()

    def show(self):
        scr = QGuiApplication.primaryScreen().availableGeometry()
        w = self.params["windows"]
        self.hud.move(self._pos(w["hud_pos"], QPoint(scr.left() + 24, scr.top() + 24)))
        self.preview.move(
            self._pos(
                w["camera_pos"],
                QPoint(scr.right() - self.preview.width() - 24, scr.top() + 24),
            )
        )
        self.gmap.move(
            self._pos(w["map_pos"], QPoint(scr.left() + 24, scr.top() + 24 + 80))
        )
        self.hud.show()
        self._update_map_visibility()
        self._update_preview_visibility()

    def set_frame(self, img: QImage):
        if self.preview.isVisible():
            self.preview.view.set_frame(img)
        if self.dev_dlg.isVisible():
            self.dev_dlg.view.set_frame(img)

    def set_mask(self, img: QImage):
        if self.dev_dlg.isVisible():
            self.dev_dlg.test.set_masks(hand=img)

    def set_masks(self, skin=None, motion=None, hand=None):
        if self.dev_dlg.isVisible():
            self.dev_dlg.test.set_masks(skin, motion, hand)

    def set_test_status(self, text: str):
        if self.dev_dlg.isVisible():
            self.dev_dlg.test.set_status(text)

    def set_fps(self, fps: float):
        if self.preview.isVisible():
            self.preview.view.set_fps(fps)
        if self.dev_dlg.isVisible():
            self.dev_dlg.view.set_fps(fps)

    def set_shapes(self, contours=None, lines=None, points=None):
        if self.preview.isVisible():
            self.preview.view.set_shapes(contours, lines, points)
        if self.dev_dlg.isVisible():
            self.dev_dlg.view.set_shapes(contours, lines, points)

    def set_detection(self, box=None, landmarks=None, confidence=None, label=""):
        if self.preview.isVisible():
            self.preview.view.set_detection(box, landmarks, confidence, label)
        if self.dev_dlg.isVisible():
            self.dev_dlg.view.set_detection(box, landmarks, confidence, label)

    def set_mode(self, mode=None):
        selected = mode or self.params["general"].get("active_mode", "system_actions")
        self.gmap.set_legend(selected, self.params)

    def show_gesture(self, gesture_id, action_text, hold_seconds):
        if self.params["general"]["show_confirmation"]:
            self.toast.show_gesture(gesture_id, action_text, hold_seconds)

    def update_countdown(self, remaining):
        self.toast.set_remaining(remaining)

    def hide_gesture(self):
        self.toast.hide_toast()

    @staticmethod
    def _pos(saved, default):
        if saved:
            p = QPoint(*saved)
            for s in QGuiApplication.screens():
                if s.availableGeometry().contains(p):
                    return p
        return default

    def _remember(self, key, pos):
        self.params["windows"][key] = [pos.x(), pos.y()]

    def save_now(self):
        save_parameters(self.params)

    def _open(self, which):
        dlg, other = (
            (self.user_dlg, self.dev_dlg)
            if which == "user"
            else (self.dev_dlg, self.user_dlg)
        )
        other.hide()
        dlg.open_dialog()
        self.hud.set_active_item(which)
        self.hud.raise_()
        self._update_preview_visibility()

    def _dialog_closed(self):
        if not (self.user_dlg.isVisible() or self.dev_dlg.isVisible()):
            self.hud.set_menu_open(False)
        self._apply_params()
        self._update_preview_visibility()

    def _on_applied(self, _):
        self._apply_params()
        if self._backend:
            self._apply_backend()
        self.parametersApplied.emit(self.params)

    def _update_map_visibility(self):
        on = self.params["general"]["show_gesture_map"]
        self.gmap.setVisible(on and self.hud.isVisible())

    def _update_preview_visibility(self):
        show = (
            not self.params["general"]["hide_camera"]
            and not self.dev_dlg.isVisible()
        )
        self.preview.setVisible(show and self.hud.isVisible())
        self._preview_visible = self.preview.isVisible()
        self._dev_visible = self.dev_dlg.isVisible()

    def _apply_params(self):
        c = self.params["camera"]
        for v in (self.preview.view, self.dev_dlg.view):
            v.set_options(
                c["show_fps"],
                c["show_landmarks"],
                c["show_hand_box"],
                c.get("show_classic_points", True),
                c.get("show_classic_outline", True),
            )
        self.gmap.set_legend(
            self.params["general"].get("active_mode", "system_actions"),
            self.params,
        )
        self._update_map_visibility()
        self._update_preview_visibility()

    def start_backend(self):
        """Start threaded camera capture and vision processing off the GUI thread."""
        import cv2
        from Gui.widgets import bgr_to_qimage, gray_to_qimage
        from Src.gesture_pipeline import GesturePipeline

        try:
            pipeline = GesturePipeline(copy.deepcopy(self.params))
        except Exception as exc:
            pipeline = None
            self.set_test_status(f"Pipeline init error: {exc}")

        self._backend = {
            "cv2": cv2,
            "pipeline": pipeline,
            "to_img": bgr_to_qimage,
            "to_gray": gray_to_qimage,
            "last_toast": None,
            "stop_event": threading.Event(),
            "frame_lock": threading.Lock(),
            "frame_event": threading.Event(),
            "latest_frame": None,
            "cam_lock": threading.Lock(),
            "cam_cfg": self._camera_config(self.params),
            "reconfig_lock": threading.Lock(),
            "pending_params": None,
            "cam_thread": None,
            "vision_thread": None,
        }
        cam_thread = threading.Thread(target=self._camera_loop, name="GRASP-Camera", daemon=True)
        vision_thread = threading.Thread(target=self._vision_loop, name="GRASP-Vision", daemon=True)
        self._backend["cam_thread"] = cam_thread
        self._backend["vision_thread"] = vision_thread
        cam_thread.start()
        vision_thread.start()

    @staticmethod
    def _camera_config(params: dict) -> tuple:
        c = params["camera"]
        return (
            int(c["index"]),
            int(c.get("width", 640)),
            int(c.get("height", 480)),
            bool(c["auto_white_balance"]),
            bool(c["auto_exposure"]),
        )

    def _open_camera_handle(self, cfg: tuple):
        cv2 = self._backend["cv2"]
        idx, width, height, auto_wb, auto_exp = cfg
        if sys.platform.startswith("linux"):
            cap = cv2.VideoCapture(idx, cv2.CAP_V4L2)
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        else:
            cap = cv2.VideoCapture(idx)
        if not cap or not cap.isOpened():
            if cap:
                cap.release()
            return None
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        cap.set(cv2.CAP_PROP_AUTO_WB, 1 if auto_wb else 0)
        cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.75 if auto_exp else 0.25)
        return cap

    def _camera_loop(self):
        b = self._backend
        cv2 = b["cv2"]
        stop_event = b["stop_event"]
        cap = None
        active_cfg = None

        try:
            while not stop_event.is_set():
                with b["cam_lock"]:
                    desired_cfg = b["cam_cfg"]

                if cap is None or not cap.isOpened() or desired_cfg != active_cfg:
                    if cap is not None:
                        cap.release()
                    cap = self._open_camera_handle(desired_cfg)
                    active_cfg = desired_cfg
                    if cap is None:
                        self._statusReady.emit(
                            "Camera unavailable — check the camera index and connection."
                        )
                        stop_event.wait(2.0)
                        continue

                ok, frame = cap.read()
                if not ok:
                    cap.release()
                    cap = None
                    stop_event.wait(0.05)
                    continue

                flipped = cv2.flip(frame, 1)
                with b["frame_lock"]:
                    b["latest_frame"] = flipped
                b["frame_event"].set()
        finally:
            if cap is not None:
                cap.release()


    def _vision_loop(self):
        b = self._backend
        stop_event = b["stop_event"]
        frame_event = b["frame_event"]
        last_t = time.monotonic()
        fps = 0.0

        try:
            if b["pipeline"] is not None:
                try:
                    b["pipeline"]._ensure_tracker()          # load MediaPipe now, not on the first gesture
                except Exception as exc:
                    self._statusReady.emit(f"Model load error: {exc}")
            while not stop_event.is_set():
                if not frame_event.wait(timeout=0.1):
                    continue

                frame_event.clear()

                if stop_event.is_set():
                    break

                with b["frame_lock"]:
                    frame = b["latest_frame"]
                    b["latest_frame"] = None

                if frame is None:
                    continue

                with b["reconfig_lock"]:
                    pending = b["pending_params"]
                    b["pending_params"] = None

                if pending is not None:
                    try:
                        if b["pipeline"] is None:
                            from Src.gesture_pipeline import GesturePipeline
                            b["pipeline"] = GesturePipeline(pending)
                        else:
                            b["pipeline"].reconfigure(pending)
                    except Exception as exc:
                        self._statusReady.emit(f"Config error: {exc}")

                pipeline = b["pipeline"]

                if pipeline is None:
                    continue

                dev_vis = self._dev_visible
                prev_vis = self._preview_visible

                try:
                    result = pipeline.process(frame, need_visuals=dev_vis)
                except Exception as exc:
                    self._statusReady.emit(f"Pipeline error: {exc}")
                    continue

                now = time.monotonic()
                fps = 0.9 * fps + 0.1 / max(now - last_t, 1e-3)
                last_t = now

            # Safely retrieve observation.
                obs = getattr(result, "observation", None)

            # Frame preview.
                frame_img = None
                if prev_vis or dev_vis:
                    try:
                        frame_img = b["to_img"](frame)
                    except Exception as exc:
                        print(f"[GUI] Frame conversion error: {exc}")

            # Safely retrieve observation masks.
                masks = None
                if dev_vis and obs is not None:
                    try:
                        skin = getattr(obs, "skin", None)
                        seed = getattr(obs, "seed", None)
                        mask = getattr(obs, "mask", None)

                        if skin is not None and seed is not None and mask is not None:
                            masks = (
                            b["to_gray"](skin),
                            b["to_gray"](seed),
                            b["to_gray"](mask),
                        )
                    except Exception as exc:
                        print(f"[GUI] Mask conversion error: {exc}")

            # Safely retrieve visualization geometry.
                shapes = None

                if (prev_vis or dev_vis) and obs is not None:
                    try:
                        contours = getattr(obs, "contours", None) or []
                        lines = getattr(obs, "lines", None) or []
                        points = getattr(obs, "points", None) or []

                        if contours or lines or points:
                            shapes = (contours, lines, points)

                    except Exception as exc:
                        print(f"[GUI] Shape extraction error: {exc}")

            # Hand detection.
                hand = getattr(result, "hand", None)

                detection = None
                if hand is not None:
                    try:
                        detection = (
                        hand.bbox(),
                        hand.xy(),
                        hand.score,
                        hand.handedness,
                    )
                    except Exception as exc:
                        print(f"[GUI] Detection extraction error: {exc}")

            # Status information.
                status = ""

                if dev_vis:
                    if obs is not None:
                        try:
                            status = obs.describe()
                        except Exception:
                            status = "Observation available"
                    else:
                        status = "No observation"

                    error = getattr(result, "error", None)
                    gate_active = getattr(result, "gate_active", False)
                    active_mode = getattr(result, "active_mode", "system_actions")
                    mode_label = {
                        "system_actions": "General",
                        "applications": "App shortcuts",
                        "video_player": "Video player",
                    }.get(active_mode, active_mode)
                    status += f" | mode: {mode_label}"

                    if error:
                        status += f" | model: {error}"
                    else:
                        status += " | model active" if gate_active else " | model gated"

                    gesture = getattr(result, "gesture", None)
                    if gesture:
                        status += f" | gesture: {gesture}"
                    action_text = getattr(result, "action_text", "")
                    if action_text:
                        status += f" | action: {action_text}"
                    remaining = getattr(result, "confirm_remaining", 0.0)
                    if remaining > 0:
                        status += f" | hold: {remaining:.1f}s"

            # Emit a complete, GUI-safe payload.
                self._post_payload({
                "frame_img": frame_img,
                "masks": masks,
                "shapes": shapes,
                "detection": detection,
                "fps": fps,
                "status": status,
                "active_mode": getattr(result, "active_mode", "system_actions"),
                "mode_switched": getattr(result, "mode_switched", False),
                "video_suggestion": getattr(result, "video_suggestion", False),
                "gesture": getattr(result, "gesture", None),
                "pending_gesture": getattr(result, "pending_gesture", None),
                "action_text": getattr(result, "action_text", None),
                "action_done": getattr(result, "action_done", False),
                "confirm_remaining": getattr(result, "confirm_remaining", 0.0),
                "confirm_total": getattr(result, "confirm_total", 0.0),
            })

        finally:
            if b["pipeline"] is not None:
                b["pipeline"].close()


    # Only the newest result is kept for the GUI thread. Previously every frame was queued, so when the
    # GUI was slower than the camera the queue grew and toasts/previews showed seconds-old state.
    _STICKY_KEYS = ("mode_switched", "video_suggestion", "action_done")

    def _post_payload(self, data: dict):
        with self._payload_lock:
            old = self._payload
            if old is not None:                      # never lose one-shot events from a dropped frame
                for key in self._STICKY_KEYS:
                    if old.get(key) and not data.get(key):
                        data[key] = old[key]
                        if key == "action_done" and not data.get("action_text"):
                            data["action_text"] = old.get("action_text")
                            data["gesture"] = old.get("gesture")
            self._payload = data
            if self._payload_posted:
                return
            self._payload_posted = True
        self._frameReady.emit(None)

    def _drain_payload(self, _=None):
        with self._payload_lock:
            data, self._payload = self._payload, None
            self._payload_posted = False
        if data is not None:
            try:
                self._on_frame_ready(data)
            except Exception:
                import traceback
                traceback.print_exc()

    def stop_backend(self):
        if not self._backend:
            return
        b = self._backend
        b["stop_event"].set()
        b["frame_event"].set()
        for key in ("vision_thread", "cam_thread"):
            t = b.get(key)
            if t is not None and t.is_alive():
                t.join(timeout=2.0)

    def _apply_backend(self):
        if not self._backend:
            return
        self.save_now()
        b = self._backend
        with b["cam_lock"]:
            b["cam_cfg"] = self._camera_config(self.params)
        with b["reconfig_lock"]:
            b["pending_params"] = copy.deepcopy(self.params)
        b["last_toast"] = None

    def _on_frame_ready(self, data: dict):
        b = self._backend
        if not b:
            return

        if data["frame_img"] is not None:
            self.set_frame(data["frame_img"])

        if self._dev_visible:
            if data["masks"] is not None:
                self.set_masks(*data["masks"])
            else:
                self.set_masks()

        if data["shapes"] is not None:
            self.set_shapes(*data["shapes"])
        else:
            self.set_shapes()

        if data["detection"] is not None:
            self.set_detection(*data["detection"])
        else:
            self.set_detection()

        active_mode = data.get("active_mode", "system_actions")
        if data.get("mode_switched"):
            self.params["general"]["active_mode"] = active_mode
            self.user_dlg.set_active_mode(active_mode)
            self.toast.hide_toast()
            b["last_toast"] = None
            self.save_now()
            self.gmap.set_legend(active_mode, self.params)
        elif active_mode != self.gmap.mode:
            self.gmap.set_legend(active_mode, self.params)

        self.set_fps(data["fps"])
        if data["status"]:
            self.set_test_status(data["status"])

        if data.get("video_suggestion") and not data.get("mode_switched"):
            self.toast.show_video_suggestion()
            b["last_toast"] = None
            return

        pending = data["pending_gesture"]
        gesture = data["gesture"]
        action_text = data["action_text"]
        hold_total = data.get("confirm_total") or self._mode_hold_seconds(active_mode)
        if pending and action_text:
            # holding: show the countdown; restart the toast if the hold timer restarted
            prev_rem = b.get("last_remaining")
            if b["last_toast"] != pending or (prev_rem is not None and data["confirm_remaining"] > prev_rem + 0.1):
                self.show_gesture(pending, action_text, hold_total)
                b["last_toast"] = pending
            b["last_remaining"] = data["confirm_remaining"]
            self.update_countdown(data["confirm_remaining"])
        elif data.get("action_done") and gesture and action_text:
            # action fired: brief confirmation, then it hides by itself
            if self.params["general"]["show_confirmation"]:
                self.toast.show_done(gesture, action_text)
            b["last_toast"] = None
            b["last_remaining"] = None
        else:
            # released / changed gesture / nothing pending: cancel the hold toast right away
            b["last_toast"] = None
            b["last_remaining"] = None
            if not self.toast.video_suggestion_active and not self.toast.done_active:
                self.hide_gesture()

    def _mode_hold_seconds(self, mode):
        key = {
            "applications": "applications_hold_seconds",
            "video_player": "video_player_hold_seconds",
        }.get(mode, "action_hold_seconds")
        return max(0.05, float(self.params["model"].get(key, 2.0)))

    def _switch_active_mode(self, mode):
        if mode not in ("system_actions", "applications", "video_player"):
            return
        self.params["general"]["active_mode"] = mode
        self.params["general"]["auto_video_mode"] = False
        self.user_dlg.set_active_mode(mode)
        self.gmap.set_legend(mode, self.params)
        if self._backend:
            self._apply_backend()
        else:
            self.save_now()