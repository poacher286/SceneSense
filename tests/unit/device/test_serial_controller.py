"""SerialController tests: ScentAction routing, outcomes, state events + port thread.

SEM Phase A re-point (plan §3): the controller subscribes "ScentAction"
(replaces "ScentTriggered"); queue entries are (kind, payload) with kinds
activate/stop/status; every resolved action publishes exactly one
"DeviceActionOutcome" from the port-thread send paths (single resolve
point); "DeviceStateChanged" publishes ONLY on terminal episode transitions
(DEV-1: the mid-command _reconnect path publishes nothing).

Pre-SEM behaviours stay pinned: mapping/conversion validation, drop-oldest
queue, lazy connect + handshake gate, same-id retries, reconnect + fresh-id
resend (C1), idle heartbeat, stop-event teardown budget, warning cadence.
"""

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


# --- ScentAction payload builders (plan §3 pinned shapes) --------------------

_TS = "2026-12-30T00:00:00Z"


def _release(
    action_id="sem-1",
    scent="Pine",
    intensity=0.35,
    duration=2.0,
    scene="Forest",
    reason="confirmed_scene_entry",
):
    return {
        "action": "release",
        "action_id": action_id,
        "scene": scene,
        "scent": scent,
        "intensity": intensity,
        "duration": duration,
        "reason": reason,
        "timestamp": _TS,
    }


def _stop(action_id="sem-2", reason="transition_target"):
    return {
        "action": "stop",
        "action_id": action_id,
        "reason": reason,
        "timestamp": _TS,
    }


def _status_request(action_id="sem-3", reason="reconnect_safe_state"):
    return {
        "action": "status_request",
        "action_id": action_id,
        "reason": reason,
        "timestamp": _TS,
    }


