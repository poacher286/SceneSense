"""Unit tests for event dataclasses (SS-005 T1/FR7)."""

from app.events.events import (
    FrameCaptured,
    ScentTriggered,
    SceneChanged,
    SceneDetected,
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
    # "ScentTriggered" is subscribed by name in bootstrap.py:118.
    assert ScentTriggered.__name__ == "ScentTriggered"
    # SceneDetected is published under bus string "SceneDetectedEvent"
    # (ai_engine.py:77); the dataclass name differs by design.
    assert SceneDetected.__name__ == "SceneDetected"


def test_frame_captured_still_importable():
    assert FrameCaptured is not None