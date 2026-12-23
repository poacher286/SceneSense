"""Hardware-simulation scenario tests for the Device Controller (issue #29).

FR1-FR6 exercise the controller's documented protocol semantics through the
REAL SimulatedTransport (subclass-only for scenario behaviour — Approach A):
decision->device full path via a hermetic Bootstrap, handshake gating,
same-id retry, reconnect + fresh-id resend, idle heartbeat, and the nine
stable NACK codes. Zero hardware, zero display, CI-runnable.

Sims fail loudly by RECORDING, not raising (F-01): the controller classifies
a raised ValueError as a dead port (_write) and _run swallows the rest, so a
raise becomes a silent disconnect, never a test failure. Protocol violations
land in sim.strict_errors and every scenario asserts it is empty.
"""

import copy
import logging
import os
import time
from typing import ClassVar

import numpy as np
import pytest

from app.bootstrap import Bootstrap
from app.device.protocol import ERROR_CODES, parse_message
from app.device.serial_controller import SerialController
from app.device.transport import SimulatedTransport
from app.events.event_bus import EventBus
from config.loader import DEFAULT_CONFIG

# Session-wide null sink for console handlers (see _quiet_console_handlers).
_NULL_STREAM = open(os.devnull, "w")  # noqa: SIM115 — must outlive any with-block; the house pattern in tests/unit/test_bootstrap_boot.py keeps it session-wide


def _quiet_console_handlers():
    """Park every app console handler on the null sink (house pattern copied
    from tests/unit/test_bootstrap_boot.py — tests/ and tests/unit/ lack
    __init__.py, so cross-directory imports are fragile).

    Logger caches one stdlib logger + console handler per name forever, each
    built against the sys.stdout snapshot taken at its creation; pytest's
    capture swaps sys.stdout per test and closes the old stream, so a
    pipeline thread logging through the dead stream makes the logging module
    dump tracebacks on stderr. The rotating file handler (has baseFilename)
    is left alone."""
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


class _FakeShot:
    width = 4
    height = 4

    def __array__(self, dtype=None, *args, **kwargs):
        return np.zeros((4, 4, 3), dtype=np.uint8)


class _FakeMss:
    monitors: ClassVar[list] = [
        {"left": 0, "top": 0, "width": 3840, "height": 2160},
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
    ]

    def grab(self, monitor):
        return _FakeShot()


class _StubLogger:
    # EventBus.publish reads logger.level unconditionally (house pattern).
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
        self.infos = []
        self.warnings = []
        self.errors = []

    def debug(self, message, *args, **extra):
        pass

    def info(self, message, *args, **extra):
        self.infos.append(message % args if args else message)

    def warning(self, message, *args, **extra):
        self.warnings.append(message % args if args else message)

    def error(self, message, *args, **extra):
        self.errors.append(message % args if args else message)


