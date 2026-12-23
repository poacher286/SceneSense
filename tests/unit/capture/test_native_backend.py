"""dxcam (DXGI) capture backend seam — issue #74 spec FR4/FR6/FR7/FR11.

Hermeticity: the fake dxcam module is injected per test via
``monkeypatch.setitem(sys.modules, "dxcam", ...)`` — the tests never
depend on whether real dxcam happens to be installed (QA R-1: the
ImportError branch is forced by injecting ``None``; the happy path by
injecting a fake). The fake is fresh per test and records ``create()``
kwargs, returning a new stub camera each call (QA E-1: the real
``create()`` dedupes by (device, output, backend) ignoring
region/color).

Frame provenance: the dxcam fake serves pixels filled with 7; the mss
fake (test_capture.py convention) serves zeros. ``image[0, 0, 0]``
therefore proves which backend served each tick.
"""

import sys
from typing import ClassVar

import numpy as np
import pytest

from app.capture.capture import ScreenCapture

_DXCAM_PIXEL = 7


class _Recorder:
    """Logger stand-in recording formatted lines per level."""

    def __init__(self):
        self.debug_lines = []
        self.info_lines = []
        self.warning_lines = []
        self.error_lines = []

    @staticmethod
    def _fmt(message, args):
        return message % args if args else message

    def debug(self, message, *args, **extra):
        self.debug_lines.append(self._fmt(message, args))

    def info(self, message, *args, **extra):
        self.info_lines.append(self._fmt(message, args))

    def warning(self, message, *args, **extra):
        self.warning_lines.append(self._fmt(message, args))

    def error(self, message, *args, **extra):
        self.error_lines.append(self._fmt(message, args))


class _FakeMetrics:
    def __init__(self):
        self.capture_ms = []
        self.resize_ms = []

    def record_capture(self, ms):
        self.capture_ms.append(ms)

    def record_resize(self, ms):
        self.resize_ms.append(ms)


class _FakeShot:
    """Mimics mss ScreenShot: numpy-convertible (zeros — mss provenance)."""

    width = 1920
    height = 1080

    def __array__(self, dtype=None, *args, **kwargs):
        return np.zeros((1080, 1920, 4), dtype=np.uint8)


class _FakeMss:
    monitors: ClassVar[list[dict[str, int]]] = [
        {"left": 0, "top": 0, "width": 3840, "height": 2160},  # [0] all monitors
        {"left": 0, "top": 0, "width": 1920, "height": 1080},  # [1] primary
    ]

    def grab(self, monitor):
        return _FakeShot()


@pytest.fixture(autouse=True)
def _patch_mss(monkeypatch):
    monkeypatch.setattr("app.capture.capture.mss", _FakeMss)
    monkeypatch.setattr("app.capture.monitor.mss", _FakeMss)


def _dxcam_frame():
    return np.full((1080, 1920, 4), _DXCAM_PIXEL, dtype=np.uint8)


class _FakeCamera:
    """One-shot stub camera. ``results`` is consumed per grab() call; an
    exhausted queue serves a fresh dxcam frame. Entries may be arrays,
    None, or exception instances (raised)."""

    def __init__(self, results):
        self._results = list(results)
        self.grab_calls = []

    def grab(self, new_frame_only=True):
        self.grab_calls.append(new_frame_only)
        if self._results:
            item = self._results.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return _dxcam_frame()


class _FakeDxcamModule:
    """Fresh-per-test fake ``dxcam`` module: records create() kwargs and
    returns a NEW stub camera per call (QA E-1)."""

    def __init__(self, grab_results=(), create_error=None, create_returns="camera"):
        self.create_calls = []
        self.cameras = []
        self._grab_results = list(grab_results)
        self._create_error = create_error
        self._create_returns = create_returns

    def create(self, **kwargs):
        self.create_calls.append(kwargs)
        if self._create_error is not None:
            raise self._create_error
        camera = _FakeCamera(self._grab_results)
        self.cameras.append(camera)
        return None if self._create_returns is None else camera

    @property
    def camera(self):
        assert len(self.cameras) == 1
        return self.cameras[0]


def _install(monkeypatch, fake):
    monkeypatch.setitem(sys.modules, "dxcam", fake)


def _capture(**kwargs):
    recorder = _Recorder()
    capture = ScreenCapture(logger=recorder, capture_max_side=2000, **kwargs)
    return capture, recorder


def _pixels(frame):
    return int(frame.image[0, 0, 0])


# --- FR4: dxcam path shape --------------------------------------------------


