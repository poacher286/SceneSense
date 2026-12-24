"""Decision engine unit tests (SS-007 T2)."""

import logging
from datetime import UTC, datetime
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


def _stable(primary, entered=(), exited=(), scores=None, confidence=0.9):
    scores = (
        scores if scores is not None else ({primary: confidence} if primary else {})
    )
    return {
        "primary": primary,
        "entered": list(entered),
        "exited": list(exited),
        "scores": scores,
        "scene": primary,
        "confidence": confidence,
        "timestamp": datetime.now(UTC),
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
    for bad in (
        {},
        {"primary": 42},
        {"primary": ""},
        "Forest",
        {"primary": "Forest", "entered": "Rain"},
    ):
        e.bus.publish("StableSceneDetectedEvent", bad)
    assert e.changes == []
    assert e.scents == []
    assert e.spy.warnings


def test_non_dict_scores_warns_without_state_change(make_engine):
    # Scan batch 2 #5: scores reaches _presence_scale's scores.get() at
    # emission time — a non-dict (e.g. a list) raised AttributeError AFTER
    # _current_scene was mutated and SceneChangedEvent published, leaving
    # half-applied state (scene changed, no scent) and no warning.
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", {"primary": "Forest", "scores": [0.9]})
    assert e.changes == []
    assert e.scents == []
    assert e.spy.warnings


# --- Cycle B: cooldown, validation, defaults ---


def test_cooldown_suppresses_same_scent_within_window(make_engine):
    # D3: every transition stands (3 changes); the second Pine is suppressed.
    e = make_engine()
    for scene in ("Forest", "Ocean", "Forest"):
        e.bus.publish("StableSceneDetectedEvent", _stable(scene))
    assert len(e.changes) == 3
    assert [c["current_scene"] for c in e.changes] == ["Forest", "Ocean", "Forest"]
    assert [s["scent"] for s in e.scents] == ["Pine", "SeaBreeze"]


def test_cooldown_expires_with_fake_clock(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    e.bus.publish("StableSceneDetectedEvent", _stable("Ocean"))
    e.clock.advance(15.1)
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert len(e.changes) == 3
    assert [s["scent"] for s in e.scents] == ["Pine", "SeaBreeze", "Pine"]


def test_cooldown_boundary_exactly_at_threshold_fires(make_engine):
    # Review Focus #2: suppression is elapsed < cooldown; exactly at the edge it fires.
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    e.bus.publish("StableSceneDetectedEvent", _stable("Ocean"))
    e.clock.advance(15.0)
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert [s["scent"] for s in e.scents] == ["Pine", "SeaBreeze", "Pine"]


def test_per_scent_cooldown_independent(make_engine):
    # Pine's cooldown must not block Petrichor (and vice versa).
    e = make_engine()
    for scene in ("Forest", "Rain", "Forest", "Rain"):
        e.bus.publish("StableSceneDetectedEvent", _stable(scene))
    assert len(e.changes) == 4
    assert [s["scent"] for s in e.scents] == ["Pine", "Petrichor"]


def test_flag_off_duplicate_reevaluates_without_change_event(make_engine):
    # D3: flag off -> duplicate re-evaluated (scent may fire) but NOT a transition.
    e = make_engine(config={**DECISION_CONFIG, "ignore_duplicates": False})
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert len(e.changes) == 1
    assert len(e.scents) == 1  # second Pine still within cooldown
    e.clock.advance(15.1)
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert len(e.changes) == 1  # flag-off duplicate never fires SceneChangedEvent
    assert [s["scent"] for s in e.scents] == ["Pine", "Pine"]


def test_suppressed_attempt_does_not_reset_cooldown_anchor(make_engine):
    # D4: a cooldown-suppressed attempt must NOT move the emission anchor.
    e = make_engine(config={**DECISION_CONFIG, "ignore_duplicates": False})
    e.bus.publish(
        "StableSceneDetectedEvent", _stable("Forest")
    )  # t=1000: fires, anchor=1000
    e.clock.advance(10)
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))  # 10 < 15: suppressed
    assert len(e.changes) == 1  # flag-off duplicate never fires SceneChangedEvent
    e.clock.advance(6)  # elapsed 16 >= 15 from anchor 1000
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert len(e.changes) == 1  # anchor regression would see elapsed 6 and suppress
    assert [s["scent"] for s in e.scents] == ["Pine", "Pine"]


