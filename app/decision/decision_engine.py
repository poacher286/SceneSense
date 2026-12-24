"""Decision engine: stable scene-set changes in, scent requests out (SS-007/SS-011).

Consumes "StableSceneDetectedEvent" dicts {primary, entered[], exited[], scores}:
applies the rule pipeline (validate -> duplicate -> transition -> map -> cooldown
-> publish, spec D3) to the primary; each entered secondary fires its own scent
(SS-011 Goal 4, score-descending, shared per-scent cooldown); exited scenes take
no action; an empty set clears the current scene without a SceneChanged (Ruling 2).
Scent intensity is presence-modulated (SS-012): base * (floor + (1 - floor) *
presence-scale), the scale ramping linearly from the event's enter_threshold.
Cooldown-suppressed fires are pended and re-fired through a direct scent channel
once the cooldown lifts (SS-012).
Publishes "SceneChangedEvent" and "ScentTriggered" (D2). Bus-only: never touches
devices (out of scope). No internal try/except — EventBus isolates subscriber
exceptions (D7).
"""

import logging
import time
from datetime import UTC, datetime

DEFAULT_CONFIG = {
    "cooldown_seconds": 15,
    "ignore_duplicates": True,
    "default_intensity": 0.40,
    "default_duration": 2.5,
    # Presence-modulation defaults (SS-012; mirror the loader DEFAULT_CONFIG so
    # partially-configured engines still have both keys).
    "intensity_floor": 0.6,
    "intensity_saturation": 0.75,
    "scene_mappings": {},
}

# Mirrors the shipped stabilizer.scene_enter_threshold; the event payload's
# enter_threshold value wins when present (SS-012 single source of truth).
_DEFAULT_RAMP_START = 0.35

# Bounded pending list (SS-012 spec: cap ~8, oldest dropped on overflow).
PENDING_MAX = 8