def test_dxcam_path_serves_bgra_frames(monkeypatch):
    fake = _FakeDxcamModule()
    _install(monkeypatch, fake)
    capture, recorder = _capture(backend="dxcam")
    frame = capture.capture_once()
    # 4-channel BGRA, served by dxcam (pixel 7, not the mss zeros).
    assert frame.image.shape == (1080, 1920, 4)
    assert frame.image.dtype == np.uint8
    assert _pixels(frame) == _DXCAM_PIXEL
    assert any("dxcam" in line for line in recorder.info_lines)


def test_dxcam_create_uses_primary_monitor_region_and_bgra(monkeypatch):
    fake = _FakeDxcamModule()
    _install(monkeypatch, fake)
    _capture(backend="dxcam")
    # Region derives from the selected mss primary dict (physical pixels).
    assert fake.create_calls == [{"region": (0, 0, 1920, 1080), "output_color": "BGRA"}]


def test_dxcam_grab_is_one_shot_shape(monkeypatch):
    fake = _FakeDxcamModule()
    _install(monkeypatch, fake)
    capture, _ = _capture(backend="dxcam")
    for _ in range(3):
        capture.capture_once()
    assert fake.camera.grab_calls == [False, False, False]  # new_frame_only=False


def test_backend_info_line_names_active_backend(monkeypatch):
    # DEV-02/FR4: a run log must always show which backend served it.
    fake = _FakeDxcamModule()
    _install(monkeypatch, fake)
    _, recorder = _capture(backend="dxcam")
    assert any("Capture backend: dxcam" in line for line in recorder.info_lines)
    assert not recorder.warning_lines


# --- FR6: metrics parity, fallback ticks included ----------------------------


@pytest.mark.parametrize("backend", ["mss", "dxcam"])
def test_capture_timer_fires_once_per_tick(backend, monkeypatch):
    if backend == "dxcam":
        _install(monkeypatch, _FakeDxcamModule())
    metrics = _FakeMetrics()
    capture = ScreenCapture(
        logger=_Recorder(),
        capture_max_side=2000,
        metrics=metrics,
        backend=backend,
    )
    for _ in range(3):
        capture.capture_once()
    assert len(metrics.capture_ms) == 3


def test_fallback_ticks_still_recorded(monkeypatch):
    # QA CQ-2/E-4: a broken dxcam must not make metrics look cleaner —
    # every fallback tick still fires record_capture exactly once.
    _install(monkeypatch, _FakeDxcamModule(create_error=RuntimeError("boom")))
    metrics = _FakeMetrics()
    capture = ScreenCapture(
        logger=_Recorder(),
        capture_max_side=2000,
        metrics=metrics,
        backend="dxcam",
    )
    for _ in range(4):
        capture.capture_once()
    assert len(metrics.capture_ms) == 4


# --- FR7: creation-failure fallbacks (WARNING + mss for the run) -------------


def test_import_error_falls_back_with_warning(monkeypatch):
    # Hermetic ImportError (QA R-1): sys.modules["dxcam"] = None makes
    # `import dxcam` raise, regardless of what is installed on the machine.
    monkeypatch.setitem(sys.modules, "dxcam", None)
    capture, recorder = _capture(backend="dxcam")
    assert capture._dxcam is None
    assert len(recorder.warning_lines) == 1
    assert "mss" in recorder.warning_lines[0]
    assert not any("Capture backend: dxcam" in line for line in recorder.info_lines)
    # mss serves the run.
    assert _pixels(capture.capture_once()) == 0


def test_create_raises_falls_back_with_warning(monkeypatch):
    _install(monkeypatch, _FakeDxcamModule(create_error=RuntimeError("dxgi fail")))
    capture, recorder = _capture(backend="dxcam")
    assert capture._dxcam is None
    assert len(recorder.warning_lines) == 1
    assert "mss" in recorder.warning_lines[0]
    assert not any("Capture backend: dxcam" in line for line in recorder.info_lines)
    assert _pixels(capture.capture_once()) == 0


def test_create_returns_none_is_a_creation_failure(monkeypatch):
    # DEV-10 ruling: create() returning None is a creation failure too —
    # WARNING, mss for the run, and never an "active backend" INFO line.
    _install(monkeypatch, _FakeDxcamModule(create_returns=None))
    capture, recorder = _capture(backend="dxcam")
    assert capture._dxcam is None
    assert len(recorder.warning_lines) == 1
    assert "None" in recorder.warning_lines[0]
    assert "mss" in recorder.warning_lines[0]
    assert not any("Capture backend: dxcam" in line for line in recorder.info_lines)
    assert _pixels(capture.capture_once()) == 0


# --- FR7: mid-run raise (ERROR once, latch, no spam) -------------------------