def test_invalid_mapping_entries_skipped_with_warning(make_engine):
    config = {
        "scene_mappings": {
            "Forest": {"scent": "Pine", "intensity": 0.35, "duration": 2.0},
            "Rain": {"scent": "Petrichor", "intensity": 1.5, "duration": 3.0},
            "Ocean": {"scent": "", "intensity": 0.30, "duration": 2.0},
            "Snow": {"scent": "ColdMint", "intensity": 0.25, "duration": 0},
        }
    }
    e = make_engine(config=config)
    assert any("Rain" in w for w in e.spy.warnings)
    assert any("Ocean" in w for w in e.spy.warnings)
    assert any("Snow" in w for w in e.spy.warnings)
    for scene in ("Rain", "Ocean", "Snow"):
        e.bus.publish("StableSceneDetectedEvent", _stable(scene))
    assert e.changes == []
    assert e.scents == []
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert [s["scent"] for s in e.scents] == ["Pine"]


def test_missing_config_keys_fall_back_to_defaults(make_engine):
    # Review Focus #3: entry-level fallback + top-level defaults (D6).
    config = {"scene_mappings": {"Forest": {"scent": "Pine"}}}
    e = make_engine(config=config)
    assert e.engine.config["cooldown_seconds"] == 15
    assert e.engine.config["ignore_duplicates"] is True
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert e.scents[0]["intensity"] == 0.40
    assert e.scents[0]["duration"] == 2.5


def test_empty_mappings_engine_ignores_all(make_engine):
    # Review Focus #4: empty mappings -> constructs with a warning, ignores everything.
    e = make_engine(config={"scene_mappings": {}})
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert e.changes == []
    assert e.scents == []
    assert e.spy.warnings


def test_non_numeric_duration_warns_and_skips_without_raising(make_engine):
    # Review round 1 (Important): a quoted/typed-wrong duration must not crash
    # construction — warn+skip like every other invalid entry.
    config = {
        "scene_mappings": {
            "Forest": {"scent": "Pine", "intensity": 0.35, "duration": 2.0},
            "Swamp": {"scent": "Moss", "intensity": 0.30, "duration": "3.0"},
        }
    }
    e = make_engine(config=config)
    assert any("Swamp" in w for w in e.spy.warnings)
    e.bus.publish("StableSceneDetectedEvent", _stable("Swamp"))
    assert e.changes == []
    assert e.scents == []
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert [s["scent"] for s in e.scents] == ["Pine"]


def test_integer_duration_accepted(make_engine):
    # Review r2: YAML/JSON parse `duration: 2` as int; it must be accepted (no
    # scene-named warning) and emitted with that duration value.
    config = {
        "scene_mappings": {
            "Forest": {"scent": "Pine", "intensity": 0.35, "duration": 2},
        }
    }
    e = make_engine(config=config)
    assert not [w for w in e.spy.warnings if "Forest" in w]
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert e.scents[0]["scent"] == "Pine"
    assert e.scents[0]["duration"] == 2


def test_integer_intensity_accepted(make_engine):
    # Improvement scan 2026-12-23: YAML/JSON parse `intensity: 1` as int; the
    # loader accepts any number (_is_number), so the engine must too —
    # rejecting int silently drops the ENTIRE scene at construction.
    config = {
        "scene_mappings": {
            "Forest": {"scent": "Pine", "intensity": 1, "duration": 2.0},
        }
    }
    e = make_engine(config=config)
    assert not [w for w in e.spy.warnings if "Forest" in w]
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert e.scents[0]["scent"] == "Pine"
    assert 0 < e.scents[0]["intensity"] <= 1


class TestNoneSemantics:
    """SS-008 D7 (closes the SS-007 parked minor): explicit None falls back."""

    def test_explicit_none_falls_back_to_defaults(self, make_engine):
        env = make_engine(
            config={
                "scene_mappings": {
                    "Forest": {"scent": "Pine", "intensity": None, "duration": None}
                }
            }
        )
        env.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
        assert env.scents[0]["intensity"] == 0.40  # engine DEFAULT_CONFIG
        assert env.scents[0]["duration"] == 2.5

    def test_zero_intensity_is_preserved(self, make_engine):
        # Discrimination: an `or default` implementation would swallow 0.0.
        env = make_engine(
            config={"scene_mappings": {"Forest": {"scent": "Pine", "intensity": 0.0}}}
        )
        env.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
        assert env.scents[0]["intensity"] == 0.0
        assert env.scents[0]["duration"] == 2.5


