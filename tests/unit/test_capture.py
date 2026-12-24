"""Unit tests for ScreenCapture (SS-005 T5/FR4)."""

import re
from pathlib import Path

import numpy as np
import pytest

from app.capture.capture import ScreenCapture
from app.capture.frame import Frame
from app.capture.monitor import MonitorManager
from config.loader import ConfigError
from tests.helpers import _FakeMss


class _Recorder:
    def __init__(self):
        self.debug_calls = []
        self.info_calls = []

    def debug(self, message, *args, **extra):
        self.debug_calls.append((message, extra))

    def info(self, message, *args, **extra):
        self.info_calls.append((message, extra))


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

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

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

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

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


def test_save_debug_image_repo_root_unique_and_honest(tmp_path, monkeypatch, capsys):
    # Scan T3-9: CWD-relative path vs the repo-root convention; second-resolution
    # filenames overwrote each other at 10 fps; ignored imwrite return still
    # printed "saved".
    monkeypatch.setattr("app.capture.capture._REPO_ROOT", tmp_path)
    capture = ScreenCapture()
    image = np.zeros((8, 8, 4), dtype=np.uint8)

    capture._save_debug_image(image)
    out = capsys.readouterr().out
    assert out.startswith(f"Debug image saved: {tmp_path}")
    stem = Path(out.strip()[len("Debug image saved: ") :]).stem
    assert re.fullmatch(r"\d{8}_\d{6}_\d{6}", stem)  # microsecond field
    assert (tmp_path / "output" / "captures" / f"{stem}.png").exists()

    monkeypatch.setattr("app.capture.capture.cv2.imwrite", lambda *a: False)
    capture._save_debug_image(image)
    out = capsys.readouterr().out
    assert "FAILED to save" in out and "Debug image saved" not in out


def test_monitor_manager_closes_each_mss_it_opens(monkeypatch):
    # Scan T3-10: MonitorManager held a never-closed MSS — every SettingsWindow
    # construction leaked one GDI-bearing instance.
    class _CountingMss:
        monitors = _FakeMss.monitors
        instances = 0
        closed = 0

        def __init__(self):
            _CountingMss.instances += 1

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            _CountingMss.closed += 1
            return False

    monkeypatch.setattr("app.capture.monitor.MSS", _CountingMss)
    MonitorManager().get_monitor(None)
    assert _CountingMss.instances >= 1
    assert _CountingMss.instances == _CountingMss.closed


def test_monitor_manager_list_monitors_opens_and_closes_its_own_mss(monkeypatch):
    # The counting test above only drives get_monitor; list_monitors (the
    # Settings UI monitor picker) must open and close its own MSS the same way.
    class _CountingMss:
        monitors = _FakeMss.monitors
        instances = 0
        closed = 0

        def __init__(self):
            _CountingMss.instances += 1

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            _CountingMss.closed += 1
            return False

    monkeypatch.setattr("app.capture.monitor.MSS", _CountingMss)
    mm = MonitorManager()
    assert mm.list_monitors() == _FakeMss.monitors
    assert _CountingMss.instances == 1 == _CountingMss.closed
