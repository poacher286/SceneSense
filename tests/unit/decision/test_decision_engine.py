"""Decision engine unit tests (SS-007 T2)."""

import logging
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.decision.decision_engine import DecisionEngine
from app.events.event_bus import EventBus
from config.loader import ConfigLoader

DECISION_CONFIG = ConfigLoader().load()["decision"]


class FakeClock:
    """Injectable monotonic clock (spec D4): deterministic cooldown tests, zero sleeps."""

    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds: float):
        self.now += seconds


class _StubLogger:
    # EventBus.publish reads logger.level unconditionally (house pattern,
    # test_pipeline_integration.py). Engine logs go to _RecordingStubLogger.
    level = logging.INFO

    def debug(self, message, *args, **extra):
        pass

    def info(self, message, *args, **extra):
        pass

    def warning(self, message, *args, **extra):
        pass

    def error(self, message, *args, **extra):
        pass


class _RecordingStubLogger:
    """Captures engine log calls; formats %-style args like stdlib."""

    level = logging.INFO

    def __init__(self):
        self.warnings = []
        self.debugs = []

    def debug(self, message, *args, **extra):
        self.debugs.append(message % args if args else message)

    def info(self, message, *args, **extra):
        pass

    def warning(self, message, *args, **extra):
        self.warnings.append(message % args if args else message)

    def error(self, message, *args, **extra):
        self.warnings.append(message % args if args else message)


def _stable(scene, confidence=0.9, votes=5):
    return {
        "scene": scene,
        "confidence": confidence,
        "votes": votes,
        "timestamp": datetime.now(timezone.utc),
    }


@pytest.fixture
def make_engine():
    """Factory: real EventBus + real engine + fake clock + recording logger.

    The fixture wires the subscription exactly as bootstrap does at runtime
    (subscriber IS the callback, D5), so tests publish on the bus like production.
    """

    def _make(config=None):
        bus = EventBus(_StubLogger())
        spy = _RecordingStubLogger()
        clock = FakeClock(start=1000.0)
        changes = []
        scents = []
        bus.subscribe("SceneChangedEvent", changes.append)
        bus.subscribe("ScentTriggered", scents.append)
        engine = DecisionEngine(
            bus,
            config=config if config is not None else DECISION_CONFIG,
            logger=spy,
            now_fn=clock,
        )
        bus.subscribe("StableSceneDetectedEvent", engine.on_stable_scene)
        return SimpleNamespace(
            bus=bus, spy=spy, clock=clock, changes=changes, scents=scents, engine=engine
        )

    return _make


# --- Cycle A: core rules ---


def test_first_stable_scene_publishes_change_and_scent(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert len(e.changes) == 1
    assert e.changes[0]["previous_scene"] is None
    assert e.changes[0]["current_scene"] == "Forest"
    assert isinstance(e.changes[0]["timestamp"], datetime)
    assert len(e.scents) == 1
    assert e.scents[0]["scene"] == "Forest"
    assert e.scents[0]["scent"] == "Pine"
    assert e.scents[0]["intensity"] == 0.35
    assert e.scents[0]["duration"] == 2.0
    assert isinstance(e.scents[0]["timestamp"], datetime)


def test_duplicate_scene_ignored(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert len(e.changes) == 1
    assert len(e.scents) == 1


def test_transition_publishes_change_and_new_scent(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    e.bus.publish("StableSceneDetectedEvent", _stable("Ocean"))
    assert [c["current_scene"] for c in e.changes] == ["Forest", "Ocean"]
    assert e.changes[1]["previous_scene"] == "Forest"
    assert e.scents[1]["scent"] == "SeaBreeze"
    assert e.scents[1]["intensity"] == 0.30
    assert e.scents[1]["duration"] == 2.0


def test_unknown_scene_warns_and_ignores(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Desert"))
    assert e.changes == []
    assert e.scents == []
    assert any("Desert" in w for w in e.spy.warnings)


def test_invalid_payload_warns_and_never_raises(make_engine):
    # Review Focus #1: malformed payloads are logged and ignored, never fatal.
    e = make_engine()
    for bad in ({}, {"scene": None}, {"scene": 42}, {"scene": ""}):
        e.bus.publish("StableSceneDetectedEvent", bad)
    assert e.changes == []
    assert e.scents == []
    assert e.spy.warnings