# --- Cycle C: SS-011 entered-scene scents + empty-set clear ---


def test_entered_secondary_fires_its_own_scent(make_engine):
    # Goal 4 (user-confirmed): rain starting in a forest smells like rain.
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest"]))
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Rain"]))
    assert [c["current_scene"] for c in e.changes] == ["Forest"]  # primary unchanged
    assert [s["scent"] for s in e.scents] == ["Pine", "Petrichor"]


def test_secondaries_fire_primary_first_then_by_score_descending(make_engine):
    e = make_engine()
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Forest", entered=["Forest"], scores={"Forest": 0.9}),
    )
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable(
            "Forest",
            entered=["Rain", "Ocean"],
            scores={"Forest": 0.5, "Rain": 0.4, "Ocean": 0.7},
        ),
    )
    assert [s["scent"] for s in e.scents] == ["Pine", "SeaBreeze", "Petrichor"]
    # Ocean (0.7) before Rain (0.4); both after the primary's Pine.


def test_shared_cooldown_spans_primary_and_secondaries(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest"]))
    e.bus.publish(
        "StableSceneDetectedEvent", _stable("Forest", entered=["Rain"])
    )  # Petrichor t=1000
    e.clock.advance(10)
    e.bus.publish("StableSceneDetectedEvent", _stable("Rain", entered=["Rain"]))
    # Transition Forest->Rain stands (SceneChanged), but Petrichor re-fire is
    # suppressed: 10 < 15 since the secondary fire at t=1000.
    assert [c["current_scene"] for c in e.changes] == ["Forest", "Rain"]
    assert [s["scent"] for s in e.scents] == ["Pine", "Petrichor"]
    # SS-012 (sanctioned migration): the suppressed re-fire pends instead of
    # dropping, and re-fires through the direct channel once the cooldown lifts.
    assert e.engine._pending == [{"scene": "Rain", "scent": "Petrichor"}]
    e.clock.advance(5)  # t=1015: 15 >= 15 since the secondary fire
    e.bus.publish("StableSceneDetectedEvent", _stable("Rain", entered=[]))
    assert [s["scent"] for s in e.scents] == ["Pine", "Petrichor", "Petrichor"]
    assert len(e.changes) == 2  # direct channel: no new SceneChanged


def test_empty_set_clears_current_scene_then_reentry_is_fresh(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest"]))
    e.bus.publish("StableSceneDetectedEvent", _stable(None))
    # Ruling 2: the clear emits no SceneChanged — the startup transition stands
    # (len 1). The brief's `e.changes == []` contradicted this test's own final
    # ["Forest", "Forest"] assertion (simulation slip — see ledger ruling).
    assert len(e.changes) == 1
    assert [s["scent"] for s in e.scents] == ["Pine"]
    e.clock.advance(15.1)
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest"]))
    assert [c["current_scene"] for c in e.changes] == ["Forest", "Forest"]
    assert [s["scent"] for s in e.scents] == [
        "Pine",
        "Pine",
    ]  # fresh transition fires again


def test_menu_reentry_within_cooldown_fires_scene_change_not_scent(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest"]))
    e.bus.publish("StableSceneDetectedEvent", _stable(None))  # short menu (< 15 s)
    e.clock.advance(5)
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest"]))
    # The clear makes re-entry a fresh SceneChanged (not a suppressed duplicate),
    # but the scent cooldown survives it: Goal 4 bounds entered-scene fires
    # "subject to the existing per-scent cooldown", and a HUD-heavy dip must not
    # re-fire scent. Final-review ruling — pinned here.
    assert [c["current_scene"] for c in e.changes] == ["Forest", "Forest"]
    assert [s["scent"] for s in e.scents] == ["Pine"]
    # SS-012 (sanctioned migration): the suppressed re-fire pends Forest/Pine;
    # once the cooldown lifts, a later event re-fires through the direct channel
    # (the moment-of-dip behavior above is unchanged).
    assert e.engine._pending == [{"scene": "Forest", "scent": "Pine"}]
    e.clock.advance(11)  # t=1016: 16 >= 15 since the first fire
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=[]))
    assert [s["scent"] for s in e.scents] == ["Pine", "Pine"]
    assert len(e.changes) == 2  # direct channel: no new SceneChanged


def test_entered_containing_primary_fires_scent_once(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest"]))
    assert len(e.scents) == 1


def test_exited_scene_takes_no_action(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest"]))
    e.bus.publish(
        "StableSceneDetectedEvent", _stable("Rain", entered=["Rain"], exited=["Forest"])
    )
    assert [s["scent"] for s in e.scents] == ["Pine", "Petrichor"]
    assert [c["current_scene"] for c in e.changes] == ["Forest", "Rain"]


def test_unknown_secondary_warns_and_is_skipped(make_engine):
    e = make_engine()
    e.bus.publish(
        "StableSceneDetectedEvent", _stable("Forest", entered=["Forest", "Desert"])
    )
    assert [s["scent"] for s in e.scents] == ["Pine"]
    assert any("Desert" in w for w in e.spy.warnings)


def test_mapping_priority_must_be_int(make_engine):
    # SS-012: optional mapping priority — a non-int value (bool included)
    # skips the entry with a warning; a valid int is accepted.
    bad_str = {
        **DECISION_CONFIG,
        "scene_mappings": {
            **DECISION_CONFIG["scene_mappings"],
            "Rain": {"scent": "Petrichor", "priority": "high"},
        },
    }
    e = make_engine(config=bad_str)
    assert any("Rain" in w and "priority" in w for w in e.spy.warnings)

    bad_bool = {
        **DECISION_CONFIG,
        "scene_mappings": {
            **DECISION_CONFIG["scene_mappings"],
            "Rain": {"scent": "Petrichor", "priority": True},
        },
    }
    e = make_engine(config=bad_bool)
    assert any("priority" in w for w in e.spy.warnings)

    good = {
        **DECISION_CONFIG,
        "scene_mappings": {
            **DECISION_CONFIG["scene_mappings"],
            "Rain": {"scent": "Petrichor", "priority": 2},
        },
    }
    e = make_engine(config=good)
    e.bus.publish("StableSceneDetectedEvent", _stable("Rain"))
    assert [s["scent"] for s in e.scents] == ["Petrichor"]
    assert not any("priority" in w for w in e.spy.warnings)


def test_presence_scale_endpoints(make_engine):
    # SS-012: intensity = base * (floor + (1 - floor) * scale), scale a linear
    # ramp from the enter threshold to saturation. Rain base 0.45, floor 0.6,
    # saturation 0.75, ramp start 0.35.
    def fire(score):
        e = make_engine()
        payload = _stable("Rain", scores={"Rain": score})
        payload["enter_threshold"] = 0.35
        e.bus.publish("StableSceneDetectedEvent", payload)
        return e.scents[0]

    at_ramp = fire(0.35)  # scale 0.0
    assert at_ramp["presence"] == pytest.approx(0.0)
    assert at_ramp["intensity"] == pytest.approx(0.27)  # 0.45 * 0.6

    at_sat = fire(0.75)  # scale 1.0
    assert at_sat["presence"] == pytest.approx(1.0)
    assert at_sat["intensity"] == pytest.approx(0.45)

    mid = fire(0.55)  # scale 0.5
    assert mid["presence"] == pytest.approx(0.5)
    assert mid["intensity"] == pytest.approx(0.36)  # 0.45 * 0.8


def test_presence_key_bounded_on_every_fire(make_engine):
    e = make_engine()
    payload = _stable(
        "Forest", entered=["Forest", "Rain"], scores={"Forest": 0.40, "Rain": 0.90}
    )
    payload["enter_threshold"] = 0.35
    e.bus.publish("StableSceneDetectedEvent", payload)
    assert len(e.scents) == 2
    for s in e.scents:
        assert 0.0 <= s["presence"] <= 1.0
    assert e.scents[0]["scene"] == "Forest"
    # Forest 0.40: scale 0.125 -> Pine 0.35 * 0.65 = 0.2275
    assert e.scents[0]["intensity"] == pytest.approx(0.2275)
    # Rain 0.90: scale 1.0 -> Petrichor 0.45
    assert e.scents[1]["intensity"] == pytest.approx(0.45)


def test_degenerate_saturation_guard(make_engine):
    # Review Focus 3: saturation <= ramp start yields a defined scale, no
    # ZeroDivisionError.
    config = {**DECISION_CONFIG, "intensity_saturation": 0.30}
    e = make_engine(config=config)
    payload = _stable("Rain", scores={"Rain": 0.50})
    payload["enter_threshold"] = 0.35
    e.bus.publish("StableSceneDetectedEvent", payload)
    assert e.scents[0]["presence"] == 1.0
    assert e.scents[0]["intensity"] == pytest.approx(0.45)

    e2 = make_engine(config=config)
    payload2 = _stable("Rain", scores={"Rain": 0.10})
    payload2["enter_threshold"] = 0.35
    e2.bus.publish("StableSceneDetectedEvent", payload2)
    assert e2.scents[0]["presence"] == 0.0
    assert e2.scents[0]["intensity"] == pytest.approx(0.27)


def test_payload_without_enter_threshold_falls_back(make_engine):
    # Review Focus 4: legacy/manual payload -> ramp start falls back to 0.35.
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Rain", scores={"Rain": 0.55}))
    # (0.55 - 0.35) / 0.4 = 0.5 -> Petrichor 0.45 * 0.8 = 0.36
    assert e.scents[0]["presence"] == pytest.approx(0.5)
    assert e.scents[0]["intensity"] == pytest.approx(0.36)

    # A bool enter_threshold is not a number: same fallback.
    e2 = make_engine()
    p2 = _stable("Rain", scores={"Rain": 0.55})
    p2["enter_threshold"] = True
    e2.bus.publish("StableSceneDetectedEvent", p2)
    assert e2.scents[0]["presence"] == pytest.approx(0.5)


def test_priority_beats_score_order(make_engine):
    # SS-012: secondary fire order is (priority desc, score desc, name asc).
    cfg = {
        **DECISION_CONFIG,
        "scene_mappings": {
            **DECISION_CONFIG["scene_mappings"],
            "Forest": {
                "scent": "Pine",
                "priority": 0,
                "intensity": 0.35,
                "duration": 2.0,
            },
            "Rain": {
                "scent": "Petrichor",
                "priority": 1,
                "intensity": 0.45,
                "duration": 3.0,
            },
        },
    }
    # Rain (priority 1) fires before Forest (priority 0) despite Forest's
    # higher score; Snow fires first as the primary.
    e = make_engine(config=cfg)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable(
            "Snow",
            entered=["Snow", "Forest", "Rain"],
            scores={"Snow": 0.8, "Forest": 0.9, "Rain": 0.4},
        ),
    )
    assert [s["scent"] for s in e.scents] == ["ColdMint", "Petrichor", "Pine"]

    # No priority keys anywhere: shipped score-desc order is unchanged.
    e2 = make_engine()
    e2.bus.publish(
        "StableSceneDetectedEvent",
        _stable(
            "Snow",
            entered=["Snow", "Forest", "Rain"],
            scores={"Snow": 0.8, "Forest": 0.4, "Rain": 0.9},
        ),
    )
    assert [s["scent"] for s in e2.scents] == ["ColdMint", "Petrichor", "Pine"]

    # Equal priority AND equal score -> name asc (Forest before Ocean).
    e3 = make_engine(config=cfg)
    e3.bus.publish(
        "StableSceneDetectedEvent",
        _stable(
            "Snow",
            entered=["Snow", "Ocean", "Forest"],
            scores={"Snow": 0.8, "Ocean": 0.6, "Forest": 0.6},
        ),
    )
    assert [s["scent"] for s in e3.scents] == ["ColdMint", "Pine", "SeaBreeze"]


# --- Cycle D: SS-012 deferral (bounded pending list, direct re-fire channel) ---


def test_suppressed_secondary_pends_and_refires_later(make_engine):
    # A cooldown-suppressed fire pends and re-fires through the direct scent
    # channel once the cooldown lifts: ScentTriggered published, NO SceneChanged.
    cfg = {
        **DECISION_CONFIG,
        "scene_mappings": {
            **DECISION_CONFIG["scene_mappings"],
            "Ocean": {"scent": "Petrichor", "intensity": 0.30, "duration": 2.0},
        },
    }
    e = make_engine(config=cfg)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain"], scores={"Rain": 0.9}),
    )  # t=1000: Petrichor fires for Rain
    e.clock.advance(5)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain", "Ocean"], scores={"Rain": 0.9, "Ocean": 0.6}),
    )  # t=1005: Ocean suppressed (5 < 15) -> pends
    assert [s["scent"] for s in e.scents] == ["Petrichor"]
    assert [c["current_scene"] for c in e.changes] == ["Rain"]  # no SceneChanged
    assert e.engine._pending == [{"scene": "Ocean", "scent": "Petrichor"}]
    e.clock.advance(15)  # t=1020: cooldown lifted (20 >= 15)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=[], scores={"Rain": 0.9, "Ocean": 0.6}),
    )
    assert [s["scene"] for s in e.scents] == ["Rain", "Ocean"]
    assert len(e.changes) == 1  # direct channel: no SceneChanged
    # Fresh modulation on the re-fire (Ocean 0.6 -> scale 0.625 -> 0.30*0.85).
    assert e.scents[1]["presence"] == pytest.approx(0.625)
    assert e.scents[1]["intensity"] == pytest.approx(0.255)


