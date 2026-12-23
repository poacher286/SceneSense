"""Unit tests for ScreenCapture (SS-005 T5/FR4)."""

from typing import ClassVar

import numpy as np
import pytest

from app.capture.capture import ScreenCapture
from app.capture.frame import Frame
from app.capture.monitor import MonitorManager
from config.loader import ConfigError


class _Recorder:
    def __init__(self):
        self.debug_calls = []
        self.info_calls = []

    def debug(self, message, *args, **extra):
        self.debug_calls.append((message, extra))

    def info(self, message, *args, **extra):
        self.info_calls.append((message, extra))


class _FakeShot:
    """Mimics mss ScreenShot: numpy-convertible with .width/.height."""

    width = 1920
    height = 1080

    def __array__(self, dtype=None, *args, **kwargs):
        return np.zeros((1080, 1920, 4), dtype=np.uint8)


class _FakeMss:
    monitors: ClassVar[list[dict[str, int]]] = [
        {"left": 0, "top": 0, "width": 3840, "height": 2160},  # [0] = all monitors
        {"left": 0, "top": 0, "width": 1920, "height": 1080},  # [1] = primary
    ]

    def grab(self, monitor):
        return _FakeShot()


@pytest.fixture(autouse=True)
def _patch_mss(monkeypatch):
    monkeypatch.setattr("app.capture.capture.MSS", _FakeMss)
    monkeypatch.setattr("app.capture.monitor.MSS", _FakeMss)


def test_print_monitor_info_uses_primary_geometry(capsys):
    capture = ScreenCapture()
    capture.print_monitor_info()
    out = capsys.readouterr().out
    assert "1920" in out and "1080" in out


def test_capture_once_returns_frame():
    # Default capture_max_side=1280 resizes the 1920x1080 fake source down.
    capture = ScreenCapture()
    frame = capture.capture_once()
    assert isinstance(frame, Frame)
    assert (frame.width, frame.height) == (1280, 720)
    assert frame.image.shape == (720, 1280, 4)


def test_capture_once_downscales_to_capture_max_side():
    capture = ScreenCapture(capture_max_side=1280)
    frame = capture.capture_once()
    assert frame.image.shape == (720, 1280, 4)
    assert (frame.width, frame.height) == (1280, 720)


def test_capture_once_no_upscale():
    capture = ScreenCapture(capture_max_side=2000)
    frame = capture.capture_once()
    assert frame.image.shape == (1080, 1920, 4)


def test_capture_once_logs_via_instance_logger():
    # A8: lines 51/64-72 called bare `logger`, which was never defined -> NameError.
    recorder = _Recorder()
    capture = ScreenCapture(logger=recorder)
    capture.capture_once()
    assert any("Starting capture" in msg for msg, _ in recorder.debug_calls)
    # SS-010 T4: per-frame capture lines are DEBUG, not INFO.
    entry = next(
        e for e in recorder.debug_calls if e[0] == "Frame captured successfully"
    )
    assert entry[1]["method"] == "capture_once"
    assert isinstance(entry[1]["duration_ms"], float)


def test_get_monitor_none_selects_primary():
    mm = MonitorManager()
    assert mm.get_monitor(None) == mm.get_primary_monitor() == _FakeMss.monitors[1]


def test_get_monitor_index_selects_physical_not_virtual(monkeypatch):
    # Review Focus #1: physical k is mss monitors[k + 1]; the virtual entry at
    # mss index 0 is never selectable.
    class _ThreeMss:
        monitors = [  # noqa: RUF012 — static fixture table, same as _FakeMss
            {"left": 0, "top": 0, "width": 3840, "height": 2160},  # [0] virtual
            {"left": 0, "top": 0, "width": 1920, "height": 1080},  # [1] physical 0
            {"left": 1920, "top": 0, "width": 2560, "height": 1440},  # [2] physical 1
        ]

    monkeypatch.setattr("app.capture.monitor.MSS", _ThreeMss)
    mm = MonitorManager()
    assert mm.get_monitor(0) == _ThreeMss.monitors[1]
    assert mm.get_monitor(1) == _ThreeMss.monitors[2]


def test_get_monitor_out_of_range_raises():
    # _FakeMss has ONE physical monitor: index 1 is stale/out of range.
    with pytest.raises(ConfigError, match="out of range"):
        MonitorManager().get_monitor(1)


def test_screen_capture_uses_monitor_index(monkeypatch):
    class _ThreeMss:
        monitors = [  # noqa: RUF012 — static fixture table, same as _FakeMss
            {"left": 0, "top": 0, "width": 3840, "height": 2160},
            {"left": 0, "top": 0, "width": 1920, "height": 1080},
            {"left": 1920, "top": 0, "width": 2560, "height": 1440},
        ]

    monkeypatch.setattr("app.capture.capture.MSS", _ThreeMss)
    monkeypatch.setattr("app.capture.monitor.MSS", _ThreeMss)
    assert ScreenCapture(monitor_index=1).monitor == _ThreeMss.monitors[2]
    assert ScreenCapture().monitor == _ThreeMss.monitors[1]


def test_initialize_capture_threads_monitor_index(monkeypatch):
    recorded = {}

    class _RecordingCapture:
        def __init__(self, **kwargs):
            recorded.update(kwargs)

    monkeypatch.setattr("app.bootstrap.ScreenCapture", _RecordingCapture)
    from app.bootstrap import Bootstrap
    from app.logger.logger import Logger

    app = Bootstrap(log_level="ERROR")
    app.logger = Logger("app.capture.test_threading")
    app.config = {"capture_max_side": 1280, "monitor_index": 1}
    app._metrics = None
    app.initialize_capture()
    assert recorded["monitor_index"] == 1
