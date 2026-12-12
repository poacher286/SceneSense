import logging
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from app.logger import Logger
from app.logger.crash_reporter import get_crash_reporter


# Initialize logger with module path
ai_logger = Logger("app.ai.ai_engine")

# SS-009 constants (spec D1/D2/D3/D6).
CLIP_MODEL_ID = "openai/clip-vit-base-patch32"
PROMPT_TEMPLATE = "a video game scene: {}"  # single constant; wording tuned by smoke calibration (D9)
SUPPORTED_AI_MODELS = ("clip",)
_MAX_SIDE = 512  # downscale ceiling; the processor resizes to 224 anyway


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

    def __init__(self, event_bus, config=None, logger=None):
        self.event_bus = event_bus
        self.logger = logger or ai_logger
        self.crash_reporter = get_crash_reporter(logger=self.logger)

        # D6: bootstrap passes {"ai_model": ..., "scene_labels": sorted(mapping keys)}.
        config = config or {}
        model_id = config.get("ai_model", "clip")
        if model_id not in SUPPORTED_AI_MODELS:
            raise ValueError(
                f"ai_model: unsupported value {model_id!r} "
                f"(supported: {', '.join(SUPPORTED_AI_MODELS)})"
            )
        self.scene_labels = list(config.get("scene_labels") or [])
        self._prompts = [PROMPT_TEMPLATE.format(label) for label in self.scene_labels]

        ai_logger.info("AI Engine initialized with event bus")

    def subscribe(self, event_name: str, callback):
        """Subscribe to SceneDetectedEvent output."""
        self.event_bus.subscribe(event_name, callback)

    def _preprocess(self, frame_data) -> np.ndarray:
        """BGRA→RGB (tolerates 3-channel, D3) + downscale to ≤512 px (only if larger).

        cv2 is imported function-level: it is in the CI subset, but a
        module-level import would add ~300 ms to boot (budget <1 s, fact #10).
        """
        image = np.asarray(frame_data)
        if image.ndim != 3:
            raise ValueError(f"expected HxWx[C] image, got shape {image.shape}")
        if image.shape[2] == 4:
            image = image[:, :, [2, 1, 0]]  # BGRA -> RGB, drop alpha
        elif image.shape[2] != 3:
            raise ValueError(f"expected 3 or 4 channels, got {image.shape[2]}")
        height, width = image.shape[:2]
        longest = max(height, width)
        if longest > _MAX_SIDE:
            import cv2

            scale = _MAX_SIDE / longest
            image = cv2.resize(
                image,
                (round(width * scale), round(height * scale)),
                interpolation=cv2.INTER_AREA,
            )
        return image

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