def test_pended_scene_exit_reentry_no_zombie(make_engine):
    # Review Focus 2: a pended scene that exits leaves no zombie; re-entry
    # within the cooldown window pends a fresh entry and fires exactly once.
    cfg = {
        **DECISION_CONFIG,
        "scene_mappings": {
            **DECISION_CONFIG["scene_mappings"],
            "Ocean": {"scent": "Petrichor", "intensity": 0.30, "duration": 2.0},
        },
    }
    e = make_engine(config=cfg)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain"], scores={"Rain": 0.9}),
    )  # t=1000: Petrichor fires for Rain
    e.clock.advance(5)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain", "Ocean"], scores={"Rain": 0.9, "Ocean": 0.6}),
    )  # t=1005: Ocean pends
    assert len(e.engine._pending) == 1
    e.clock.advance(2)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=[], exited=["Ocean"], scores={"Rain": 0.9}),
    )  # t=1007: Ocean exits -> entry expires
    assert e.engine._pending == []
    e.clock.advance(2)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Ocean"], scores={"Rain": 0.9, "Ocean": 0.6}),
    )  # t=1009: re-entry within the window -> suppressed -> fresh entry
    assert len(e.scents) == 1  # still no Ocean scent
    assert len(e.engine._pending) == 1
    e.clock.advance(10)  # t=1019: cooldown lifted (19 >= 15)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=[], scores={"Rain": 0.9, "Ocean": 0.6}),
    )
    assert [s["scene"] for s in e.scents] == ["Rain", "Ocean"]  # fires exactly once
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=[], scores={"Rain": 0.9, "Ocean": 0.6}),
    )
    assert len(e.scents) == 2  # no zombie re-fire