def _wait_until(predicate, timeout=2.0, interval=0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


# --- Wire helpers and fakes ---------------------------------------------------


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


def status_response(msg_id, state="ready"):
    return to_wire(
        {
            "id": msg_id,
            "type": "status_response",
            "payload": {"state": state, "uptime": 0, "firmware": "1.0.0"},
        }
    )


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


class _AutoSim(FakeTransport):
    """Answers hello/activate/stop with acks and status with a status_response
    (echoing the written id); heartbeats answered or silenced per flag — the
    terminal-loss / recovery scenario driver (plan §3 DeviceStateChanged)."""

    def __init__(self, answer_heartbeats=True):
        super().__init__([])
        self.answer_heartbeats = answer_heartbeats

    def read_line(self, timeout):
        last = self._last_written
        if last is None:
            return None
        mtype, msg_id = last.get("type"), last.get("id")
        if mtype == "hello":
            return ready_hello(msg_id)
        if mtype == "heartbeat":
            return hb_response(msg_id) if self.answer_heartbeats else None
        if mtype == "status":
            return status_response(msg_id)
        return ack(msg_id)


class _StopSilenceThenAck(FakeTransport):
    """First stop read is silent (timeout), the second answers with an ack of
    the SAME id — the same-id retry contract for stop."""

    def __init__(self, script):
        super().__init__(script)

    def read_line(self, timeout):
        # _wait_for POLLS read_line until its deadline, so "first read" is
        # not a reliable attempt marker — key off the stop WRITE count
        # instead: silent while only one stop has been written, ack after.
        last = self._last_written
        if last is not None and last.get("type") == "stop":
            stops = [w for w in self.written if w.get("type") == "stop"]
            if len(stops) == 1:
                return None  # first attempt times out
            return ack(last["id"])
        return super().read_line(timeout)


class _WriteFailOnStop(FakeTransport):
    """Stop writes raise OSError (USB glitch on the stop send)."""

    def write_line(self, line):
        msg = parse_message(line)
        if msg.get("type") == "stop":
            raise OSError("usb glitch")
        super().write_line(line)


class _Recorder:
    """Collects DeviceActionOutcome / DeviceStateChanged payloads."""

    def __init__(self, bus):
        self.outcomes = []
        self.states = []
        bus.subscribe("DeviceActionOutcome", self.outcomes.append)
        bus.subscribe("DeviceStateChanged", self.states.append)

    def outcome_for(self, action_id):
        return [o for o in self.outcomes if o.get("action_id") == action_id]


@pytest.fixture
def make_controller():
    """Factory: real EventBus + real controller + recording spy (house style)."""

    def _make(config=None):
        bus = EventBus(_StubLogger())
        spy = _RecordingStubLogger()
        engine = SerialController(bus, config=config or _cfg(), logger=spy)
        return bus, engine, spy, _Recorder(bus)

    return _make


@pytest.fixture
def make_controller_with_fake():
    def _make(script, config=None, auto=False, fake=None):
        bus = EventBus(_StubLogger())
        spy = _RecordingStubLogger()
        fake = fake if fake is not None else FakeTransport(script, auto=auto)
        engine = SerialController(
            bus, config=config or _fast_cfg(), logger=spy, transport=fake
        )
        return bus, engine, spy, fake, _Recorder(bus)

    return _make


# --- Subscription contract -----------------------------------------------------


def test_controller_subscribes_scent_action_not_scent_triggered(make_controller):
    # Plan §3: ScentAction replaces ScentTriggered as the controller's only
    # subscription (SEM is the ScentTriggered subscriber now).
    bus, _, _, _ = make_controller()
    assert bus.get_metrics("ScentAction")["subscribers_count"] == 1
    assert "error" in bus.get_metrics("ScentTriggered")


# --- Core (mapping, conversions, bounded queue) ---------------------------------


def test_release_action_enqueues_an_activate(make_controller):
    bus, engine, _, _ = make_controller()
    bus.publish("ScentAction", _release())
    assert engine._queue.qsize() == 1
    kind, _payload = engine._queue.get_nowait()
    assert kind == "activate"


def test_stop_and_status_kinds_enqueue(make_controller):
    bus, engine, _, _ = make_controller()
    bus.publish("ScentAction", _stop())
    bus.publish("ScentAction", _status_request())
    kinds = [engine._queue.get_nowait()[0] for _ in range(2)]
    assert kinds == ["stop", "status"]


def test_invalid_channel_publishes_failed_outcome(make_controller):
    # Plan §3: unmapped scent -> warn + drop + DeviceActionOutcome failed
    # error="invalid_channel" so SEM cannot hang.
    bus, engine, spy, rec = make_controller()
    bus.publish("ScentAction", _release(scent="Sparkle"))
    assert engine._queue.empty()
    assert any("Sparkle" in w for w in spy.warnings)
    outcomes = rec.outcome_for("sem-1")
    assert len(outcomes) == 1
    assert outcomes[0]["outcome"] == "failed"
    assert outcomes[0]["error"] == "invalid_channel"


def test_queue_full_drop_publishes_failed_for_dropped_action(make_controller):
    # DEV-10: the dropped action_id gets an immediate failed outcome — SEM
    # never waits out a timeout for a command that was never queued.
    bus, engine, spy, rec = make_controller()
    for i in range(32):
        bus.publish("ScentAction", _release(action_id=f"sem-{i + 1}"))
    bus.publish("ScentAction", _release(action_id="sem-33"))
    assert engine._queue.qsize() == 32
    # Drop-oldest stays: the SECOND action is now at the head.
    kind, _payload = engine._queue.get_nowait()
    assert kind == "activate"
    dropped = rec.outcome_for("sem-1")
    assert len(dropped) == 1
    assert dropped[0]["outcome"] == "failed"
    assert any("dropped" in w.lower() for w in spy.warnings)
    # The kept commands have no outcome yet (unresolved).
    assert rec.outcome_for("sem-33") == []


def test_malformed_action_warns_and_enqueues_nothing(make_controller):
    bus, engine, spy, _rec = make_controller()
    release = _release()
    del release["duration"]  # required key missing
    bus.publish("ScentAction", release)
    assert engine._queue.empty()
    assert spy.warnings


def test_invalid_action_payloads_never_raise(make_controller):
    # Validation (plan §3): dict; action in the three kinds; non-empty
    # action_id str. Everything else warns and drops — no queue, no wire.
    bus, engine, spy, _rec = make_controller()
    bus.publish("ScentAction", "not-a-dict")
    bus.publish("ScentAction", {"action": "launch", "action_id": "sem-9"})
    bus.publish("ScentAction", {"action": "stop", "action_id": ""})
    bus.publish("ScentAction", {"action": "release", "scent": "Pine"})
    assert engine._queue.empty()
    assert spy.warnings
    bus.publish("ScentAction", _release(scent=["Pine"]))  # unhashable: never raises
    assert engine._queue.empty()


def test_intensity_rounds_and_clamps_on_the_wire(make_controller_with_fake):
    fake = _AutoSim()
    bus, engine, _spy, fake, rec = make_controller_with_fake([], fake=fake)
    engine.start()
    try:
        bus.publish("ScentAction", _release(action_id="sem-1", intensity=0.354))
        bus.publish("ScentAction", _release(action_id="sem-2", intensity=1.0))
        bus.publish("ScentAction", _release(action_id="sem-3", intensity=0.0))
        assert _wait_until(lambda: len(rec.outcomes) >= 3)
        acts = [w for w in fake.written if w["type"] == "activate"]
        assert [a["payload"]["intensity"] for a in acts] == [35, 100, 0]
        # the firmware rejects non-integer intensity (protocol.cpp integer check)
        assert all(isinstance(a["payload"]["intensity"], int) for a in acts)
    finally:
        engine.stop()


# --- ScentAction routing on the wire --------------------------------------------


def test_release_reaches_wire_as_activate_and_acks_once(make_controller_with_fake):
    bus, engine, spy, fake, rec = make_controller_with_fake(
        [ready_hello("cmd-1"), ack("cmd-2")]
    )
    engine.start()
    try:
        bus.publish("ScentAction", _release())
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
        assert any("cmd-2" in i for i in spy.infos)
        # Single resolve point: exactly one outcome, acked, for the action.
        assert _wait_until(lambda: len(rec.outcomes) == 1)
        outcome = rec.outcomes[0]
        assert outcome["action_id"] == "sem-1"
        assert outcome["action"] == "release"
        assert outcome["outcome"] == "acked"
        assert outcome["error"] is None
        assert "timestamp" in outcome
    finally:
        engine.stop()


def test_stop_reaches_wire_and_acks(make_controller_with_fake):
    bus, engine, _spy, fake, rec = make_controller_with_fake(
        [ready_hello("cmd-1"), ack("cmd-2")]
    )
    engine.start()
    try:
        bus.publish("ScentAction", _stop())
        assert _wait_until(lambda: len(rec.outcomes) == 1)
        stops = [w for w in fake.written if w["type"] == "stop"]
        assert len(stops) == 1
        assert stops[0]["id"] == "cmd-2"  # PROTOCOL.md: {"id", "type"} only
        assert set(stops[0]) == {"id", "type"}
        assert rec.outcomes[0]["action"] == "stop"
        assert rec.outcomes[0]["outcome"] == "acked"
    finally:
        engine.stop()


def test_status_request_reaches_wire_and_accepts_status_response(
    make_controller_with_fake,
):
    bus, engine, _spy, fake, rec = make_controller_with_fake(
        [ready_hello("cmd-1"), status_response("cmd-2")]
    )
    engine.start()
    try:
        bus.publish("ScentAction", _status_request())
        assert _wait_until(lambda: len(rec.outcomes) == 1)
        statuses = [w for w in fake.written if w["type"] == "status"]
        assert len(statuses) == 1
        assert set(statuses[0]) == {"id", "type"}  # PROTOCOL.md shape
        assert rec.outcomes[0]["action"] == "status_request"
        assert rec.outcomes[0]["outcome"] == "acked"
    finally:
        engine.stop()


def test_status_request_accepts_plain_ack(make_controller_with_fake):
    # Plan §3: status_request accepts status_response OR ack matched by id.
    bus, engine, _spy, _fake, rec = make_controller_with_fake(
        [ready_hello("cmd-1"), ack("cmd-2")]
    )
    engine.start()
    try:
        bus.publish("ScentAction", _status_request())
        assert _wait_until(lambda: len(rec.outcomes) == 1)
        assert rec.outcomes[0]["outcome"] == "acked"
    finally:
        engine.stop()


def test_status_request_timeout_publishes_failed(make_controller_with_fake):
    bus, engine, _spy, _fake, rec = make_controller_with_fake(
        [ready_hello("cmd-1")]  # device silent on status
    )
    engine.start()
    try:
        bus.publish("ScentAction", _status_request())
        assert _wait_until(lambda: len(rec.outcomes) == 1, timeout=3.0)
        outcome = rec.outcomes[0]
        assert outcome["action"] == "status_request"
        assert outcome["outcome"] == "failed"
        assert outcome["error"] == "timeout"
    finally:
        engine.stop()


def test_stop_same_id_retry_then_ack(make_controller_with_fake):
    fake = _StopSilenceThenAck([ready_hello("cmd-1")])
    bus, engine, _spy, fake, rec = make_controller_with_fake([], fake=fake)
    engine.start()
    try:
        bus.publish("ScentAction", _stop())
        assert _wait_until(lambda: len(rec.outcomes) == 1, timeout=3.0)
        stops = [w for w in fake.written if w["type"] == "stop"]
        assert len(stops) == 2  # first attempt timed out
        assert stops[0]["id"] == stops[1]["id"]  # SAME id on retry
        assert rec.outcomes[0]["outcome"] == "acked"
    finally:
        engine.stop()


def test_stop_timeout_exhausted_publishes_failed(make_controller_with_fake):
    bus, engine, _spy, _fake, rec = make_controller_with_fake(
        [ready_hello("cmd-1")]  # silent: every stop attempt times out
    )
    engine.start()
    try:
        bus.publish("ScentAction", _stop())
        assert _wait_until(lambda: len(rec.outcomes) == 1, timeout=3.0)
        assert rec.outcomes[0]["outcome"] == "failed"
        assert rec.outcomes[0]["error"] == "timeout"
    finally:
        engine.stop()


def test_stop_link_lost_never_resent(make_controller_with_fake):
    # Plan §3: stop on link loss -> failed, NO resend (a stale stop is never
    # replayed). _write's failure already disconnected; the stop send path
    # must resolve the outcome and stop there.
    fake = _WriteFailOnStop([ready_hello("cmd-1")])
    bus, engine, _spy, fake, rec = make_controller_with_fake([], fake=fake)
    engine.start()
    try:
        bus.publish("ScentAction", _stop())
        assert _wait_until(lambda: len(rec.outcomes) == 1, timeout=3.0)
        outcome = rec.outcomes[0]
        assert outcome["action"] == "stop"
        assert outcome["outcome"] == "failed"
        assert outcome["error"] == "link_lost"
        time.sleep(0.2)  # no SECOND stop may ever follow
        stops = [w for w in fake.written if w["type"] == "stop"]
        assert len(stops) <= 1
        assert len(rec.outcomes) == 1  # resolved exactly once
    finally:
        engine.stop()


# --- Disabled / DEV-10 -------------------------------------------------------------


def test_disabled_device_publishes_immediate_failed_per_action():
    # DEV-10: the disabled path publishes failed IMMEDIATELY for the dropped
    # action_id — SEM never waits out a timeout for a command never queued.
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    engine = SerialController(
        bus, config=_cfg(simulation=False, serial_port=None), logger=spy
    )
    rec = _Recorder(bus)
    engine.start()
    assert engine._thread is None  # no thread launched
    bus.publish("ScentAction", _release(action_id="sem-1"))
    bus.publish("ScentAction", _release(action_id="sem-2"))
    engine.stop()  # safe when never running
    assert engine._queue.empty()
    assert len([w for w in spy.warnings if "no serial_port" in w]) == 1
    failed = [o for o in rec.outcomes if o["outcome"] == "failed"]
    assert sorted(o["action_id"] for o in failed) == ["sem-1", "sem-2"]
    assert all(o["action"] == "release" for o in failed)


# --- Activate send paths (C1: same-id retries + reconnect fresh-id resend) --------


def test_timeout_retries_then_reconnects_then_resends(make_controller_with_fake):
    bus, engine, spy, fake, rec = make_controller_with_fake(
        [ready_hello("cmd-1")], auto=True
    )
    engine.start()
    try:
        bus.publish("ScentAction", _release(action_id="sem-1"))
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
        # The give-up path resolves the outcome EXACTLY ONCE (single
        # resolve point) — failed, not acked.
        assert _wait_until(lambda: len(rec.outcomes) == 1)
        assert rec.outcomes[0]["action_id"] == "sem-1"
        assert rec.outcomes[0]["outcome"] == "failed"
        # The queue keeps accepting: a later command still reaches the wire.
        bus.publish(
            "ScentAction",
            _release(action_id="sem-2", scent="Petrichor", scene="Ocean"),
        )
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


class _WriteFailOnKinds(_AutoSim):
    """Writes of the listed kinds raise OSError (USB glitch on that send),
    each kind only on its FIRST write; every later write behaves normally and
    the inherited _AutoSim keeps answering, so a later command can close the
    episode with a successful handshake."""

    def __init__(self, kinds):
        super().__init__()
        self.kinds = frozenset(kinds)
        self._raised = set()

    def write_line(self, line):
        msg = parse_message(line)
        kind = msg.get("type")
        if kind in self.kinds and kind not in self._raised:
            self._raised.add(kind)
            raise OSError("usb glitch")
        super().write_line(line)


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
    _, engine, _, _ = make_controller()
    assert engine._transport is None
    assert engine._write({"id": "x", "type": "heartbeat"}) is False


def test_midloop_disconnect_reconnects_and_resends(make_controller_with_fake):
    # A USB glitch during the ack wait left _transport None; the designed
    # recovery is reconnect + fresh-id resend. DEV-1: the mid-command
    # _reconnect publishes NO DeviceStateChanged — the command's own outcome
    # event tells the truth.
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    fake = _ReadFailOnActivate(
        [ready_hello("cmd-1"), ready_hello("cmd-3"), ack("cmd-4")], auto=True
    )
    engine = SerialController(bus, config=_fast_cfg(), logger=spy, transport=fake)
    rec = _Recorder(bus)
    engine.start()
    try:
        bus.publish("ScentAction", _release(action_id="sem-1"))
        assert _wait_until(lambda: any("resent activate" in i for i in spy.infos))
        acts = [w for w in fake.written if w["type"] == "activate"]
        assert [a["id"] for a in acts] == ["cmd-2", "cmd-4"]
        assert len([w for w in fake.written if w["type"] == "hello"]) == 2
        assert fake.closes == 1  # one disconnect; the injected fake is reused
        assert not any("loop error" in w for w in spy.warnings)
        assert any("link lost" in w for w in spy.warnings)
        assert not any("timed out" in w for w in spy.warnings)
        assert not any("giving up" in w for w in spy.warnings)  # resend was acked
        # DEV-1: a transient hiccup that recovers inside one command cycle
        # publishes nothing.
        assert rec.states == []
        # Single resolve point: the acked resend resolves sem-1 exactly once.
        assert _wait_until(lambda: len(rec.outcomes) == 1)
        assert rec.outcomes[0]["action_id"] == "sem-1"
        assert rec.outcomes[0]["outcome"] == "acked"
    finally:
        engine.stop()


def test_write_failure_reconnects_and_resends(make_controller_with_fake):
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    fake = _WriteFailOnFirstActivate(
        [ready_hello("cmd-1"), ready_hello("cmd-3"), ack("cmd-4")], auto=True
    )
    engine = SerialController(bus, config=_fast_cfg(), logger=spy, transport=fake)
    rec = _Recorder(bus)
    engine.start()
    try:
        bus.publish("ScentAction", _release(action_id="sem-1"))
        assert _wait_until(lambda: any("resent activate" in i for i in spy.infos))
        acts = [w for w in fake.written if w["type"] == "activate"]
        assert [a["id"] for a in acts] == ["cmd-4"]
        assert len([w for w in fake.written if w["type"] == "hello"]) == 2
        assert fake.closes == 1
        assert not any("loop error" in w for w in spy.warnings)
        assert any("link lost" in w for w in spy.warnings)
        assert not any("timed out" in w for w in spy.warnings)
        assert not any("giving up" in w for w in spy.warnings)
        # DEV-1: transient, recovered mid-cycle -> no state event.
        assert rec.states == []
        assert _wait_until(lambda: len(rec.outcomes) == 1)
        assert rec.outcomes[0]["outcome"] == "acked"
    finally:
        engine.stop()


def test_nack_is_definitive_and_resolves_failed(make_controller_with_fake):
    bus, engine, spy, fake, rec = make_controller_with_fake(
        [ready_hello("cmd-1"), nack("cmd-2", "busy")]
    )
    engine.start()
    try:
        bus.publish("ScentAction", _release(action_id="sem-1"))
        assert _wait_until(lambda: any("busy" in w for w in spy.warnings))
        acts = [w for w in fake.written if w["type"] == "activate"]
        assert len(acts) == 1  # NACK is definitive: no retry, no reconnect
        assert fake.closes == 0
        assert _wait_until(lambda: len(rec.outcomes) == 1)
        assert rec.outcomes[0]["outcome"] == "failed"
        assert rec.outcomes[0]["error"] == "busy"  # the nack code, verbatim
        assert rec.states == []  # a NACK is not a link failure
    finally:
        engine.stop()


def test_booting_device_gates_commands(make_controller_with_fake):
    bus, engine, _, fake, _rec = make_controller_with_fake(
        [booting_hello("cmd-1"), booting_hello("cmd-2")]
    )
    engine.start()
    try:
        bus.publish("ScentAction", _release(action_id="sem-1"))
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


# --- DeviceStateChanged: terminal-loss-only publish points (DEV-1) -------------


def test_heartbeat_timeout_publishes_connected_false_then_true():
    # connected=False ONLY on terminal loss (heartbeat timeout here);
    # connected=true only on handshake success after that terminal loss.
    sim = _AutoSim(answer_heartbeats=False)
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    engine = SerialController(
        bus,
        config=_cfg(
            protocol={"timeout_ms": 100, "retries": 0, "heartbeat_seconds": 0.2}
        ),
        logger=spy,
        transport=sim,
    )
    rec = _Recorder(bus)
    engine.start()
    try:
        bus.publish("ScentAction", _release(action_id="sem-1"))
        assert _wait_until(
            lambda: any("timed out" in w for w in spy.warnings), timeout=3.0
        )
        assert _wait_until(lambda: len(rec.states) == 1, timeout=3.0)
        assert rec.states[0]["connected"] is False
        # Idle: the controller must not reconnect on its own, and must not
        # re-publish the state (episode transitions only).
        time.sleep(0.3)
        assert len(rec.states) == 1
        assert len([w for w in sim.written if w["type"] == "hello"]) == 1
        # The device answers again: the next command reconnects.
        sim.answer_heartbeats = True
        bus.publish("ScentAction", _release(action_id="sem-2"))
        assert _wait_until(lambda: len(rec.states) == 2, timeout=3.0)
        assert rec.states[1]["connected"] is True
        assert all("timestamp" in s for s in rec.states)
    finally:
        engine.stop()


def test_stop_link_loss_reports_terminal_episode_and_closes_on_reconnect(
    make_controller_with_fake,
):
    # REV-1 (D-018 item 17): a stop that dies on the link must report the
    # terminal episode like every other terminal-loss path — exactly one
    # DeviceStateChanged(connected=false) — and a later successful handshake
    # publishes connected=true (the episode closes instead of sticking).
    fake = _WriteFailOnKinds({"stop"})
    bus, engine, _spy, fake, rec = make_controller_with_fake([], fake=fake)
    engine.start()
    try:
        bus.publish("ScentAction", _stop())
        assert _wait_until(lambda: len(rec.outcomes) == 1, timeout=3.0)
        assert rec.outcomes[0]["action"] == "stop"
        assert rec.outcomes[0]["outcome"] == "failed"
        assert rec.outcomes[0]["error"] == "link_lost"
        assert _wait_until(lambda: len(rec.states) == 1, timeout=3.0)
        assert rec.states[0]["connected"] is False
        assert engine._loss_reported is True  # episode bookkeeping closed
        # Idempotency guard: a repeat call inside the same episode publishes
        # nothing (connected=false is once per episode).
        engine._report_terminal_loss()
        assert len(rec.states) == 1
        # Recovery: the next command reconnects and closes the episode.
        bus.publish("ScentAction", _release(action_id="sem-1"))
        assert _wait_until(lambda: len(rec.states) == 2, timeout=3.0)
        assert rec.states[1]["connected"] is True
        assert _wait_until(lambda: len(rec.outcomes) == 2, timeout=3.0)
        assert rec.outcomes[1]["action_id"] == "sem-1"
        assert rec.outcomes[1]["outcome"] == "acked"
    finally:
        engine.stop()


def test_status_link_loss_reports_terminal_episode(make_controller_with_fake):
    # REV-1: the status_request send path is symmetric with the activate and
    # heartbeat paths — link loss ends the episode with one connected=false.
    fake = _WriteFailOnKinds({"status"})
    bus, engine, _spy, fake, rec = make_controller_with_fake([], fake=fake)
    engine.start()
    try:
        bus.publish("ScentAction", _status_request())
        assert _wait_until(lambda: len(rec.outcomes) == 1, timeout=3.0)
        assert rec.outcomes[0]["action"] == "status_request"
        assert rec.outcomes[0]["outcome"] == "failed"
        assert rec.outcomes[0]["error"] == "link_lost"
        assert _wait_until(lambda: len(rec.states) == 1, timeout=3.0)
        assert rec.states[0]["connected"] is False
        assert engine._loss_reported is True
    finally:
        engine.stop()


# --- Port-thread lifecycle ----------------------------------------------------------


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
            "ScentAction", _release(action_id="sem-1")
        )  # first command establishes the connection
        assert _wait_until(
            lambda: sum(1 for w in written if w["type"] == "heartbeat") >= 2,
            timeout=3.0,
        )
    finally:
        engine.stop()


