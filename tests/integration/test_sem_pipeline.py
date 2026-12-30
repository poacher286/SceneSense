"""SEM end-to-end pipeline tests (SEM Phase A plan §6).

Real EventBus + real SerialController + real SEM on a FakeClock, with the
strict SimulatedTransport subclass pattern (house precedent
tests/integration/test_simulated_device_scenarios.py:1-14): protocol
violations land in sim.strict_errors and every scenario asserts it is empty.

Scenarios (plan test-strategy table):
1. entry -> sustained -> refresh -> transition with the stop-ack-anchored
   purge deadline (QA-9).
2. fault -> reconnect -> status_request safe-state verification -> resume
   WITHOUT replaying pre-fault actions (DEV-4 / SEM-014/016).

SEM deadlines ride the injected FakeClock (driven by sem.tick() calls);
wire I/O and outcome dispatch stay on the real port thread, so the bus
contracts are exercised as they run in production.
"""

import copy
import logging
import time

from app.device.protocol import parse_message
from app.device.serial_controller import SerialController
from app.device.transport import SimulatedTransport
from app.events.event_bus import EventBus
from app.sem.scent_experience_manager import ScentExperienceManager

_SEM_CONFIG = {
    "enabled": True,
    "scene": {
        "entry_confirmation_seconds": 2.5,
        "exit_confirmation_seconds": 3.0,
        "minimum_confidence": 0.70,
    },
    "entry": {"enabled": True},
    "adaptive_refresh": {
        "enabled": True,
        "interval_seconds": 300,
        "duration_seconds": 1.0,
        "max_consecutive_refreshes": 3,
        "require_scene_stability": True,
    },
    "transition": {
        "strategy": "purge",
        "purge_duration_seconds": 8,
        "minimum_transition_interval_seconds": 10,
        "cancel_pending_transition_on_target_change": True,
    },
    "safety": {
        "disable_on_unknown_scene": True,
        "disable_on_pause": True,
        "disable_on_loading": True,
        "disable_on_device_error": True,
        "enforce_global_exposure_limits": True,
        "session_exposure_budget_seconds": 120.0,
        "action_timeout_seconds": 15.0,
        "excluded_scenes": [],
    },
}


class FakeClock:
    """Injectable monotonic clock (ruling C5): deterministic deadlines."""

    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds: float):
        self.now += seconds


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


class PipelineSim(SimulatedTransport):
    """Strict SimulatedTransport: records every controller line, flags
    protocol violations in strict_errors (F-01 precedent), and supports an
    `unresponsive` flag modelling a yanked cable (writes land, nothing is
    answered). close() records and clears pending responses but keeps
    is_open True — the device is still physically there (ScenarioSim
    precedent), so the same instance recovers across the reconnect."""

    def __init__(self, unresponsive=False):
        super().__init__()
        self.written = []
        self.strict_errors = []
        self.closes = 0
        self.unresponsive = unresponsive

    def write_line(self, line):
        msg = parse_message(line)
        if msg is None:
            self.strict_errors.append(f"unparsable controller line: {line!r}")
            return
        if not isinstance(msg.get("id"), str):
            self.strict_errors.append(f"non-str id in controller line: {msg!r}")
            return
        self.written.append(msg)
        if self.unresponsive:
            return  # recorded, never answered
        super().write_line(line)

    def close(self):
        self.closes += 1
        with self._lock:
            self._pending.clear()  # F-05: no stale response across reconnect

    def of_type(self, msg_type, **payload_match):
        found = []
        for w in self.written:
            if w.get("type") != msg_type:
                continue
            if all(w.get("payload", {}).get(k) == v for k, v in payload_match.items()):
                found.append(w)
        return found