def test_mid_run_raise_logs_error_once_then_latches(monkeypatch):
    fake = _FakeDxcamModule(grab_results=[RuntimeError("ACCESS_LOST")])
    _install(monkeypatch, fake)
    capture, recorder = _capture(backend="dxcam")
    assert _pixels(capture.capture_once()) == 0  # first tick raises -> mss
    for _ in range(4):  # subsequent ticks must not re-attempt or re-log
        assert _pixels(capture.capture_once()) == 0
    assert len(recorder.error_lines) == 1  # ERROR once, no spam over 5 ticks
    assert capture._dxcam is None  # latched to mss for the run
    assert len(fake.camera.grab_calls) == 1  # grab never retried after the latch


# --- FR7: consecutive-None escalation ----------------------------------------


def test_consecutive_none_grace_then_latch(monkeypatch):
    fake = _FakeDxcamModule(grab_results=[None, None, None, None])
    _install(monkeypatch, fake)
    capture, recorder = _capture(backend="dxcam")
    # Ticks 1-3: mss served, DEBUG only, no latch yet.
    for _ in range(3):
        assert _pixels(capture.capture_once()) == 0
        assert not recorder.error_lines
        assert capture._dxcam is not None
    assert sum("dxcam returned None" in line for line in recorder.debug_lines) == 3
    # 4th consecutive None: ERROR once + latch.
    assert _pixels(capture.capture_once()) == 0
    assert len(recorder.error_lines) == 1
    assert capture._dxcam is None
    assert len(fake.camera.grab_calls) == 4


def test_success_resets_none_counter(monkeypatch):
    # Ruling sequence: None, frame, None,None,None, frame, None,None,None,None
    # — the latch fires only at the 4th CONSECUTIVE None (tick 10), never on
    # the isolated ones (ticks 1, 3-5 after resets).
    fake = _FakeDxcamModule(
        grab_results=[
            None,
            _dxcam_frame(),
            None,
            None,
            None,
            _dxcam_frame(),
            None,
            None,
            None,
            None,
        ]
    )
    _install(monkeypatch, fake)
    capture, recorder = _capture(backend="dxcam")
    expected_pixels = [0, _DXCAM_PIXEL, 0, 0, 0, _DXCAM_PIXEL, 0, 0, 0, 0]
    for i, expected in enumerate(expected_pixels):
        assert _pixels(capture.capture_once()) == expected, f"tick {i + 1}"
        if i < 9:
            assert not recorder.error_lines, f"ERROR fired early at tick {i + 1}"
    assert len(recorder.error_lines) == 1  # exactly at the 4th consecutive None
    assert capture._dxcam is None
    assert len(fake.camera.grab_calls) == 10


# --- FR4: primary-only rule ---------------------------------------------------


def test_non_primary_monitor_index_warns_and_never_creates(monkeypatch):
    fake = _FakeDxcamModule()
    _install(monkeypatch, fake)
    capture, recorder = _capture(backend="dxcam", monitor_index=0)
    assert fake.create_calls == []  # dxcam.create() never called
    assert capture._dxcam is None
    assert len(recorder.warning_lines) == 1
    assert "primary monitor only" in recorder.warning_lines[0]
    assert not any("Capture backend: dxcam" in line for line in recorder.info_lines)
    assert _pixels(capture.capture_once()) == 0  # mss serves the run


# --- FR11: default path never imports dxcam -----------------------------------


def test_default_backend_never_imports_dxcam(monkeypatch):
    # The dxcam import must stay function-level (it enumerates DXGI adapters
    # and mutates logging config at import). A default ScreenCapture + one
    # tick must not put "dxcam" into sys.modules.
    monkeypatch.delitem(sys.modules, "dxcam", raising=False)
    capture, _ = _capture()
    capture.capture_once()
    assert "dxcam" not in sys.modules


# --- bootstrap wiring ----------------------------------------------------------


def test_initialize_capture_threads_capture_backend(monkeypatch):
    recorded = {}

    class _RecordingCapture:
        def __init__(self, **kwargs):
            recorded.update(kwargs)

    monkeypatch.setattr("app.bootstrap.ScreenCapture", _RecordingCapture)
    from app.bootstrap import Bootstrap
    from app.logger.logger import Logger

    app = Bootstrap(log_level="ERROR")
    app.logger = Logger("app.capture.test_backend_threading")
    app.config = {
        "capture_max_side": 1280,
        "monitor_index": None,
        "capture_backend": "dxcam",
    }
    app._metrics = None
    app.initialize_capture()
    assert recorded["backend"] == "dxcam"
