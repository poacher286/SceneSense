"""Unit tests for event dataclasses (SS-005 T1/FR7)."""

from app.events.events import (
    FrameCaptured,
    SceneChanged,
    SceneDetected,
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
    # "ScentTriggered" is subscribed by name in SerialController; the decision
    # engine publishes it.
    assert ScentTriggered.__name__ == "ScentTriggered"
    # SceneDetected is published under bus string "SceneDetectedEvent"
    # (by AIEngine); the dataclass name differs by design.
    assert SceneDetected.__name__ == "SceneDetected"


def test_frame_captured_still_importable():
    assert FrameCaptured is not None


def test_scent_triggered_has_intensity_duration_defaults():
    # SS-007 FR8: defaults match the D6 config defaults; positional construction stays valid.
    event = ScentTriggered(scene="Forest")
    assert event.intensity == 0.40
    assert event.duration == 2.5
    assert ScentTriggered("Forest", 0.5, 3.0).duration == 3.0
