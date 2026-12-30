"""Unit tests for event dataclasses (SS-005 T1/FR7; SEM Phase A pins)."""

from app.events.events import (
    DeviceActionOutcome,
    DeviceStateChanged,
    SceneChanged,
    SceneDetected,
    ScentAction,
    ScentTriggered,
)


def test_scene_detected_fields():
    event = SceneDetected(scene="Forest", confidence=0.85)
    assert event.scene == "Forest"
    assert event.confidence == 0.85


def test_scene_changed_fields():
    event = SceneChanged(previous_scene=None, current_scene="Ocean")
    assert event.previous_scene is None
    assert event.current_scene == "Ocean"


def test_scent_triggered_fields():
    assert ScentTriggered(scene="Forest").scene == "Forest"


def test_bus_string_mapping_documented():
    # D2: the bus strings are the contract; dataclasses exist so imports resolve.
    # "ScentTriggered" is published by the decision engine and subscribed by
    # name in the SEM (SEM Phase A: the SerialController re-pointed to
    # "ScentAction").
    assert ScentTriggered.__name__ == "ScentTriggered"
    # SceneDetected is published under bus string "SceneDetectedEvent"
    # (by AIEngine); the dataclass name differs by design.
    assert SceneDetected.__name__ == "SceneDetected"


def test_sem_dataclasses_pin_bus_strings():
    # SEM Phase A (plan §3): the three new events carry bus strings WITHOUT
    # the "Event" suffix (D2 convention, like ScentTriggered).
    assert ScentAction.__name__ == "ScentAction"
    assert DeviceActionOutcome.__name__ == "DeviceActionOutcome"
    assert DeviceStateChanged.__name__ == "DeviceStateChanged"


def test_scent_action_core_fields():
    # Plan §3 correlation core: action + action_id. The bus carries plain
    # dicts (house convention — SceneDetected's dataclass likewise documents
    # the payload keys in its docstring without carrying them all); the full
    # release payload shape is pinned by the SEM unit tests, which record
    # the published dicts.
    action = ScentAction(action="release", action_id="sem-1")
    assert action.action == "release"
    assert action.action_id == "sem-1"


def test_device_action_outcome_core_fields():
    outcome = DeviceActionOutcome(
        action_id="sem-1", action="release", outcome="failed", error="timeout"
    )
    assert outcome.action_id == "sem-1"
    assert outcome.outcome == "failed"
    assert outcome.error == "timeout"


def test_device_state_changed_core_field():
    state = DeviceStateChanged(connected=False)
    assert state.connected is False


def test_scent_triggered_has_intensity_duration_defaults():
    # SS-007 FR8: defaults match the D6 config defaults; positional construction stays valid.
    event = ScentTriggered(scene="Forest")
    assert event.intensity == 0.40
    assert event.duration == 2.5
    assert ScentTriggered("Forest", 0.5, 3.0).duration == 3.0
