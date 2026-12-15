"""Unit tests for aggregate capture metrics (SS-010 T4)."""

from app.capture.metrics import CaptureMetrics


def test_summary_p50_and_max():
    m = CaptureMetrics()
    for v in (10, 20, 30, 40):
        m.record_capture(float(v))
    s = m.summary()
    assert s["capture_ms_p50"] == 25.0 and s["capture_ms_max"] == 40.0


def test_drops_and_ticks_counted():
    m = CaptureMetrics()
    m.record_drop()
    m.record_loop()
    m.record_loop()
    s = m.summary()
    assert s["drops"] == 1 and s["ticks"] == 2


def test_reset_window_clears_counts():
    m = CaptureMetrics()
    m.record_capture(5.0)
    m.reset_window()
    assert m.summary()["capture_ms_p50"] == 0.0
