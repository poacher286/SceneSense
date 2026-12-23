from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass(slots=True, frozen=True)
class StableScene:
    """Stabilized scene ready for decision engine.

    Aggregated from PredictionBuffer majority voting.
    """

    scene: str
    confidence: float
    votes: int  # Number of predictions supporting this scene
    timestamp: datetime = field(default_factory=lambda: datetime.now(tz=UTC))


@dataclass(slots=True, frozen=True)
class StableSceneDetectedEvent:
    """Published when the ACTIVE SCENE SET changes (SS-011).

    Emission rule: set-change only — a primary-only (rank) flip publishes
    nothing (design: Stabilization), EXCEPT a bounded dominance drift
    (SS-012): with the set unchanged, a non-anchor label reaching
    `avg[anchor] + dominance_margin` re-publishes with `dominance_shift=True`.
    `scene`/`confidence` mirror `primary` for backward compatibility.
    """

    primary: str | None
    entered: tuple[str, ...]
    exited: tuple[str, ...]
    scores: dict[str, float]
    timestamp: datetime = field(default_factory=lambda: datetime.now(tz=UTC))
    dominance_shift: bool = False  # True only for dominance-drift events (SS-012)

    @property
    def scene(self) -> str | None:
        return self.primary

    @property
    def confidence(self) -> float | None:
        return self.scores.get(self.primary) if self.primary else None