def _wait_until(predicate, timeout=5.0, interval=0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def _stable(bus, primary, entered=(), exited=(), scores=None):
    scores = scores if scores is not None else ({primary: 0.9} if primary else {})
    bus.publish(
        "StableSceneDetectedEvent",
        {
            "primary": primary,
            "entered": list(entered),
            "exited": list(exited),
            "scores": scores,
            "scene": primary,
            "confidence": scores.get(primary) if primary else None,
            "timestamp": "2026-12-30T00:00:00Z",
            "dominance_shift": False,
        },
    )


def _trigger(bus, scene, scent, intensity, duration):
    bus.publish(
        "ScentTriggered",
        {
            "scene": scene,
            "scent": scent,
            "intensity": intensity,
            "duration": duration,
            "timestamp": "2026-12-30T00:00:00Z",
        },
    )


def _transition_releases(actions):
    """QA-9 constrains RELEASES only — the transition stop also carries
    reason transition_target."""
    return [
        a
        for a in actions
        if a["action"] == "release" and a["reason"] == "transition_target"
    ]


def _harness(clock, *, heartbeat_seconds=5, unresponsive=False):
    bus = EventBus(_StubLogger())
    sim = PipelineSim(unresponsive=unresponsive)
    sem = ScentExperienceManager(
        bus, config=copy.deepcopy(_SEM_CONFIG), logger=_StubLogger(), now_fn=clock
    )
    ctrl = SerialController(
        bus,
        config={
            "serial_port": None,
            "simulation": True,
            "protocol": {
                "timeout_ms": 150,
                "retries": 1,
                "heartbeat_seconds": heartbeat_seconds,
            },
        },
        logger=_StubLogger(),
        transport=sim,
    )
    actions = []
    outcomes = []
    states = []
    bus.subscribe("ScentAction", actions.append)
    bus.subscribe("DeviceActionOutcome", outcomes.append)
    bus.subscribe("DeviceStateChanged", states.append)
    return bus, sem, ctrl, sim, actions, outcomes, states


def test_sem_pipeline_entry_refresh_transition():
    """Entry -> sustained -> refresh -> transition, with the purge deadline
    anchored at the stop ACK (QA-9) and the wire order stop-before-activate."""
    clock = FakeClock()
    bus, sem, ctrl, sim, actions, _outcomes, states = _harness(clock)
    ctrl.start()
    try:
        # -- entry: confirm then burst ---------------------------------------
        _stable(bus, "Forest", entered=("Forest",))
        _trigger(bus, "Forest", "Pine", 0.35, 2.0)
        clock.advance(2.6)
        sem.tick()
        assert len(sim.of_type("activate")) == 0  # nothing before confirmation
        assert len(actions) == 1 and actions[0]["action"] == "release"
        assert actions[0]["reason"] == "confirmed_scene_entry"
        # The controller puts it on the wire; the sim acks; SEM sustains.
        assert _wait_until(
            lambda: len(sim.of_type("activate", cartridge="pine")) == 1
        ), sim.written
        assert _wait_until(lambda: sem.state == "SUSTAINING"), sem.state
        assert states == []  # lazy first connect publishes nothing (QA-2)

        # -- refresh: one adaptive burst when the interval elapses ------------
        clock.advance(300.1)
        sem.tick()
        refreshes = [a for a in actions if a["reason"] == "adaptive_refresh"]
        assert len(refreshes) == 1, actions
        assert refreshes[0]["duration"] == 1.0
        assert _wait_until(lambda: sem.state == "SUSTAINING"), sem.state
        assert _wait_until(
            lambda: len(sim.of_type("activate", cartridge="pine")) == 2
        ), sim.written

        # -- transition: stop -> purge (anchored at the ack) -> release --------
        _stable(bus, "Rain", entered=("Rain",), scores={"Forest": 0.4, "Rain": 0.9})
        _trigger(bus, "Rain", "Petrichor", 0.45, 3.0)
        assert sem.state == "TRANSITION_PENDING", sem.state
        clock.advance(2.6)
        sem.tick()
        assert actions[-1]["action"] == "stop", actions
        # Stop acked -> PURGING; the purge window starts AT THE ACK.
        assert _wait_until(lambda: sem.state == "PURGING"), sem.state
        clock.advance(7.9)  # just shy of purge_duration_seconds from the ack
        sem.tick()
        # QA-9: send-anchored timing must not fire early. The stop itself
        # carries reason transition_target — only RELEASES are constrained.
        assert not _transition_releases(actions), actions
        clock.advance(0.2)
        sem.tick()
        transition_releases = _transition_releases(actions)
        assert len(transition_releases) == 1, actions
        assert transition_releases[0]["scent"] == "Petrichor"
        assert transition_releases[0]["scene"] == "Rain"
        assert _wait_until(
            lambda: len(sim.of_type("activate", cartridge="petrichor")) == 1
        ), sim.written
        assert _wait_until(lambda: sem.state == "SUSTAINING"), sem.state

        # Wire order: the stop always precedes the new scent's activate.
        idx_stop = next(i for i, w in enumerate(sim.written) if w["type"] == "stop")
        idx_act = next(
            i
            for i, w in enumerate(sim.written)
            if w["type"] == "activate" and w["payload"]["cartridge"] == "petrichor"
        )
        assert idx_stop < idx_act
        assert sim.strict_errors == [], sim.strict_errors
    finally:
        ctrl.stop()
        sem.stop()


def test_sem_pipeline_fault_reconnect_no_replay():
    """Device error -> DEVICE_FAULT; when the device answers again the
    controller reconnects, SEM verifies the safe state with a
    status_request (DEV-4) and returns to IDLE WITHOUT replaying any
    pre-fault action; a new scene entry then works (resume, not replay)."""
    clock = FakeClock()
    bus, sem, ctrl, sim, actions, _outcomes, states = _harness(
        clock, heartbeat_seconds=0.3
    )
    ctrl.start()
    try:
        # Reach SUSTAINING (pine acked).
        _stable(bus, "Forest", entered=("Forest",))
        _trigger(bus, "Forest", "Pine", 0.35, 2.0)
        clock.advance(2.6)
        sem.tick()
        assert _wait_until(
            lambda: len(sim.of_type("activate", cartridge="pine")) == 1
        ), sim.written
        assert _wait_until(lambda: sem.state == "SUSTAINING"), sem.state
        n_acts_before_fault = len(sim.of_type("activate"))
        n_actions_before_fault = len(actions)

        # Yank the cable: heartbeats go unanswered -> terminal loss.
        sim.unresponsive = True
        assert _wait_until(lambda: sem.state == "DEVICE_FAULT"), sem.state
        assert [s["connected"] for s in states] == [False], states

        # The device answers again: the controller's reconnect handshake
        # succeeds -> connected=True -> SEM status_request -> acked -> IDLE.
        sim.unresponsive = False
        assert _wait_until(lambda: len(sim.of_type("status")) >= 1, timeout=8.0), (
            sim.written
        )
        assert _wait_until(lambda: sem.state == "IDLE", timeout=8.0), sem.state
        assert [s["connected"] for s in states] == [False, True], states

        # No replay: no pre-fault activate (pine) re-appears after recovery;
        # everything SEM published post-fault is a best-effort stop or a
        # safe-state query — never a release.
        assert len(sim.of_type("activate")) == n_acts_before_fault
        post_fault = actions[n_actions_before_fault:]
        assert all(a["action"] in ("stop", "status_request") for a in post_fault), (
            actions
        )

        # Resume: a NEW scene entry releases (and only then) again.
        _stable(bus, "Snow", entered=("Snow",), scores={"Snow": 0.9})
        _trigger(bus, "Snow", "ColdMint", 0.25, 2.0)
        clock.advance(2.6)
        sem.tick()
        assert _wait_until(
            lambda: len(sim.of_type("activate", cartridge="cold_mint")) == 1
        ), sim.written
        assert _wait_until(lambda: sem.state == "SUSTAINING"), sem.state
        assert sim.strict_errors == [], sim.strict_errors
    finally:
        ctrl.stop()
        sem.stop()