def test_pending_clears_on_empty_set(make_engine):
    # The menu clear wipes the pending list and the active-set replica.
    cfg = {
        **DECISION_CONFIG,
        "scene_mappings": {
            **DECISION_CONFIG["scene_mappings"],
            "Ocean": {"scent": "Petrichor", "intensity": 0.30, "duration": 2.0},
        },
    }
    e = make_engine(config=cfg)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain"], scores={"Rain": 0.9}),
    )  # t=1000
    e.clock.advance(5)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain", "Ocean"], scores={"Rain": 0.9, "Ocean": 0.6}),
    )  # t=1005: Ocean pends
    assert len(e.engine._pending) == 1
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable(None, entered=[], exited=["Rain", "Ocean"], scores={}),
    )  # menu clear
    assert e.engine._pending == []
    assert e.engine._active_scenes == set()
    # Re-entry after the cooldown lifts is a fresh start, not a deferred re-fire.
    e.clock.advance(15)  # t=1020
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain"], scores={"Rain": 0.9}),
    )
    assert [s["scene"] for s in e.scents] == ["Rain", "Rain"]


def test_one_entry_per_scene_replacement(make_engine):
    # The same scene suppressed twice pends ONE entry, updated in place.
    cfg = {
        **DECISION_CONFIG,
        "scene_mappings": {
            **DECISION_CONFIG["scene_mappings"],
            "Ocean": {"scent": "Petrichor", "intensity": 0.30, "duration": 2.0},
        },
    }
    e = make_engine(config=cfg)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain"], scores={"Rain": 0.9}),
    )  # t=1000
    e.clock.advance(5)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain", "Ocean"], scores={"Rain": 0.9, "Ocean": 0.6}),
    )  # t=1005: Ocean suppressed -> pends
    e.clock.advance(1)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain", "Ocean"], scores={"Rain": 0.9, "Ocean": 0.55}),
    )  # t=1006: suppressed again -> updated in place
    assert len(e.engine._pending) == 1
    assert e.engine._pending[0] == {"scene": "Ocean", "scent": "Petrichor"}


