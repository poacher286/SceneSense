"""End-to-end device pipeline tests (issue #19).

CLAUDE.md places integration tests in tests/integration/. Two levels:
1. The real pieces wired the way bootstrap does: EventBus -> SerialController
   -> SimulatedTransport. A ScentTriggered event reaches the wire as an
   activate command and its ack is logged (zero hardware).
2. Bootstrap wiring: initialize_event_bus + initialize_device actually start
   the controller and own the ScentTriggered subscription (the no-op
   placeholder block is gone).
"""

import logging
import time

from app.bootstrap import Bootstrap
from app.device.protocol import parse_message
from app.device.serial_controller import SerialController
from app.device.transport import SimulatedTransport
from app.events.event_bus import EventBus
from app.logger.logger import Logger


class RecordingSim(SimulatedTransport):
    """SimulatedTransport that records every line the controller writes."""

    def __init__(self):
        super().__init__()
        self.written = []

    def write_line(self, line):
        self.written.append(parse_message(line))
        super().write_line(line)


class _SpyLogger:
    """Captures INFO lines; other levels silent (house stub pattern)."""

    level = logging.INFO

    def __init__(self):
        self.infos = []

    def debug(self, message, *args, **extra):
        pass

    def info(self, message, *args, **extra):
        self.infos.append(message % args if args else message)

    def warning(self, message, *args, **extra):
        pass

    def error(self, message, *args, **extra):
        pass


def _wait_until(predicate, timeout=2.0, interval=0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def _activates_for(sim, cartridge):
    return [
        w
        for w in sim.written
        if w is not None
        and w.get("type") == "activate"
        and w.get("payload", {}).get("cartridge") == cartridge
    ]


def test_scent_event_reaches_simulated_device_end_to_end():
    bus = EventBus(_SpyLogger())
    spy = _SpyLogger()
    sim = RecordingSim()
    config = {
        "serial_port": None,
        "simulation": True,
        "protocol": {"timeout_ms": 200, "retries": 1, "heartbeat_seconds": 5},
    }
    controller = SerialController(bus, config=config, logger=spy, transport=sim)
    controller.start()
    try:
        bus.publish(
            "ScentTriggered",
            {
                "scene": "Rain",
                "scent": "Petrichor",
                "intensity": 0.45,
                "duration": 3.0,
                "timestamp": "2026-12-13T00:00:00Z",
            },
        )
        assert _wait_until(lambda: bool(_activates_for(sim, "petrichor")))
        activate = _activates_for(sim, "petrichor")[0]
        assert activate["payload"] == {
            "cartridge": "petrichor",
            "intensity": 45,
            "duration": 3.0,
        }
        # The ack correlation is logged at INFO with the message id (PROTOCOL.md Logging).
        assert _wait_until(lambda: any("acknowledged" in i for i in spy.infos))
    finally:
        controller.stop()


def test_bootstrap_initialize_device_starts_controller():
    app = Bootstrap(log_level="ERROR")
    app.logger = Logger("app.device.test_integration")
    app.config = {
        "serial_port": None,
        "simulation": True,
        "protocol": {"timeout_ms": 100, "retries": 0, "heartbeat_seconds": 5},
    }
    app.initialize_event_bus()
    app.initialize_device()
    try:
        assert app.device._running  # start() is wired into initialize_device
        assert app.device._thread is not None
        assert app.device._thread.is_alive()
        # The controller is the ONLY ScentTriggered subscriber: the no-op
        # placeholder block is gone (metrics still record via the real one).
        metrics = app.event_bus.get_metrics("ScentTriggered")
        assert metrics["subscribers_count"] == 1
    finally:
        app.stop()
