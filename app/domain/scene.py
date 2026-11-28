from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass(slots=True, frozen=True)
class StableScene:
    """Stabilized scene ready for decision engine.

    Aggregated from PredictionBuffer majority voting.
    """

    scene: str
    confidence: float
    votes: int                     # Number of predictions supporting this scene
    timestamp: datetime = field(default_factory=lambda: datetime.now(tz=UTC))


@dataclass(slots=True, frozen=True)
class StableSceneDetectedEvent:
    """Published when a stable scene is detected.

    Event flow: AI → Stabilizer.process() → StableSceneDetectedEvent → Decision Engine
    """

    scene: str
    confidence: float
    votes: int                     # Votes for this scene in buffer
    timestamp: datetime = field(default_factory=lambda: datetime.now(tz=UTC))