def test_cap_drops_oldest(make_engine, monkeypatch):
    # Overflow drops the oldest entry (PENDING_MAX monkeypatched to 3).
    monkeypatch.setattr("app.decision.decision_engine.PENDING_MAX", 3)
    petrichor = {"scent": "Petrichor", "intensity": 0.30, "duration": 2.0}
    cfg = {
        **DECISION_CONFIG,
        "scene_mappings": {
            **DECISION_CONFIG["scene_mappings"],
            "Forest": petrichor,
            "Ocean": petrichor,
            "Snow": petrichor,
            "Fire": petrichor,
        },
    }
    e = make_engine(config=cfg)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain"], scores={"Rain": 0.9}),
    )  # t=1000: Petrichor anchor
    e.clock.advance(1)
    # t=1001: four secondaries suppressed at once (all priority 0 -> score desc:
    # Fire 0.7, Snow 0.6, Ocean 0.5, Forest 0.4). Cap 3 drops the first pended.
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable(
            "Rain",
            entered=["Rain", "Forest", "Ocean", "Snow", "Fire"],
            scores={"Rain": 0.9, "Forest": 0.4, "Ocean": 0.5, "Snow": 0.6, "Fire": 0.7},
        ),
    )
    assert [p["scene"] for p in e.engine._pending] == ["Snow", "Ocean", "Forest"]


