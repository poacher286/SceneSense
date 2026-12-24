"""End-to-end pipeline integration (SS-005 T11)."""

import logging
import time

import numpy as np
import pytest

from app.ai.ai_engine import AIEngine
from app.bootstrap import Bootstrap
from app.capture.frame import Frame
from app.events.event_bus import EventBus
from tests.helpers import _FakeMss, _quiet_console_handlers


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


@pytest.fixture
def booted_app(monkeypatch):
    _quiet_console_handlers()
    # Q2: mss is always mocked, never a real display.
    monkeypatch.setattr("app.capture.capture.MSS", _FakeMss)
    monkeypatch.setattr("app.capture.monitor.MSS", _FakeMss)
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
