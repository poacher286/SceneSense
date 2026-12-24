"""State machine for scene stabilization."""

import logging
from collections import deque
from datetime import UTC, datetime
from typing import Any

from app.events.event_bus import EventBus

from ..domain.scene import StableSceneDetectedEvent


class SceneStabilizer:
    """Active-scene-set tracker with enter/exit hysteresis (SS-011).

    A rolling window of per-label score vectors (deque, maxlen=window_len).
    A label enters when its score clears scene_enter_threshold in ALL window
    frames and exits when it drops below scene_exit_threshold in ALL frames
    (Ruling 1: unanimous — majority-of-3 oscillates on confident alternating
    noise and enters on 2-frame flashes, violating the shipped SS-010
    contract / SC4). An event is published when the active set changes; rank
    flips inside the set publish nothing WITHIN the dominance_margin (δ) band
    — a flip whose window-top label crosses the band beyond the anchor
    publishes a bounded drift event instead (SS-012).
    """

    def __init__(
        self,
        event_bus: EventBus,
        config: dict[str, Any],
        on_stable_change=None,
        logger=None,
    ):
        """Initialize stabilizer.

        Args:
            event_bus: Existing EventBus instance for publishing events
            config: Stabilizer configuration (buffer_size, scene_enter_threshold,
                scene_exit_threshold, dominance_margin)
            on_stable_change: Callback invoked when a set-change event is published
            logger: Optional logger instance; defaults to module logger
        """
        self.event_bus = event_bus
        self.logger = (
            logger
            if logger is not None
            else logging.getLogger("app.stabilizer.scene_stabilizer")
        )
        self.window_len = max(2, int(config.get("buffer_size", 3)))
        self.enter_threshold = float(config.get("scene_enter_threshold", 0.35))
        self.exit_threshold = float(config.get("scene_exit_threshold", 0.20))
        self.dominance_margin = float(config.get("dominance_margin", 0.10))

        # Internal state: ONE vector window (deque of score dicts), not five
        # per-label deques — 3 frames x 5 labels is trivial work per tick.
        self._window: deque[dict[str, float]] = deque(maxlen=self.window_len)
        self._active: set[str] = set()
        self._anchor: str | None = None  # drift anchor: last published primary
        # no _previous_scene / _initialized: emission is set-change-driven now

        # Wire callback
        self.on_stable_change = on_stable_change or (lambda e: None)

        self.logger.info(
            "SceneStabilizer initialized: window=%d, enter>=%.2f, exit<%.2f",
            self.window_len,
            self.enter_threshold,
            self.exit_threshold,
        )

    def process(
        self, scores: dict[str, float] | None
    ) -> StableSceneDetectedEvent | None:
        """Feed one frame's per-label score vector (SS-011).

        Args:
            scores: {label: probability} from AIEngine.predict_scene. None,
                non-dict and empty feeds are skipped — they never advance the
                window. Values are not type-checked here: garbage values
                surface as TypeErrors downstream (the AI contract is floats).

        Returns:
            StableSceneDetectedEvent when the active set changes, or on a
            dominance-drift crossing (SS-012); None otherwise.
        """
        if not isinstance(scores, dict) or not scores:
            self.logger.warning("Skipping invalid scores: %r", scores)  # feeds nothing
            return None

        self._window.append(scores)
        if len(self._window) < self.window_len:
            return None  # warmup: window filling

        union = {l for frame in self._window for l in frame}
        entered, exited = set(), set()
        # Ruling 7: an absent label scores 0.0 — iterate the union PLUS the
        # active set, or an active label that stopped appearing in the feed
        # never exits (and the set-change path below indexes avg for it).
        for label in union | self._active:
            frames = [f.get(label, 0.0) for f in self._window]
            if label in self._active:
                if all(s < self.exit_threshold for s in frames):
                    exited.add(label)
            elif all(s >= self.enter_threshold for s in frames):
                entered.add(label)

        if entered or exited:
            self._active = (self._active - exited) | entered
            avg = {
                l: sum(f.get(l, 0.0) for f in self._window) / len(self._window)
                for l in union
            }
            primary = (
                max(self._active, key=lambda l: (avg.get(l, 0.0), l))
                if self._active
                else None
            )
            event = StableSceneDetectedEvent(
                primary=primary,
                entered=tuple(sorted(entered)),
                exited=tuple(sorted(exited)),
                scores=avg,
                timestamp=datetime.now(UTC),
            )
            self._anchor = primary  # SS-012: drift anchor re-sets on every change

            self.logger.info(
                "Stable scene set: primary=%s entered=%s exited=%s",
                primary,
                sorted(entered),
                sorted(exited),
            )

            payload = self._payload(event)
            self.event_bus.publish("StableSceneDetectedEvent", payload)
            self.on_stable_change(event)
            return event

        # Set unchanged: dominance-drift check (SS-012). Mutually exclusive with
        # the set-change path above — a window update never publishes both.
        if self._active and self._anchor is not None and self._anchor in self._active:
            avg = {
                l: sum(f.get(l, 0.0) for f in self._window) / len(self._window)
                for l in union
            }
            top = max(self._active, key=lambda l: (avg.get(l, 0.0), l))
            threshold = avg.get(self._anchor, 0.0) + self.dominance_margin
            if top != self._anchor and avg.get(top, 0.0) >= threshold:
                event = StableSceneDetectedEvent(
                    primary=top,
                    entered=(),
                    exited=(),
                    scores=avg,
                    timestamp=datetime.now(UTC),
                    dominance_shift=True,
                )
                self._anchor = top
                self.logger.info(
                    "Dominance drift: new primary=%s (band %.2f)",
                    top,
                    self.dominance_margin,
                )
                payload = self._payload(event)
                self.event_bus.publish("StableSceneDetectedEvent", payload)
                self.on_stable_change(event)
                return event
        return None

    def _payload(self, event: StableSceneDetectedEvent) -> dict:
        """Bus payload dict: SS-011 shape + SS-012 fields. enter_threshold is
        the ramp-start single source of truth for the decision engine (SS-012)."""
        primary = event.primary
        return {
            "primary": primary,
            "entered": list(event.entered),
            "exited": list(event.exited),
            "scores": event.scores,
            "scene": primary,  # read by bootstrap's stable-scene log line (_log_stable_scene)
            "confidence": event.scores.get(primary) if primary else None,
            "timestamp": event.timestamp,
            "dominance_shift": event.dominance_shift,
            "enter_threshold": self.enter_threshold,
        }
