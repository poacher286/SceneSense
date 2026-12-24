from dataclasses import dataclass

from app.capture.frame import Frame


@dataclass(slots=True)
class FrameCaptured:
    frame: Frame


@dataclass(slots=True)
class SceneDetected:
    """Raw AI prediction. Published on the bus as "SceneDetectedEvent" (D2).

    Bus payload dict: {"scene", "confidence", "scores", "timestamp"}.
    scores (SS-011): per-label vector {label: prob}; scene/confidence stay as
    the top-label backward-compat fields. With sink labels present (D-010/#79)
    the vector no longer sums to 1 — sinks compete in the softmax but are
    dropped without renormalization (it sums to 1 minus the sink mass); with
    an empty sink_labels the sum-to-1 invariant holds as before.
    """

    scene: str
    confidence: float
    scores: dict | None = None


@dataclass(slots=True)
class SceneChanged:
    """Published on the bus as "SceneChangedEvent" (SS-007 FR3; D2 convention).

    Bus payload dict adds: {"previous_scene", "current_scene", "timestamp"}.
    """

    previous_scene: str | None
    current_scene: str


@dataclass(slots=True)
class ScentTriggered:
    """Published on the bus as "ScentTriggered" (no "Event" suffix — the
    decision engine publishes it and SerialController subscribes by name;
    SS-007 D2).

    Bus payload dict: {"scene", "scent", "intensity", "duration", "timestamp"},
    plus an optional "presence" key (float 0..1 — presence scale at fire time,
    SS-012). intensity/duration defaults match the SS-007 D6 config defaults.
    """

    scene: str
    intensity: float = 0.40
    duration: float = 2.5
