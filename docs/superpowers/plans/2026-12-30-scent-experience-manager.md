STATUS: DRAFT

# Scent Experience Manager (SEM) — Phase A Implementation Plan

Spec: `docs/superpowers/specs/SCENT_EXPERIENCE_MANAGER_SPEC.md` (Phase A, §12)
Issue: #135. Owner directive: software now, no waiting for hardware; physical
timing configurable and marked pending validation; no firmware change; no
duplicate of existing functionality; no physical-validation claims from simulation.

## 1. Technical solution (summary)

SEM is a new module `app/sem/scent_experience_manager.py` that sits between the
Decision Engine and the device controller. Today `DecisionEngine` publishes
`ScentTriggered` and `SerialController` subscribes to it directly
(`app/bootstrap.py:309-316`, `app/device/serial_controller.py:85`). After this
feature:

```
DecisionEngine --ScentTriggered--> SEM --ScentAction--> SerialController --> ESP32
                                      ^   |                              |
                                      |   +------ DeviceActionOutcome <---+
                                      +------ DeviceStateChanged <--------+
SEM also subscribes: StableSceneDetectedEvent (scene tracking),
                    DeviceActionOutcome, DeviceStateChanged.
```

- SEM is the **only** publisher path to device scent output. `enabled: false`
  makes SEM inert (no actions published; device silent) — one code path, no
  passthrough duplicate of today's behaviour.
- DecisionEngine is **not modified** (its cooldown/dedupe/priority/pending stay;
  its tests stay green).
- SEM owns an explicit 8-state machine (§6 of spec) with a transition table,
  a `now_fn`-injectable clock, and a public `tick()` (production: daemon thread;
  tests: called directly with a FakeClock).

## 2. Affected and new modules

| File | Change |
|---|---|
| `app/sem/__init__.py`, `app/sem/scent_experience_manager.py` | NEW — SEM module |
| `app/device/protocol.py` | `build_stop(id)`, `build_status(id)` (shapes per `docs/hardware/PROTOCOL.md` Stop/Status sections) |
| `app/device/serial_controller.py` | subscribe `ScentAction` (replaces `ScentTriggered`); queue entries become `(kind, payload)` with kinds `activate`/`stop`/`status`; publish `DeviceActionOutcome` + `DeviceStateChanged` |
| `app/device/transport.py` | `SimulatedTransport`: `status` → `status_response {state:"ready", uptime:0, firmware:"1.0.0"}` (sim cannot model busy timing; Wokwi covers real busy behaviour) |
| `app/events/events.py` | dataclasses `ScentAction`, `DeviceActionOutcome`, `DeviceStateChanged` (bus strings without `Event` suffix, D2 convention) |
| `app/bootstrap.py` | `initialize_sem()` + `sem.start()`; `stop()` stops SEM before device |
| `config/loader.py` | `scent_experience` section in `DEFAULT_CONFIG`, validation in `_validate`, exclude `scent_experience.safety.excluded_scenes` from env-override leaves (list, like `sink_labels`) |
| `config.yaml` | mirror the new section (drift guard `tests/unit/config/test_loader.py:219`) |
| `simulation/wokwi/scenario.yaml` | SIM-013 stop/status block + expect-pin after SIM-012's existing `c8` stop |
| docs | `docs/implementation/SCENT_EXPERIENCE_MANAGER.md` (new), `CONFIGURATION.md`, `DEVICE_CONTROLLER.md`, `EVENT_PROCESSING.md`, `docs/DECISIONS.md` (D-013), `docs/development/TASKS.md` |