def _wait_until(predicate, timeout=2.0, interval=0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def _scent(scent="Pine", intensity=0.35, duration=2.0, scene="Forest"):
    return {
        "scene": scene,
        "scent": scent,
        "intensity": intensity,
        "duration": duration,
        "timestamp": "2026-12-15T00:00:00Z",
    }


class ScenarioSim(SimulatedTransport):
    """Real SimulatedTransport + scenario hooks.

    write_line parses with parse_message and RECORDS violations in
    strict_errors (unparsable lines, non-str ids) instead of raising (F-01).
    Response policy delegates to overridable per-type methods whose defaults
    reproduce SimulatedTransport's canned behaviour via self._respond.
    close() records the close but keeps is_open True (FakeTransport
    precedent: the device is still physically there, the controller must
    reconnect) and clears _pending (F-05: a stale queued response must not
    satisfy a post-reconnect handshake — _handshake matches by type only).
    """

    def __init__(
        self,
        *,
        booting_hellos=0,
        swallow_first_activate=False,
        silent_activates=False,
        silent_heartbeats=False,
        nack_code=None,
    ):
        super().__init__()
        self.written = []
        self.strict_errors = []
        self.closes = 0
        self.booting_hellos = booting_hellos
        self.swallow_first_activate = swallow_first_activate
        self.silent_activates = silent_activates
        self.silent_heartbeats = silent_heartbeats
        self.nack_code = nack_code
        self._hellos = 0
        self._activate_writes = 0

    def write_line(self, line):
        msg = parse_message(line)
        if msg is None:
            self.strict_errors.append(f"unparsable controller line: {line!r}")
            return
        if not isinstance(msg.get("id"), str):
            self.strict_errors.append(f"non-str id in controller line: {msg!r}")
            return
        self.written.append(msg)
        msg_type = msg.get("type")
        if msg_type == "hello":
            self._on_hello(msg)
        elif msg_type == "heartbeat":
            self._on_heartbeat(msg)
        else:
            self._on_other(msg)

    # -- response policy (defaults = canned SimulatedTransport behaviour) ----

    def _on_hello(self, msg):
        self._hellos += 1
        status = "booting" if self._hellos <= self.booting_hellos else "ready"
        self._respond(
            {
                "id": msg["id"],
                "type": "hello_response",
                "payload": {"device": "ESP32", "firmware": "1.0.0", "status": status},
            }
        )

    def _on_heartbeat(self, msg):
        if self.silent_heartbeats:
            return
        self._respond({"id": msg["id"], "type": "heartbeat_response"})

    def _on_other(self, msg):
        if msg.get("type") == "activate":
            self._on_activate(msg)
        else:
            # Unknown types are acked, matching the canned default (F-01).
            self._respond({"id": msg["id"], "type": "ack"})

    def _on_activate(self, msg):
        self._activate_writes += 1
        if self.nack_code is not None:
            self._respond(
                {"id": msg["id"], "type": "nack", "payload": {"error": self.nack_code}}
            )
        elif self.silent_activates:
            pass  # device silent on activate (FR4, pre-reconnect)
        elif self.swallow_first_activate and self._activate_writes == 1:
            pass  # FR3: swallow the first response only
        else:
            self._respond({"id": msg["id"], "type": "ack"})

    def close(self):
        self.closes += 1  # keeps is_open True — device still physically there
        with self._lock:
            self._pending.clear()  # F-05: no stale response across reconnect
        self._on_close()

    def _on_close(self):
        """Hook: the device 'recovers' across the reconnect (FR4 subclass)."""


class ReconnectingSim(ScenarioSim):
    """FR4: silent on activate until the controller reconnects (close), then
    answers — the silence-lifted variant completes in ~0.62 s with a fresh
    resend id (Dev-measured, F-04)."""

    def __init__(self):
        super().__init__(silent_activates=True)

    def _on_close(self):
        self.silent_activates = False


# Config pins (plan, Task 1): FR1-FR4/FR6 share timeout_ms=150 / retries=2
# with the heartbeat far out of the assertion windows; FR5 swaps in
# heartbeat 0.2 s + retries 0 (F-06: the heartbeat-timeout wait is then
# deterministic).
_FAST_CONFIG = {
    "serial_port": None,
    "simulation": True,
    "protocol": {"timeout_ms": 150, "retries": 2, "heartbeat_seconds": 5},
}
_HEARTBEAT_CONFIG = {
    "serial_port": None,
    "simulation": True,
    "protocol": {"timeout_ms": 150, "retries": 0, "heartbeat_seconds": 0.2},
}


def _mk(sim, config):
    """Real EventBus + real controller + recording spy + injected sim
    (unit-test precedent: tests/unit/device/test_serial_controller.py)."""
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    ctrl = SerialController(bus, config=config, logger=spy, transport=sim)
    return bus, spy, ctrl


def test_decision_path_reaches_simulated_device(monkeypatch, caplog):
    """FR1: the decision->device full path through the SHIPPED bootstrap
    wiring. Three consecutive Forest predictions on the real bus produce
    exactly one activate for cartridge pine on the wire (shipped mapping),
    with the shipped payload and a complete {id, type, payload, timestamp}
    envelope; the ack is logged. Boots through a hermetic Bootstrap (QA-01:
    a hand-rolled copy of the wiring dead-ends) with the recording sim
    class-patched so the controller bootstrap materializes it (_factory
    resolves the module global at call time)."""
    merged = copy.deepcopy(DEFAULT_CONFIG)
    merged["simulation"] = True
    merged["protocol"] = {"timeout_ms": 300, "retries": 1, "heartbeat_seconds": 5}
    monkeypatch.setattr("config.loader.ConfigLoader.load", lambda self: merged)
    monkeypatch.setattr("app.capture.capture.MSS", _FakeMss)
    monkeypatch.setattr("app.capture.monitor.MSS", _FakeMss)
    # Silence the AI feed BEFORE start() (F-03): CI has no torch (the latched
    # degradation would write logs/crash_reports/), local runs would load
    # real CLIP.
    monkeypatch.setattr(
        "app.ai.ai_engine.AIEngine.on_frame_captured", lambda self, frame: None
    )
    sims = []

    class RecordingSim(ScenarioSim):
        def __init__(self):
            super().__init__()
            sims.append(self)

    monkeypatch.setattr("app.device.serial_controller.SimulatedTransport", RecordingSim)
    _quiet_console_handlers()
    app = Bootstrap(log_level="INFO")
    with caplog.at_level(logging.INFO):
        app.start()
        _quiet_console_handlers()
        try:
            for _ in range(3):
                app.event_bus.publish(
                    "SceneDetectedEvent",
                    {"scene": "Forest", "confidence": 0.9, "scores": {"Forest": 0.9}},
                )
            assert _wait_until(
                lambda: (
                    len(sims) == 1
                    and any(w["type"] == "activate" for w in sims[0].written)
                ),
                timeout=5.0,
            ), "no activate reached the simulated device"
            sim = sims[0]
            acts = [w for w in sim.written if w["type"] == "activate"]
            assert len(acts) == 1, acts
            activate = acts[0]
            assert activate["payload"] == {
                "cartridge": "pine",
                "intensity": 35,
                "duration": 2.0,
            }, activate
            assert set(activate) == {"id", "type", "payload", "timestamp"}, activate
            assert _wait_until(
                lambda: any("acknowledged" in r.getMessage() for r in caplog.records)
            ), "activate ack was never logged"
            assert sim.strict_errors == [], sim.strict_errors
            assert len(sims) == 1  # one controller, one connection
        finally:
            app.stop()


def test_booting_device_gates_handshake_until_ready():
    """FR2: a device answering 'booting' for the first two hellos gates the
    handshake; the controller retries hello with a FRESH id each attempt and
    sends no activate before the ready response (wire order: the first
    activate only after the third, ready, hello)."""
    sim = ScenarioSim(booting_hellos=2)
    bus, spy, ctrl = _mk(sim, _FAST_CONFIG)
    ctrl.start()
    try:
        bus.publish("ScentTriggered", _scent())
        assert _wait_until(
            lambda: any("acknowledged" in i for i in spy.infos), timeout=5.0
        ), spy.infos
        hellos = [w for w in sim.written if w["type"] == "hello"]
        ids = [h["id"] for h in hellos]
        assert len(ids) >= 3, ids  # fresh id per attempt
        assert len(set(ids)) == len(ids), ids
        acts = [w for w in sim.written if w["type"] == "activate"]
        assert len(acts) == 1, acts
        first_act = next(
            i for i, w in enumerate(sim.written) if w["type"] == "activate"
        )
        hello_idxs = [i for i, w in enumerate(sim.written) if w["type"] == "hello"]
        assert first_act > hello_idxs[2], (first_act, hello_idxs)
        assert sim.strict_errors == [], sim.strict_errors
    finally:
        ctrl.stop()


def test_activate_timeout_retries_with_same_id():
    """FR3: a swallowed activate response times out; the controller
    retransmits with the SAME id (dedupe-by-id exposure for firmware #20)
    and accepts the later ack."""
    sim = ScenarioSim(swallow_first_activate=True)
    bus, spy, ctrl = _mk(sim, _FAST_CONFIG)
    ctrl.start()
    try:
        bus.publish("ScentTriggered", _scent())
        assert _wait_until(
            lambda: any("acknowledged" in i for i in spy.infos), timeout=5.0
        ), spy.infos
        acts = [w for w in sim.written if w["type"] == "activate"]
        assert len(acts) == 2, acts
        assert acts[0]["id"] == acts[1]["id"], acts  # same id on retry
        assert sim.strict_errors == [], sim.strict_errors
    finally:
        ctrl.stop()


def test_reconnect_resends_once_with_fresh_id():
    """FR4: silent on activate through every attempt, the controller exhausts
    1 + retries same-id tries, reconnects (transport closed and
    re-handshaked), then resends EXACTLY ONCE with a fresh id; the ack is
    accepted after the device 'recovers' across the reconnect."""
    sim = ReconnectingSim()
    bus, spy, ctrl = _mk(sim, _FAST_CONFIG)
    ctrl.start()
    try:
        bus.publish("ScentTriggered", _scent())
        assert _wait_until(
            lambda: any("resent activate" in i for i in spy.infos), timeout=5.0
        ), spy.infos
        acts = [w for w in sim.written if w["type"] == "activate"]
        ids = [a["id"] for a in acts]
        assert ids[:3] == [ids[0]] * 3, ids  # 1 + retries same-id attempts
        assert len(ids) == 4, ids  # exactly one resend
        assert ids[3] != ids[0], ids  # fresh id on the resend
        hellos = [w for w in sim.written if w["type"] == "hello"]
        assert len(hellos) == 2, hellos  # initial + reconnect handshake
        assert sim.closes >= 1
        assert _wait_until(lambda: any("acknowledged" in i for i in spy.infos)), (
            spy.infos
        )
        assert sim.strict_errors == [], sim.strict_errors
    finally:
        ctrl.stop()


def test_heartbeat_while_idle_and_timeout_disconnects():
    """FR5: (a) connected + idle, a heartbeat reaches the wire and is
    answered — past the response window no timeout warning exists; (b) an
    unanswered heartbeat marks the device disconnected (warning logged) and
    the reconnect happens on the NEXT command, not by itself."""
    # (a) answered heartbeat while idle.
    sim = ScenarioSim()
    bus, spy, ctrl = _mk(sim, _HEARTBEAT_CONFIG)
    ctrl.start()
    try:
        bus.publish("ScentTriggered", _scent())  # first command connects
        assert _wait_until(
            lambda: any(w["type"] == "heartbeat" for w in sim.written), timeout=3.0
        ), sim.written
        # An unanswered heartbeat logs "timed out; marking device
        # disconnected" within timeout_ms; assert absence past that window.
        time.sleep(0.25)  # > 150 ms timeout: absence, not elapsed time
        assert not any("timed out" in w for w in spy.warnings), spy.warnings
        assert sim.strict_errors == [], sim.strict_errors
    finally:
        ctrl.stop()
    # (b) silent heartbeat -> disconnect; reconnect only on next command.
    sim = ScenarioSim(silent_heartbeats=True)
    bus, spy, ctrl = _mk(sim, _HEARTBEAT_CONFIG)
    ctrl.start()
    try:
        bus.publish("ScentTriggered", _scent())
        assert _wait_until(
            lambda: any("timed out" in w for w in spy.warnings), timeout=3.0
        ), spy.warnings
        time.sleep(0.3)  # idle window: the controller must NOT reconnect alone
        assert len([w for w in sim.written if w["type"] == "hello"]) == 1
        bus.publish(
            "ScentTriggered", _scent(scene="Ocean", scent="SeaBreeze", intensity=0.30)
        )
        assert _wait_until(
            lambda: len([w for w in sim.written if w["type"] == "hello"]) == 2,
            timeout=3.0,
        )
        assert _wait_until(
            lambda: any(
                w["type"] == "activate" and w["payload"]["cartridge"] == "sea_breeze"
                for w in sim.written
            ),
            timeout=3.0,
        )
        assert sim.strict_errors == [], sim.strict_errors
    finally:
        ctrl.stop()


@pytest.mark.parametrize("code", sorted(ERROR_CODES))
def test_nack_codes_are_definitive(code):
    """FR6: a NACK carrying any of the nine stable error codes is definitive
    — exactly one activate on the wire (no retry, no reconnect) and the code
    surfaced in the warning log. Parametrizing over ERROR_CODES pins the
    nine-code contract firmware #20 must not extend."""
    sim = ScenarioSim(nack_code=code)
    bus, spy, ctrl = _mk(sim, _FAST_CONFIG)
    ctrl.start()
    try:
        bus.publish("ScentTriggered", _scent())
        assert _wait_until(lambda: any(code in w for w in spy.warnings), timeout=3.0), (
            spy.warnings
        )
        acts = [w for w in sim.written if w["type"] == "activate"]
        assert len(acts) == 1, acts  # NACK is definitive: never retried
        assert sim.closes == 0  # a NACK is not a link failure
        assert sim.strict_errors == [], sim.strict_errors
    finally:
        ctrl.stop()
