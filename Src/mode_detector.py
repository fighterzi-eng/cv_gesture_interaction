"""Detect YouTube or a video player for a manual-mode suggestion."""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from typing import Callable, Tuple

VIDEO_KEYWORDS = (
    "vlc",
    "mpv",
    "youtube",
    "quicktime",
    "iina",
    "potplayer",
    "media player",
    "kmplayer",
)


def is_video_player_title(title: str, app_name: str = "") -> bool:
    """Return True if the active window title or app name matches a known video player."""
    combined = f"{app_name} {title}".strip().lower()
    if not combined:
        return False
    return any(kw in combined for kw in VIDEO_KEYWORDS)


def get_active_window_info() -> Tuple[str, str]:
    """Best-effort (app_name, window_title) lookup for the foreground window."""
    try:
        if sys.platform == "darwin":
            script = (
                'tell application "System Events"\n'
                '  set frontApp to first application process whose frontmost is true\n'
                '  set appName to name of frontApp\n'
                '  set winTitle to ""\n'
                '  try\n'
                '    set winTitle to name of front window of frontApp\n'
                '  end try\n'
                '  return appName & "|||" & winTitle\n'
                'end tell'
            )
            out = subprocess.check_output(
                ["osascript", "-e", script],
                stderr=subprocess.DEVNULL,
                timeout=0.5,
                text=True,
            ).strip()
            if "|||" in out:
                app_name, title = out.split("|||", 1)
                return app_name.strip(), title.strip()
            return out, ""

        if sys.platform == "win32":
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return "", ""
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return "", ""
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            return "", buf.value.strip()

        # Linux / X11 fallback
        out = subprocess.check_output(
            ["xdotool", "getactivewindow", "getwindowname"],
            stderr=subprocess.DEVNULL,
            timeout=0.5,
            text=True,
        ).strip()
        return "", out
    except Exception:
        return "", ""


def is_desktop_window(app_name: str, title: str, class_name: str = "") -> bool:
    """Return True if the foreground window is the OS desktop (not an open app)."""
    cls = (class_name or "").strip().lower()
    app = (app_name or "").strip().lower()
    ttl = (title or "").strip().lower()
    if cls in ("progman", "workerw", "shell_traywnd", "shell_secondarytraywnd"):
        return True
    if sys.platform == "win32":
        if cls == "" and ttl == "":
            return True
        if ttl == "program manager":
            return True
        return False
    if sys.platform == "darwin":
        return app == "finder" and ttl in ("", "desktop")
    if sys.platform.startswith("linux"):
        return ttl in ("", "desktop") and app in ("", "desktop", "nautilus", "pcmanfm")
    return False


def get_active_window_class() -> str:
    """Best-effort foreground window class name (Windows only)."""
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        return buf.value.strip()
    except Exception:
        return ""


class VideoModeDetector:
    """Throttled foreground-window check (video-player suggestion + desktop check).

    With background=True the slow window lookup (osascript / xdotool, up to 0.5 s) runs on a helper
    thread and the is_*_active() calls return the last known value immediately, so the vision loop
    never waits for it. background=False polls inline (used by tests).
    """

    def __init__(
        self,
        poll_interval: float = 1.0,
        window_fn: Callable[[], Tuple[str, str]] | None = None,
        class_fn: Callable[[], str] | None = None,
        background: bool = False,
    ):
        self.poll_interval = max(0.1, float(poll_interval))
        self._window_fn = window_fn or get_active_window_info
        self._class_fn = class_fn or get_active_window_class
        self.background = bool(background)
        self._last_poll = -1e9
        self._last_video = False
        self._last_desktop = False
        self._busy = False

    def _poll_now(self) -> None:
        try:
            app_name, title = self._window_fn()
            class_name = self._class_fn()
            self._last_video = is_video_player_title(title, app_name)
            self._last_desktop = is_desktop_window(app_name, title, class_name)
        except Exception:
            pass
        finally:
            self._busy = False

    def _refresh(self, now: float | None) -> None:
        now = time.monotonic() if now is None else now
        if (now - self._last_poll) < self.poll_interval or self._busy:
            return
        self._last_poll = now
        self._busy = True
        if self.background:
            threading.Thread(target=self._poll_now, name="GRASP-WindowPoll", daemon=True).start()
        else:
            self._poll_now()

    def is_video_active(self, now: float | None = None) -> bool:
        self._refresh(now)
        return self._last_video

    def is_desktop_active(self, now: float | None = None) -> bool:
        self._refresh(now)
        return self._last_desktop

    def reset(self) -> None:
        self._last_poll = -1e9
        self._last_video = False
        self._last_desktop = False
