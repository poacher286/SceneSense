"""Drop-oldest latest-frame slot (SS-010 T2).

One-slot holder between the capture thread and the AI thread: a scene
recognizer gains nothing from stale frames, so put() replaces the unconsumed
frame and counts the drop instead of queueing.
"""

import threading
import time


class LatestFrameSlot:
    def __init__(self):
        self._cond = threading.Condition()
        self._frame = None
        self.drop_count = 0

    def put(self, frame) -> bool:
        """Store frame; True when an unconsumed frame was replaced (dropped)."""
        with self._cond:
            dropped = self._frame is not None
            self._frame = frame
            if dropped:
                self.drop_count += 1
            self._cond.notify_all()
            return dropped

    def get(self, timeout: float):
        """Consume the newest frame; None when timeout passes empty."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._frame is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(remaining)
            frame = self._frame
            self._frame = None
            return frame
