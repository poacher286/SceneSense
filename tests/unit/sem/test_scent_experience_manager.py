"""Scent Experience Manager unit tests (SEM Phase A, plan §6).

Deterministic per ruling C5: every timing is a deadline on the injected
FakeClock (house pattern tests/unit/decision/test_decision_engine.py) and the
public tick() is driven synchronously — no threads, no sleeps, except the
QA-4 concurrency block which uses the house sys.setswitchinterval pattern
(tests/unit/test_event_bus.py::_tight_switch).

Contracts pinned by docs/superpowers/plans/2026-12-30-scent-experience-manager.md:
bus payloads (§3), the 8-state machine (§6 of the spec), config keys (§4).
"""

import contextlib
import copy
import logging
import sys
import threading
from datetime import UTC, datetime

import pytest

from app.device.protocol import FIRMWARE_MAX_DURATION_S
from app.events.event_bus import EventBus
from app.sem.scent_experience_manager import ScentExperienceManager

# Plan §4 defaults — the SEM config the tests build on (literal, so the suite
# does not ride on the loader landing first; the loader pins live in
# tests/unit/config/test_scent_experience_config.py).
_BASE_CONFIG = {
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

# Pinned ScentAction reason vocabulary (plan §3).
_REASONS = {"confirmed_scene_entry", "adaptive_refresh", "transition_target"}


def _config(**sections):
    cfg = copy.deepcopy(_BASE_CONFIG)
    for name, over in sections.items():
        if isinstance(over, dict):
            cfg[name].update(over)
        else:  # top-level scalar override (e.g. enabled=False)
            cfg[name] = over
    return cfg


class FakeClock:
    """Injectable monotonic clock (ruling C5 / DecisionEngine pattern D4)."""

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


class _RecordingStubLogger:
    """Captures SEM log calls; formats %-style args like stdlib."""

    level = logging.INFO

    def __init__(self):
        self.infos = []
        self.warnings = []

    def debug(self, message, *args, **extra):
        pass

    def info(self, message, *args, **extra):
        self.infos.append(message % args if args else message)

    def warning(self, message, *args, **extra):
        self.warnings.append(message % args if args else message)

    def error(self, message, *args, **extra):
        self.warnings.append(message % args if args else message)


def _stable_payload(primary, entered=(), exited=(), scores=None, dominance=False):
    """StableSceneDetectedEvent bus payload (stabilizer _payload shape)."""
    scores = scores if scores is not None else ({primary: 0.9} if primary else {})
    return {
        "primary": primary,
        "entered": list(entered),
        "exited": list(exited),
        "scores": scores,
        "scene": primary,
        "confidence": scores.get(primary) if primary else None,
        "timestamp": datetime.now(UTC),
        "dominance_shift": dominance,
    }


class Harness:
    """Real EventBus + SEM on a FakeClock; records every ScentAction."""

    def __init__(self, clock=None, **sections):
        self.clock = clock if clock is not None else FakeClock()
        self.bus = EventBus(_StubLogger())
        self.spy = _RecordingStubLogger()
        self.actions = []
        self.bus.subscribe("ScentAction", self._record)
        self.sem = ScentExperienceManager(
            self.bus,
            config=_config(**sections),
            logger=self.spy,
            now_fn=self.clock,
        )

    def _record(self, data):
        self.actions.append(dict(data))

    # -- event shorthands ---------------------------------------------------

    def stable(self, primary, entered=(), exited=(), scores=None, dominance=False):
        self.bus.publish(
            "StableSceneDetectedEvent",
            _stable_payload(primary, entered, exited, scores, dominance),
        )

    def trigger(self, scene, scent, intensity=0.35, duration=2.0):
        self.bus.publish(
            "ScentTriggered",
            {
                "scene": scene,
                "scent": scent,
                "intensity": intensity,
                "duration": duration,
                "timestamp": datetime.now(UTC),
            },
        )

    def outcome(self, action_id, outcome, action="release", error=None):
        self.bus.publish(
            "DeviceActionOutcome",
            {
                "action_id": action_id,
                "action": action,
                "outcome": outcome,
                "error": error,
                "timestamp": datetime.now(UTC),
            },
        )

    def ack(self, action_id, action="release"):
        self.outcome(action_id, "acked", action=action)

    def fail(self, action_id, action="release", error="timeout"):
        self.outcome(action_id, "failed", action=action, error=error)

    def connected(self, flag):
        self.bus.publish(
            "DeviceStateChanged",
            {"connected": flag, "timestamp": datetime.now(UTC)},
        )

    # -- query shorthands ---------------------------------------------------

    @property
    def state(self):
        return self.sem.state

    def of_kind(self, kind):
        return [a for a in self.actions if a["action"] == kind]

    @property
    def releases(self):
        return self.of_kind("release")

    @property
    def stops(self):
        return self.of_kind("stop")

    @property
    def status_requests(self):
        return self.of_kind("status_request")

    def last(self):
        assert self.actions, "no ScentAction published"
        return self.actions[-1]

    # -- flows ---------------------------------------------------------------

    def confirm_entry(self, scene="Forest", scent="Pine", intensity=0.35, duration=2.0):
        """Stable scene -> trigger + deadline tick; returns the release (unacked)."""
        n = len(self.actions)
        self.stable(scene, entered=(scene,))
        self.trigger(scene, scent, intensity, duration)
        self.clock.advance(_BASE_CONFIG["scene"]["entry_confirmation_seconds"] + 0.1)
        self.sem.tick()
        assert len(self.releases) == 1, self.actions
        release = self.actions[-1]
        assert len(self.actions) == n + 1
        return release

    def enter_sustaining(
        self, scene="Forest", scent="Pine", intensity=0.35, duration=2.0
    ):
        """Stable scene -> confirmed entry burst -> acked -> SUSTAINING."""
        self.stable(scene, entered=(scene,))
        release = self.confirm_entry(scene, scent, intensity, duration)
        self.ack(release["action_id"])
        assert self.state == "SUSTAINING", self.state


@contextlib.contextmanager
def _tight_switch():
    """Force frequent GIL switches so contention tests actually race
    (house pattern tests/unit/test_event_bus.py)."""
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        yield
    finally:
        sys.setswitchinterval(old)


def _transition_releases(h):
    return [r for r in h.releases if r.get("reason") == "transition_target"]


def _purge_pending(h):
    """Drive a Forest->Rain transition to the point where the stop is sent
    but NOT yet acked; returns the stop action."""
    h.stable("Rain", entered=("Rain",), scores={"Forest": 0.4, "Rain": 0.9})
    h.trigger("Rain", "Petrichor", intensity=0.45, duration=3.0)
    assert h.state == "TRANSITION_PENDING", h.state
    h.clock.advance(_BASE_CONFIG["scene"]["entry_confirmation_seconds"] + 0.1)
    h.sem.tick()
    assert len(h.stops) == 1, h.actions
    return h.stops[-1]


# --- SEM-001: entry confirm -> burst ---------------------------------------


def test_sem001_entry_confirm_then_release():
    h = Harness()
    release = h.confirm_entry()
    assert h.state == "ENTRY_RELEASE", h.state
    assert release["scene"] == "Forest"
    assert release["scent"] == "Pine"
    assert release["intensity"] == 0.35
    assert release["duration"] == 2.0  # decision-engine-resolved per-scene duration
    assert release["reason"] == "confirmed_scene_entry"
    assert release["reason"] in _REASONS
    assert isinstance(release["action_id"], str) and release["action_id"]
    # acked -> SUSTAINING (exposure anchor set; counters reset)
    h.ack(release["action_id"])
    assert h.state == "SUSTAINING", h.state


def test_sem001_no_release_before_confirmation_deadline():
    h = Harness()
    h.stable("Forest", entered=("Forest",))
    h.trigger("Forest", "Pine")
    assert h.state == "CONFIRMING", h.state
    h.clock.advance(2.4)  # inside the 2.5 s window
    h.sem.tick()
    assert h.actions == []
    h.clock.advance(0.2)  # past the deadline
    h.sem.tick()
    assert len(h.releases) == 1


def test_sem001_duration_clamped_to_firmware_cap():
    # The entry path clamps the engine-resolved per-scene duration at publish.
    h = Harness()
    h.stable("Forest", entered=("Forest",))
    h.trigger("Forest", "Pine", duration=25.0)
    h.clock.advance(2.6)
    h.sem.tick()
    assert h.last()["duration"] == FIRMWARE_MAX_DURATION_S


def test_sem001_deadline_failure_target_left_active_set():
    # Never tracked stable: at the deadline the target is not in the active
    # set -> IDLE, no stop (no output was ever issued).
    h = Harness()
    h.trigger("Forest", "Pine")
    assert h.state == "CONFIRMING", h.state
    h.clock.advance(2.6)
    h.sem.tick()
    assert h.state == "IDLE", h.state
    assert h.actions == []


def test_sem001_deadline_failure_target_exited():
    h = Harness()
    h.stable("Forest", entered=("Forest",))
    h.trigger("Forest", "Pine")
    h.stable(None, exited=("Forest",), scores={})  # Forest leaves the set
    h.clock.advance(2.6)
    h.sem.tick()
    assert h.state == "IDLE", h.state
    assert h.releases == []


def test_sem005b_second_trigger_same_scent_ignored_during_confirming():
    # DEV-5b: same scent during CONFIRMING is ignored — the deadline is the
    # original one.
    h = Harness()
    h.stable("Forest", entered=("Forest",))
    h.trigger("Forest", "Pine")
    h.clock.advance(1.0)
    h.trigger("Forest", "Pine")  # duplicate arrival (engine re-fire)
    h.clock.advance(1.4)  # 2.4 s after the FIRST trigger: not due yet
    h.sem.tick()
    assert h.actions == []
    h.clock.advance(0.2)  # 2.6 s after the first: due
    h.sem.tick()
    assert len(h.releases) == 1


def test_sem005b_second_trigger_different_scent_replaces_and_restarts():
    # DEV-5b: different scent replaces the pending target and restarts the
    # confirmation deadline (latest-wins — no intermediate-scene bursts).
    h = Harness()
    h.stable("Forest", entered=("Forest",))
    h.stable("Rain", entered=("Rain",), exited=(), scores={"Forest": 0.9, "Rain": 0.8})
    h.trigger("Forest", "Pine")
    h.clock.advance(2.0)
    h.trigger("Rain", "Petrichor", intensity=0.45, duration=3.0)  # replaces
    h.clock.advance(2.4)  # only 2.4 s after the replacement: not due
    h.sem.tick()
    assert h.actions == []
    h.clock.advance(0.2)  # 2.6 s after the replacement: due
    h.sem.tick()
    release = h.last()
    assert release["scent"] == "Petrichor"
    assert release["scene"] == "Rain"
    assert release["duration"] == 3.0


def test_entry_disabled_suppresses_idle_burst():
    # DEV-11 first half: entry.enabled=false suppresses the IDLE entry burst.
    h = Harness(entry={"enabled": False})
    h.stable("Forest", entered=("Forest",))
    h.trigger("Forest", "Pine")
    h.clock.advance(10.0)
    h.sem.tick()
    assert h.releases == []


# --- SEM-002 / SEM-003 / SEM-004: sustaining and refresh --------------------


def test_sem002_sustained_scene_never_releases_continuously():
    h = Harness()
    h.enter_sustaining()
    # Ticks well inside the 300 s refresh interval: nothing ever repeats.
    for _ in range(10):
        h.clock.advance(10.0)
        h.sem.tick()
    assert len(h.releases) == 1, h.actions


def test_sem004_refresh_not_due_within_interval():
    h = Harness()
    h.enter_sustaining()
    h.clock.advance(299.0)  # inside interval_seconds
    h.sem.tick()
    assert len(h.releases) == 1, h.actions


def test_sem003_refresh_when_eligible():
    h = Harness()
    h.enter_sustaining()
    h.clock.advance(300.1)
    h.sem.tick()
    refresh = h.last()
    assert refresh["action"] == "release"
    assert refresh["reason"] == "adaptive_refresh"
    assert refresh["duration"] == 1.0  # adaptive_refresh.duration_seconds
    assert refresh["duration"] < 2.0  # refresh shorter than the entry burst
    assert h.state == "REFRESH_RELEASE", h.state
    h.ack(refresh["action_id"])
    assert h.state == "SUSTAINING", h.state


def test_sem003_only_one_refresh_pending_per_window():
    # No duplicate refresh within the same eligibility window: at most ONE
    # unresolved refresh action at a time.
    h = Harness()
    h.enter_sustaining()
    h.clock.advance(300.1)
    h.sem.tick()
    h.sem.tick()
    h.clock.advance(5.0)
    h.sem.tick()
    assert len(h.releases) == 2, h.actions  # entry + exactly one refresh
    h.ack(h.releases[-1]["action_id"])
    assert h.state == "SUSTAINING", h.state


def test_sem003_refresh_disabled_config():
    h = Harness(adaptive_refresh={"enabled": False})
    h.enter_sustaining()
    h.clock.advance(1000.0)
    h.sem.tick()
    assert len(h.releases) == 1, h.actions


def test_sem003_max_consecutive_refreshes():
    # Refresh cannot continue indefinitely: max_consecutive_refreshes caps it.
    h = Harness(adaptive_refresh={"max_consecutive_refreshes": 1})
    h.enter_sustaining()
    h.clock.advance(300.1)
    h.sem.tick()
    h.ack(h.releases[-1]["action_id"])
    h.clock.advance(300.1)
    h.sem.tick()
    assert len(h.releases) == 2, h.actions  # no second refresh


def test_sem003_counter_resets_on_committed_transition():
    # DEV-11: consecutive_refreshes resets on a committed transition.
    h = Harness(adaptive_refresh={"max_consecutive_refreshes": 1})
    h.enter_sustaining()
    h.clock.advance(300.1)
    h.sem.tick()
    h.ack(h.releases[-1]["action_id"])  # consecutive = 1 (max reached)
    # Committed Forest->Rain transition resets the counter.
    h.stable("Rain", entered=("Rain",), scores={"Forest": 0.4, "Rain": 0.9})
    h.trigger("Rain", "Petrichor", intensity=0.45, duration=3.0)
    h.clock.advance(2.6)
    h.sem.tick()  # stop
    h.ack(h.stops[-1]["action_id"], action="stop")
    h.clock.advance(8.1)
    h.sem.tick()  # purge deadline -> release
    h.ack(h.releases[-1]["action_id"])
    assert h.state == "SUSTAINING", h.state
    # A refresh is eligible again (counter was reset by the transition).
    h.clock.advance(300.1)
    h.sem.tick()
    # entry + pre-transition refresh + transition release + post-transition refresh
    assert len(h.releases) == 4, h.actions


def test_sem003_refresh_requires_minimum_confidence():
    # QA-3a: the confidence SEM gates on is sampled at stable events.
    h = Harness()
    h.stable("Forest", entered=("Forest",), scores={"Forest": 0.6})
    h.trigger("Forest", "Pine")
    h.clock.advance(2.6)
    h.sem.tick()
    h.ack(h.releases[-1]["action_id"])
    # Confidence below minimum_confidence (0.70): refresh blocked.
    h.stable("Forest", scores={"Forest": 0.6})
    h.clock.advance(300.1)
    h.sem.tick()
    assert len(h.releases) == 1, h.actions
    # Confidence recovers above the threshold: refresh allowed.
    h.stable("Forest", scores={"Forest": 0.9})
    h.clock.advance(300.1)
    h.sem.tick()
    assert len(h.releases) == 2, h.actions


def test_sem003_dominance_drift_resets_refresh_anchor():
    # QA-3b: a dominance_shift event counts as a scene change for
    # require_scene_stability — refreshes never ride across a dominance flip.
    h = Harness()
    h.enter_sustaining()
    # Drift just before the refresh would be due: the anchor/counters reset,
    # so the refresh is NOT due until a full interval AFTER the drift.
    h.clock.advance(299.0)
    h.stable(
        "Beach",
        scores={"Forest": 0.4, "Beach": 0.8},
        dominance=True,
    )
    h.clock.advance(2.0)  # 301 s after entry, but only 2 s after the drift
    h.sem.tick()
    assert len(h.releases) == 1, h.actions  # no refresh rides across the flip
    h.clock.advance(297.0)  # drift + 299 s: short of a full interval
    h.sem.tick()
    assert len(h.releases) == 1, h.actions
    h.clock.advance(1.0)  # exactly a full interval after the flip
    h.sem.tick()
    assert len(h.releases) == 2, h.actions  # refresh resumes post-drift


# --- SEM-005: transition ordering (stop -> purge -> release) ----------------


def test_sem005_stop_then_purge_then_release():
    h = Harness()
    h.enter_sustaining()
    stop = _purge_pending(h)
    assert stop["reason"] in _REASONS
    # QA-9: the purge deadline is anchored at the stop ACK, not the send.
    # A full purge window (8 s) plus margin elapses between SEND and ACK:
    # nothing may fire until the ack lands and a fresh window runs.
    h.clock.advance(9.0)
    h.sem.tick()
    assert not _transition_releases(h), h.actions
    h.ack(stop["action_id"], action="stop")
    assert h.state == "PURGING", h.state
    h.clock.advance(7.9)
    h.sem.tick()
    assert not _transition_releases(h), h.actions  # purge window not elapsed
    h.clock.advance(0.2)
    h.sem.tick()
    release = h.last()
    assert release["action"] == "release"
    assert release["reason"] == "transition_target"
    assert release["scene"] == "Rain"
    assert release["scent"] == "Petrichor"
    assert h.state == "ENTRY_RELEASE", h.state
    h.ack(release["action_id"])
    assert h.state == "SUSTAINING", h.state
    # Wire order: the stop always precedes the new release.
    assert h.actions.index(stop) < h.actions.index(release)


def test_sem005_transition_rejected_within_minimum_interval():
    # SEM-007: a different-scent candidate inside
    # minimum_transition_interval_seconds is rejected (log + stay).
    h = Harness(transition={"minimum_transition_interval_seconds": 60})
    h.enter_sustaining()
    h.stable("Rain", entered=("Rain",), scores={"Forest": 0.4, "Rain": 0.9})
    h.trigger("Rain", "Petrichor", intensity=0.45, duration=3.0)
    assert h.state == "TRANSITION_PENDING", h.state  # first transition: accepted
    # Commit it (anchor stays at acceptance time T0).
    h.clock.advance(2.6)
    h.sem.tick()  # stop
    h.ack(h.stops[-1]["action_id"], action="stop")
    h.clock.advance(8.1)
    h.sem.tick()  # purge deadline -> release
    h.ack(h.releases[-1]["action_id"])
    assert h.state == "SUSTAINING", h.state
    # T0 + ~10.7 s: a new candidate is inside the 60 s interval -> rejected.
    h.stable("Ocean", entered=("Ocean",), scores={"Rain": 0.4, "Ocean": 0.9})
    h.trigger("Ocean", "SeaBreeze", intensity=0.30, duration=2.0)
    assert h.state == "SUSTAINING", h.state
    assert len(h.stops) == 1, h.actions  # no stop issued for the rejected try
    # The rejection did NOT move the anchor: at T0 + 60 the candidate is
    # accepted. (A buggy anchor-at-rejection would compute 60 - 10.7 < 60.)
    h.clock.advance(60.0 - 10.7)
    h.trigger("Ocean", "SeaBreeze", intensity=0.30, duration=2.0)
    assert h.state == "TRANSITION_PENDING", h.state


def test_sem005_candidate_reverted_before_commit():
    # §3.5 / SEM-007 "candidate reverted": the scene reverts to the previous
    # scene before commit -> cancel, stay SUSTAINING (previous), no stop,
    # no purge.
    h = Harness()
    h.enter_sustaining()
    h.stable("Rain", entered=("Rain",), scores={"Forest": 0.4, "Rain": 0.9})
    h.trigger("Rain", "Petrichor", intensity=0.45, duration=3.0)
    assert h.state == "TRANSITION_PENDING", h.state
    h.stable("Forest", entered=(), exited=("Rain",), scores={"Forest": 0.9})
    h.clock.advance(2.6)
    h.sem.tick()
    assert h.state == "SUSTAINING", h.state
    assert len(h.releases) == 1 and h.stops == [], h.actions  # entry burst only


def test_sem005_deadline_failure_reverts_no_stop():
    # DEV-5a: the transition target left the active set by the deadline ->
    # revert to the previous scene's SUSTAINING, no stop, no purge.
    h = Harness()
    h.enter_sustaining()
    h.stable("Rain", entered=("Rain",), scores={"Forest": 0.4, "Rain": 0.9})
    h.trigger("Rain", "Petrichor", intensity=0.45, duration=3.0)
    h.stable("Forest", entered=(), exited=("Rain",), scores={"Forest": 0.9})
    h.clock.advance(2.6)
    h.sem.tick()
    assert h.state == "SUSTAINING", h.state
    assert len(h.releases) == 1 and h.stops == [], h.actions  # entry burst only


def test_sem006_target_replaced_during_purge_latest_wins():
    # SEM-006: Forest -> Rain -> Snow during the purge; cancel_pending_
    # transition_on_target_change=true -> the LATEST confirmed target
    # proceeds (Rain is skipped).
    h = Harness()
    h.enter_sustaining()
    stop = _purge_pending(h)
    h.ack(stop["action_id"], action="stop")  # purge window starts here
    h.clock.advance(1.0)
    h.stable(
        "Snow", entered=("Snow",), scores={"Forest": 0.3, "Rain": 0.3, "Snow": 0.8}
    )
    h.trigger("Snow", "ColdMint", intensity=0.25, duration=2.0)
    h.clock.advance(7.5)  # purge window elapsed from the ack
    h.sem.tick()
    release = h.last()
    assert release["scent"] == "ColdMint"
    assert release["scene"] == "Snow"
    assert release["reason"] == "transition_target"
    h.ack(release["action_id"])
    assert h.state == "SUSTAINING", h.state


def test_sem018_multiple_candidates_only_latest_proceeds():
    h = Harness()
    h.enter_sustaining()
    stop = _purge_pending(h)
    h.ack(stop["action_id"], action="stop")
    h.clock.advance(1.0)
    h.stable(
        "Snow", entered=("Snow",), scores={"Forest": 0.3, "Rain": 0.3, "Snow": 0.8}
    )
    h.trigger("Snow", "ColdMint", intensity=0.25, duration=2.0)
    h.stable("Ocean", entered=("Ocean",), scores={"Ocean": 0.8})
    h.trigger("Ocean", "SeaBreeze", intensity=0.30, duration=2.0)  # latest
    h.clock.advance(7.5)
    h.sem.tick()
    release = h.last()
    assert release["scent"] == "SeaBreeze"
    assert release["scene"] == "Ocean"


def test_sem006_flag_off_keeps_first_target():
    # cancel_pending_transition_on_target_change=false: the FIRST pending
    # target proceeds even though a later candidate arrived.
    h = Harness(
        transition={"cancel_pending_transition_on_target_change": False},
    )
    h.enter_sustaining()
    stop = _purge_pending(h)
    h.ack(stop["action_id"], action="stop")
    h.clock.advance(1.0)
    h.stable(
        "Snow", entered=("Snow",), scores={"Forest": 0.3, "Rain": 0.3, "Snow": 0.8}
    )
    h.trigger("Snow", "ColdMint", intensity=0.25, duration=2.0)
    h.clock.advance(7.5)
    h.sem.tick()
    release = h.last()
    assert release["scent"] == "Petrichor"  # the first target (Rain), not Snow
    assert release["scene"] == "Rain"


def test_same_scent_scene_change_absorbs():
    # Same scent as the active scene (Ocean/SeaBreeze -> Beach/SeaBreeze):
    # absorb — update the tracked scene, no purge, no stop.
    h = Harness()
    h.enter_sustaining(scene="Ocean", scent="SeaBreeze", intensity=0.30, duration=2.0)
    h.stable("Beach", entered=("Beach",), scores={"Ocean": 0.4, "Beach": 0.9})
    h.trigger("Beach", "SeaBreeze", intensity=0.30, duration=2.0)
    h.clock.advance(30.0)  # well past any transition interval
    h.sem.tick()
    assert h.state == "SUSTAINING", h.state
    assert h.stops == [] and len(h.releases) == 1, h.actions


# --- SEM-008 / SEM-009 / SEM-010: unknown, menu, loading --------------------


def test_sem008_unknown_scene_debounce_then_stop():
    h = Harness()
    h.enter_sustaining()
    h.stable(None, exited=("Forest",), scores={})  # the set emptied
    # The debounce window anchors at the first tick on which the exit
    # condition holds (production tick cadence is 1 s).
    h.clock.advance(2.9)
    h.sem.tick()
    assert h.stops == [], h.actions
    assert h.state == "SUSTAINING", h.state
    h.clock.advance(2.9)  # still inside the 3.0 s debounce
    h.sem.tick()
    assert h.stops == [], h.actions
    h.clock.advance(0.2)  # past the debounce
    h.sem.tick()
    assert len(h.stops) == 1, h.actions  # SEM-008: stop scent
    assert h.state == "SUSTAINING", h.state  # awaiting the stop ack
    h.ack(h.stops[-1]["action_id"], action="stop")
    assert h.state == "IDLE", h.state
    assert len(h.releases) == 1, h.actions  # no new burst issued


def test_sem008_disable_on_unknown_scene_gate():
    h = Harness(safety={"disable_on_unknown_scene": False})
    h.enter_sustaining()
    h.stable(None, exited=("Forest",), scores={})
    h.clock.advance(10.0)
    h.sem.tick()
    assert h.state == "SUSTAINING", h.state  # the exit path is gated off
    assert h.stops == [], h.actions


@pytest.mark.parametrize("excluded_scene", ["Menu", "Loading"])
def test_sem009_sem010_excluded_scene_stops(excluded_scene):
    # SEM-009 (menu) / SEM-010 (loading) — Phase A's only excluded-state
    # signal is safety.excluded_scenes (stated outright per the QA ruling):
    # a primary in the excluded list takes the same debounce -> stop -> IDLE
    # path as an unknown scene.
    h = Harness(safety={"excluded_scenes": ["Menu", "Loading"]})
    h.enter_sustaining()
    h.stable(
        excluded_scene,
        entered=(excluded_scene,),
        exited=("Forest",),
        scores={excluded_scene: 0.9},
    )
    h.clock.advance(3.1)
    h.sem.tick()  # first tick with the condition: debounce starts
    assert h.stops == [], h.actions
    h.clock.advance(3.1)  # past the 3.0 s debounce
    h.sem.tick()
    assert len(h.stops) == 1, h.actions
    h.ack(h.stops[-1]["action_id"], action="stop")
    assert h.state == "IDLE", h.state


def test_sem008_pending_refresh_cancelled_by_exit():
    h = Harness()
    h.enter_sustaining()
    h.clock.advance(300.1)
    h.sem.tick()  # refresh release sent, unacked
    assert h.state == "REFRESH_RELEASE", h.state
    h.stable(None, exited=("Forest",), scores={})
    # The in-flight refresh cannot be unsent on the wire: it resolves first,
    # then the exit debounce runs to the stop.
    h.ack(h.releases[-1]["action_id"])
    assert h.state == "SUSTAINING", h.state
    h.clock.advance(3.1)
    h.sem.tick()  # first tick with the exit condition: debounce starts
    assert h.stops == [], h.actions
    h.clock.advance(3.1)
    h.sem.tick()
    assert len(h.releases) == 2, h.actions  # no further release issued
    assert len(h.stops) == 1, h.actions
    h.ack(h.stops[-1]["action_id"], action="stop")
    assert h.state == "IDLE", h.state


# --- SEM-011: exposure budget ------------------------------------------------


def test_sem011_budget_blocks_refresh():
    h = Harness(safety={"session_exposure_budget_seconds": 3.0})
    h.enter_sustaining()  # exposure 2.0 (entry duration)
    h.clock.advance(300.1)
    h.sem.tick()
    assert len(h.releases) == 2, h.actions  # 2.0 + 1.0 <= 3.0: allowed
    h.ack(h.releases[-1]["action_id"])  # exposure 3.0
    h.clock.advance(300.1)
    h.sem.tick()
    assert len(h.releases) == 2, h.actions  # 3.0 + 1.0 > 3.0: blocked


def test_sem011_entry_release_not_gated_by_budget():
    # Recorded ruling (D-013): the exposure budget gates REFRESHES only —
    # a confirmed entry releases even below its duration.
    h = Harness(safety={"session_exposure_budget_seconds": 0.5})
    h.stable("Forest", entered=("Forest",))
    h.trigger("Forest", "Pine", duration=2.0)
    h.clock.advance(2.6)
    h.sem.tick()
    assert len(h.releases) == 1, h.actions


def test_sem011_budget_enforcement_disabled():
    h = Harness(
        safety={
            "enforce_global_exposure_limits": False,
            "session_exposure_budget_seconds": 0.5,
        }
    )
    h.enter_sustaining()
    h.clock.advance(300.1)
    h.sem.tick()
    assert len(h.releases) == 2, h.actions


# --- SEM-012 / SEM-013 / SEM-014: faults, disconnect, reconnect --------------


def test_sem012_failed_outcome_enters_fault():
    h = Harness()
    release = h.confirm_entry()  # ENTRY_RELEASE, unacked
    h.fail(release["action_id"], error="timeout")
    assert h.state == "DEVICE_FAULT", h.state
    # No new releases while faulted: a fresh trigger never reaches the wire.
    h.stable("Rain", entered=("Rain",), scores={"Rain": 0.9})
    h.trigger("Rain", "Petrichor", intensity=0.45, duration=3.0)
    h.clock.advance(30.0)
    h.sem.tick()
    assert len(h.releases) == 1, h.actions


def test_sem012_connected_false_enters_fault():
    h = Harness()
    h.enter_sustaining()
    h.connected(False)
    assert h.state == "DEVICE_FAULT", h.state


def test_sem012_fault_gate_off():
    # disable_on_device_error=false: neither fault trigger (failed outcome
    # for a PENDING action, connected=False) moves the SEM to DEVICE_FAULT.
    # REV-2 (D-018 item 17): the failed action no longer wedges SEM in the
    # in-flight state — it soft-resets scheduling and returns to IDLE.
    h = Harness(safety={"disable_on_device_error": False})
    h.stable("Forest", entered=("Forest",))
    release = h.confirm_entry()  # ENTRY_RELEASE, pending
    h.fail(release["action_id"], error="timeout")
    assert h.state != "DEVICE_FAULT", h.state
    assert h.state == "IDLE", h.state  # soft-reset (stuck at ENTRY_RELEASE pre-fix)
    h.connected(False)
    assert h.state != "DEVICE_FAULT", h.state
    assert h.state == "IDLE", h.state


# --- REV-2: gate-off failure soft-reset (D-018 item 17) ----------------------


def test_rev2_gate_off_failed_entry_release_soft_resets_and_re_arms():
    # A tracked release that fails with fault gating OFF must not wedge SEM:
    # scheduling soft-resets, state returns to IDLE, and the next confirmed
    # entry releases normally.
    h = Harness(safety={"disable_on_device_error": False})
    h.stable("Forest", entered=("Forest",))
    release = h.confirm_entry()  # ENTRY_RELEASE, pending, unacked
    assert h.state == "ENTRY_RELEASE", h.state
    n = len(h.actions)
    h.fail(release["action_id"], error="timeout")
    assert h.state != "DEVICE_FAULT", h.state
    assert h.state == "IDLE", h.state
    assert len(h.actions) == n  # the failure itself publishes nothing
    # Scheduling/exit-debounce state is cleared (white-box: the wedge itself
    # is not observable through the bus).
    assert h.sem._pending is None
    assert h.sem._pending_target is None
    assert h.sem._exit_deadline is None
    assert h.sem._purge_deadline is None
    # No wedge, no re-fire: a tick far past the refresh interval stays quiet.
    h.clock.advance(300.1)
    h.sem.tick()
    assert len(h.actions) == n, h.actions
    # Re-arm: a fresh confirmed entry reaches the wire and sustains.
    h.trigger("Forest", "Pine")
    assert h.state == "CONFIRMING", h.state
    h.clock.advance(_BASE_CONFIG["scene"]["entry_confirmation_seconds"] + 0.1)
    h.sem.tick()
    assert len(h.releases) == 2, h.actions
    h.ack(h.releases[-1]["action_id"])
    assert h.state == "SUSTAINING", h.state


def test_rev2_gate_off_failed_exit_stop_does_not_refire():
    # A failed exit stop must not re-fire on the next tick (no tight retry
    # loop): the soft-reset clears the debounced exit deadline, so a retry
    # is only possible after a fresh entry cycle.
    h = Harness(safety={"disable_on_device_error": False})
    h.enter_sustaining()
    h.stable(None, exited=("Forest",), scores={})
    h.clock.advance(3.1)
    h.sem.tick()  # first qualifying tick: the debounce window anchors
    assert h.stops == [], h.actions
    h.clock.advance(3.1)
    h.sem.tick()  # past the debounce: the exit stop is sent
    assert len(h.stops) == 1, h.actions
    h.fail(h.stops[-1]["action_id"], action="stop", error="link_lost")
    assert h.state != "DEVICE_FAULT", h.state
    assert h.state == "IDLE", h.state
    n = len(h.actions)
    for _ in range(3):  # three ticks inside the old debounce window
        h.clock.advance(1.0)
        h.sem.tick()
        assert len(h.actions) == n, h.actions  # no stop re-published
    h.clock.advance(300.0)
    h.sem.tick()
    assert len(h.actions) == n, h.actions
    assert h.sem._exit_deadline is None  # the window is cleared, not re-armed


def test_rev2_gate_off_pending_timeout_soft_resets():
    # The tick-driven path (a silent device: no outcome ever arrives) takes
    # the same soft-reset — the wedge REV-2 kills also applies to expiry.
    h = Harness(safety={"disable_on_device_error": False})
    h.enter_sustaining()
    h.clock.advance(300.1)
    h.sem.tick()  # refresh release sent, unacked
    assert h.state == "REFRESH_RELEASE", h.state
    h.clock.advance(_BASE_CONFIG["safety"]["action_timeout_seconds"] + 0.1)
    h.sem.tick()  # synthesized timeout -> failed
    assert h.state != "DEVICE_FAULT", h.state
    assert h.state == "IDLE", h.state
    n = len(h.actions)
    h.clock.advance(300.1)
    h.sem.tick()
    assert len(h.actions) == n, h.actions  # no re-fire, no wedge


def test_sem013_disconnect_mid_release_is_safe():
    # SEM-013: the device disconnects while a release is in flight (output
    # may be on) -> fault path with a best-effort stop; no new release.
    h = Harness()
    release = h.confirm_entry()  # ENTRY_RELEASE, unacked
    h.connected(False)
    assert h.state == "DEVICE_FAULT", h.state
    # Best-effort stop: any action published by the fault path is a stop.
    fault_actions = h.actions[h.actions.index(release) + 1 :]
    assert all(a["action"] == "stop" for a in fault_actions), h.actions
    # No new release while faulted.
    h.clock.advance(30.0)
    h.sem.tick()
    assert len(h.releases) == 1, h.actions


def test_sem012_duplicate_fault_triggers_are_idempotent():
    h = Harness()
    h.enter_sustaining()
    h.connected(False)
    assert h.state == "DEVICE_FAULT", h.state
    h.connected(False)  # back-to-back duplicate
    h.fail(h.releases[-1]["action_id"], error="link_lost")  # stale foreign id
    assert h.state == "DEVICE_FAULT", h.state


def test_sem014_reconnect_verifies_safe_state_until_acked():
    # DEV-4: connected=True while faulted -> status_request; a failed or
    # timed-out request is re-sent on a bounded interval (>= max(action_
    # timeout_seconds, 5 s)) until acked; acked -> IDLE with NO replay of
    # pre-fault actions (SEM-014/016).
    h = Harness()
    h.enter_sustaining()
    h.connected(False)
    assert h.state == "DEVICE_FAULT", h.state
    # The fault issued a best-effort stop (output may have been on); the
    # single-pending rule keeps safe-state verification gated until it
    # resolves (its outcome is ignored while faulted — DEV-1).
    assert h.stops, h.actions
    h.ack(h.stops[-1]["action_id"], action="stop")
    n_before = len(h.actions)
    h.connected(True)
    assert h.status_requests, "no status_request after reconnect"
    req = h.status_requests[-1]
    assert req["reason"] == "reconnect_safe_state"  # plan §3 pins this value
    assert h.state == "DEVICE_FAULT", h.state  # not IDLE until verified
    # The request times out (no outcome): the tick re-sends it on a bounded
    # interval (default action_timeout_seconds = 15.0 >= 5).
    h.clock.advance(15.1)
    h.sem.tick()  # the pending request expires as failed
    h.sem.tick()  # bounded-interval re-send
    assert len(h.status_requests) == 2, h.actions
    # A failed attempt also re-sends on the bounded interval.
    h.fail(h.status_requests[-1]["action_id"], action="status_request", error="timeout")
    h.clock.advance(15.1)
    h.sem.tick()
    assert len(h.status_requests) == 3, h.actions
    # Acked -> IDLE (fresh start).
    h.ack(h.status_requests[-1]["action_id"], action="status_request")
    assert h.state == "IDLE", h.state
    # No replay: everything published after the fault is a status_request.
    post_fault = h.actions[n_before:]
    assert all(a["action"] == "status_request" for a in post_fault), h.actions


def test_sem014_connected_true_while_not_faulted_is_silent():
    h = Harness()
    h.enter_sustaining()
    h.connected(True)
    assert h.state == "SUSTAINING", h.state
    assert h.status_requests == [], h.actions


def test_action_timeout_missing_ack_is_failure():
    # §10: missing acknowledgement = unsuccessful action. A pending release
    # with no outcome past safety.action_timeout_seconds faults on tick.
    h = Harness()
    h.confirm_entry()  # ENTRY_RELEASE, unacked
    assert h.state == "ENTRY_RELEASE", h.state
    h.clock.advance(14.9)
    h.sem.tick()
    assert h.state == "ENTRY_RELEASE", h.state  # not yet expired
    h.clock.advance(0.2)
    h.sem.tick()
    assert h.state == "DEVICE_FAULT", h.state


def test_late_acked_outcome_after_fault_is_dropped():
    # DEV-2 + QA-1: an outcome for an already-resolved (timed-out) action
    # never mutates state — the SEM stays faulted. (The exposure accounting
    # side effect of QA-1 is internal state, not observable through the bus.)
    h = Harness()
    release = h.confirm_entry()
    h.clock.advance(15.1)
    h.sem.tick()
    assert h.state == "DEVICE_FAULT", h.state
    h.ack(release["action_id"])  # late ack for the timed-out release
    assert h.state == "DEVICE_FAULT", h.state


def test_sem015_foreign_outcome_dropped_no_state_change():
    h = Harness()
    h.enter_sustaining()
    h.spy.infos.clear()
    h.spy.warnings.clear()
    h.outcome("sem-999", "acked")  # never tracked
    assert h.state == "SUSTAINING", h.state
    # DEV-2: logged and dropped.
    logged = h.spy.infos + h.spy.warnings
    assert any("sem-999" in line for line in logged), logged


def test_sem015_duplicate_outcome_for_resolved_action_dropped():
    h = Harness()
    release = h.confirm_entry()
    h.ack(release["action_id"])
    assert h.state == "SUSTAINING", h.state
    h.ack(release["action_id"])  # duplicate of an already-resolved action
    assert h.state == "SUSTAINING", h.state


def test_sem015_duplicate_trigger_while_sustaining_no_release():
    h = Harness()
    h.enter_sustaining()
    h.trigger("Forest", "Pine")  # engine re-fire, same scene/scent
    h.clock.advance(30.0)
    h.sem.tick()
    assert len(h.releases) == 1, h.actions
    assert h.state == "SUSTAINING", h.state


# --- SEM-016: restart safety (pinned per QA-11, not tautological) ------------


def test_sem016_construction_and_idle_publish_nothing():
    # Construction reads no persisted state; a fresh SEM in IDLE publishes
    # nothing — not even on a bare tick().
    h = Harness()
    assert h.state == "IDLE", h.state
    h.sem.tick()
    h.sem.tick()
    assert h.actions == []


def test_sem016_recovery_never_replays_pre_fault_actions():
    # The non-tautological half: after a fault + safe-state verification the
    # SEM returns to IDLE and re-emits NOTHING that was in flight or
    # scheduled before the fault; only a NEW confirmation may release.
    h = Harness()
    h.enter_sustaining()  # Forest/Pine sustained
    n_pre_fault = len(h.actions)
    h.connected(False)
    assert h.state == "DEVICE_FAULT", h.state
    h.ack(h.stops[-1]["action_id"], action="stop")  # best-effort stop resolves
    h.connected(True)
    assert h.status_requests, "no status_request after reconnect"
    h.ack(h.status_requests[-1]["action_id"], action="status_request")
    assert h.state == "IDLE", h.state
    # Exactly one release in the whole run: the pre-fault entry burst —
    # nothing scheduled before the fault was ever re-emitted.
    assert len(h.releases) == 1, h.actions
    assert h.actions.index(h.releases[0]) < n_pre_fault
    # A NEW scene entry after recovery works (resume, not replay).
    h.stable("Snow", entered=("Snow",), scores={"Snow": 0.9})
    h.trigger("Snow", "ColdMint", intensity=0.25, duration=2.0)
    h.clock.advance(2.6)
    h.sem.tick()
    assert len(h.releases) == 2, h.actions
    assert h.last()["scent"] == "ColdMint"


# --- lifecycle: enabled=false, stop() teardown -------------------------------


def test_disabled_sem_is_inert():
    # DEV-7/DEV-8: enabled=false -> handlers no-op, nothing published.
    h = Harness(enabled=False)
    # The whole flow that would normally drive the SEM, event by event.
    h.stable("Forest", entered=("Forest",))
    h.trigger("Forest", "Pine")
    h.clock.advance(10.0)
    h.sem.tick()
    assert h.state == "IDLE", h.state
    assert h.actions == []
    h.connected(False)
    h.connected(True)
    h.clock.advance(1000.0)
    h.sem.tick()
    assert h.actions == []


def test_stop_unsubscribes_and_drops_late_events():
    h = Harness()
    h.enter_sustaining()
    h.sem.stop()
    h.sem.stop()  # idempotent
    # Port-thread events landing after teardown are dropped: no mutation.
    h.connected(False)
    h.fail(h.releases[-1]["action_id"], error="link_lost")
    assert h.state == "SUSTAINING", h.state
    assert h.actions == [] or len(h.releases) == 1


# --- QA-4 concurrency ---------------------------------------------------------


def test_start_spawns_daemon_tick_thread():
    # House precedent: tests/integration/test_device_pipeline.py:121-123
    # asserts the controller's port thread is alive after start().
    h = Harness()
    h.sem.start()
    try:
        ticks = [t for t in threading.enumerate() if t.name == "sem-tick"]
        assert len(ticks) == 1, [t.name for t in threading.enumerate()]
        assert ticks[0].is_alive()
        assert ticks[0].daemon
    finally:
        h.sem.stop()
    assert not [t for t in threading.enumerate() if t.name == "sem-tick"]


def test_disabled_start_is_noop():
    h = Harness(enabled=False)
    h.sem.start()
    try:
        assert not [t for t in threading.enumerate() if t.name == "sem-tick"]
    finally:
        h.sem.stop()


def test_contention_outcome_handler_vs_tick_at_purge_deadline():
    # The purge deadline fires on the tick thread while a (foreign) outcome
    # lands on the publisher thread: the RLock-guarded state machine must
    # produce exactly one release and no exception under any interleaving.
    h = Harness()
    h.enter_sustaining()
    stop = _purge_pending(h)
    h.ack(stop["action_id"], action="stop")
    h.clock.advance(8.1)  # purge deadline passed
    errors = []

    def ticker():
        try:
            for _ in range(300):
                h.sem.tick()
        except Exception as exc:  # noqa: BLE001 — test collects thread failures
            errors.append(exc)

    def stranger():
        try:
            for _ in range(300):
                h.outcome("sem-999", "acked")  # foreign: must never mutate
        except Exception as exc:  # noqa: BLE001 — test collects thread failures
            errors.append(exc)

    with _tight_switch():
        threads = [threading.Thread(target=ticker), threading.Thread(target=stranger)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert not errors, errors
    # Exactly one transition release; the foreign outcome changed nothing.
    assert len(h.releases) == 2, h.actions  # entry + transition
    assert h.releases[-1]["reason"] == "transition_target"
    assert h.state in ("ENTRY_RELEASE", "SUSTAINING"), h.state


def test_contention_back_to_back_duplicate_fault_triggers():
    # A failed outcome and connected=False land simultaneously from two
    # threads: idempotent — one DEVICE_FAULT, no exception, no release.
    h = Harness()
    h.stable("Forest", entered=("Forest",))
    release = h.confirm_entry()  # ENTRY_RELEASE: the failed outcome is live
    errors = []

    def fault_via_outcome():
        try:
            h.fail(release["action_id"], error="link_lost")
        except Exception as exc:  # noqa: BLE001 — test collects thread failures
            errors.append(exc)

    def fault_via_disconnect():
        try:
            h.connected(False)
        except Exception as exc:  # noqa: BLE001 — test collects thread failures
            errors.append(exc)

    with _tight_switch():
        threads = [
            threading.Thread(target=fault_via_outcome),
            threading.Thread(target=fault_via_disconnect),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert not errors, errors
    assert h.state == "DEVICE_FAULT", h.state
    assert len(h.releases) == 1, h.actions  # idempotent: no extra actions


def test_contention_stop_ack_vs_tick_firing():
    # QA-9 under contention: the tick thread races the stop-acked handler.
    # Whatever the interleaving, the purge window must run FROM THE ACK —
    # a release may never precede the ack, and never fires before a full
    # purge_duration after it.
    h = Harness()
    h.enter_sustaining()
    stop = _purge_pending(h)
    h.clock.advance(9.0)  # purge window elapses between send and ack
    errors = []

    def ticker():
        try:
            for _ in range(300):
                h.sem.tick()
        except Exception as exc:  # noqa: BLE001 — test collects thread failures
            errors.append(exc)

    def acker():
        try:
            h.ack(stop["action_id"], action="stop")
        except Exception as exc:  # noqa: BLE001 — test collects thread failures
            errors.append(exc)

    with _tight_switch():
        threads = [threading.Thread(target=ticker), threading.Thread(target=acker)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert not errors, errors
    # The ack landed; the purge window just started — no release yet, even
    # though 9 s elapsed since the stop was SENT.
    assert h.releases == [] or all(
        a["reason"] != "transition_target" for a in h.releases
    ), h.actions
    # After a full purge window from the ack, exactly one transition
    # release fires.
    h.clock.advance(8.1)
    h.sem.tick()
    assert len(h.of_kind("release")) == 2, h.actions
    assert h.last()["reason"] == "transition_target"
