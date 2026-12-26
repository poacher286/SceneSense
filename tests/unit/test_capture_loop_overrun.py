"""SS-010 overrun rule, unit level: a saturated capture (grab+resize slower
than the frame interval) must not spin with zero pause between iterations —
every overrun re-arms the deadline AND sleeps, so the thread yields the core
instead of hammering the capture backend at 100% duty.

Driven by a fake clock and a fake stop event: fully deterministic, no
wall-clock dependence (the integration pacing tests in
tests/integration/test_performance_budget.py keep the real-time contract).
"""

import types

from app.bootstrap import Bootstrap

_INTERVAL = 0.02  # capture_fps 50 -> 20 ms frame interval
_GRAB_S = 0.05  # every stub grab overruns the interval
_START_T = 1000.0
_STOP_AFTER = 5


class _StopEvent:
    def __init__(self):
        self.iterations = 0
        self.waits = []

    def is_set(self):
        return self.iterations >= _STOP_AFTER

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return False


def test_overrun_capture_loop_sleeps_floor_between_iterations(monkeypatch):
    clock_t = [_START_T]

    def fake_perf_counter():
        return clock_t[0]

    monkeypatch.setattr(
        "app.bootstrap.time", types.SimpleNamespace(perf_counter=fake_perf_counter)
    )

    app = Bootstrap.__new__(Bootstrap)
    app.config = {"capture_fps": 50}
    stop = _StopEvent()
    app._stop_event = stop

    def grab():
        stop.iterations += 1
        clock_t[0] += _GRAB_S
        return object()  # the frame-slot fake accepts anything

    app.capture = types.SimpleNamespace(capture_once=grab)
    app._frame_slot = types.SimpleNamespace(put=lambda frame: True)
    app._metrics = types.SimpleNamespace(
        record_drop=lambda: None, record_loop=lambda: None
    )
    app._last_metrics_emit = clock_t[0]
    app._metrics_interval = 1e9  # metrics line never fires in this test
    app._log_metrics = lambda: None

    app._capture_loop()

    assert len(stop.waits) >= _STOP_AFTER - 1, (
        f"overrun loop never slept between iterations: {stop.waits}"
    )
    assert all(w is not None and w >= _INTERVAL * 0.99 for w in stop.waits), (
        f"overrun iterations must sleep at least the frame interval, "
        f"got {stop.waits}"
    )