def test_stop_is_idempotent_and_joins(make_controller_with_fake):
    bus, engine, _, fake, _ = make_controller_with_fake(
        [ready_hello("cmd-1"), ack("cmd-2")]
    )
    engine.start()
    engine.start()  # double-start guard
    # Lazy connect: the transport materializes on the first command, so a
    # connection must exist before "transport closed" is assertable.
    bus.publish("ScentAction", _release(action_id="sem-1"))
    assert _wait_until(lambda: len(fake.written) >= 2)
    engine.stop()
    engine.stop()  # idempotent
    assert engine._thread is None or not engine._thread.is_alive()
    assert fake.closes >= 1


def test_handshake_honors_stop_event(make_controller_with_fake):
    # Tier 2 teardown: stop() joins the port thread with a 2 s budget,
    # but the handshake retry loop can keep a full timeout cycle per attempt.
    _, engine, _, fake, _ = make_controller_with_fake([])
    engine._transport = fake  # materialized as _run would on first connect
    engine._stop_event.set()
    assert engine._handshake() is False
    assert fake.written == []


def test_send_command_honors_stop_event(make_controller_with_fake):
    # Same race on the command path: with stop set, the send path must not
    # write, and must not run the reconnect+resend cycle that overruns
    # stop()'s join budget. The command is taken straight from the queue in
    # the (kind, payload) form the port thread passes it. The dropped
    # command still resolves its outcome (DEV-10: no dangling SEM timeout).
    bus, engine, _, fake, rec = make_controller_with_fake([])
    bus.publish("ScentAction", _release(action_id="sem-1"))
    command = engine._queue.get_nowait()
    engine._stop_event.set()
    engine._process_command(command)
    assert fake.written == []
    assert len(rec.outcomes) == 1
    assert rec.outcomes[0]["action_id"] == "sem-1"
    assert rec.outcomes[0]["outcome"] == "failed"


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
    # stop() is a full teardown. A restarted controller must re-materialize
    # from config instead of dead-ending forever on the closed injection.
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    fake = _CloseOnShutdownFake([ready_hello("cmd-1"), ack("cmd-2")])
    engine = SerialController(bus, config=_fast_cfg(), logger=spy, transport=fake)
    engine.start()
    try:
        bus.publish("ScentAction", _release(action_id="sem-1"))
        assert _wait_until(lambda: any("acknowledged" in i for i in spy.infos))
        engine.stop()
        assert not fake.is_open  # stop closed the injected transport
        spy.infos.clear()
        engine.start()  # restart must not dead-end on the closed injection
        bus.publish("ScentAction", _release(action_id="sem-1"))
        assert _wait_until(
            lambda: any("acknowledged" in i for i in spy.infos), timeout=2.0
        )
    finally:
        engine.stop()


