"""Map recognized gestures to operating-system input actions (no GUI dependency).

Supported platforms: Windows, macOS, Linux (X11 fully; Wayland partially).

Setup per platform
------------------
All:      pip install pyautogui pillow
Windows:  nothing else needed.
macOS:    grant Accessibility + Screen Recording permission to your terminal/IDE
          (System Settings > Privacy & Security).
Linux:    use an X11 session ("Ubuntu on Xorg"), then:
              sudo apt install python3-tk python3-dev scrot
          Volume uses wpctl, pactl or amixer (whichever is installed).

Run `python action_dispatcher.py` to print a diagnostic report for your machine.
"""
#everything works fine and its mostly independant dont touch again
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")


def _is_wayland() -> bool:
    if not IS_LINUX:
        return False
    return (
        os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
        or bool(os.environ.get("WAYLAND_DISPLAY"))
    ) and not os.environ.get("DISPLAY_FORCE_X11")


def _enable_windows_dpi_awareness() -> None:
    """Avoid wrong cursor positions on scaled (high-DPI) Windows displays."""
    if not IS_WINDOWS:
        return
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


class ActionDispatcher:
    ACTIONS = {
        "move_mouse": "Move mouse",
        "left_click": "Left click",
        "right_click": "Right click",
        "double_click": "Double click",
        "scroll_up": "Scroll up",
        "scroll_down": "Scroll down",
        "take_screenshot": "Take screenshot",
        "press_enter": "Press Enter",
        "press_escape": "Press Escape",
        "press_space": "Press Space",
        "copy": "Copy (Ctrl+C)",
        "paste": "Paste (Ctrl+V)",
        "volume_up": "Volume up",
        "volume_down": "Volume down",
        "drag": "Drag & drop",
        "zoom": "Pinch zoom",
        "none": "No action",
    }

    DEFAULT_VOLUME_STEP = 5  # percent per gesture

    def __init__(self, params: dict, cursor_margin: float = 0.12, cursor_smoothing: float = 0.35):
        self.cursor_margin = max(0.0, min(0.4, float(cursor_margin)))
        self.cursor_smoothing = max(0.05, min(1.0, float(cursor_smoothing)))
        self.update(params)
        self._pyautogui = None
        self._smooth_cursor: Optional[tuple[float, float]] = None
        self._warned_wayland = False
        _enable_windows_dpi_awareness()
        self._warn_if_wayland()

    # ------------------------------------------------------------------
    # Setup / config
    # ------------------------------------------------------------------
    def reset_cursor(self) -> None:
        self._smooth_cursor = None

    def update(self, params: dict) -> None:
        self.params = params
        input_config = params.get("input", {})
        if not isinstance(input_config, dict):
            input_config = {}
        try:
            margin = float(input_config.get("cursor_margin", 0.12))
        except (TypeError, ValueError):
            margin = 0.12
        try:
            smoothing = float(input_config.get("cursor_smoothing", 0.35))
        except (TypeError, ValueError):
            smoothing = 0.35
        self.cursor_margin = max(0.0, min(0.4, margin))
        self.cursor_smoothing = max(0.05, min(1.0, smoothing))

    def _general(self, key: str, default):
        return (self.params or {}).get("general", {}).get(key, default)

    def _warn_if_wayland(self) -> None:
        if self._warned_wayland or not _is_wayland():
            return
        self._warned_wayland = True
        print(
            "Warning: Wayland session detected. pyautogui needs X11 to move the mouse, "
            "send keys and take screenshots. Log in with 'Ubuntu on Xorg' (or your "
            "distro's X11 session) for reliable behavior."
        )

    def mapping_for(self, gesture: str) -> Optional[dict]:
        item = next(
            (
                item
                for item in self.params.get("system_actions", [])
                if item.get("gesture") == gesture
            ),
            None,
        )
        if item is not None:
            return item
        ext_action = self.params.get("gestures", {}).get("actions", {}).get(gesture)
        if ext_action:
            return {"gesture": gesture, "action": ext_action}
        return None

    def describe(self, gesture: str) -> str:
        item = self.mapping_for(gesture)

        if not item:
            return "No action mapped"

        return self.ACTIONS.get(
            item.get("action", "none"),
            "No action",
        )

    def _input(self):
        if self._pyautogui is None:
            try:
                import pyautogui
            except ImportError as exc:
                raise RuntimeError(
                    "Install pyautogui to control the mouse and keyboard."
                ) from exc
            except Exception as exc:  # e.g. no DISPLAY on Linux, missing Xlib/tkinter
                raise RuntimeError(
                    f"pyautogui could not start ({exc}). On Linux make sure you are in an "
                    "X11 session and have python3-tk installed."
                ) from exc

            self._pyautogui = pyautogui
            self._pyautogui.PAUSE = 0

        return self._pyautogui

    KEY_MAP = {
        "space": "space",
        "→": "right",
        "right": "right",
        "←": "left",
        "left": "left",
        "↑": "up",
        "up": "up",
        "↓": "down",
        "down": "down",
        "enter": "enter",
        "esc": "esc",
        "escape": "esc",
    }

    def _normalize_key(self, key: str) -> str:
        raw = (key or "").strip()
        return self.KEY_MAP.get(raw.lower(), raw.lower())

    DESKTOP_NAV_ACTIONS = ("move_mouse", "left_click", "right_click")
    
    def mapping_for_mode(self, gesture: str, mode: str = "system_actions") -> Optional[dict]:
        if mode == "video_player":
            sys_item = self.mapping_for(gesture)
            if sys_item and sys_item.get("action") in self.DESKTOP_NAV_ACTIONS:
                return sys_item
            return next(
                (item for item in self.params.get("video_player", [])
                 if item.get("gesture") == gesture),
                None,
            )
        if mode == "applications":
            return next(
                (item for item in self.params.get("applications", [])
                 if item.get("gesture") == gesture),
                None,
            )
        return self.mapping_for(gesture)

    def describe_mode(self, gesture: str, mode: str = "system_actions") -> str:
        if mode == "video_player":
            sys_item = self.mapping_for(gesture)
            if sys_item and sys_item.get("action") in self.DESKTOP_NAV_ACTIONS:
                return self.describe(gesture)
            item = self.mapping_for_mode(gesture, mode)
            if not item:
                return "No video shortcut"
            return f"{item.get('action', 'Key')} ({item.get('key', '')})"
        if mode == "applications":
            item = self.mapping_for_mode(gesture, mode)
            if not item:
                return "No app shortcut"
            return f"Open {item.get('name', 'app')}"
        return self.describe(gesture)

    def dispatch_mode(self, gesture: str, mode: str = "system_actions") -> bool:
        if mode == "video_player":
            sys_item = self.mapping_for(gesture)
            if sys_item and sys_item.get("action") in self.DESKTOP_NAV_ACTIONS:
                return self.dispatch(gesture)
            item = self.mapping_for_mode(gesture, mode)
            if not item:
                return False
            parts = [part.strip() for part in (item.get("key") or "").split("+")]
            key = self._normalize_key(parts[-1]) if parts else ""
            if not key:
                return False
            modifiers = [self._normalize_key(part) for part in parts[:-1] if part]
            if modifiers:
                self._input().hotkey(*modifiers, key)
            else:
                self._input().press(key)
            return True
        if mode == "applications":
            item = self.mapping_for_mode(gesture, mode)
            if not item:
                return False
            return self.launch_app(item.get("name", ""), item.get("path", ""))
        return self.dispatch(gesture)

    def launch_app(self, name: str, path: str = "") -> bool:
        target = (path or "").strip()
        app_name = (name or "").strip()
        if target:
            p = Path(target).expanduser()
            if sys.platform == "darwin" and p.suffix == ".app":
                subprocess.Popen(["open", str(p)])
                return True
            if p.exists():
                subprocess.Popen([str(p)])
                return True
            found = shutil.which(target)
            if found:
                subprocess.Popen([found])
                return True
            return False
        if not app_name:
            return False
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-a", app_name])
            return True
        found = shutil.which(app_name.lower())
        if found:
            subprocess.Popen([found])
            return True
        return False

    def dispatch(self, gesture: str) -> bool:
        item = self.mapping_for(gesture)
        action = item.get("action", "none") if item else "none"
        return self.execute_action(action)

    # ------------------------------------------------------------------
    # Platform helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _shortcut_modifier() -> str:
        """Modifier for copy/paste: Cmd on macOS, Ctrl elsewhere."""
        return "command" if IS_MAC else "ctrl"

    def _zoom_modifier(self) -> str:
        """Modifier held while scrolling to zoom. Override with general.zoom_modifier."""
        return str(self._general("zoom_modifier", "ctrl"))

    @staticmethod
    def _run(cmd: list[str]) -> bool:
        try:
            result = subprocess.run(cmd, check=False, capture_output=True)
        except Exception:
            return False
        return result.returncode == 0

    def _volume_step(self) -> int:
        try:
            return max(1, min(50, int(self._general("volume_step", self.DEFAULT_VOLUME_STEP))))
        except (TypeError, ValueError):
            return self.DEFAULT_VOLUME_STEP

    def _change_volume(self, delta: int) -> bool:
        """Change system volume by `delta` percent. Returns True if something succeeded."""
        amount = abs(delta)
        up = delta > 0

        if IS_LINUX:
            sign = "+" if up else "-"
            candidates: list[list[str]] = []
            if shutil.which("wpctl"):  # PipeWire (default on recent Ubuntu/Fedora)
                candidates.append(
                    [
                        "wpctl",
                        "set-volume",
                        "-l",
                        "1.0",
                        "@DEFAULT_AUDIO_SINK@",
                        f"{amount}%{sign}",
                    ]
                )
            if shutil.which("pactl"):  # PulseAudio / pipewire-pulse
                candidates.append(
                    ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{sign}{amount}%"]
                )
            if shutil.which("amixer"):  # ALSA
                candidates.append(["amixer", "-D", "pulse", "sset", "Master", f"{amount}%{sign}"])
                candidates.append(["amixer", "sset", "Master", f"{amount}%{sign}"])

            for cmd in candidates:
                if self._run(cmd):
                    return True
            print("Volume control failed: no working wpctl, pactl or amixer found.")
            return False

        if IS_MAC:
            script = (
                "set v to (output volume of (get volume settings)) + "
                f"{delta}\n"
                "if v > 100 then set v to 100\n"
                "if v < 0 then set v to 0\n"
                "set volume output volume v"
            )
            return self._run(["osascript", "-e", script])

        if IS_WINDOWS:
            pg = self._input()
            key = "volumeup" if up else "volumedown"
            for _ in range(max(1, amount // 2)):  # each press is about 2%
                pg.press(key)
            return True

        return False

    def _native_screenshot_commands(self, target: Path) -> list[list[str]]:
        path = str(target)
        if IS_MAC:
            return [["screencapture", "-x", path]]
        if IS_LINUX:
            commands = [
                ["scrot", path],
                ["gnome-screenshot", "-f", path],
                ["import", "-window", "root", path],  # ImageMagick
                ["spectacle", "-b", "-n", "-o", path],  # KDE
            ]
            if _is_wayland():
                commands.insert(0, ["grim", path])  # wlroots-based Wayland compositors
            else:
                commands.append(["grim", path])
            return commands
        return []

    def _take_screenshot(self) -> bool:
        folder = Path(self._general("screenshot_dir", "screenshots"))

        if not folder.is_absolute():
            folder = Path(__file__).resolve().parent.parent / folder

        folder.mkdir(parents=True, exist_ok=True)

        filename = datetime.now().strftime("screenshot_%Y%m%d_%H%M%S_%f.png")
        target = folder / filename
        errors: list[str] = []

        # 1) pyautogui (uses Pillow / scrot / screencapture internally)
        try:
            self._input().screenshot().save(str(target))
            print(f"Screenshot saved: {target}")
            return True
        except Exception as exc:
            errors.append(f"pyautogui: {exc}")

        # 2) Pillow ImageGrab directly
        try:
            from PIL import ImageGrab

            ImageGrab.grab().save(str(target))
            print(f"Screenshot saved: {target}")
            return True
        except Exception as exc:
            errors.append(f"ImageGrab: {exc}")

        # 3) Native command-line tools
        for cmd in self._native_screenshot_commands(target):
            if shutil.which(cmd[0]) and self._run(cmd) and target.exists():
                print(f"Screenshot saved: {target}")
                return True

        print("Screenshot failed. " + " | ".join(errors))
        if IS_LINUX:
            print("Hint: install scrot (sudo apt install scrot) and use an X11 session.")
        elif IS_MAC:
            print("Hint: grant Screen Recording permission to your terminal/IDE.")
        return False

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def execute_action(self, action: str) -> bool:
        if action in ("none", "move_mouse"):
            return False

        if action == "volume_up":
            return self._change_volume(self._volume_step())

        if action == "volume_down":
            return self._change_volume(-self._volume_step())

        if action == "take_screenshot":
            return self._take_screenshot()

        pg = self._input()

        if action == "left_click":
            pg.click()

        elif action == "right_click":
            pg.click(button="right")

        elif action == "double_click":
            pg.doubleClick()

        elif action == "scroll_up":
            pg.scroll(3)

        elif action == "scroll_down":
            pg.scroll(-3)

        elif action == "press_enter":
            pg.press("enter")

        elif action == "press_escape":
            pg.press("esc")

        elif action == "press_space":
            pg.press("space")

        elif action == "copy":
            pg.hotkey(self._shortcut_modifier(), "c")

        elif action == "paste":
            pg.hotkey(self._shortcut_modifier(), "v")

        else:
            return False

        return True

    def move_cursor(self, hand, frame_size) -> bool:
        if hand is None or len(hand.points) <= 8:
            return False

        pg = self._input()
        width, height = pg.size()
        if width < 3 or height < 3:
            return False

        raw_x = float(hand.points[8][0])
        raw_y = float(hand.points[8][1])
        return self.move_normalized(raw_x, raw_y)

    def move_normalized(self, raw_x: float, raw_y: float) -> bool:
        pg = self._input()
        width, height = pg.size()
        if width < 3 or height < 3:
            return False

        # Map active camera area [margin, 1 - margin] -> [0, 1] so edges are reachable.
        m = self.cursor_margin
        span = max(1e-4, 1.0 - 2.0 * m)
        norm_x = max(0.0, min(1.0, (raw_x - m) / span))
        norm_y = max(0.0, min(1.0, (raw_y - m) / span))

        if self._smooth_cursor is None:
            sx, sy = norm_x, norm_y
        else:
            a = self.cursor_smoothing
            sx = a * norm_x + (1.0 - a) * self._smooth_cursor[0]
            sy = a * norm_y + (1.0 - a) * self._smooth_cursor[1]
        self._smooth_cursor = (sx, sy)

        # Keep a 1px margin from screen edges to avoid triggering pyautogui's (0, 0) failsafe.
        px = max(1, min(width - 2, int(round(sx * (width - 1)))))
        py = max(1, min(height - 2, int(round(sy * (height - 1)))))

        pg.moveTo(px, py, duration=0)
        return True

    def mouse_down(self) -> bool:
        self._input().mouseDown()
        return True

    def mouse_up(self) -> bool:
        self._input().mouseUp()
        return True

    def zoom_step(self, ticks: int) -> bool:
        if ticks == 0:
            return False
        pg = self._input()
        mod = self._zoom_modifier()
        # Windows scroll units are 120 per notch; Linux (X11 button 4/5) and macOS use 1.
        scale = 120 if IS_WINDOWS else 1
        pg.keyDown(mod)
        try:
            pg.scroll(int(ticks) * scale)
        finally:
            pg.keyUp(mod)
        return True

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------
    def diagnose(self) -> None:
        print(f"Platform:        {sys.platform}")
        if IS_LINUX:
            print(f"Session type:    {os.environ.get('XDG_SESSION_TYPE', 'unknown')}")
            print(f"DISPLAY:         {os.environ.get('DISPLAY', '(not set)')}")
            for tool in ("wpctl", "pactl", "amixer", "scrot", "gnome-screenshot", "grim"):
                print(f"{tool:<16} {'found' if shutil.which(tool) else 'missing'}")
        elif IS_MAC:
            for tool in ("osascript", "screencapture"):
                print(f"{tool:<16} {'found' if shutil.which(tool) else 'missing'}")
        try:
            pg = self._input()
            print(f"pyautogui:       OK, screen size {pg.size()}")
        except Exception as exc:
            print(f"pyautogui:       FAILED ({exc})")


if __name__ == "__main__":
    ActionDispatcher({}).diagnose()