def test_successful_fire_consumes_entry(make_engine):
    # A pended scene that fires legitimately consumes its entry: no late
    # duplicate fire after the cooldown lifts.
    cfg = {
        **DECISION_CONFIG,
        "scene_mappings": {
            **DECISION_CONFIG["scene_mappings"],
            "Ocean": {"scent": "Petrichor", "intensity": 0.30, "duration": 2.0},
        },
    }
    e = make_engine(config=cfg)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain"], scores={"Rain": 0.9}),
    )  # t=1000: Petrichor fires for Rain
    e.clock.advance(5)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain", "Ocean"], scores={"Rain": 0.9, "Ocean": 0.6}),
    )  # t=1005: Ocean suppressed -> pends
    assert len(e.engine._pending) == 1
    e.clock.advance(11)  # t=1016: cooldown lifted (16 >= 15)
    # Ocean promoted to primary: fires through the primary path, consumes entry.
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Ocean", entered=[], scores={"Ocean": 0.6, "Rain": 0.9}),
    )
    assert [s["scene"] for s in e.scents] == ["Rain", "Ocean"]
    assert [c["current_scene"] for c in e.changes] == ["Rain", "Ocean"]
    assert e.engine._pending == []
    e.clock.advance(16)  # t=1032: cooldown lifted again — but the entry is gone
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Ocean", entered=[], scores={"Ocean": 0.6, "Rain": 0.9}),
    )
    assert [s["scene"] for s in e.scents] == ["Rain", "Ocean"]  # no late duplicate


