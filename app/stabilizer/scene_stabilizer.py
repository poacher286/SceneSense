"""State machine for scene stabilization."""

from datetime import datetime, timezone
from typing import Optional, Dict, Any
import logging

from app.events.event_bus import EventBus
from .prediction_buffer import PredictionBuffer
from ..domain.scene import StableSceneDetectedEvent


class SceneStabilizer:
    """Smooths AI predictions into stable scene states.

    Prevents flickering by requiring:
    1. Majority votes in buffer (configurable threshold)
    2. Confidence above minimum (filters low-confidence predictions)

    State machine logic:
    - Startup: Buffer fills, waiting for majority
    - Stable: Scene detected, tracking previous state for transitions
    """

    def __init__(
        self,
        event_bus: EventBus,
        config: Dict[str, Any],
        on_stable_change=None,
        logger=None,
    ):
        """Initialize stabilizer.

        Args:
            event_bus: Existing EventBus instance for publishing events
            config: Stabilizer configuration (buffer_size, minimum_votes, etc.)
            on_stable_change: Callback invoked when StableSceneDetectedEvent published
            logger: Optional logger instance; defaults to module logger
        """
        self.event_bus = event_bus
        self.logger = (
            logger if logger is not None
            else logging.getLogger("app.stabilizer.scene_stabilizer")
        )
        self.config = {
            "buffer_size": config.get("buffer_size", 3),
            "minimum_votes": config.get("minimum_votes", 3),
            "confidence_threshold": float(config.get("confidence_threshold", 0.80)),
        }

        # Internal state
        self.buffer: PredictionBuffer = PredictionBuffer(max_size=self.config["buffer_size"])
        self._previous_scene: Optional[str] = None      # Last stabilized scene
        self._initialized = False                       # True when warmup complete

        # Wire callback
        self.on_stable_change = on_stable_change or (lambda e: None)

        self.logger.info(
            "SceneStabilizer initialized: buffer_size=%d, minimum_votes=%d, "
            "confidence_threshold=%.2f",
            self.config["buffer_size"],
            self.config["minimum_votes"],
            self.config["confidence_threshold"],
        )

    def process(self, scene: str, confidence: float = 1.0) -> Optional[StableSceneDetectedEvent]:
        """Process a new AI prediction.

        Args:
            scene: Scene name from AI output (e.g., "Forest")
            confidence: Model confidence for this prediction (default 1.0)

        Returns:
            StableSceneDetectedEvent if stable scene detected, None otherwise.
        """
        # Skip empty/invalid scenes
        if not scene or not isinstance(scene, str):
            self.logger.warning("Skipping invalid scene: %r", scene)
            return None

        self.buffer.add(scene, confidence)

        # Need enough samples before deciding
        if not self.buffer.is_buffer_full:
            return None

        # Get dominant scene from buffer
        vote_counts = self.buffer.get_votes()
        dominant_scene, avg_confidence = self.buffer.get_dominant_scene()

        if not dominant_scene:
            self.logger.debug("No clear winner in buffer, continuing to sample")
            return None

        votes_for_dominant = vote_counts.get(dominant_scene, 0)
        if votes_for_dominant < self.config["minimum_votes"]:
            self.logger.debug(
                "Dominant scene %s has %d votes (< minimum_votes %d), continuing to sample",
                dominant_scene, votes_for_dominant, self.config["minimum_votes"],
            )
            return None

        if avg_confidence < self.config["confidence_threshold"]:
            self.logger.debug(
                "Dominant scene %s has avg confidence %.2f, below threshold %.2f",
                dominant_scene, avg_confidence, self.config["confidence_threshold"]
            )
            return None

        # Scene is stable - publish event if different from previous
        if dominant_scene != self._previous_scene:
            event = StableSceneDetectedEvent(
                scene=dominant_scene,
                confidence=avg_confidence,
                votes=vote_counts.get(dominant_scene, 0),
            )

            self.logger.info("Stable scene detected: %s (confidence=%.2f)", dominant_scene, avg_confidence)

            # Update state
            self._previous_scene = dominant_scene
            self._initialized = True

            payload = {
                "scene": dominant_scene,
                "confidence": avg_confidence,
                "votes": vote_counts.get(dominant_scene, 0),
                "timestamp": datetime.now(timezone.utc),
            }
            self.event_bus.publish("StableSceneDetectedEvent", payload)
            self.on_stable_change(event)

            return event

        return None  # Same scene as before - no new event needed