Firmware: untouched (frozen, issue #20). `simulation/wokwi/wokwi.toml`: never staged.

## 3. Bus contracts (pinned — dev and QA implement exactly these)

All payloads are plain dicts (bus convention); dataclasses in `events.py` document them.

### `ScentAction` (SEM → SerialController)
```python
# release
{"action": "release", "action_id": "sem-3", "scene": "Forest", "scent": "Pine",
 "intensity": 0.35, "duration": 2.0, "reason": "confirmed_scene_entry",
 "timestamp": datetime}
# reason ∈ {confirmed_scene_entry, adaptive_refresh, transition_target}
# stop / safe-state query
{"action": "stop", "action_id": "sem-4", "reason": "<same vocabulary>", "timestamp": ...}
{"action": "status_request", "action_id": "sem-5", "reason": "reconnect_safe_state", "timestamp": ...}
```
`action_id` is a host-side correlation id (`sem-N` counter), distinct from wire
`cmd-N` message ids.

### `DeviceActionOutcome` (SerialController → SEM; also observable by tests/UI)
```python
{"action_id": "sem-3", "action": "release", "outcome": "acked" | "failed",
 "error": None | "<nack code or 'timeout'|'link_lost'>", "timestamp": ...}
```
Published exactly once per resolved action, after ack / NACK / retry-exhaustion
/ link-loss. "Missing ack = unsuccessful" (`outcome: failed`).

### `DeviceStateChanged` (SerialController → SEM)
```python
{"connected": True | False, "timestamp": ...}
```
Published only on actual transitions (lazy-connect success; `_disconnect` from
connected). Not published while already in the target state; not on teardown.

### SerialController behaviour changes
- `on_scent_action(data)` validates: dict; `action` in the three kinds;
  `action_id` non-empty str. `release` keeps today's scent/intensity/duration
  validation + `SCENT_TO_CARTRIDGE` mapping (invalid channel → warn + drop,
  `DeviceActionOutcome failed` with `error="invalid_channel"` so SEM cannot hang).
- `activate` keeps the exact existing retry / same-id / reconnect+fresh-id-resend
  logic (C1 ruling). `stop`: `build_stop`, same-id retries per `protocol.retries`;
  on link loss → `failed`, **no resend** (a stale stop is never replayed).
  `status_request`: `build_status`; accepts `status_response` or `ack` matched
  by id; timeout → `failed`.
- After every activate/stop/status resolution → publish `DeviceActionOutcome`
  (port thread; bus dispatch is synchronous inline — SEM handlers must be quick).

### SEM public interface
```python
class ScentExperienceManager:
    def __init__(self, event_bus, config=None, logger=None, now_fn=time.monotonic)
    def start(self)   # daemon thread "sem-tick", TICK_INTERVAL_S = 1.0; no-op if disabled
    def stop(self)    # idempotent
    def tick(self)    # public: deadline evaluation; tests drive it directly
    @property state   # current state string
```
States (module constants): `IDLE, CONFIRMING, ENTRY_RELEASE, SUSTAINING,
REFRESH_RELEASE, TRANSITION_PENDING, PURGING, DEVICE_FAULT`.
`_ALLOWED_TRANSITIONS` table per spec §6; invalid transition → warning log, no
mutation. All mutable state guarded by one `threading.RLock` (handlers run on
AI thread, port thread, and tick thread).

**Ordering note:** EventBus dispatch is synchronous in subscription order; SEM
must not assume whether its `StableSceneDetectedEvent` or the decision engine's
runs first for one publish. All confirmation logic is deadline-based
(`entry_confirmation_seconds` after the trigger), so ordering cannot corrupt it.

### SEM logic (per spec section)
- **Entry (§3.1):** `ScentTriggered` while IDLE → `CONFIRMING` (deadline
  `scene.entry_confirmation_seconds`); at deadline, if the tracked stable
  primary still equals the target scene → publish release `ScentAction`
  (duration = the decision-engine-resolved per-scene duration from the payload;
  clamped to `FIRMWARE_MAX_DURATION_S`) → `ENTRY_RELEASE`; on `acked` →
  `SUSTAINING` (exposure += duration; last-release anchor). `acked` fails or
  action times out → fault path.
- **Sustaining/refresh (§3.2, §7):** at tick, if `SUSTAINING` and
  `adaptive_refresh.enabled` and due (`interval_seconds` since last completed
  release, or since scene activation if none) → eligibility conjunction:
  scene unchanged since last refresh (when `require_scene_stability`),
  confidence ≥ `scene.minimum_confidence` (when tracked), refresh not within
  the same eligibility window (no duplicates), `consecutive_refreshes <
  max_consecutive_refreshes`, exposure budget available (when
  `safety.enforce_global_exposure_limits`: `exposure + duration <=
  safety.session_exposure_budget_seconds`), device healthy, scene not excluded.
  Publish refresh release (`adaptive_refresh.duration_seconds`) →
  `REFRESH_RELEASE` → `acked` → `SUSTAINING`, counters updated.
- **Transition (§3.3, §3.5):** `ScentTriggered` with a different scent while
  `SUSTAINING`/`CONFIRMING`-tracked scene active: reject if
  `now - last_transition_start < transition.minimum_transition_interval_seconds`
  (SEM-007, log + stay); else cancel pending refresh → `TRANSITION_PENDING`
  (confirmation window = `entry_confirmation_seconds`; target = latest).
  At deadline: target still valid (tracked primary) → publish `stop`
  (`reason: transition`); `stop acked` → `PURGING` (deadline
  `transition.purge_duration_seconds`). Target changed meanwhile → replace
  pending target when `cancel_pending_transition_on_target_change` else keep
  first (SEM-006/018). Purge deadline → verify latest target still valid →
  publish release (`reason: transition_target`) → `ENTRY_RELEASE` → `SUSTAINING`.
  Scene reverts to the active scene before commit → cancel → `SUSTAINING`
  (previous), no stop, no purge (SEM-005 candidate-reject path).
  Same scent as active (Forest→Beach) → absorb: update tracked scene, no purge.
- **Excluded/unknown (§3.6):** tracked stable set loses the active scene
  (primary `None`, active scene exited, or primary in `safety.excluded_scenes`):
  cancel refresh/transition; after `scene.exit_confirmation_seconds` debounce →
  publish `stop` (if output may be on) → `IDLE`. `safety.disable_on_unknown_scene`
  gates this; `disable_on_pause`/`disable_on_loading` are validated and
  documented as awaiting a game-state feed (no signal exists — Phase C).
- **Faults (§10):** `DeviceActionOutcome failed` or `DeviceStateChanged
  connected=False` (gated by `safety.disable_on_device_error`) → cancel all
  pending scheduling, best-effort `stop`, → `DEVICE_FAULT`; no new releases
  while faulted. `connected=True` while faulted → publish `status_request`
  (`reason: reconnect_safe_state`); `acked` → `IDLE` (fresh start; **no replay**
  of pre-fault actions — SEM-014/016). Every pending action carries a deadline
  (`safety.action_timeout_seconds`, default 5.0); expiry with no outcome =
  failed → fault path (covers a disabled/silent controller).

## 4. Config (`scent_experience`)

```yaml
scent_experience:
  enabled: true
  scene:
    entry_confirmation_seconds: 2.5
    exit_confirmation_seconds: 3.0
    minimum_confidence: 0.70
  entry:
    enabled: true
  adaptive_refresh:
    enabled: true
    interval_seconds: 300
    duration_seconds: 1.0
    max_consecutive_refreshes: 3
    require_scene_stability: true
  transition:
    strategy: purge
    purge_duration_seconds: 8
    minimum_transition_interval_seconds: 10
    cancel_pending_transition_on_target_change: true
  safety:
    disable_on_unknown_scene: true
    disable_on_pause: true
    disable_on_loading: true
    disable_on_device_error: true
    enforce_global_exposure_limits: true
    session_exposure_budget_seconds: 120.0
    action_timeout_seconds: 5.0
    excluded_scenes: []
```

Deviations from spec §4 (justified, recorded in D-013):
- `entry.duration_seconds` DROPPED: the entry burst carries the per-scene
  duration already resolved and validated by `decision.scene_mappings.*.duration`
  (single source of truth; a second global entry duration would be a duplicate
  config the issue's non-goals forbid). Refresh duration stays global
  (`adaptive_refresh.duration_seconds`).
- `safety.session_exposure_budget_seconds` + `safety.action_timeout_seconds`
  ADDED: §7/§10 require a cumulative session exposure limit and
  missing-ack-is-failure; both need a value. `safety.excluded_scenes` ADDED:
  issue scope item 5 allows a configurable excluded list (env-override excluded
  as a list, like `sink_labels`).

Validation (SEM-017): `_validate` checks each key with a dotted-path ConfigError:
bools are bools; durations/seconds numbers > 0 (confirmation/exit seconds >= 0);
`minimum_confidence` 0..1; `max_consecutive_refreshes` int >= 0;
`strategy` must be `"purge"` (only Phase A value); `session_exposure_budget_seconds`
> 0; `action_timeout_seconds` > 0; `excluded_scenes` list of non-empty strings.
All values documented as development-only, pending physical validation.

## 5. C1–C6 rulings

- **C1 (resend conflict):** KEEP the controller's tested same-id retries +
  reconnect/fresh-id resend for the in-flight activate (FR-3,
  `test_simulated_device_scenarios.py`); do not rewrite tested behaviour.
  Spec §10 "no stale replay" is enforced one layer up: SEM cancels all pending
  scheduling on fault/disconnect, never re-enqueues pre-fault actions, and
  requires an explicit safe-state verification (`status_request` acked) after
  `DeviceStateChanged connected=true` before resuming. The transport resend
  covers ONE in-flight command (device dedupes by id); SEM owns resumption
  authority. `stop` is never resent after link loss (stale stop = no replay).
- **C2 (purge expressibility):** Phase A purge = SEM-sequenced
  `stop` → stop-ack (= output-off confirmation; firmware `stop()` closes valve
  + fan + diffusion immediately) → configurable host-side purge window
  (`purge_duration_seconds`) → latest-target verification → activate. No
  fan-only/neutral-air wire primitive exists and the mechanical design is
  pending → purge effectiveness vs residual scent is explicitly PENDING
  PHYSICAL VALIDATION (spec §8 forbids claiming otherwise). No firmware change.
- **C3 (contract naming):** §9 adapted to repo conventions: no new scene event
  (reuse `StableSceneDetectedEvent`); no scent-profile table (durations live in
  `decision.scene_mappings`); scent/transition actions collapse into ONE
  `ScentAction` bus event with an `action_id` correlation field (host-level
  `sem-N`, not wire `cmd-N`). No duplicate event types.
- **C4 (scheduler):** NO separate ScentScheduler module. The SEM state machine
  + `tick()` IS the scheduler: it sequences actions, prevents overlapping
  actuator commands via explicit transition validation and a single-pending-
  action rule. A second module would only relay bus events with no behaviour.
- **C5 (deterministic time):** SEM takes `now_fn=time.monotonic` (DecisionEngine
  pattern, `decision_engine.py:45`); every timing is deadline arithmetic on
  `now_fn()`. Tests use the per-file FakeClock pattern
  (`tests/unit/decision/test_decision_engine.py:16-27`) and drive `tick()`
  synchronously — no threads, no sleeps. Production: SEM daemon tick thread
  (necessary: the stabilizer publishes only on scene CHANGE, so a 300 s refresh
  has no event to hang off). Transport stays wall-clock-bound; purge timing is
  SEM state, not wire timing.
- **C6 (decision-engine layering):** DecisionEngine untouched. SEM adds only
  what the engine does not do: entry/transition confirmation windows, refresh
  interval + max-consecutive, global exposure budget, purge sequencing,
  fault/reconnect gating, exit debounce. The engine's per-scent 15 s cooldown,
  dedupe, priority and pendings keep working underneath (a cooldown-suppressed
  engine re-fire simply arrives later; SEM treats each arrival per its state).

Additional rulings (Low/Medium, documented): `enabled: false` → SEM inert,
device silent (single code path); exposure budget gates REFRESHES only —
confirmed scene entries are user-driven and bounded by scene changes (recorded
in D-013); pause/loading flags are config-validated no-ops until a game-state
feed exists.

## 6. Test strategy (SEM-001..SEM-018 → files)

QA owns `tests/`; deterministic FakeClock, zero sleeps.

| Scenario | File |
|---|---|
| SEM-001 entry confirm→burst; SEM-002 no continuous release; SEM-003 refresh when eligible; SEM-004 refresh blocked in cooldown; SEM-007 transition rejected (min interval / candidate reverted); SEM-011 budget exhausted; SEM-015 duplicate event absorbed; SEM-016 fresh SEM replays nothing | `tests/unit/sem/test_scent_experience_manager.py` (FakeBus recorder or EventBus + stub controller) |
| SEM-005 stop→purge→activate ordering; SEM-006/018 target replacement during purge; SEM-008/009/010 excluded/unknown scene stop | same file |
| SEM-012 device error → DEVICE_FAULT; SEM-013 disconnect mid-release safe; SEM-014 reconnect verifies safe state before resuming | same file |
| SEM-017 invalid config rejected, dotted paths | `tests/unit/config/test_scent_experience_config.py` |
| `build_stop`/`build_status` wire shape (PROTOCOL.md parity) | extend `tests/unit/device/test_protocol*.py` |
| Controller: ScentAction routing, stop/status senders, outcome + state-change events, invalid channel → failed | extend `tests/unit/device/test_serial_controller.py` |
| Integration: EventBus + SerialController + SimulatedTransport end-to-end (entry→refresh→transition; fault→reconnect) | `tests/integration/test_sem_pipeline.py` |
| Regression re-points: `test_device_pipeline.py`, `test_simulated_device_scenarios.py` (FR-3 resend MUST stay covered), `test_bootstrap_boot.py`, `test_events.py` | existing files, QA updates |
| Wokwi: SIM-013 (activate→status busy→stop→pins low→status ready) + expect-pin after SIM-012 `c8` stop | `simulation/wokwi/scenario.yaml` (CI wokwi job; wokwi-cli not installed locally — CI is the verifier) |

Coverage gate ≥ 87 (`ci.yml:151-154`); `python -m ruff check app tests` +
`ruff format --check` clean; decision-engine tests must stay green unmodified.

## 7. Implementation sequence

1. Dev: config section + validation + config.yaml (+ config tests coordinate with QA).
2. Dev: protocol builders + SimulatedTransport status branch.
3. Dev: SEM module (state machine, handlers, tick).
4. Dev: SerialController re-point + outcome/state events.
5. Dev: bootstrap wiring.
6. QA (parallel, interface-pinned): unit SEM scenarios, config tests, controller tests, integration, regression re-points.
7. Dev: Wokwi scenario extension.
8. Both: docs (SEM doc, CONFIGURATION, DEVICE_CONTROLLER, EVENT_PROCESSING, D-013, TASKS).
9. PM: gates → whole-branch review → fix pass → PR.

## 8. Rollback

Single feature branch; revert = revert the merge. No data migration, no
persistence, no firmware/wire-format change (stop/status already implemented
device-side). `enabled: false` silences SEM without a revert.

## 9. Definition of done

Spec §13 checklist, plus: spec/plan statuses APPROVED, discussions ledger
complete, gates green from this branch HEAD, PR carries the §14 completion
report distinguishing implemented / unit-tested / integration-tested /
Wokwi-tested / physically-verified (nothing physically verified).