def test_reevaluation_order_priority_then_insertion(make_engine):
    # Re-evaluation fires priority-desc; equal priorities fire in insertion
    # (FIFO) order — not name order.
    cfg_priority = {
        **DECISION_CONFIG,
        "scene_mappings": {
            **DECISION_CONFIG["scene_mappings"],
            "Snow": {"scent": "ColdMint", "priority": 1},
        },
    }
    # Priority beats insertion: Ocean pends first, Snow (priority 1) fires first.
    e = make_engine(config=cfg_priority)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable(
            "Rain",
            entered=["Rain", "Ocean", "Snow"],
            scores={"Rain": 0.9, "Ocean": 0.6, "Snow": 0.8},
        ),
    )  # t=1000: all three fire (anchors 1000)
    e.clock.advance(1)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=[], exited=["Ocean", "Snow"], scores={"Rain": 0.9}),
    )  # t=1001: both exit
    e.clock.advance(1)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Ocean"], scores={"Rain": 0.9, "Ocean": 0.6}),
    )  # t=1002: Ocean re-enters, suppressed -> pends first
    e.clock.advance(1)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Snow"], scores={"Rain": 0.9, "Snow": 0.8}),
    )  # t=1003: Snow re-enters, suppressed -> pends second
    assert [p["scene"] for p in e.engine._pending] == ["Ocean", "Snow"]
    e.clock.advance(13)  # t=1016: both cooldowns lifted (16 >= 15)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=[], scores={"Rain": 0.9, "Ocean": 0.6, "Snow": 0.8}),
    )
    assert [s["scene"] for s in e.scents] == ["Rain", "Snow", "Ocean", "Snow", "Ocean"]

    # Equal priorities -> insertion (FIFO) order, not name (Forest < Ocean) order.
    e2 = make_engine()
    e2.bus.publish(
        "StableSceneDetectedEvent",
        _stable(
            "Rain",
            entered=["Rain", "Ocean", "Forest"],
            scores={"Rain": 0.9, "Ocean": 0.6, "Forest": 0.5},
        ),
    )  # t=1000: all fire (Ocean 0.6 > Forest 0.5 -> SeaBreeze first)
    e2.clock.advance(1)
    e2.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=[], exited=["Ocean", "Forest"], scores={"Rain": 0.9}),
    )  # t=1001: both exit
    e2.clock.advance(1)
    e2.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Ocean"], scores={"Rain": 0.9, "Ocean": 0.6}),
    )  # t=1002: Ocean pends first
    e2.clock.advance(1)
    e2.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Forest"], scores={"Rain": 0.9, "Forest": 0.5}),
    )  # t=1003: Forest pends second
    assert [p["scene"] for p in e2.engine._pending] == ["Ocean", "Forest"]
    e2.clock.advance(13)  # t=1016: both lifted
    e2.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=[], scores={"Rain": 0.9, "Ocean": 0.6, "Forest": 0.5}),
    )
    assert [s["scene"] for s in e2.scents] == [
        "Rain",
        "Ocean",
        "Forest",
        "Ocean",
        "Forest",
    ]


# --- D-012: Beach/Cave adoption (owner ruling 2026-12-23) ---------------------


def test_beach_fire_dual_scent_fires_both(make_engine):
    # D-012 accepted cost (a), bf_1-style: Beach (SeaBreeze) top-1 + Fire
    # (Smoke) entered secondary. The scents differ, so the per-scent cooldown
    # does not cross them — BOTH fires land, neither suppressed. Intensities
    # pin the SS-012 presence math at the measured scores (~0.20 / ~0.33 in
    # the D-009 re-run's finding 5).
    e = make_engine()
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable(
            "Beach",
            entered=["Beach", "Fire"],
            scores={"Beach": 0.42, "Fire": 0.40},
        ),
    )
    assert [(s["scene"], s["scent"]) for s in e.scents] == [
        ("Beach", "SeaBreeze"),
        ("Fire", "Smoke"),
    ]
    # Beach 0.42: scale (0.42-0.35)/0.4 = 0.175 -> 0.30 * (0.6 + 0.4*0.175).
    # Fire 0.40:  scale (0.40-0.35)/0.4 = 0.125 -> 0.50 * (0.6 + 0.4*0.125).
    assert e.scents[0]["intensity"] == pytest.approx(0.30 * 0.67)
    assert e.scents[1]["intensity"] == pytest.approx(0.50 * 0.65)
    assert not [d for d in e.spy.debugs if "suppressed" in d]


def test_cave_rain_shared_petrichor_cooldown_and_refire(make_engine):
    # D-012: Cave shares Rain's Petrichor. The cooldown keys on SCENT, not
    # scene: Rain's fire anchors Petrichor, Cave's fire is suppressed and
    # pends; the second event re-lists Cave in `entered`, so it re-fires
    # through the entered-transition path, which consumes the pended entry.
    # The direct channel (_reevaluate_pending, no re-listing) is covered by
    # test_suppressed_secondary_pends_and_refires_later.
    # SS-012 mechanics under test — not reimplemented here.
    e = make_engine()
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain", "Cave"], scores={"Rain": 0.9, "Cave": 0.6}),
    )  # t=1000: Petrichor anchor for Rain; Cave suppressed -> pends
    assert [s["scene"] for s in e.scents] == ["Rain"]
    assert e.engine._pending == [{"scene": "Cave", "scent": "Petrichor"}]
    e.clock.advance(15)  # cooldown lifts (15 >= 15)
    e.bus.publish(
        "StableSceneDetectedEvent",
        _stable("Rain", entered=["Rain", "Cave"], scores={"Rain": 0.9, "Cave": 0.6}),
    )
    assert [s["scene"] for s in e.scents] == ["Rain", "Cave"]
    assert e.engine._pending == []  # re-fire consumed the entry
