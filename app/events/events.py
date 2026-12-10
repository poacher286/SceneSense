from dataclasses import dataclass

from app.capture.frame import Frame


@dataclass(slots=True)
class FrameCaptured:
    frame: Frame


@dataclass(slots=True)
class SceneDetected:
    """Raw AI prediction. Published on the bus as "SceneDetectedEvent" (D2)."""

    scene: str
    confidence: float


@dataclass(slots=True)
class SceneChanged:
    """Published on the bus as "SceneChangedEvent" (SS-007 FR3; D2 convention).

    Bus payload dict adds: {"previous_scene", "current_scene", "timestamp"}.
    """

    previous_scene: str | None
    current_scene: str


@dataclass(slots=True)
class ScentTriggered:
    """Published on the bus as "ScentTriggered" (no "Event" suffix — pinned by
    bootstrap.py:136 and SS-007 D2).

    Bus payload dict: {"scene", "scent", "intensity", "duration", "timestamp"}.
    intensity/duration defaults match the SS-007 D6 config defaults.
    """

    scene: str
    intensity: float = 0.40
    duration: float = 2.5