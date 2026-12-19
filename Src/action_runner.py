"""Runs OS actions (keys, scroll, volume, screenshot, launching apps) off the vision thread.

pyautogui, subprocess and screenshots can block for hundreds of milliseconds. Running them on the
vision thread froze gesture recognition and the confirmation toast, so every action goes through one
worker thread instead. A single worker keeps actions in order and keeps pyautogui single-threaded.
"""
from __future__ import annotations

import queue
import threading
import traceback


class ActionRunner:
    def __init__(self, enabled: bool = True, max_pending: int = 8):
        self.enabled = bool(enabled)
        self._q: "queue.Queue" = queue.Queue(maxsize=max_pending)
        self._thread = None
        self._lock = threading.Lock()
        self._latest = {}                      # key -> newest (fn, args) not yet executed

    def run(self, fn, *args) -> bool:
        """Queue fn(*args). Returns True when queued (or the real result when synchronous)."""
        if not self.enabled:
            return bool(fn(*args))
        self._ensure_thread()
        try:
            self._q.put_nowait((fn, args))
        except queue.Full:                 # worker is busy: drop instead of building a backlog
            return False
        return True

    def run_latest(self, key: str, fn, *args) -> bool:
        """Like run(), but a newer call with the same key replaces one still waiting (cursor moves)."""
        if not self.enabled:
            return bool(fn(*args))
        self._ensure_thread()
        with self._lock:
            already_queued = key in self._latest
            self._latest[key] = (fn, args)
        if already_queued:
            return True
        try:
            self._q.put_nowait((self._run_latest, (key,)))
        except queue.Full:
            with self._lock:
                self._latest.pop(key, None)
            return False
        return True

    def _run_latest(self, key: str) -> None:
        with self._lock:
            job = self._latest.pop(key, None)
        if job is not None:
            job[0](*job[1])

    def _ensure_thread(self) -> None:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, name="GRASP-Actions", daemon=True)
                self._thread.start()

    def _loop(self) -> None:
        while True:
            job = self._q.get()
            if job is None:
                return
            fn, args = job
            try:
                fn(*args)
            except Exception:
                traceback.print_exc()

    def close(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            try:
                self._q.put_nowait(None)
            except queue.Full:
                pass
