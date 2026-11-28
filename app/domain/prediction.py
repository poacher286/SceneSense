from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass(slots=True, frozen=True)
class ScenePrediction:
    """AI-generated scene prediction with confidence.

    Reused from AI Engine pattern for prediction buffering.
    """

    scene: str                     # e.g., "Forest", "Rain"
    confidence: float              # 0.0 to 1.0
    timestamp: datetime = field(default_factory=lambda: datetime.now(tz=UTC))
