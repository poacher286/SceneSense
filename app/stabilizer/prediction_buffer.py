"""Rolling buffer for AI predictions with majority voting."""

from collections import deque
from typing import Dict, Optional, Tuple, List
from datetime import UTC, datetime
import logging


logger = logging.getLogger("app.stabilizer.prediction_buffer")


class PredictionBuffer:
    """Stores last N predictions for majority voting.

    Uses FIFO eviction when buffer is full. Stores both scene name and
    confidence for averaging during vote calculation.

    Attributes:
        max_size: Maximum number of predictions to retain (default: 5)
    """

    def __init__(self, max_size: int = 5):
        self.max_size = max_size
        self._buffer: deque[Tuple[str, float]] = deque()

    def add(self, scene: str, confidence: float) -> None:
        """Add prediction to buffer, evict oldest if full.

        Args:
            scene: Scene name (e.g., "Forest")
            confidence: AI model confidence for this scene

        Raises:
            ValueError: If scene or confidence is invalid
        """
        # Defensive check
        if not isinstance(scene, str) or not scene.strip():
            logger.error("Invalid scene value: %r", scene)
            return
        if not (0.0 <= confidence <= 1.0):
            logger.warning("Clamping confidence %.2f to [0,1]", confidence)
            confidence = max(0.0, min(1.0, confidence))

        self._buffer.append((scene, confidence))

        # FIFO eviction if over capacity
        if len(self._buffer) > self.max_size:
            self._buffer.popleft()

    def get_votes(self) -> Dict[str, int]:
        """Return count of each scene in buffer.

        Returns:
            dict mapping scene → vote count, or empty dict if buffer empty

        Example:
            {"Forest": 3, "Ocean": 2}
        """
        votes: Dict[str, int] = {}
        for scene, _ in self._buffer:
            votes[scene] = votes.get(scene, 0) + 1
        return votes

    def get_dominant_scene(self) -> Optional[Tuple[str, float]]:
        """Find scene with highest votes and average confidence.

        Returns:
            (scene_name, avg_confidence) or None if no clear winner
                (e.g., all votes tied or buffer empty)
        """
        votes = self.get_votes()

        if not votes:
            return None

        # Pick highest vote count, break ties alphabetically for determinism
        dominant_scene = max(votes.keys(), key=lambda s: (votes[s], s))
        scene_confidences = [c for s, c in self._buffer if s == dominant_scene]
        avg_confidence = sum(scene_confidences) / len(scene_confidences)

        return (dominant_scene, avg_confidence)

    @property
    def is_buffer_full(self) -> bool:
        """Check if buffer has reached configured size."""
        return len(self._buffer) >= self.max_size

    def reset(self) -> None:
        """Clear buffer (used on startup or error recovery)."""
        self._buffer.clear()
