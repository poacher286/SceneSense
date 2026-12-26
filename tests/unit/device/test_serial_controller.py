"""SerialController tests (issue #19): core mapping/conversions/queue + port thread."""

import logging
import time

import pytest

from app.device.protocol import parse_message, to_wire
from app.device.serial_controller import SerialController
from app.device.transport import SimulatedTransport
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
        self.infos = []
        self.errors = []

    def debug(self, message, *args, **extra):
        pass

    def info(self, message, *args, **extra):
        self.infos.append(message % args if args else message)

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


def _fast_cfg(**over):
    # Short timeouts, retries=1, heartbeat far enough out not to interfere.
    return _cfg(
        protocol={"timeout_ms": 100, "retries": 1, "heartbeat_seconds": 5}, **over
    )


def _scent(scent, intensity=0.35, duration=2.0, scene="Forest"):
    return {
        "scene": scene,
        "scent": scent,
        "intensity": intensity,
        "duration": duration,
        "timestamp": "2026-12-13T00:00:00Z",
    }


def _wait_until(predicate, timeout=2.0, interval=0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


# --- Port-thread fixtures and helpers -------------------------------------


def ready_hello(msg_id):
    return to_wire(
        {
            "id": msg_id,
            "type": "hello_response",
            "payload": {"device": "ESP32", "firmware": "1.0.0", "status": "ready"},
        }
    )


def booting_hello(msg_id):
    return to_wire(
        {
            "id": msg_id,
            "type": "hello_response",
            "payload": {"device": "ESP32", "firmware": "1.0.0", "status": "booting"},
        }
    )


def ack(msg_id):
    return to_wire({"id": msg_id, "type": "ack"})


def nack(msg_id, code):
    return to_wire({"id": msg_id, "type": "nack", "payload": {"error": code}})


def hb_response(msg_id):
    return to_wire({"id": msg_id, "type": "heartbeat_response"})


class FakeTransport:
    """Scripted transport: read_line pops the next script entry (None = silence).

    auto=True: once the script is exhausted, hello -> ready response and
    heartbeat -> heartbeat_response (echoing the last written id), so the
    controller's reconnect handshake succeeds against this same instance.
    close() is recorded; the fake stays "open" (models a device that is
    still physically there).
    """

    def __init__(self, script, auto=False):
        self.script = list(script)
        self.auto = auto
        self.written = []
        self.closes = 0
        self._last_written = None

    def write_line(self, line):
        msg = parse_message(line)
        self.written.append(msg)
        self._last_written = msg

    def read_line(self, timeout):
        if self.script:
            return self.script.pop(0)
        if self.auto and self._last_written is not None:
            mtype = self._last_written.get("type")
            msg_id = self._last_written.get("id")
            if mtype == "hello":
                return ready_hello(msg_id)
            if mtype == "heartbeat":
                return hb_response(msg_id)
        return None

    def close(self):
        self.closes += 1

    @property
    def is_open(self):
        return True


@pytest.fixture
def make_controller():
    """Factory: real EventBus + real controller + recording spy (house style)."""

    def _make(config=None):
        bus = EventBus(_StubLogger())
        spy = _RecordingStubLogger()
        engine = SerialController(bus, config=config or _cfg(), logger=spy)
        return bus, engine, spy

    return _make


@pytest.fixture
def make_controller_with_fake():
    def _make(script, config=None, auto=False):
        bus = EventBus(_StubLogger())
        spy = _RecordingStubLogger()
        fake = FakeTransport(script, auto=auto)
        engine = SerialController(
            bus, config=config or _fast_cfg(), logger=spy, transport=fake
        )
        return bus, engine, spy, fake

    return _make


# --- Task 4: core (mapping, conversions, bounded queue) ---------------------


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


def test_unhashable_scent_warns_and_never_raises(make_controller):
    # Scan batch 2 #7: SCENT_TO_CARTRIDGE.get() on a non-hashable scent
    # raised TypeError on the AI thread — the "never raises" contract above
    # on_scent_triggered. Direct call: bus dispatch is best-effort and would
    # swallow the raise.
    _, engine, spy = make_controller()
    engine.on_scent_triggered(_scent(["Pine"]))  # must not raise
    assert engine._queue.empty()
    assert any("non-string scent" in w for w in spy.warnings)


# --- Task 5: port thread (handshake gate, retries, heartbeat, lifecycle) ---


def test_disabled_device_warns_once_and_drops():
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    engine = SerialController(
        bus, config=_cfg(simulation=False, serial_port=None), logger=spy
    )
    engine.start()
    assert engine._thread is None  # no thread launched
    bus.publish("ScentTriggered", _scent("Pine"))
    bus.publish("ScentTriggered", _scent("Pine"))
    engine.stop()  # safe when never running
    assert engine._queue.empty()
    assert len([w for w in spy.warnings if "no serial_port" in w]) == 1
    assert len([w for w in spy.warnings if "dropped" in w]) == 1


def test_happy_path_handshake_then_activate(make_controller_with_fake):
    bus, engine, spy, fake = make_controller_with_fake(
        [ready_hello("cmd-1"), ack("cmd-2")]
    )
    engine.start()
    try:
        bus.publish("ScentTriggered", _scent("Pine"))
        assert _wait_until(lambda: len(fake.written) >= 2)
        hello, activate = fake.written[0], fake.written[1]
        assert hello["type"] == "hello"
        assert hello["payload"]["client"] == "SceneSense"
        assert activate["type"] == "activate"
        assert activate["payload"] == {
            "cartridge": "pine",
            "intensity": 35,
            "duration": 2.0,
        }
        # the firmware rejects non-integer intensity (protocol.cpp integer check) —
        # equality alone would let 35.0 through
        assert isinstance(activate["payload"]["intensity"], int)
        assert any("cmd-2" in i for i in spy.infos)
    finally:
        engine.stop()


def test_timeout_retries_then_reconnects_then_resends(
    make_controller_with_fake,
):  # Review Focus #3
    bus, engine, spy, fake = make_controller_with_fake(
        [ready_hello("cmd-1")], auto=True
    )
    engine.start()
    try:
        bus.publish("ScentTriggered", _scent("Pine"))
        assert _wait_until(lambda: any("giving up" in w for w in spy.warnings))
        acts = [w for w in fake.written if w["type"] == "activate"]
        hellos = [w for w in fake.written if w["type"] == "hello"]
        assert [a["id"] for a in acts] == [
            "cmd-2",
            "cmd-2",
            "cmd-4",
        ]  # same-id retry, fresh-id resend
        assert len(hellos) == 2  # initial + reconnect handshake
        assert fake.closes == 1  # exactly one reconnect
        # The queue keeps accepting: a later command still reaches the wire.
        bus.publish("ScentTriggered", _scent("Petrichor", scene="Ocean"))
        assert _wait_until(
            lambda: any(
                w["type"] == "activate" and w["payload"]["cartridge"] == "petrichor"
                for w in fake.written
            )
        )
    finally:
        engine.stop()


class _ReadFailOnActivate(FakeTransport):
    """First read after an activate write raises OSError (a USB glitch
    mid-wait); every later read behaves like the base fake."""

    def __init__(self, script, auto=False):
        super().__init__(script, auto=auto)
        self._raised = False

    def read_line(self, timeout):
        last = self._last_written
        if not self._raised and last is not None and last.get("type") == "activate":
            self._raised = True
            raise OSError("usb glitch")
        return super().read_line(timeout)


class _WriteFailOnFirstActivate(FakeTransport):
    """First activate write raises OSError (USB brownout mid-write); every
    later write behaves like the base fake."""

    def __init__(self, script, auto=False):
        super().__init__(script, auto=auto)
        self._raised = False

    def write_line(self, line):
        msg = parse_message(line)
        if not self._raised and msg.get("type") == "activate":
            self._raised = True
            raise OSError("usb glitch")
        super().write_line(line)


def test_write_with_no_transport_returns_false(make_controller):
    # Scan T2-1 (guard half): writing with no transport must return False —
    # the old code dereferenced None, raising an AttributeError that
    # _IO_ERRORS does not cover, so it escaped to _run's generic net.
    _, engine, _ = make_controller()
    assert engine._transport is None
    assert engine._write({"id": "x", "type": "heartbeat"}) is False


def test_midloop_disconnect_reconnects_and_resends(make_controller_with_fake):
    # Scan T2-1: a USB glitch during the ack wait left _transport None; the
    # next attempt's _write raised AttributeError, _run's net ate it, and the
    # command was dropped — skipping the designed reconnect + fresh-id
    # resend. With the fix: break to reconnect, resend on a fresh id, and
    # the warning names the dead link, not "timed out".
    # Script: initial hello, reconnect hello (cmd-3), then the ack the
    # resend waits for — _wait_for drains mismatched lines, so every read
    # before the ack must be served explicitly.
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    fake = _ReadFailOnActivate(
        [ready_hello("cmd-1"), ready_hello("cmd-3"), ack("cmd-4")], auto=True
    )
    engine = SerialController(bus, config=_fast_cfg(), logger=spy, transport=fake)
    engine.start()
    try:
        bus.publish("ScentTriggered", _scent("Pine"))
        assert _wait_until(lambda: any("resent activate" in i for i in spy.infos))
        acts = [w for w in fake.written if w["type"] == "activate"]
        # Attempt wrote cmd-2; the resend carries a fresh id (cmd-4: the
        # reconnect handshake took cmd-3).
        assert [a["id"] for a in acts] == ["cmd-2", "cmd-4"]
        assert len([w for w in fake.written if w["type"] == "hello"]) == 2
        assert fake.closes == 1  # one disconnect; the injected fake is reused
        assert not any("loop error" in w for w in spy.warnings)  # net never reached
        # PM minor 1: the episode is logged as a dead link, not a timeout.
        assert any("link lost" in w for w in spy.warnings)
        assert not any("timed out" in w for w in spy.warnings)
        assert not any("giving up" in w for w in spy.warnings)  # resend was acked
    finally:
        engine.stop()


def test_write_failure_reconnects_and_resends(make_controller_with_fake):
    # Scan batch 1 (2026-12-24) #2: a write-side failure returned False
    # outright — command dropped — while the symmetric read-side failure
    # (test above) got reconnect + fresh-id resend. The engine had already
    # latched the scene, so the miss was sticky. _write's own comment
    # documents the contract: callers fall through to their reconnect paths.
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    fake = _WriteFailOnFirstActivate(
        [ready_hello("cmd-1"), ready_hello("cmd-3"), ack("cmd-4")], auto=True
    )
    engine = SerialController(bus, config=_fast_cfg(), logger=spy, transport=fake)
    engine.start()
    try:
        bus.publish("ScentTriggered", _scent("Pine"))
        assert _wait_until(lambda: any("resent activate" in i for i in spy.infos))
        acts = [w for w in fake.written if w["type"] == "activate"]
        # The failed attempt never reached the wire; the resend carries a
        # fresh id (cmd-4: the reconnect handshake took cmd-3).
        assert [a["id"] for a in acts] == ["cmd-4"]
        assert len([w for w in fake.written if w["type"] == "hello"]) == 2
        assert fake.closes == 1  # one disconnect; the injected fake is reused
        assert not any("loop error" in w for w in spy.warnings)
        assert any("link lost" in w for w in spy.warnings)
        assert not any("timed out" in w for w in spy.warnings)
        assert not any("giving up" in w for w in spy.warnings)  # resend was acked
    finally:
        engine.stop()


def test_nack_is_definitive_no_retry(make_controller_with_fake):
    bus, engine, spy, fake = make_controller_with_fake(
        [ready_hello("cmd-1"), nack("cmd-2", "busy")]
    )
    engine.start()
    try:
        bus.publish("ScentTriggered", _scent("Pine"))
        assert _wait_until(lambda: any("busy" in w for w in spy.warnings))
        acts = [w for w in fake.written if w["type"] == "activate"]
        assert len(acts) == 1  # NACK is definitive: no retry, no reconnect
        assert fake.closes == 0
    finally:
        engine.stop()


def test_booting_device_gates_commands(make_controller_with_fake):  # Review Focus #4
    bus, engine, _, fake = make_controller_with_fake(
        [booting_hello("cmd-1"), booting_hello("cmd-2")]
    )
    engine.start()
    try:
        bus.publish("ScentTriggered", _scent("Pine"))
        time.sleep(
            0.3
        )  # generous over the 0.05 s loop poll; asserts absence, not elapsed time
        assert not any(w["type"] == "activate" for w in fake.written)
        assert (
            len([w for w in fake.written if w["type"] == "hello"]) >= 2
        )  # lazily retried
        fake.script.append(ready_hello("cmd-99"))  # device finishes booting
        assert _wait_until(
            lambda: any(
                w["type"] == "activate" and w["payload"]["cartridge"] == "pine"
                for w in fake.written
            )
        )
    finally:
        engine.stop()


def test_heartbeat_fires_while_idle():
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    sim = SimulatedTransport()
    written = []
    orig_write = sim.write_line

    def recording_write(line):
        written.append(parse_message(line))
        orig_write(line)

    sim.write_line = recording_write  # instance attribute shadows the method
    engine = SerialController(
        bus,
        config=_cfg(
            protocol={"timeout_ms": 100, "retries": 1, "heartbeat_seconds": 0.2}
        ),
        logger=spy,
        transport=sim,
    )
    engine.start()
    try:
        bus.publish(
            "ScentTriggered", _scent("Pine")
        )  # first command establishes the connection
        assert _wait_until(
            lambda: sum(1 for w in written if w["type"] == "heartbeat") >= 2,
            timeout=3.0,
        )
    finally:
        engine.stop()


def test_stop_is_idempotent_and_joins(make_controller_with_fake):
    bus, engine, _, fake = make_controller_with_fake(
        [ready_hello("cmd-1"), ack("cmd-2")]
    )
    engine.start()
    engine.start()  # double-start guard
    # Lazy connect: the transport materializes on the first command, so a
    # connection must exist before "transport closed" is assertable.
    bus.publish("ScentTriggered", _scent("Pine"))
    assert _wait_until(lambda: len(fake.written) >= 2)
    engine.stop()
    engine.stop()  # idempotent
    assert engine._thread is None or not engine._thread.is_alive()
    assert fake.closes >= 1


def test_handshake_honors_stop_event(make_controller_with_fake):
    # Tier 2 teardown race: stop() joins the port thread with a 2 s budget,
    # but the handshake retry loop can keep a full timeout cycle per attempt.
    # A stop that lands before/during the loop must be honored between
    # attempts — the wire stays silent.
    _, engine, _, fake = make_controller_with_fake([])
    engine._transport = fake  # materialized as _run would on first connect
    engine._stop_event.set()
    assert engine._handshake() is False
    assert fake.written == []


def test_send_command_honors_stop_event(make_controller_with_fake):
    # Same race on the command path: with stop set, _send_command must not
    # write, and must not run the reconnect+resend cycle that overruns
    # stop()'s join budget.
    _, engine, _, fake = make_controller_with_fake([])
    engine._transport = fake
    engine._stop_event.set()
    assert engine._send_command(("pine", 35, 2.0)) is False
    assert fake.written == []


class _CloseOnShutdownFake(FakeTransport):
    """FakeTransport that really closes: is_open flips on close(), the way a
    real transport does after a teardown."""

    def __init__(self, script):
        super().__init__(script)
        self.open = True

    def close(self):
        super().close()
        self.open = False

    @property
    def is_open(self):
        return self.open


def test_stop_releases_injected_transport_for_restart():
    # Tier 3 item 9: stop() is a full teardown. A restarted controller must
    # re-materialize from config instead of dead-ending forever on the closed
    # injected transport ("transport is closed" warnings, no handshake).
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    fake = _CloseOnShutdownFake([ready_hello("cmd-1"), ack("cmd-2")])
    engine = SerialController(bus, config=_fast_cfg(), logger=spy, transport=fake)
    engine.start()
    try:
        bus.publish("ScentTriggered", _scent("Pine"))
        assert _wait_until(lambda: any("acknowledged" in i for i in spy.infos))
        engine.stop()
        assert not fake.is_open  # stop closed the injected transport
        spy.infos.clear()
        engine.start()  # restart must not dead-end on the closed injection
        bus.publish("ScentTriggered", _scent("Pine"))
        assert _wait_until(
            lambda: any("acknowledged" in i for i in spy.infos), timeout=2.0
        )
    finally:
        engine.stop()


def test_outage_attempt_details_stay_off_the_info_stream(make_controller_with_fake):
    # Tier 3 item 11: with a command queued and the device silent, the port
    # thread re-handshakes every _IDLE_POLL_S. Per-attempt "sent" lines are
    # debug detail; INFO stays for milestones and failures stay throttled
    # (HS-01 cadence) — otherwise an outage spams the INFO stream.
    bus, engine, spy, _ = make_controller_with_fake([])
    engine.start()
    try:
        bus.publish("ScentTriggered", _scent("Pine"))
        time.sleep(0.5)
        assert not [i for i in spy.infos if "attempt" in i]
        # The episode is still visible where it belongs: throttled warnings.
        assert any("handshake attempt" in w for w in spy.warnings)
    finally:
        engine.stop()


# --- connect-failure warning cadence (log hygiene) --------------------------


class _FlippableTransport(FakeTransport):
    """FakeTransport whose is_open can be toggled (models a device that goes
    away / a cable yanked). Writes always succeed, so failures surface through
    the connect path, not the I/O path."""

    def __init__(self, script):
        super().__init__(script)
        self.open = False

    @property
    def is_open(self):
        return self.open


def test_connect_failure_warning_is_throttled():
    # The port thread retries _connect every _IDLE_POLL_S while a command is
    # queued; an unreachable device must not log one warning per retry.
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    fake = _FlippableTransport([])
    engine = SerialController(bus, config=_fast_cfg(), logger=spy, transport=fake)
    engine.start()
    try:
        bus.publish("ScentTriggered", _scent("Pine"))
        time.sleep(0.4)  # ~8 loop polls at 50 ms; unthrottled this logs ~8 warnings
        closed = [w for w in spy.warnings if "transport is closed" in w]
        assert len(closed) == 1  # first failure warns; repeats wait for the interval
        assert not any(w["type"] == "hello" for w in fake.written)
    finally:
        engine.stop()


def test_connect_failure_rewarns_after_interval(monkeypatch):
    # A failure episode that lasts (device absent for minutes) must keep
    # warning at the throttled cadence, not once per controller lifetime.
    monkeypatch.setattr("app.device.serial_controller._CONNECT_WARN_INTERVAL_S", 0.05)
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    fake = _FlippableTransport([])
    engine = SerialController(bus, config=_fast_cfg(), logger=spy, transport=fake)
    engine.start()
    try:
        bus.publish("ScentTriggered", _scent("Pine"))
        time.sleep(0.4)  # 0.4 s at a 0.05 s interval -> several repeats
        closed = [w for w in spy.warnings if "transport is closed" in w]
        assert len(closed) >= 3
    finally:
        engine.stop()


def test_connect_success_resets_warning_cadence():
    # After a successful connect, the NEXT failure episode must warn
    # immediately: the previous episode's interval must not swallow it.
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    fake = _FlippableTransport([])
    engine = SerialController(bus, config=_fast_cfg(), logger=spy, transport=fake)
    engine.start()
    try:
        bus.publish("ScentTriggered", _scent("Pine"))
        assert _wait_until(
            lambda: any("transport is closed" in w for w in spy.warnings)
        )
        # Device appears on the same transport: hello -> ready, activate -> ack.
        fake.script.extend([ready_hello("cmd-1"), ack("cmd-2")])
        fake.open = True
        assert _wait_until(
            lambda: any(w["type"] == "activate" for w in fake.written), timeout=2.0
        )
        # Cable yanked again: the queued command times out and triggers a
        # reconnect, whose first failure must warn without waiting out the
        # previous episode's interval.
        fake.open = False
        n_before = len([w for w in spy.warnings if "transport is closed" in w])
        bus.publish("ScentTriggered", _scent("Petrichor", scene="Ocean"))
        assert _wait_until(
            lambda: (
                len([w for w in spy.warnings if "transport is closed" in w]) > n_before
            ),
            timeout=2.0,
        )
    finally:
        engine.stop()
