import logging
from datetime import UTC, datetime
from pathlib import Path

from app.logger import Logger
from app.logger.crash_reporter import get_crash_reporter


# Initialize logger with module path
ai_logger = Logger("app.ai.ai_engine")


class AIEngine:
    """AI Engine for scene recognition.

    Publishes raw predictions via SceneDetectedEvent (raw),
    and stabilizes via SceneStabilizer to publish StableSceneDetectedEvent.

    Event flow:
        FrameCaptured → AI Inference → SceneDetectedEvent(scene=..., confidence=...)
                                   ↓
                    [Scene Stabilizer subscribes]
                                   ↓
                    StableSceneDetectedEvent (after cooldown)
    """

    def __init__(self, event_bus, logger=None):
        self.event_bus = event_bus
        self.logger = logger or ai_logger
        self.crash_reporter = get_crash_reporter(logger=self.logger)

        ai_logger.info("AI Engine initialized with event bus")

    def subscribe(self, event_name: str, callback):
        """Subscribe to SceneDetectedEvent output."""
        self.event_bus.subscribe(event_name, callback)

    def predict_scene(self, frame_data=None) -> tuple[str, float]:
        """
        Simple placeholder AI inference.
        Replace with real CLIP model integration in Phase 2.

        Returns (scene_name, confidence) or None on error.
        """
        try:
            # TODO: In Phase 2, integrate CLIP model here
            ai_logger.info("AI prediction placeholder - use CLIP inference")

            # Demo: always return "Forest" for testing
            import random
            scene = ["Forest", "Ocean", "Rain", "Fire", "Snow"][random.randint(0, 4)]
            confidence = max(0.7, min(0.95, random.uniform(0.75, 0.92)))

            return (scene, confidence)

        except Exception as e:
            ai_logger.error("AI prediction failed: %s", e)
            self.crash_reporter.report_exception(e)
            return (None, 0.0)

    def on_frame_captured(self, frame):
        """Callback invoked when new frame captured."""
        scene, confidence = self.predict_scene()

        if scene is None:
            ai_logger.error("Failed to predict scene from frame")
            return

        # Publish raw prediction via event bus
        from app.events.events import SceneDetected  # type: ignore

        ai_logger.info(
            "AI prediction: scene=%s, confidence=%.2f",
            scene, confidence, method="on_frame_captured"
        )

        self.event_bus.publish("SceneDetectedEvent", {
            "scene": scene,
            "confidence": confidence,
            "timestamp": datetime.now(tz=UTC),
        })

        return (scene, confidence)