class DecisionEngine:
    """Rule layer between the stabilizer and scent outputs (SS-007 D1)."""

    def __init__(
        self, event_bus, config: dict | None = None, logger=None, now_fn=time.monotonic
    ):
        self.config = {**DEFAULT_CONFIG, **(config or {})}
        self.event_bus = event_bus
        self.logger = (
            logger
            if logger is not None
            else logging.getLogger("app.decision.decision_engine")
        )
        self.now_fn = now_fn
        self._current_scene: str | None = None
        self._last_scent_emit: dict[str, float] = {}
        self._pending: list[dict] = []  # deferred re-fires (SS-012)
        self._active_scenes: set[str] = set()  # replica of the active scene set
        self._mappings = self._validate_mappings(self.config["scene_mappings"])

    def on_stable_scene(self, data: dict) -> None:
        if not isinstance(data, dict) or "primary" not in data:
            self.logger.warning(f"Ignoring stable scene with invalid payload: {data!r}")
            return  # rule 1a (Review Focus #1)
        primary = data["primary"]
        entered = data.get("entered") or []
        scores = data.get("scores") or {}
        if not isinstance(entered, list) or not isinstance(scores, dict):
            self.logger.warning(f"Ignoring stable scene with invalid payload: {data!r}")
            return
        ramp_start = self._ramp_start(data)
        # Active-set replica + pending expiry (SS-012): entries for scenes that
        # are no longer active are dropped on every event.
        exited = data.get("exited")
        self._active_scenes = (
            self._active_scenes - set(exited if isinstance(exited, list) else [])
        ) | set(entered)
        self._pending = [p for p in self._pending if p["scene"] in self._active_scenes]
        if primary is None:
            # SS-011 settled decision: an empty active set clears the current scene
            # (menu/loading return = fresh transition). Ruling 2: no SceneChanged.
            # Cooldown anchors deliberately survive the clear: Goal 4 bounds fires
            # "subject to the existing per-scent cooldown" — a HUD-heavy dip must
            # not re-fire scent (pinned by the within-cooldown re-entry test).
            self._pending.clear()
            self._active_scenes.clear()
            if self._current_scene is not None:
                self.logger.info(
                    f"Scene cleared: empty active set (was {self._current_scene})"
                )
                self._current_scene = None
            return
        if not isinstance(primary, str) or not primary:
            self.logger.warning(f"Ignoring stable scene with invalid payload: {data!r}")
            return
        # --- primary path: SS-007 rules, unchanged semantics ---
        fires = True
        if not self._is_known(primary):
            self.logger.warning(f"Ignoring unknown scene (no mapping): {primary}")
            fires = False
        if fires and self._is_duplicate(primary) and self.config["ignore_duplicates"]:
            self.logger.debug(f"Duplicate scene suppressed: {primary}")
            fires = False
        if fires:
            resolved = self._resolve_scent(primary)  # rule 4
            if primary != self._current_scene:  # rule 3
                previous = self._current_scene
                self._current_scene = primary
                self.event_bus.publish(
                    "SceneChangedEvent",
                    {
                        "previous_scene": previous,
                        "current_scene": primary,
                        "timestamp": datetime.now(UTC),
                    },
                )
                self.logger.info(f"Scene changed: {previous} -> {primary}")
            scent = resolved["scent"]
            now = self.now_fn()
            if self._cooldown_active(scent, now):
                self.logger.debug(f"Scent suppressed by cooldown: {scent}")
                self._add_pending(primary, scent)  # SS-012: defer, don't drop
            else:
                self._consume_pending(primary)  # any success consumes the entry
                self._last_scent_emit[scent] = now  # emission anchor (D4)
                scale = self._presence_scale(primary, scores, ramp_start)
                intensity = self._effective_intensity(resolved["intensity"], scale)
                self.event_bus.publish(
                    "ScentTriggered",
                    {
                        "scene": primary,
                        "scent": scent,
                        "intensity": intensity,
                        "presence": scale,
                        "duration": resolved["duration"],
                        "timestamp": datetime.now(UTC),
                    },
                )
                self.logger.info(
                    f"Scent triggered: {scent} for {primary} "
                    f"(intensity={intensity}, duration={resolved['duration']}s)"
                )
        # --- entered secondaries: SS-011 Goal 4 (user-confirmed). Primary first is
        # owned by the path above (Ruling 2b); secondaries by priority desc, then
        # score desc, then name asc (SS-012). Cooldown suppression skips ONLY
        # this scene's scent.
        secondaries = sorted(
            (s for s in entered if s != primary),
            key=lambda s: (-self._priority(s), -scores.get(s, 0.0), s),
        )
        for scene in secondaries:
            if not self._is_known(scene):
                self.logger.warning(f"Ignoring unknown scene (no mapping): {scene}")
                continue
            resolved = self._resolve_scent(scene)
            scent = resolved["scent"]
            now = self.now_fn()
            if self._cooldown_active(scent, now):
                self.logger.debug(f"Scent suppressed by cooldown: {scent}")
                self._add_pending(scene, scent)  # SS-012: defer, don't drop
                continue
            self._consume_pending(scene)  # any success consumes the entry
            self._last_scent_emit[scent] = now
            scale = self._presence_scale(scene, scores, ramp_start)
            intensity = self._effective_intensity(resolved["intensity"], scale)
            self.event_bus.publish(
                "ScentTriggered",
                {
                    "scene": scene,
                    "scent": scent,
                    "intensity": intensity,
                    "presence": scale,
                    "duration": resolved["duration"],
                    "timestamp": datetime.now(UTC),
                },
            )
            self.logger.info(
                f"Scent triggered: {scent} for {scene} (entered) "
                f"(intensity={intensity}, duration={resolved['duration']}s)"
            )
        # SS-012: deferred re-fires get their tick on every non-clear event.
        self._reevaluate_pending(data)

    def _is_known(self, scene: str) -> bool:
        return scene in self._mappings

    def _is_duplicate(self, scene: str) -> bool:
        return scene == self._current_scene

    def _resolve_scent(self, scene: str) -> dict:
        # Present-but-None values are treated as absent (SS-008 D7): validation
        # already uses that semantics; `or default` would swallow a valid 0.0.
        entry = self._mappings[scene]
        intensity = entry.get("intensity")
        duration = entry.get("duration")
        return {
            "scent": entry["scent"],
            "intensity": self.config["default_intensity"]
            if intensity is None
            else intensity,
            "duration": self.config["default_duration"]
            if duration is None
            else duration,
        }

    def _priority(self, scene: str) -> int:
        """Mapping priority (higher fires first); absent or invalid -> 0 (SS-012)."""
        entry = self._mappings.get(scene) or {}
        p = entry.get("priority")
        return p if isinstance(p, int) and not isinstance(p, bool) else 0

    def _presence_scale(self, scene: str, scores: dict, ramp_start: float) -> float:
        """Presence scale 0..1 for a fired scene (SS-012): linear ramp from the
        enter threshold (ramp_start) to intensity_saturation, clamped."""
        saturation = float(self.config["intensity_saturation"])
        avg = float(scores.get(scene, 0.0))
        denom = saturation - ramp_start
        if denom <= 0:
            return 1.0 if avg >= ramp_start else 0.0  # degenerate config guard
        return max(0.0, min(1.0, (avg - ramp_start) / denom))

    def _effective_intensity(self, base: float, scale: float) -> float:
        """Mapping base scaled by presence: base * (floor + (1 - floor) * scale)."""
        floor = float(self.config["intensity_floor"])
        return base * (floor + (1.0 - floor) * scale)

    def _cooldown_active(self, scent: str, now: float) -> bool:
        last = self._last_scent_emit.get(scent)
        return last is not None and now - last < self.config["cooldown_seconds"]

    @staticmethod
    def _ramp_start(data: dict) -> float:
        """Enter threshold carried by the payload; 0.35 fallback for legacy/manual
        payloads (SS-012 single source of truth, module fallback)."""
        ramp = data.get("enter_threshold")
        if not isinstance(ramp, (int, float)) or isinstance(ramp, bool):
            return _DEFAULT_RAMP_START
        return float(ramp)

    def _add_pending(self, scene: str, scent: str) -> None:
        """Defer a cooldown-suppressed fire (SS-012): one entry per scene
        (re-suppression updates in place); overflow drops the oldest."""
        for p in self._pending:
            if p["scene"] == scene:
                p["scent"] = scent
                return
        if len(self._pending) >= PENDING_MAX:
            self._pending.pop(0)
        self._pending.append({"scene": scene, "scent": scent})

    def _consume_pending(self, scene: str) -> None:
        """Drop a scene's pending entry after any successful fire (SS-012)."""
        self._pending = [p for p in self._pending if p["scene"] != scene]

    def _reevaluate_pending(self, data: dict) -> None:
        """Direct re-fire channel (SS-012): pending entries whose scene is still
        active fire as soon as their scent's cooldown lifts — no SceneChanged,
        no dedup gate. Priority desc, insertion order within ties."""
        if not self._pending:
            return
        scores = data.get("scores") or {}
        ramp_start = self._ramp_start(data)
        now = self.now_fn()
        eligible = [p for p in self._pending if p["scene"] in self._active_scenes]
        eligible.sort(key=lambda p: -self._priority(p["scene"]))  # stable sort
        for p in eligible:
            scene = p["scene"]
            resolved = self._resolve_scent(scene)  # re-resolve: freshness wins
            scent = resolved["scent"]
            if self._cooldown_active(scent, now):
                continue  # stays pending; a later event re-evaluates
            self._last_scent_emit[scent] = now
            scale = self._presence_scale(scene, scores, ramp_start)
            intensity = self._effective_intensity(resolved["intensity"], scale)
            self.event_bus.publish(
                "ScentTriggered",
                {
                    "scene": scene,
                    "scent": scent,
                    "intensity": intensity,
                    "presence": scale,
                    "duration": resolved["duration"],
                    "timestamp": datetime.now(UTC),
                },
            )
            self.logger.info(
                f"Scent re-fired (deferred): {scent} for {scene} "
                f"(intensity={intensity}, duration={resolved['duration']}s)"
            )
            self._consume_pending(scene)

    def _validate_mappings(self, raw) -> dict:
        """Keep only valid entries: dict, non-empty str scent, intensity a number
        in 0.0..1.0 when present, duration > 0 when present, priority an int when
        present. Invalid -> warning, skipped."""
        if not isinstance(raw, dict) or not raw:
            self.logger.warning(
                "No scene mappings configured; all scenes will be ignored."
            )
            return {}
        valid = {}
        for scene, entry in raw.items():
            reason = self._entry_problem(entry)
            if reason is None:
                valid[scene] = entry
            else:
                self.logger.warning(f"Ignoring scene mapping '{scene}': {reason}")
        return valid

    @staticmethod
    def _entry_problem(entry) -> str | None:
        if not isinstance(entry, dict):
            return f"expected a mapping dict, got {type(entry).__name__}"
        if not isinstance(entry.get("scent"), str) or not entry["scent"]:
            return "scent must be a non-empty string"
        intensity = entry.get("intensity")
        if intensity is not None and (
            not isinstance(intensity, (int, float)) or not 0.0 <= intensity <= 1.0
        ):
            return f"intensity must be a number in 0.0..1.0, got {intensity!r}"
        duration = entry.get("duration")
        if duration is not None and (
            not isinstance(duration, (int, float)) or not duration > 0
        ):
            return f"duration must be > 0, got {duration!r}"
        priority = entry.get("priority")
        if priority is not None and (
            not isinstance(priority, int) or isinstance(priority, bool)
        ):
            return f"priority must be an integer, got {priority!r}"
        return None
