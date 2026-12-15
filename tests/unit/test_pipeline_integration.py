"""End-to-end pipeline integration (SS-005 T11)."""

import logging
import os
import time
from typing import ClassVar

import numpy as np
import pytest

from app.ai.ai_engine import AIEngine
from app.bootstrap import Bootstrap
from app.capture.frame import Frame
from app.events.event_bus import EventBus

# Session-wide null sink for console handlers (see _quiet_console_handlers).
_NULL_STREAM = open(os.devnull, "w")  # noqa: SIM115 — session-lifetime sink; closing it would break handler parking


def _quiet_console_handlers():
    """Park every app console handler on the null sink (pattern from
    tests/unit/test_bootstrap_boot.py, T10): Logger caches one stdlib logger +
    console handler per name forever, each built against the sys.stdout
    snapshot taken at its creation; pytest's capture swaps sys.stdout per test
    and closes the old stream, so the live pipeline thread logging through the
    dead stream makes the logging module dump multi-KB tracebacks on stderr.
    The rotating file handler (has baseFilename) is left alone."""
    for stdlib_logger in list(logging.Logger.manager.loggerDict.values()):
        if not isinstance(stdlib_logger, logging.Logger):
            continue
        for handler in stdlib_logger.handlers:
            if isinstance(handler, logging.StreamHandler):
                try:
                    # setStream flushes the OLD stream first; a cached handler
                    # whose stdout was already closed by pytest raises.
                    handler.setStream(_NULL_STREAM)
                except ValueError:
                    pass


class _StubLogger:
    # EventBus.publish reads logger.level unconditionally (T2 contract).
    level = logging.INFO

    def debug(self, message, *args, **extra):
        pass

    def info(self, message, *args, **extra):
        pass

    def warning(self, message, *args, **extra):
        pass

    def error(self, message, *args, **extra):
        pass


class _FakeShot:
    width = 1920
    height = 1080

    def __array__(self, dtype=None, *args, **kwargs):
        return np.zeros((1080, 1920, 4), dtype=np.uint8)


class _FakeMss:
    monitors: ClassVar[list[dict[str, int]]] = [
        {"left": 0, "top": 0, "width": 3840, "height": 2160},
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
    ]

    def grab(self, monitor):
        return _FakeShot()


@pytest.fixture
def booted_app(monkeypatch):
    _quiet_console_handlers()
    # Q2: mss is always mocked, never a real display.
    monkeypatch.setattr("app.capture.capture.mss", _FakeMss)
    monkeypatch.setattr("app.capture.monitor.mss", _FakeMss)
    # Silence the pipeline thread's AI feed BEFORE start(): the thread resolves
    # on_frame_captured at call time, so a pre-start patch makes stray
    # SceneDetectedEvents impossible by construction (stop() races in-flight
    # iterations otherwise — see report F2).
    monkeypatch.setattr(
        "app.ai.ai_engine.AIEngine.on_frame_captured", lambda self, frame: None
    )
    app = Bootstrap()
    app.start()
    _quiet_console_handlers()  # console handlers created during boot
    yield app
    app.stop()


def test_ai_publishes_scene_detected_on_real_bus(monkeypatch):
    # Replaces the placeholder-random pin (SS-009 D8): the engine now classifies
    # real frames, so the test injects a fake model bundle instead — CI never
    # touches torch or weights. Same contract: published scene in vocabulary,
    # confidence a float.
    from types import SimpleNamespace

    bus = EventBus(_StubLogger())
    received = []
    bus.subscribe("SceneDetectedEvent", lambda data: received.append(data))
    labels = ["Fire", "Forest", "Ocean", "Rain", "Snow"]
    ai = AIEngine(bus, config={"ai_model": "clip", "scene_labels": labels})
    monkeypatch.setattr(
        ai,
        "_load_clip_model",
        lambda: (
            lambda **kw: SimpleNamespace(
                logits_per_image=np.array([[0.0, 7.0, 0.0, 0.0, 0.0]])
            ),
            lambda **kw: {},
            "cpu",
        ),
    )
    frame = Frame(
        image=np.zeros((4, 4, 4), dtype=np.uint8),
        width=4,
        height=4,
        timestamp=time.time(),
    )
    ai.on_frame_captured(frame)
    assert len(received) == 1
    assert received[0]["scene"] == "Forest"
    assert isinstance(received[0]["confidence"], float)


def test_booted_app_stabilizes_scene_events(booted_app):
    # Determinism contract (report F2): the fixture silences the pipeline
    # thread's AI feed BEFORE start(), so zero stray detections can reach the
    # stabilizer — the set-change/confidence assertions below are exact, not
    # statistical. The loop is stopped here before publishing.
    booted_app.stop()

    stable = []
    booted_app.event_bus.subscribe(
        "StableSceneDetectedEvent", lambda data: stable.append(data)
    )
    for _ in range(5):
        booted_app.event_bus.publish(
            "SceneDetectedEvent",
            {"scene": "Forest", "confidence": 0.9, "scores": {"Forest": 0.9}},
        )
    assert len(stable) == 1
    assert stable[0]["primary"] == "Forest"
    # Shipped window=3: the 3rd consecutive frame fires the event (unanimous
    # enter); predictions 4-5 add no set change (no further events).
    assert abs(stable[0]["confidence"] - 0.9) < 1e-9
