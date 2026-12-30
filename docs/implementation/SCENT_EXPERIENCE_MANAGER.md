# SceneSense Scent Experience Manager

> **Version:** 1.0  
> **Status:** Phase A implemented (issue #135)  
> **Module:** `sem`

---

# Purpose

The Scent Experience Manager (SEM) sits between the Decision Engine and the
device controller and owns *when* scent is released, refreshed, stopped and
transitioned. The Decision Engine stays the fire authority (cooldown, dedupe,
priority, pending re-fires — untouched, C6); the SEM adds only what the engine
does not do: entry/transition confirmation windows, adaptive refresh
scheduling, the global exposure budget, purge sequencing, exit debounce, and
fault/reconnect gating.

```
DecisionEngine --ScentTriggered--> SEM --ScentAction--> SerialController --> ESP32
                                      ^   |                              |
                                      |   +------ DeviceActionOutcome <---+
                                      +------ DeviceStateChanged <--------+
```

SEM is the **only** publisher path to device scent output. `enabled: false`
makes it inert (handlers no-op, device silent) — one code path, no passthrough
duplicate. It never reads `scene_mappings` (no mapping knowledge) and never
touches the device directly (bus-only).

Spec: `docs/superpowers/specs/SCENT_EXPERIENCE_MANAGER_SPEC.md` (Phase A).
Plan: `docs/superpowers/plans/2026-12-30-scent-experience-manager.md`.
Decision record: D-018 in `docs/DECISIONS.md`.

---

# State machine

Eight states (spec §6), module constants in
`app/sem/scent_experience_manager.py`; explicit transition validation via
`_ALLOWED_TRANSITIONS` — an invalid transition logs a warning and mutates
nothing:

```
IDLE -> CONFIRMING -> ENTRY_RELEASE -> SUSTAINING
SUSTAINING -> REFRESH_RELEASE -> SUSTAINING
SUSTAINING -> TRANSITION_PENDING -> PURGING -> ENTRY_RELEASE -> SUSTAINING
TRANSITION_PENDING -> SUSTAINING (candidate rejected/reverted)
PURGING -> SUSTAINING (target invalid at purge deadline)
Any state with output possibly on -> DEVICE_FAULT (device failure)
SUSTAINING/TRANSITION_PENDING/PURGING -> IDLE (exit stop / recovery)
ENTRY_RELEASE/REFRESH_RELEASE -> IDLE (gate-off soft-reset: a failed
  tracked action with `safety.disable_on_device_error: false` — REV-2,
  D-018 item 17; do not "clean up" these edges, they are load-bearing)
DEVICE_FAULT -> IDLE (safe state verified; fresh start, no replay)
```

All mutable state is guarded by one `threading.RLock` — handlers run on the AI
thread, the port thread and the tick thread. Timing is injectable
(`now_fn=time.monotonic`, the DecisionEngine pattern) and every deadline is
arithmetic on `now_fn()`; `tick()` is public — production runs a daemon
`sem-tick` thread at `TICK_INTERVAL_S = 1.0`, tests drive `tick()` directly
with a FakeClock (C5).

---

# Behaviour

## Scene entry (§3.1)

`ScentTriggered` while IDLE -> `CONFIRMING` with a deadline
(`scene.entry_confirmation_seconds`). At the deadline, if the target scene is
still in the tracked stable **active set** (DEV-3: active-set membership, not
primary equality — drift of the primary to an unmapped label keeps the target
valid), SEM publishes a release `ScentAction` (duration = the
decision-engine-resolved per-scene duration, clamped to
`FIRMWARE_MAX_DURATION_S`) -> `ENTRY_RELEASE`; on `acked` -> `SUSTAINING`
(exposure += duration, refresh anchors set, consecutive-refresh counter
reset). Deadline failure (target left the active set) -> `IDLE`, no stop (no
output was issued; DEV-5a). A second trigger during CONFIRMING: same scent
ignored, different scent replaces the pending target and restarts the
deadline (DEV-5b latest-wins). `entry.enabled=false` suppresses the IDLE
entry burst only — transition commits still release (DEV-11).

## Sustaining / adaptive refresh (§3.2, §7)

No continuous release. At tick, in `SUSTAINING` with
`adaptive_refresh.enabled` and the interval elapsed (since the last completed
release, or scene activation if none), a refresh fires only when the full
eligibility conjunction holds: scene unchanged since the last refresh
(`require_scene_stability`), confidence >= `scene.minimum_confidence` (when
tracked), no other action pending (at most one unresolved refresh),
`consecutive_refreshes < max_consecutive_refreshes`, exposure budget
available (`enforce_global_exposure_limits`), device healthy, scene not
excluded. The consecutive counter resets on an acked entry release and on a
committed transition (DEV-11). A `dominance_shift=True` stable event updates
the tracked primary, counts as a scene change, and resets the refresh
anchor/counters (QA-3b) — refreshes never ride across a dominance flip.

## Transitions (§3.3–§3.5)

A `ScentTriggered` with a different scent while `SUSTAINING` is accepted
unless `now - last_transition_start < minimum_transition_interval_seconds`
(SEM-007; the anchor moves on ACCEPTED transitions only — QA-8). Accepted ->
cancel pending refresh -> `TRANSITION_PENDING` (confirmation window =
`entry_confirmation_seconds`). At the deadline, target valid (active-set
membership) -> publish `stop` (the state stays `TRANSITION_PENDING` while the
stop is in flight; plan §7 enters `PURGING` at the stop ACK); the stop ACK
anchors the purge deadline (QA-9 — stop retries must not eat the purge
window; spec §3.3 requires output-OFF confirmation first). Purge
deadline -> verify the latest target is still valid -> release
(`reason: transition_target`) -> `ENTRY_RELEASE` -> `SUSTAINING` (counters
reset). Deadline failure reverts to the previous scene's `SUSTAINING` with no
stop and no purge (DEV-5a). A trigger for the active scent mid-transition
absorbs (cancel, no purge — §3.5). Target changed during
`TRANSITION_PENDING`/`PURGING`: replaced with the latest when
`cancel_pending_transition_on_target_change` (SEM-006/018 latest-wins), else
the first candidate is kept. Same scent as the active scene (Forest->Beach)
absorbs: tracked scene updates, no purge.

Phase A purge (C2): SEM-sequenced `stop` -> stop-ack (output-off confirmed;
firmware `stop()` closes valve + fan + diffusion immediately) -> configurable
host-side purge window (`purge_duration_seconds`) -> target verification ->
activate. There is no fan-only/neutral-air wire primitive; purge effectiveness
vs residual scent is **pending physical validation** (spec §8 forbids claiming
otherwise).

## Unknown / menu / excluded scenes (§3.6)

When the tracked stable set loses the active scene (primary `None`, active
scene exited, or primary in `safety.excluded_scenes`), refresh/transition
scheduling cancels and, after `exit_confirmation_seconds` debounce, SEM
publishes a `stop` (`reason: safety_stop`) if output may be on, then ->
`IDLE`. Gated by `safety.disable_on_unknown_scene`. `excluded_scenes` is the
only excluded-state signal Phase A has (no menu/loading/game-state feed
exists); `disable_on_pause`/`disable_on_loading` are validated no-ops awaiting
that feed (Phase C).

## Faults and reconnect (§10)

SEM assumes the device HEALTHY at construction (lazy connect means no
`connected=True` event precedes the first command — QA-2); only
`connected=False` flips it. A `DeviceActionOutcome failed` or
`DeviceStateChanged connected=False` (gated by
`safety.disable_on_device_error`) cancels all pending scheduling, issues a
best-effort `stop`, and enters `DEVICE_FAULT`; duplicate/back-to-back fault
triggers are idempotent. While faulted with a healthy device, `tick()` sends
a `status_request` (`reason: reconnect_safe_state`) on a bounded interval
(>= `max(action_timeout_seconds, 5 s)`) until acked (DEV-4 — no permanent
stuck state); `connected=True` while faulted triggers the request
immediately. Safe-state verification accepts any acked `status_request` — the
`state` payload ("ready"/"busy") is logged, not gated (busy mid-run is
legitimate — DEV-11). `acked` -> `IDLE` (fresh start; **no replay** of
pre-fault actions — SEM-014/016). Every pending action carries a deadline
(`safety.action_timeout_seconds`, default 15.0 — above the controller's
worst-case activate cycle ~9 s, DEV-2/QA-1); expiry with no outcome counts as
`failed` -> fault path (covers a disabled/silent controller).

**Gating off (`disable_on_device_error: false`, REV-2 / D-018 item 17):** a
failed tracked action (release, exit stop, or an expired pending) soft-resets
scheduling and returns to IDLE instead of faulting — no wedge mid-release,
and a failed exit stop does not re-fire without a fresh debounce window.
Known consequence, accepted because the config explicitly opts out of fault
handling: with gating off, a disconnect or failed stop leaves device output
un-retried (no best-effort stop, no DEVICE_FAULT); the 15 s pending timeout
and scene-level recovery remain. `_outstanding_releases` is intentionally not
cleared by the soft-reset — late acks still count toward exposure (QA-1).

**Startup safe state (QA-12):** satisfied without a startup status_request —
the firmware boots its pins low (`controller.cpp:16-20`), the first activate
only follows a successful handshake, and SEM starts IDLE publishing nothing
until confirmation.

## Exposure accounting (QA-1/DEV-9)

An `acked` release outcome ALWAYS adds its duration to the exposure budget,
whatever state SEM is in (a timed-out-then-late-acked release still counts —
the budget never under-counts a release the device actually ran). Exposure
tracks COMMANDED seconds; the budget gates refreshes only — confirmed scene
entries are user-driven and bounded by scene changes (ratified, D-018).

---

# Bus contracts

All payloads are plain dicts (bus convention); the dataclasses in
`app/events/events.py` document them. Bus strings carry no "Event" suffix (D2).

### `ScentAction` (SEM -> SerialController)

```python
# release
{"action": "release", "action_id": "sem-3", "scene": "Forest", "scent": "Pine",
 "intensity": 0.35, "duration": 2.0, "reason": "confirmed_scene_entry",
 "timestamp": datetime}
# stop / safe-state query
{"action": "stop", "action_id": "sem-4", "reason": "<see below>", "timestamp": ...}
{"action": "status_request", "action_id": "sem-5",
 "reason": "reconnect_safe_state", "timestamp": ...}
```

`reason` vocabulary (plan §3 — stops reuse the same vocabulary):
`confirmed_scene_entry`, `adaptive_refresh`, `transition_target` (the
transition's stop AND release), plus the dev addition `safety_stop`
(exit-debounce and fault best-effort stops — the pinned three do not describe
them) and `reconnect_safe_state` (safe-state queries). `action_id` is a
host-side correlation id (`sem-N` counter), distinct from wire `cmd-N`
message ids. Note: filtering transition releases by `reason` alone also
matches the transition's stop — filter `action == "release"` too.

### `DeviceActionOutcome` (SerialController -> SEM)

```python
{"action_id": "sem-3", "action": "release", "outcome": "acked" | "failed",
 "error": None | "<nack code or 'timeout'|'link_lost'|'invalid_channel'|
 'device_disabled'|'queue_full'>", "timestamp": ...}
```

Published exactly once per resolved action (single resolve point in the
port-thread send paths; never-queued drops resolve immediately on the AI
thread). "Missing ack = unsuccessful" (`outcome: failed`).

### `DeviceStateChanged` (SerialController -> SEM)

```python
{"connected": True | False, "timestamp": ...}
```

Published only on actual episode transitions (DEV-1): `connected=false` on
TERMINAL loss only (heartbeat timeout, send give-up paths — including
`_send_stop`/`_send_status` failing on link loss (REV-1) — loop exception
net; never inside the mid-command reconnect); `connected=true` only on
handshake success after a terminal loss. Not published on teardown, and the
first-ever lazy connect publishes nothing.

### SEM subscriptions

`ScentTriggered`, `StableSceneDetectedEvent`, `DeviceActionOutcome`,
`DeviceStateChanged` — subscribed unconditionally, even when
`enabled=false` (DEV-7/QA-7: handlers no-op; no "No subscribers" spam).
`stop()` unsubscribes via the ids returned by `event_bus.subscribe` and sets
a torn-down guard (DEV-8).

**Ordering (DEV-6):** SEM is initialized after the decision engine and before
threads start. Dispatch is synchronous in subscription order, so the engine's
nested `ScentTriggered` publish reaches SEM BEFORE SEM's own
`StableSceneDetectedEvent` handler for the same outer publish. Rule:
`on_scent_triggered` reads only its payload, never tracking state the same
publish updates; all confirmation logic is deadline-based.

---

# Configuration

Section `scent_experience` (loader: `config/loader.py`, mirrored exactly in
`config.yaml`). **ALL values are development-only defaults — pending physical
validation (Phase B); do not treat them as physically validated.**

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `true` | false = SEM inert (subscribes, handlers no-op; device silent) |
| `scene.entry_confirmation_seconds` | `2.5` | target must stay in the active set this long |
| `scene.exit_confirmation_seconds` | `3.0` | debounce before an unknown-scene stop |
| `scene.minimum_confidence` | `0.70` | refresh confidence gate (0..1) |
| `entry.enabled` | `true` | false suppresses the IDLE entry burst only |
| `adaptive_refresh.enabled` | `true` | refresh scheduling on/off |
| `adaptive_refresh.interval_seconds` | `300` | since the last completed release |
| `adaptive_refresh.duration_seconds` | `1.0` | refresh burst length (<= firmware cap 10) |
| `adaptive_refresh.max_consecutive_refreshes` | `3` | bounds unattended repeats |
| `adaptive_refresh.require_scene_stability` | `true` | no refresh across a scene change |
| `transition.strategy` | `purge` | the only Phase A value (validated) |
| `transition.purge_duration_seconds` | `8` | host-side window, anchored at the stop ACK |
| `transition.minimum_transition_interval_seconds` | `10` | SEM-007; anchor moves on acceptance only |
| `transition.cancel_pending_transition_on_target_change` | `true` | latest-wins target replacement |
| `safety.disable_on_unknown_scene` | `true` | exit-debounce stop gate |
| `safety.disable_on_pause` | `true` | validated no-op (no game-state feed — Phase C) |
| `safety.disable_on_loading` | `true` | validated no-op (no game-state feed — Phase C) |
| `safety.disable_on_device_error` | `true` | failed outcome / disconnect -> DEVICE_FAULT |
| `safety.enforce_global_exposure_limits` | `true` | budget gates refreshes |
| `safety.session_exposure_budget_seconds` | `120.0` | cumulative commanded-release budget |
| `safety.action_timeout_seconds` | `15.0` | per-action deadline (> controller worst case ~9 s) |
| `safety.excluded_scenes` | `[]` | excluded-scene list (env-override excluded, like `sink_labels`) |

Validation (SEM-017): every key checked with a dotted-path `ConfigError`;
bools are bools; seconds are numbers > 0 (confirmation windows >= 0);
`minimum_confidence` 0..1; `max_consecutive_refreshes` int >= 0; `strategy`
must be `"purge"`; `excluded_scenes` a list of non-empty strings;
`adaptive_refresh.duration_seconds` <= `FIRMWARE_MAX_DURATION_S` (10) — an
over-cap value would be NACKed `invalid_duration` on the wire and fault-loop
the SEM (QA-6). The entry path additionally clamps the engine-resolved
per-scene duration at publish time.

---

# Pending physical validation (Phase B)

None of the following has been validated on hardware; simulation and Wokwi
prove software sequencing only (owner directive: no physical-validation claims
from simulation):

- Purge effectiveness vs residual scent (no neutral-air primitive exists yet)
- Residual scent between scenes
- Airflow and cartridge behaviour (fan draw through a closed valve)
- Actual scent release duration / consistency
- Fan noise
- Refresh frequency tuning (`interval_seconds`, `max_consecutive_refreshes`)
- User comfort / exposure calibration (`session_exposure_budget_seconds`)

All physical timing values stay configurable for that purpose.

---

# Known limitations

- **Stale confidence sampling (QA-3a):** the stabilizer publishes only on
  set-change/dominance-drift events, so the confidence SEM gates refreshes on
  is sampled at those events and can be arbitrarily old. True current-
  confidence gating needs an AI-side feed (Phase C candidate).
- **Lost-ack double-fire undercount (DEV-9):** exposure counts COMMANDED
  release seconds, not device-side truth. A lost-ack resend can make the
  device fire twice; the overcount is bounded by `protocol.retries` + one
  fresh-id resend. Pending physical validation.
- **AI-failure stall (QA-11):** if recognition fails (`predict_scene` None),
  no stable-scene events publish, so confirmation windows and the exit
  debounce stall on stale scene state. Bounded by
  `adaptive_refresh.max_consecutive_refreshes` — unattended refreshes cannot
  continue indefinitely.
- **No game-state feed:** pause/loading detection does not exist;
  `safety.excluded_scenes` is the only excluded-state signal (SEM-009/010 are
  tested through it).
- **Outstanding-release ledger cap:** a release whose ack is lost forever
  keeps its exposure-ledger entry; the oldest is dropped past 64 entries (a
  late ack for a dropped entry would not count).

---

# Testing

Deterministic FakeClock tests drive `tick()` directly (zero sleeps); the
production tick thread gets a start() smoke test. Coverage map:
`tests/unit/sem/`, `tests/unit/config/test_scent_experience_config.py`,
controller/protocol tests in `tests/unit/device/`, integration in
`tests/integration/test_sem_pipeline.py`, Wokwi SIM-013 in
`simulation/wokwi/scenario.yaml`. SEM-016 proves what it can: construction +
`start()` read no persisted state, a fresh SEM in IDLE publishes nothing, and
pre-fault/pre-cancelled actions are never re-emitted (QA-11).