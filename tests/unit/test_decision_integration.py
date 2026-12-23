"""Decision engine integration: loader config -> engine -> real bus outputs (SS-007 T4)."""

import logging
from datetime import UTC, datetime

from app.ai.ai_engine import AIEngine
from app.decision.decision_engine import DecisionEngine
from app.events.event_bus import EventBus
from config.loader import ConfigLoader


class _StubLogger:
    # EventBus.publish reads logger.level unconditionally (house pattern,
    # test_pipeline_integration.py).
    level = logging.INFO

    def debug(self, message, *args, **extra):
        pass

    def info(self, message, *args, **extra):
        pass

    def warning(self, message, *args, **extra):
        pass

    def error(self, message, *args, **extra):
        pass


def test_ai_vocabulary_matches_scene_mappings():
    # Replaces test_placeholder_ai_labels_are_all_mapped (SS-009 D8): the random-
    # vocabulary pin is dead with the placeholder; labels are now config-derived.
    # Contract preserved: every AI label is mappable, so scent triggers stay reachable.
    # FR2: adding a mapping makes the label recognizable with no code change.
    mappings = dict(ConfigLoader().load()["decision"]["scene_mappings"])
    mappings["Desert"] = {"scent": "DryAir", "intensity": 0.3, "duration": 2.0}
    ai = AIEngine(
        event_bus=None, config={"ai_model": "clip", "scene_labels": sorted(mappings)}
    )
    assert ai.scene_labels == sorted(mappings)


def test_stable_scene_flows_to_both_outputs_real_bus():
    bus = EventBus(_StubLogger())
    changes = []
    scents = []
    bus.subscribe("SceneChangedEvent", changes.append)
    bus.subscribe("ScentTriggered", scents.append)
    engine = DecisionEngine(bus, config=ConfigLoader().load()["decision"])
    bus.subscribe("StableSceneDetectedEvent", engine.on_stable_scene)

    # Forest -> Ocean -> Forest inside the 15s cooldown (real clock, ms-scale
    # test runtime): every transition stands; the second Pine is suppressed.
    for scene in ("Forest", "Ocean", "Forest"):
        bus.publish(
            "StableSceneDetectedEvent",
            {
                "primary": scene,
                "entered": [scene],
                "exited": [],
                "scores": {scene: 0.9},
                "scene": scene,
                "confidence": 0.9,
                "timestamp": datetime.now(UTC),
            },
        )

    assert [c["current_scene"] for c in changes] == ["Forest", "Ocean", "Forest"]
    assert changes[0]["previous_scene"] is None
    assert [s["scent"] for s in scents] == ["Pine", "SeaBreeze"]
    # Exact payload shapes (FR3/FR4; SS-012 adds the optional "presence" key —
    # the spec sanctions it: "gains an optional presence key carrying the raw scale").
    assert set(changes[0].keys()) == {"previous_scene", "current_scene", "timestamp"}
    assert set(scents[0].keys()) == {
        "scene",
        "scent",
        "intensity",
        "presence",
        "duration",
        "timestamp",
    }
    assert isinstance(scents[0]["timestamp"], datetime)
    assert isinstance(changes[0]["timestamp"], datetime)
    assert scents[0]["intensity"] == 0.35
    assert scents[0]["duration"] == 2.0