def test_outage_attempt_details_stay_off_the_info_stream(make_controller_with_fake):
    # Per-attempt "sent" lines are debug detail; INFO stays for milestones
    # and failures stay throttled (log-cadence hygiene).
    bus, engine, spy, _, _ = make_controller_with_fake([])
    engine.start()
    try:
        bus.publish("ScentAction", _release(action_id="sem-1"))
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
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    fake = _FlippableTransport([])
    engine = SerialController(bus, config=_fast_cfg(), logger=spy, transport=fake)
    engine.start()
    try:
        bus.publish("ScentAction", _release(action_id="sem-1"))
        time.sleep(0.4)  # ~8 loop polls at 50 ms; unthrottled this logs ~8 warnings
        closed = [w for w in spy.warnings if "transport is closed" in w]
        assert len(closed) == 1  # first failure warns; repeats wait for the interval
        assert not any(w["type"] == "hello" for w in fake.written)
    finally:
        engine.stop()


def test_connect_failure_rewarns_after_interval(monkeypatch):
    monkeypatch.setattr("app.device.serial_controller._CONNECT_WARN_INTERVAL_S", 0.05)
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    fake = _FlippableTransport([])
    engine = SerialController(bus, config=_fast_cfg(), logger=spy, transport=fake)
    engine.start()
    try:
        bus.publish("ScentAction", _release(action_id="sem-1"))
        time.sleep(0.4)  # 0.4 s at a 0.05 s interval -> several repeats
        closed = [w for w in spy.warnings if "transport is closed" in w]
        assert len(closed) >= 3
    finally:
        engine.stop()


def test_connect_success_resets_warning_cadence():
    bus = EventBus(_StubLogger())
    spy = _RecordingStubLogger()
    fake = _FlippableTransport([])
    engine = SerialController(bus, config=_fast_cfg(), logger=spy, transport=fake)
    engine.start()
    try:
        bus.publish("ScentAction", _release(action_id="sem-1"))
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
        bus.publish(
            "ScentAction", _release(action_id="sem-2", scent="Petrichor", scene="Ocean")
        )
        assert _wait_until(
            lambda: (
                len([w for w in spy.warnings if "transport is closed" in w]) > n_before
            ),
            timeout=2.0,
        )
    finally:
        engine.stop()
