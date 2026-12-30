"""Scent Experience Manager (SEM, issue #135): adaptive scent-release
scheduling between the decision engine and the device controller.

Consumes "ScentTriggered" (decision engine), "StableSceneDetectedEvent"
(stabilizer), "DeviceActionOutcome" and "DeviceStateChanged" (serial
controller); publishes "ScentAction" — the only publisher path to device
scent output. An explicit 8-state machine (spec §6) with an injectable
now_fn (DecisionEngine pattern) and a public tick(): production runs a
daemon "sem-tick" thread, tests drive tick() with a FakeClock. All mutable
state is guarded by one RLock — handlers run on the AI thread, the port
thread and the tick thread. Bus-only: never touches the device directly.

Phase A timing values are development defaults — pending physical
validation (docs/implementation/SCENT_EXPERIENCE_MANAGER.md).
"""

import itertools
import logging
import threading
import time
from datetime import UTC, datetime

from app.device.protocol import FIRMWARE_MAX_DURATION_S

TICK_INTERVAL_S = 1.0

# State machine states (spec §6).
IDLE = "IDLE"
CONFIRMING = "CONFIRMING"
ENTRY_RELEASE = "ENTRY_RELEASE"
SUSTAINING = "SUSTAINING"
REFRESH_RELEASE = "REFRESH_RELEASE"
TRANSITION_PENDING = "TRANSITION_PENDING"
PURGING = "PURGING"
DEVICE_FAULT = "DEVICE_FAULT"

_ALLOWED_TRANSITIONS = {
    IDLE: frozenset({CONFIRMING, DEVICE_FAULT}),
    CONFIRMING: frozenset({ENTRY_RELEASE, IDLE, DEVICE_FAULT}),
    # IDLE reachable from ENTRY_RELEASE/REFRESH_RELEASE: REV-2 (D-018 item 17)
    # gate-off failure soft-resets to IDLE — the old wedge had no way out.
    ENTRY_RELEASE: frozenset({SUSTAINING, IDLE, DEVICE_FAULT}),
    REFRESH_RELEASE: frozenset({SUSTAINING, IDLE, DEVICE_FAULT}),
    SUSTAINING: frozenset({REFRESH_RELEASE, TRANSITION_PENDING, IDLE, DEVICE_FAULT}),
    TRANSITION_PENDING: frozenset({PURGING, SUSTAINING, IDLE, DEVICE_FAULT}),
    PURGING: frozenset({ENTRY_RELEASE, SUSTAINING, IDLE, DEVICE_FAULT}),
    DEVICE_FAULT: frozenset({IDLE}),
}

# ScentAction.reason vocabulary (bus contract, plan §3 — pinned: stops reuse
# the same vocabulary; the transition stop carries "transition_target").
# safety_stop covers the exit-debounce and fault best-effort stops, which the
# pinned reasons do not describe (dev addition, D-018).
REASON_ENTRY = "confirmed_scene_entry"
REASON_REFRESH = "adaptive_refresh"
REASON_TRANSITION = "transition_target"
REASON_SAFETY = "safety_stop"
REASON_RECONNECT = "reconnect_safe_state"

# Exposure-ledger cap: a release whose ack is lost forever would otherwise
# pin its entry; the oldest is dropped on overflow (documented limitation —
# a late ack for a dropped entry does not count toward exposure).
_OUTSTANDING_MAX = 64

