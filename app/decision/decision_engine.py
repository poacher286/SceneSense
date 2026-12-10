"""Decision engine: stable scenes in, scent requests out (SS-007).

Consumes "StableSceneDetectedEvent" dicts; applies the rule pipeline
(validate -> duplicate -> transition -> map -> cooldown -> publish, spec D3);
publishes "SceneChangedEvent" and "ScentTriggered" (D2). Bus-only: never
touches devices (out of scope). No internal try/except — EventBus isolates
subscriber exceptions (D7).
"""

import logging
import time
from datetime import datetime, timezone

DEFAULT_CONFIG = {
    "cooldown_seconds": 15,
    "ignore_duplicates": True,
    "default_intensity": 0.40,
    "default_duration": 2.5,
    "scene_mappings": {},
}


class DecisionEngine:
    """Rule layer between the stabilizer and scent outputs (SS-007 D1)."""

    def __init__(self, event_bus, config: dict | None = None, logger=None,
                 now_fn=time.monotonic):
        # Cycle A: config merge only; mapping validation + empty-mapping warning
        # arrive in Cycle B (Step 8) when their tests demand them.
        self.config = {**DEFAULT_CONFIG, **(config or {})}
        self.event_bus = event_bus
        self.logger = (
            logger if logger is not None
            else logging.getLogger("app.decision.decision_engine")
        )
        self.now_fn = now_fn
        self._current_scene: str | None = None
        self._last_scent_emit: dict[str, float] = {}

    def on_stable_scene(self, data: dict) -> None:
        scene = data.get("scene") if isinstance(data, dict) else None
        if not isinstance(scene, str) or not scene:
            self.logger.warning(f"Ignoring stable scene with invalid payload: {data!r}")
            return                                              # rule 1a (Review Focus #1)
        if not self._is_known(scene):
            self.logger.warning(f"Ignoring unknown scene (no mapping): {scene}")
            return                                              # rule 1b
        if self._is_duplicate(scene):
            if self.config["ignore_duplicates"]:
                self.logger.debug(f"Duplicate scene suppressed: {scene}")
                return                                          # rule 2
            # flag off: re-evaluate, NOT a transition (D3) — falls through
        resolved = self._resolve_scent(scene)                    # rule 4
        if scene != self._current_scene:                         # rule 3: accepted transition
            previous = self._current_scene
            self._current_scene = scene
            self.event_bus.publish("SceneChangedEvent", {
                "previous_scene": previous,
                "current_scene": scene,
                "timestamp": datetime.now(timezone.utc),
            })
            self.logger.info(f"Scene changed: {previous} -> {scene}")
        scent = resolved["scent"]
        self._last_scent_emit[scent] = self.now_fn()             # emission anchor (D4)
        self.event_bus.publish("ScentTriggered", {
            "scene": scene,
            "scent": scent,
            "intensity": resolved["intensity"],
            "duration": resolved["duration"],
            "timestamp": datetime.now(timezone.utc),
        })
        self.logger.info(
            f"Scent triggered: {scent} for {scene} "
            f"(intensity={resolved['intensity']}, duration={resolved['duration']}s)"
        )

    def _is_known(self, scene: str) -> bool:
        return scene in self.config["scene_mappings"]

    def _is_duplicate(self, scene: str) -> bool:
        return scene == self._current_scene

    def _resolve_scent(self, scene: str) -> dict:
        entry = self.config["scene_mappings"][scene]
        return {"scent": entry["scent"], "intensity": entry["intensity"],
                "duration": entry["duration"]}