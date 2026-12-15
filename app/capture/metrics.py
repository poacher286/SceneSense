"""Aggregate capture-stage metrics (SS-010 T4).

One lock-protected accumulator shared by the capture and AI threads; the
capture loop summarizes it to a single INFO line every few seconds instead
of one JSON line per frame.
"""

import statistics
import threading
import time
from collections import deque

_WINDOW = 200


class CaptureMetrics:
    def __init__(self):
        self._lock = threading.Lock()
        self._capture = deque(maxlen=_WINDOW)
        self._resize = deque(maxlen=_WINDOW)
        self._inference = deque(maxlen=_WINDOW)
        self._drops = 0
        self._ticks = 0
        self._window_start = time.monotonic()

    def record_capture(self, ms: float) -> None:
        with self._lock:
            self._capture.append(ms)

    def record_resize(self, ms: float) -> None:
        with self._lock:
            self._resize.append(ms)

    def record_inference(self, ms: float) -> None:
        with self._lock:
            self._inference.append(ms)

    def record_drop(self) -> None:
        with self._lock:
            self._drops += 1

    def record_loop(self) -> None:
        with self._lock:
            self._ticks += 1

    def reset_window(self) -> None:
        with self._lock:
            self._capture.clear()
            self._resize.clear()
            self._inference.clear()
            self._drops = 0
            self._ticks = 0
            self._window_start = time.monotonic()

    def summary(self) -> dict:
        with self._lock:
            elapsed = max(time.monotonic() - self._window_start, 1e-9)

            def p50_max(bucket):
                if not bucket:
                    return 0.0, 0.0
                return float(statistics.median(bucket)), float(max(bucket))

            cap_p50, cap_max = p50_max(self._capture)
            res_p50, res_max = p50_max(self._resize)
            inf_p50, inf_max = p50_max(self._inference)
            return {
                "capture_ms_p50": cap_p50,
                "capture_ms_max": cap_max,
                "resize_ms_p50": res_p50,
                "resize_ms_max": res_max,
                "inference_ms_p50": inf_p50,
                "inference_ms_max": inf_max,
                "drops": self._drops,
                "ticks": self._ticks,
                "fps": self._ticks / elapsed,
            }