# Mirrors the loader's scent_experience section so a partially configured
# SEM still runs (the DecisionEngine DEFAULT_CONFIG pattern). The loader is
# the single source of truth for shipped defaults; all values here are
# development-only, pending physical validation.
DEFAULT_CONFIG = {
    "enabled": True,
    "scene": {
        "entry_confirmation_seconds": 2.5,
        "exit_confirmation_seconds": 3.0,
        "minimum_confidence": 0.70,
    },
    "entry": {"enabled": True},
    "adaptive_refresh": {
        "enabled": True,
        "interval_seconds": 300,
        "duration_seconds": 1.0,
        "max_consecutive_refreshes": 3,
        "require_scene_stability": True,
    },
    "transition": {
        "strategy": "purge",
        "purge_duration_seconds": 8,
        "minimum_transition_interval_seconds": 10,
        "cancel_pending_transition_on_target_change": True,
    },
    "safety": {
        "disable_on_unknown_scene": True,
        "disable_on_pause": True,
        "disable_on_loading": True,
        "disable_on_device_error": True,
        "enforce_global_exposure_limits": True,
        "session_exposure_budget_seconds": 120.0,
        "action_timeout_seconds": 15.0,
        "excluded_scenes": [],
    },
}


def _merge_config(defaults: dict, overrides: dict) -> dict:
    """Deep-merge one nesting level: a partial override dict must not drop
    sibling keys (QA drives tick() with small config dicts)."""
    merged = dict(defaults)
    for key, value in (overrides or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge_config(defaults[key], value)
        else:
            merged[key] = value
    return merged


class ScentExperienceManager:
    def __init__(
        self, event_bus, config: dict | None = None, logger=None, now_fn=time.monotonic
    ):
        self.event_bus = event_bus
        self.logger = (
            logger
            if logger is not None
            else logging.getLogger("app.sem.scent_experience_manager")
        )
        self.now_fn = now_fn
        self.config = _merge_config(DEFAULT_CONFIG, config)
        self._enabled = bool(self.config["enabled"])
        self._lock = threading.RLock()
        self._state = IDLE
        self._running = False
        self._torn_down = False
        self._stop_event = None
        self._thread = None
        self._sub_ids = []
        # Scene tracking (mirrors the decision engine's replica rules; DEV-3:
        # validity = active-set membership, never mapping knowledge).
        self._active_set: set[str] = set()
        self._primary: str | None = None
        self._confidence: float | None = None
        self._scene_change_seq = 0
        # The sustained experience.
        self._active_scene: str | None = None
        self._active_scent: str | None = None
        self._active_intensity: float | None = None
        self._scene_activated_at: float | None = None
        # Refresh scheduling.
        self._last_release_at: float | None = None
        self._refresh_seq: int | None = None
        self._consecutive_refreshes = 0
        # Safety accounting.
        self._exposure = 0.0
        self._outstanding_releases: dict[str, float] = {}
        # Scheduling state.
        self._pending_target: dict | None = None
        self._pending: dict | None = None  # single-pending-action rule (C4)
        self._purge_deadline: float | None = None
        self._exit_deadline: float | None = None
        self._last_transition_start: float | None = None
        self._device_healthy = True  # QA-2: assumed healthy at construction
        self._safe_state_next: float | None = None
        self._action_counter = itertools.count(1)
        # Subscribe unconditionally: enabled=false makes SEM inert (handlers
        # no-op) so a disabled SEM never spams "No subscribers" (DEV-7/QA-7).
        for name, handler in (
            ("ScentTriggered", self.on_scent_triggered),
            ("StableSceneDetectedEvent", self.on_stable_scene),
            ("DeviceActionOutcome", self.on_device_action_outcome),
            ("DeviceStateChanged", self.on_device_state_changed),
        ):
            self._sub_ids.append((name, self.event_bus.subscribe(name, handler)))

    # -- public interface ------------------------------------------------------

    def start(self) -> None:
        """Daemon tick thread "sem-tick" at TICK_INTERVAL_S; no-op when
        disabled (DEV-7) or already running."""
        if not self._enabled or self._running or self._torn_down:
            return
        self._stop_event = threading.Event()
        self._thread = threading.Thread(
            target=self._tick_loop, name="sem-tick", daemon=True
        )
        self._running = True
        self._thread.start()

    def stop(self) -> None:
        """Idempotent: stops the tick thread, unsubscribes via the ids
        returned by subscribe, and sets the running guard so port-thread
        events landing after teardown are dropped (DEV-8)."""
        if self._stop_event is not None:
            self._stop_event.set()
        self._running = False
        self._torn_down = True
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        for name, subscriber_id in self._sub_ids:
            self.event_bus.unsubscribe(name, subscriber_id)
        self._sub_ids.clear()

    def tick(self) -> None:
        """Public: deadline evaluation. Production runs it on the sem-tick
        thread; tests drive it directly with a FakeClock (C5)."""
        if not self._enabled or self._torn_down:
            return
        with self._lock:
            self._tick(self.now_fn())

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    # -- bus handlers (AI thread / port thread; must stay quick) ---------------

    def on_scent_triggered(self, data) -> None:
        """Bus subscriber (runs on the AI thread). DEV-6: reads only the
        payload — the engine's nested publish reaches SEM before SEM's own
        StableSceneDetectedEvent handler for the same outer publish, and all
        confirmation logic is deadline-based."""
        if not self._enabled or self._torn_down:
            return
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("scene"), str)
            or not isinstance(data.get("scent"), str)
        ):
            self.logger.warning("ignoring malformed ScentTriggered payload: %r", data)
            return
        with self._lock:
            self._on_scent_triggered(data, self.now_fn())

    def on_stable_scene(self, data) -> None:
        """Bus subscriber: tracks the stable active set, primary and
        confidence sample (QA-3a: the stabilizer publishes only on set-change/
        drift, so the confidence can be arbitrarily old — Phase A limitation)."""
        if not self._enabled or self._torn_down:
            return
        if not isinstance(data, dict) or "primary" not in data:
            self.logger.warning("ignoring stable scene with invalid payload: %r", data)
            return
        with self._lock:
            self._on_stable_scene(data, self.now_fn())

    def on_device_action_outcome(self, data) -> None:
        if not self._enabled or self._torn_down:
            return
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("action_id"), str)
            or data.get("outcome") not in ("acked", "failed")
        ):
            self.logger.warning(
                "ignoring malformed DeviceActionOutcome payload: %r", data
            )
            return
        with self._lock:
            self._resolve_outcome(
                data["action_id"],
                data.get("action"),
                data["outcome"],
                data.get("error"),
                self.now_fn(),
            )

    def on_device_state_changed(self, data) -> None:
        if not self._enabled or self._torn_down:
            return
        if not isinstance(data, dict) or not isinstance(data.get("connected"), bool):
            self.logger.warning(
                "ignoring malformed DeviceStateChanged payload: %r", data
            )
            return
        connected = data["connected"]
        with self._lock:
            now = self.now_fn()
            if connected:
                self._device_healthy = True
                if self._state == DEVICE_FAULT and self._pending is None:
                    # DEV-4: verify the safe state before resuming.
                    self._publish_safe_state_request(now)
            else:
                self._device_healthy = False
                if self._state != DEVICE_FAULT:
                    if self.config["safety"]["disable_on_device_error"]:
                        self._enter_fault("link_lost", now)
                    else:
                        self.logger.warning(
                            "device disconnected while %s; fault gating disabled by config",
                            self._state,
                        )

    # -- trigger handling --------------------------------------------------------

    def _on_scent_triggered(self, data: dict, now: float) -> None:
        scene = data["scene"]
        scent = data["scent"]
        state = self._state
        if state == DEVICE_FAULT:
            # No new releases while faulted; recovery runs through the
            # safe-state verification (DEV-4).
            self.logger.debug("ScentTriggered ignored while DEVICE_FAULT: %s", scent)
            return
        if state == IDLE:
            if not self.config["entry"]["enabled"]:
                # DEV-11: suppresses the IDLE entry burst only — transition
                # commits still release the new scene's scent.
                self.logger.debug(
                    "entry burst suppressed (entry.enabled=false): %s", scent
                )
                return
            self._pending_target = self._target_fields(
                data, now + self.config["scene"]["entry_confirmation_seconds"]
            )
            self._set_state(CONFIRMING)
            return
        if state == CONFIRMING:
            target = self._pending_target
            if target is not None and scent == target["scent"]:
                return  # DEV-5b: same-scent trigger during confirmation — ignored
            # DEV-5b: a different scent replaces the pending target and
            # restarts the confirmation deadline (latest-wins — avoids
            # intermediate-scene bursts).
            self._pending_target = self._target_fields(
                data, now + self.config["scene"]["entry_confirmation_seconds"]
            )
            return
        if state == SUSTAINING:
            if scent == self._active_scent:
                # Absorb: same scent as the active experience (Forest ->
                # Beach) — update the tracked scene, no purge (spec §3.3).
                self._active_scene = scene
                if data.get("intensity") is not None:
                    self._active_intensity = data["intensity"]
                self._scene_activated_at = now
                return
            min_interval = self.config["transition"][
                "minimum_transition_interval_seconds"
            ]
            if (
                self._last_transition_start is not None
                and now - self._last_transition_start < min_interval
            ):
                # SEM-007/QA-8: rejected attempts never move the anchor —
                # flapping candidates cannot lock out legitimate transitions.
                self.logger.info(
                    "transition rejected (minimum interval): %s -> %s",
                    self._active_scent,
                    scent,
                )
                return
            self._last_transition_start = now
            self._pending_target = self._target_fields(
                data, now + self.config["scene"]["entry_confirmation_seconds"]
            )
            self._set_state(TRANSITION_PENDING)
            return
        if state in (TRANSITION_PENDING, PURGING):
            target = self._pending_target
            if target is None:
                return
            if scent == self._active_scent:
                # Spec §3.5: the scene reverted to the active one before
                # commit — cancel, no stop, no purge.
                self._pending_target = None
                self._set_state(SUSTAINING)
                return
            if scent == target["scent"]:
                return  # duplicate candidate: the pending target already is it
            if self.config["transition"]["cancel_pending_transition_on_target_change"]:
                # SEM-006/018: only the latest confirmed target proceeds.
                self.logger.info(
                    "pending transition target replaced: %s -> %s",
                    target["scent"],
                    scent,
                )
                self._pending_target = self._target_fields(data, target["deadline"])
            else:
                self.logger.debug(
                    "target change ignored (keep first candidate): %s", scent
                )
            return
        # ENTRY_RELEASE / REFRESH_RELEASE: single-pending-action rule — the
        # in-flight action resolves first; the engine re-fires later if needed.
        self.logger.debug("ScentTriggered ignored while %s (action in flight)", state)

    @staticmethod
    def _target_fields(data: dict, deadline: float) -> dict:
        return {
            "scene": data["scene"],
            "scent": data["scent"],
            "intensity": data.get("intensity"),
            "duration": data.get("duration"),
            "deadline": deadline,
        }

    # -- stable-scene tracking ----------------------------------------------------

    def _on_stable_scene(self, data: dict, now: float) -> None:
        primary = data["primary"]
        entered = data.get("entered") or []
        exited = data.get("exited") or []
        scores = data.get("scores") or {}
        if not isinstance(entered, list) or not isinstance(scores, dict):
            self.logger.warning("ignoring stable scene with invalid payload: %r", data)
            return
        drift = bool(data.get("dominance_shift"))
        previous = self._primary
        if primary is None:
            self._active_set.clear()
            self._primary = None
            self._confidence = None
        else:
            if not isinstance(primary, str) or not primary:
                self.logger.warning(
                    "ignoring stable scene with invalid payload: %r", data
                )
                return
            self._active_set = (self._active_set - set(exited)) | set(entered)
            self._primary = primary
            confidence = scores.get(primary)
            self._confidence = (
                confidence
                if isinstance(confidence, (int, float))
                and not isinstance(confidence, bool)
                else None
            )
        if drift or primary != previous:
            self._scene_change_seq += 1
            if drift:
                # QA-3b: a dominance flip counts as a scene change — refresh
                # never rides across it. The refresh interval anchor restarts
                # AT the flip and the stability gate re-baselines, so refresh
                # resumes only a full interval after the flip (a gate that
                # stayed bumped would block refreshes forever — no acked
                # release can re-baseline it in between).
                self._last_release_at = now
                self._consecutive_refreshes = 0
                self._refresh_seq = self._scene_change_seq

    # -- tick ---------------------------------------------------------------------

    def _tick_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.tick()
            except (
                Exception
            ):  # a scheduling error must not silently kill the tick thread
                self.logger.exception("SEM tick failed")
            self._stop_event.wait(TICK_INTERVAL_S)

    def _tick(self, now: float) -> None:
        """Lock held. Deadline evaluation for every state."""
        if self._state == DEVICE_FAULT:
            self._tick_fault(now)
            return
        # Every pending action carries a deadline (safety.action_timeout_seconds,
        # above the controller's worst-case activate cycle ~9 s); expiry with
        # no outcome = failed -> fault path (DEV-2/QA-1, covers a disabled or
        # silent controller). expire=True keeps the exposure-ledger entry so a
        # late ack still counts (QA-1).
        if self._pending is not None and now >= self._pending["deadline"]:
            self._resolve_outcome(
                self._pending["action_id"],
                self._pending["action"],
                "failed",
                "timeout",
                now,
                expire=True,
            )
            return
        if self._state == CONFIRMING:
            self._tick_confirming(now)
        elif self._state == TRANSITION_PENDING:
            self._tick_transition_pending(now)
        elif self._state == PURGING:
            self._tick_purging(now)
        elif self._state == SUSTAINING:
            self._tick_sustaining(now)

    def _tick_confirming(self, now: float) -> None:
        target = self._pending_target
        if target is None or now < target["deadline"]:
            return
        if target["scene"] in self._active_set:
            # DEV-3/5c: validity = active-set membership (still stably
            # present, not necessarily primary).
            self._publish_release(
                target["scene"],
                target["scent"],
                target["intensity"],
                target["duration"],
                REASON_ENTRY,
                "entry",
                now,
            )
            self._set_state(ENTRY_RELEASE)
        else:
            # DEV-5a: the target left the active set — no output was issued;
            # IDLE without a stop.
            self._pending_target = None
            self._set_state(IDLE)

    def _tick_transition_pending(self, now: float) -> None:
        target = self._pending_target
        if target is None or now < target["deadline"]:
            return
        if self._pending is not None:
            return  # transition stop in flight — no re-send while unacked
        if target["scene"] in self._active_set:
            self._purge_deadline = None  # set at the stop ACK, not here (QA-9)
            # Plan §7: publish the stop; PURGING is entered at the stop ACK,
            # not at the send — the purge deadline is anchored at the ACK and
            # output-OFF must be confirmed first (QA-9: stop retries must not
            # eat the purge window; spec §3.3).
            self._publish_stop(REASON_TRANSITION, "transition_stop", now)
        else:
            # DEV-5a: candidate reverted — back to the previous scene's
            # SUSTAINING; no stop, no purge.
            self._pending_target = None
            self._set_state(SUSTAINING)

    def _tick_purging(self, now: float) -> None:
        if self._purge_deadline is None or now < self._purge_deadline:
            return
        target = self._pending_target
        if target is not None and target["scene"] in self._active_set:
            self._publish_release(
                target["scene"],
                target["scent"],
                target["intensity"],
                target["duration"],
                REASON_TRANSITION,
                "transition_release",
                now,
            )
            self._set_state(ENTRY_RELEASE)
        else:
            # Target no longer valid at the purge deadline: revert to the
            # previous scene, no release.
            self._pending_target = None
            self._purge_deadline = None
            self._set_state(SUSTAINING)

    def _tick_sustaining(self, now: float) -> None:
        if (
            self.config["safety"]["disable_on_unknown_scene"]
            and self._active_scene is not None
            and self._exit_condition_holds()
        ):
            if self._pending is not None:
                return  # exit stop in flight
            if self._exit_deadline is None:
                # Spec §3.6 debounce: cancel refresh/transition scheduling
                # and stop only after exit_confirmation_seconds.
                self._exit_deadline = (
                    now + self.config["scene"]["exit_confirmation_seconds"]
                )
            elif now >= self._exit_deadline:
                self._pending_target = None
                self._publish_stop(REASON_SAFETY, "exit_stop", now)
            return
        self._exit_deadline = None
        self._maybe_refresh(now)

    def _exit_condition_holds(self) -> bool:
        """The tracked stable set lost the active scene: primary None, the
        active scene exited, or the primary is a configured excluded scene."""
        excluded = self.config["safety"]["excluded_scenes"]
        primary = self._primary
        return (
            primary is None
            or self._active_scene not in self._active_set
            or (primary is not None and primary in excluded)
        )

    def _maybe_refresh(self, now: float) -> None:
        cfg = self.config["adaptive_refresh"]
        if not cfg["enabled"]:
            return
        if self._pending is not None:
            # Single-pending-action rule: at most ONE refresh may be
            # pending/unresolved at a time (DEV-11).
            return
        anchor = self._last_release_at
        if anchor is None:
            anchor = self._scene_activated_at
        if anchor is None or now - anchor < cfg["interval_seconds"]:
            return
        # Eligibility conjunction (spec §7).
        if (
            cfg["require_scene_stability"]
            and self._refresh_seq != self._scene_change_seq
        ):
            return
        minimum_confidence = self.config["scene"]["minimum_confidence"]
        if self._confidence is not None and self._confidence < minimum_confidence:
            return
        if self._consecutive_refreshes >= cfg["max_consecutive_refreshes"]:
            return
        safety = self.config["safety"]
        duration = min(float(cfg["duration_seconds"]), float(FIRMWARE_MAX_DURATION_S))
        if safety["enforce_global_exposure_limits"] and (
            self._exposure + duration > safety["session_exposure_budget_seconds"]
        ):
            return  # SEM-011: budget exhausted — no refresh
        if not self._device_healthy:
            return
        if self._active_scene in safety["excluded_scenes"]:
            return
        self._publish_release(
            self._active_scene,
            self._active_scent,
            self._active_intensity,
            duration,
            REASON_REFRESH,
            "refresh",
            now,
        )
        self._set_state(REFRESH_RELEASE)

    # -- fault handling -----------------------------------------------------------

    def _tick_fault(self, now: float) -> None:
        if not self._device_healthy:
            return  # wait for connected=True (the handler verifies immediately)
        if self._pending is not None:
            if now < self._pending["deadline"]:
                return  # safe-state request in flight
            # Plan §10: a request that times out counts as failed — resolve it
            # so the bounded-interval re-send below can fire (expire=True
            # keeps the exposure ledger; safe_state is not in it anyway).
            self._resolve_outcome(
                self._pending["action_id"],
                self._pending["action"],
                "failed",
                "timeout",
                now,
                expire=True,
            )
            return
        if self._safe_state_next is not None and now < self._safe_state_next:
            return
        # DEV-4: while faulted with a healthy device, verify the safe state on
        # a bounded interval until acked — no permanent stuck state.
        self._publish_safe_state_request(now)

    def _enter_fault(self, error, now: float) -> None:
        if self._state == DEVICE_FAULT:
            return  # idempotent: back-to-back fault triggers (QA-4)
        self.logger.warning(
            "entering DEVICE_FAULT (device error: %s)", error or "link lost"
        )
        output_maybe_on = self._state in (
            SUSTAINING,
            TRANSITION_PENDING,
            ENTRY_RELEASE,
            REFRESH_RELEASE,
        )
        # Cancel all pending scheduling; in-flight outcomes arriving later
        # are logged and dropped (DEV-1).
        self._pending_target = None
        self._exit_deadline = None
        self._purge_deadline = None
        self._pending = None
        self._safe_state_next = None
        self._set_state(DEVICE_FAULT)
        if output_maybe_on:
            # Best-effort stop; its outcome is ignored while faulted (DEV-1),
            # so it is NOT tracked — an unacked best-effort stop must never
            # block the reconnect safe-state request (plan §10).
            self._publish_stop(REASON_SAFETY, "fault_stop", now, track=False)

    def _resolve_fault_outcome(self, action_id, outcome, error, now: float) -> None:
        pending = self._pending
        if pending is not None and pending["action_id"] == action_id:
            self._pending = None
            if pending["purpose"] == "safe_state":
                if outcome == "acked":
                    self._safe_state_next = None
                    self._reset_scheduling()
                    self.logger.info(
                        "safe state verified; resuming from IDLE "
                        "(no replay of pre-fault actions)"
                    )
                    self._set_state(IDLE)
                else:
                    # DEV-4: _safe_state_next bounds the retry interval.
                    self.logger.warning(
                        "safe-state verification failed (%s); will retry", error
                    )
            else:
                # DEV-1: an in-flight action's outcome arriving after a fault
                # is logged and ignored (no state change).
                self.logger.info(
                    "ignoring %s outcome for %s while DEVICE_FAULT",
                    outcome,
                    pending["purpose"],
                )
        else:
            self.logger.info(
                "ignoring late/foreign %s outcome for %r while DEVICE_FAULT",
                outcome,
                action_id,
            )

    def _reset_scheduling(self) -> None:
        """Fresh start after a verified safe state or an exit stop: every
        scheduling anchor resets; scene tracking and the cumulative exposure
        budget survive (the budget never resets downward)."""
        self._pending_target = None
        self._exit_deadline = None
        self._purge_deadline = None
        self._active_scene = None
        self._active_scent = None
        self._active_intensity = None
        self._scene_activated_at = None
        self._last_release_at = None
        self._refresh_seq = None
        self._consecutive_refreshes = 0
        self._last_transition_start = None

    # -- outcome resolution ---------------------------------------------------------

    def _resolve_outcome(
        self,
        action_id,
        action,
        outcome: str,
        error,
        now: float,
        *,
        expire: bool = False,
    ) -> None:
        """Lock held. The single outcome-resolution point inside SEM."""
        if not expire:
            # QA-1/DEV-9: an acked release ALWAYS adds its duration to the
            # exposure budget, whatever state SEM is in (a timed-out-then-
            # late-acked release still counts). A synthesized timeout
            # (expire=True) must NOT pop the ledger entry — the device may
            # still ack late.
            duration = self._outstanding_releases.pop(action_id, None)
            if duration is not None and outcome == "acked":
                self._exposure += duration
        if self._state == DEVICE_FAULT:
            self._resolve_fault_outcome(action_id, outcome, error, now)
            return
        pending = self._pending
        if pending is None or pending["action_id"] != action_id:
            # DEV-2: late/foreign outcome — logged and dropped, never mutates.
            self.logger.info(
                "ignoring %s outcome for untracked action_id %r", outcome, action_id
            )
            return
        self._pending = None
        if outcome == "failed":
            self.logger.warning("device action %s failed (%s)", action_id, error)
            if self.config["safety"]["disable_on_device_error"]:
                self._enter_fault(error, now)
            else:
                # REV-2 (D-018 item 17): gate-off failure must not wedge SEM
                # nor re-fire a failed exit stop every tick — soft-reset
                # scheduling and return to IDLE, mirroring exit-stop-acked.
                # Exit re-arms only through a fresh debounce window.
                self.logger.warning(
                    "device action failed while %s; fault gating disabled by "
                    "config; soft-resetting scheduling and returning to IDLE",
                    self._state,
                )
                self._reset_scheduling()
                self._set_state(IDLE)
            return
        self._on_acked(pending, now)

    def _on_acked(self, pending: dict, now: float) -> None:
        purpose = pending["purpose"]
        if purpose in ("entry", "transition_release"):
            self._last_release_at = now
            self._scene_activated_at = now
            self._consecutive_refreshes = 0  # DEV-11 reset point
            self._refresh_seq = self._scene_change_seq
            self._set_state(SUSTAINING)
        elif purpose == "refresh":
            self._last_release_at = now
            self._consecutive_refreshes += 1
            self._refresh_seq = self._scene_change_seq
            self._set_state(SUSTAINING)
        elif purpose == "transition_stop":
            # QA-9: the purge window starts at the stop ACK (output-OFF
            # confirmed), not at the stop send; plan §7 enters PURGING here.
            self._purge_deadline = (
                now + self.config["transition"]["purge_duration_seconds"]
            )
            self._set_state(PURGING)
        elif purpose == "exit_stop":
            self._reset_scheduling()
            self._set_state(IDLE)

    # -- publishing (lock held) ------------------------------------------------------

    def _next_action_id(self) -> str:
        return f"sem-{next(self._action_counter)}"

    def _publish_release(
        self, scene, scent, intensity, duration, reason, purpose, now
    ) -> None:
        # QA-6: clamp to the firmware cap — an over-cap duration would be
        # NACKed invalid_duration on the wire and fault-loop the SEM.
        duration = min(float(duration), float(FIRMWARE_MAX_DURATION_S))
        action_id = self._next_action_id()
        self._pending = {
            "action_id": action_id,
            "action": "release",
            "purpose": purpose,
            "deadline": now + self.config["safety"]["action_timeout_seconds"],
            "duration": duration,
        }
        if purpose in ("entry", "transition_release"):
            # The experience's scene becomes active when its release is
            # commanded; a failed outcome faults anyway.
            self._active_scene = scene
            self._active_scent = scent
            self._active_intensity = intensity
        if len(self._outstanding_releases) >= _OUTSTANDING_MAX:
            # shortcut: oldest ledger entry dropped on overflow — a late ack
            # for it would not count toward exposure (bounded by _OUTSTANDING_MAX).
            self._outstanding_releases.pop(next(iter(self._outstanding_releases)))
        self._outstanding_releases[action_id] = duration
        self.event_bus.publish(
            "ScentAction",
            {
                "action": "release",
                "action_id": action_id,
                "scene": scene,
                "scent": scent,
                "intensity": intensity,
                "duration": duration,
                "reason": reason,
                "timestamp": datetime.now(UTC),
            },
        )

    def _publish_stop(self, reason, purpose, now, *, track: bool = True) -> None:
        action_id = self._next_action_id()
        if track:
            self._pending = {
                "action_id": action_id,
                "action": "stop",
                "purpose": purpose,
                "deadline": now + self.config["safety"]["action_timeout_seconds"],
            }
        self.event_bus.publish(
            "ScentAction",
            {
                "action": "stop",
                "action_id": action_id,
                "reason": reason,
                "timestamp": datetime.now(UTC),
            },
        )

    def _publish_safe_state_request(self, now: float) -> None:
        action_id = self._next_action_id()
        timeout = self.config["safety"]["action_timeout_seconds"]
        self._pending = {
            "action_id": action_id,
            "action": "status_request",
            "purpose": "safe_state",
            "deadline": now + timeout,
        }
        # DEV-4: if the request fails or times out, the tick re-sends it on
        # this bounded interval (>= max(action_timeout_seconds, 5 s)) until
        # acked.
        self._safe_state_next = now + max(timeout, 5.0)
        self.event_bus.publish(
            "ScentAction",
            {
                "action": "status_request",
                "action_id": action_id,
                "reason": REASON_RECONNECT,
                "timestamp": datetime.now(UTC),
            },
        )

    # -- state machine ---------------------------------------------------------------

    def _set_state(self, new_state: str) -> None:
        if new_state == self._state:
            return
        allowed = _ALLOWED_TRANSITIONS.get(self._state, frozenset())
        if new_state not in allowed:
            # Explicit transition validation (spec §6): invalid transition ->
            # warning, no mutation.
            self.logger.warning(
                "invalid SEM transition %s -> %s; ignored", self._state, new_state
            )
            return
        self.logger.debug("SEM state %s -> %s", self._state, new_state)
        self._state = new_state
