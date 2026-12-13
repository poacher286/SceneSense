"""SerialController core tests (issue #19): mapping, conversions, bounded queue."""

import logging

import pytest

from app.device.serial_controller import SerialController
from app.events.event_bus import EventBus


class _StubLogger:
    # EventBus.publish reads logger.level unconditionally (house pattern,
    # tests/unit/decision/test_decision_engine.py). Controller logs go to the spy.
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
    """Captures controller log calls; formats %-style args like stdlib."""

    level = logging.INFO

    def __init__(self):
        self.warnings = []
        self.errors = []

    def debug(self, message, *args, **extra):
        pass

    def info(self, message, *args, **extra):
        pass

    def warning(self, message, *args, **extra):
        self.warnings.append(message % args if args else message)

    def error(self, message, *args, **extra):
        self.errors.append(message % args if args else message)


def _cfg(**over):
    base = {
        "serial_port": None,
        "simulation": True,
        "protocol": {"timeout_ms": 1000, "retries": 3, "heartbeat_seconds": 5},
    }
    base.update(over)
    return base


def _scent(scent, intensity=0.35, duration=2.0, scene="Forest"):
    return {
        "scene": scene,
        "scent": scent,
        "intensity": intensity,
        "duration": duration,
        "timestamp": "2026-12-13T00:00:00Z",
    }


@pytest.fixture
def make_controller():
    """Factory: real EventBus + real controller + recording spy (house style)."""

    def _make(config=None):
        bus = EventBus(_StubLogger())
        spy = _RecordingStubLogger()
        engine = SerialController(bus, config=config or _cfg(), logger=spy)
        return bus, engine, spy

    return _make


def test_known_scent_converts_and_enqueues(make_controller):
    bus, engine, _ = make_controller()
    bus.publish("ScentTriggered", _scent("Pine"))
    assert engine._queue.qsize() == 1
    assert engine._queue.get_nowait() == ("pine", 35, 2.0)


def test_unmapped_scent_warns_and_enqueues_nothing(make_controller):  # Review Focus #1
    bus, engine, spy = make_controller()
    bus.publish("ScentTriggered", _scent("Sparkle"))
    assert engine._queue.empty()
    assert any("Sparkle" in w for w in spy.warnings)


def test_overflow_drops_oldest_with_warning(make_controller):  # Review Focus #2
    bus, engine, spy = make_controller()
    scents = ["Pine", "ColdMint", "Petrichor", "SeaBreeze", "Smoke"]
    for i in range(32):
        bus.publish("ScentTriggered", _scent(scents[i % 5], scene=f"S{i}"))
    bus.publish("ScentTriggered", _scent("Pine", scene="LAST"))
    assert engine._queue.qsize() == 32
    # The FIRST published command (Pine) was the dropped-oldest; second is ColdMint.
    assert engine._queue.get_nowait() == ("cold_mint", 35, 2.0)
    assert any("dropped" in w.lower() for w in spy.warnings)


def test_intensity_rounds_and_clamps(make_controller):
    bus, engine, _ = make_controller()
    bus.publish("ScentTriggered", _scent("Pine", intensity=0.354))
    assert engine._queue.get_nowait() == ("pine", 35, 2.0)
    bus.publish("ScentTriggered", _scent("Pine", intensity=1.0))
    assert engine._queue.get_nowait() == ("pine", 100, 2.0)
    bus.publish("ScentTriggered", _scent("Pine", intensity=0.0))
    assert engine._queue.get_nowait() == ("pine", 0, 2.0)


def test_malformed_event_warns_and_enqueues_nothing(make_controller):
    bus, engine, spy = make_controller()
    bus.publish("ScentTriggered", {"scene": "Forest"})  # required keys missing
    assert engine._queue.empty()
    assert spy.warnings