"""Decision engine integration: loader config -> engine -> real bus outputs (SS-007 T4)."""

import logging
from datetime import datetime, timezone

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


def test_placeholder_ai_labels_are_all_mapped():
    # Pin: the placeholder AI's vocabulary stays a subset of the mapping keys,
    # so runtime scent triggers are reachable without real CLIP (SS-007 gate).
    # Real random, 100 draws: an unmapped label would surface with near-certainty
    # (miss probability for one extra label ~ (5/6)^100 ~ 1e-8).
    mapping_keys = set(ConfigLoader().load()["decision"]["scene_mappings"].keys())
    ai = AIEngine(event_bus=None)
    scenes = {ai.predict_scene()[0] for _ in range(100)}
    assert scenes <= mapping_keys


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
            {"scene": scene, "confidence": 0.9, "votes": 5,
             "timestamp": datetime.now(timezone.utc)},
        )

    assert [c["current_scene"] for c in changes] == ["Forest", "Ocean", "Forest"]
    assert changes[0]["previous_scene"] is None
    assert [s["scent"] for s in scents] == ["Pine", "SeaBreeze"]
    # Exact payload shapes (FR3/FR4).
    assert set(changes[0].keys()) == {"previous_scene", "current_scene", "timestamp"}
    assert set(scents[0].keys()) == {
        "scene", "scent", "intensity", "duration", "timestamp"
    }
    assert isinstance(scents[0]["timestamp"], datetime)
    assert isinstance(changes[0]["timestamp"], datetime)
    assert scents[0]["intensity"] == 0.35
    assert scents[0]["duration"] == 2.0