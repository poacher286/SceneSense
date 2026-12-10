"""Boot-path tests for Bootstrap (SS-005 T7: FR1, NFR2, Q1 degraded boot)."""

import logging

import numpy as np
import pytest

from app.bootstrap import Bootstrap


class _FakeShot:
    width = 1920
    height = 1080

    def __array__(self, dtype=None, *args, **kwargs):
        return np.zeros((1080, 1920, 4), dtype=np.uint8)


class _FakeMss:
    monitors = [
        {"left": 0, "top": 0, "width": 3840, "height": 2160},
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
    ]

    def grab(self, monitor):
        return _FakeShot()


@pytest.fixture
def boot(monkeypatch):
    """Boot factory. NO teardown: Bootstrap.stop() does not exist until Task 10,
    which converts this fixture to yield+finalizer calling stop() on every
    booted app (daemon threads must not outlive monkeypatch patches)."""

    def _boot(log_level=None, stabilizer_factory=None):
        # Q2: mss is always mocked, never a real display.
        monkeypatch.setattr("app.capture.capture.mss", _FakeMss)
        monkeypatch.setattr("app.capture.monitor.mss", _FakeMss)
        if stabilizer_factory is not None:
            monkeypatch.setattr(
                "app.stabilizer.scene_stabilizer.SceneStabilizer", stabilizer_factory
            )
        app = Bootstrap(log_level=log_level)
        app.start()
        return app

    return _boot


def test_happy_path_boots_with_ready_banner(boot, capsys):
    boot()
    out = capsys.readouterr().out
    assert "SceneSense is ready." in out
    assert "DEGRADED" not in out


def test_happy_path_initializes_all_modules(boot):
    app = boot()
    assert app.config is not None
    assert app.logger is not None
    assert app.event_bus is not None
    assert app.crash_reporter is not None
    assert app.ai is not None
    assert app.stabilizer is not None
    assert app.capture is not None
    assert app.device is not None


def test_happy_path_logs_no_errors(boot, caplog):
    with caplog.at_level(logging.INFO):
        boot()
    assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []


def test_log_level_forwarded_from_constructor(boot):
    app = boot(log_level="DEBUG")
    assert app.logger.level == logging.DEBUG


def test_degraded_boot_when_stabilizer_fails(boot, capsys, caplog):
    # Review Focus #4 / Q1: stabilizer failure must degrade, not kill boot.
    def broken_factory(*args, **kwargs):
        raise RuntimeError("stabilizer exploded")

    with caplog.at_level(logging.INFO):
        app = boot(stabilizer_factory=broken_factory)
    out = capsys.readouterr().out
    assert "DEGRADED" in out
    assert app.stabilizer is None
    assert any(
        r.levelno >= logging.ERROR and "Failed to initialize stabilizer" in r.getMessage()
        for r in caplog.records
    )


def test_scene_detected_event_feeds_stabilizer(boot):
    app = boot()
    calls = []
    original = app.stabilizer.process

    def spy(scene, confidence):
        calls.append((scene, confidence))
        return original(scene, confidence)

    app.stabilizer.process = spy
    app.event_bus.publish("SceneDetectedEvent", {"scene": "Forest", "confidence": 0.9})
    assert ("Forest", 0.9) in calls


def test_stable_scene_logged_on_bus(boot, caplog):
    stable = []
    app = boot()
    app.event_bus.subscribe("StableSceneDetectedEvent", lambda data: stable.append(data))
    with caplog.at_level(logging.INFO):
        for _ in range(5):
            app.event_bus.publish(
                "SceneDetectedEvent", {"scene": "Forest", "confidence": 0.9}
            )
    assert len(stable) == 1
    assert stable[0]["scene"] == "Forest"
    assert any("Stable scene: Forest" in r.getMessage() for r in caplog.records)


def test_degraded_boot_ignores_scene_events(boot):
    # Green pin: a degraded boot must not raise when scene events arrive.
    def broken_factory(*args, **kwargs):
        raise RuntimeError("stabilizer exploded")

    app = boot(stabilizer_factory=broken_factory)
    app.event_bus.publish("SceneDetectedEvent", {"scene": "Forest", "confidence": 0.9})