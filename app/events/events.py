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
    """Reserved for the decision engine (Phase 2); not yet published."""

    previous_scene: str | None
    current_scene: str


@dataclass(slots=True)
class ScentTriggered:
    """Subscribed on the bus by name: "ScentTriggered" (bootstrap.py:118)."""

    scene: str