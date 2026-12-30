from dataclasses import dataclass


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
    decision engine publishes it; since SEM Phase A (#135) the Scent
    Experience Manager subscribes by name and the SerialController consumes
    the ScentAction it derives; SS-007 D2).

    Bus payload dict: {"scene", "scent", "intensity", "duration", "timestamp"},
    plus an optional "presence" key (float 0..1 — presence scale at fire time,
    SS-012). intensity/duration defaults match the SS-007 D6 config defaults.
    """

    scene: str
    intensity: float = 0.40
    duration: float = 2.5


@dataclass(slots=True)
class ScentAction:
    """Published on the bus as "ScentAction" (SEM Phase A, #135; D2 convention
    — no "Event" suffix). The SEM is the only publisher path to device scent
    output; the SerialController subscribes by name.

    Bus payload dicts (plain-dict bus convention):
    release: {"action": "release", "action_id": "sem-3", "scene", "scent",
    "intensity", "duration", "reason", "timestamp"}
    stop: {"action": "stop", "action_id": ..., "reason", "timestamp"}
    status_request: {"action": "status_request", "action_id": ...,
    "reason", "timestamp"}
    reason vocabulary (plan §3 — stops reuse it): confirmed_scene_entry |
    adaptive_refresh | transition_target | reconnect_safe_state (status
    queries), plus the dev addition safety_stop (exit/fault stops), which the
    pinned reasons do not describe. action_id is a host-side correlation id
    ("sem-N" counter), distinct from wire "cmd-N" message ids.
    scene/scent/intensity/duration ride on release actions only.
    """

    action: str
    action_id: str
    scene: str | None = None
    scent: str | None = None
    intensity: float | None = None
    duration: float | None = None
    reason: str = ""


@dataclass(slots=True)
class DeviceActionOutcome:
    """Published on the bus as "DeviceActionOutcome" (SEM Phase A, #135).

    Bus payload dict: {"action_id", "action", "outcome", "error",
    "timestamp"}; outcome is "acked" or "failed", error is None or a NACK
    code / "timeout" / "link_lost" / a controller-drop reason. Published
    exactly once per resolved action (single resolve point in the port-thread
    send paths); "missing ack = unsuccessful" (outcome "failed").
    """

    action_id: str
    action: str
    outcome: str
    error: str | None = None


@dataclass(slots=True)
class DeviceStateChanged:
    """Published on the bus as "DeviceStateChanged" (SEM Phase A, #135).

    Bus payload dict: {"connected": bool, "timestamp"}. Published only on
    actual episode transitions: connected=false on TERMINAL link loss
    (heartbeat timeout, send give-up paths, loop exception net — never inside
    the mid-command reconnect); connected=true only on handshake success
    after a terminal loss. Not published on teardown.
    """

    connected: bool
