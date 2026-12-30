SPEC: APPROVED (2026-12-30 — Phase A scope ratified; QA confirmed testability
after the pinned semantics in docs/superpowers/plans/2026-12-30-scent-experience-manager.md;
Dev confirmed technical feasibility; PM final approval. Findings ledger:
docs/agent-workflow/sem-phase-a/discussions.md)

# SceneSense — Scent Experience Manager
## Product Behaviour, Architecture and Implementation Specification

**Status:** Proposed implementation  
**Target:** SceneSense One  
**Implementation priority:** Current development phase  
**Owner:** Claude Code  
**Feature:** Adaptive scent release with purge-based transitions

---

# 1. Objective

Implement a dedicated Scent Experience Manager (SEM) responsible for controlling when scents are released, refreshed, stopped and transitioned.

The system must provide an immersive experience without continuously releasing fragrance or rapidly switching between scent channels.

The two product decisions are:

1. **Adaptive scent release:** Release an initial scent burst when entering a confirmed scene. If the scene persists, optionally provide controlled refresh bursts after a configurable interval.
2. **Purge-based transitions:** When transitioning to a different scent, stop the previous scent, execute a neutral-air purge, confirm the target scene is still valid, and then activate the new scent.

The SEM must be independent of the scene recognition model and physical hardware implementation.

# 2. Implementation decision

Start implementing this feature in the current development phase.

Do not wait for the complete physical hardware setup.

The software architecture, scheduling logic, state transitions, configuration, error handling and tests can be implemented with the existing simulated device transport and Wokwi environment.

Physical hardware testing is required later to calibrate:

- Actual scent release duration.
- Purge duration.
- Residual scent.
- Airflow and cartridge behaviour.
- Fan noise.
- Refresh frequency.
- User comfort and exposure limits.

All physical timing parameters must remain configurable.

Do not treat initial software defaults as validated physical values.

# 3. Product behaviour

## 3.1 Scene entry

Example: Player enters a forest.

Expected behaviour:

1. Scene recognition detects forest.
2. Scene stabilizer confirms forest as the dominant scene.
3. SEM identifies this as a new scent experience.
4. SEM checks the configured scent profile and safety constraints.
5. SEM requests a short pine scent burst.
6. Device controller activates the corresponding channel.
7. After the configured duration, the valve is closed.
8. SEM enters the sustained-scene state.

A scene must not trigger a scent simply because it appears in one or two frames.

Use the existing scene stabilization and confidence mechanisms.

## 3.2 Remaining in the same scene

Example: Player continues walking through a forest for ten minutes.

Expected behaviour:

- Do not continuously release pine scent.
- Keep forest as the active logical scene.
- Monitor scene confidence and stability.
- Track time since the last completed scent release.
- Schedule a refresh only if the configured interval has elapsed.
- Check exposure budget and cooldown before refreshing.
- Suppress refresh if the player enters a menu, loading screen, paused state or unknown environment.

The refresh burst should be shorter than the entry burst.

## 3.3 Transition to another scene

Example: Forest → Rain.

Expected sequence:

1. Confirm rain as the new dominant scene.
2. Cancel pending forest refresh.
3. Stop the forest scent valve.
4. Confirm the previous output is OFF.
5. Execute the neutral-air purge.
6. Verify that rain is still the latest confirmed target.
7. Activate the rain scent profile.
8. Return to the sustained-scene state.

The system must never activate the new scent before the previous scent has been stopped and the purge sequence has completed.

## 3.4 New scene during purge

Example: Forest → Rain → Snow.

If snow becomes the latest confirmed target while rain is pending during purge:

- Do not activate rain.
- Update the pending target to snow.
- Continue the safe purge sequence.
- Confirm snow is still valid.
- Activate snow after purge completion.

Avoid unnecessary scent bursts for intermediate scenes.

## 3.5 Scene changes before confirmation

Example:

Forest → Rain candidate → Forest.

Expected behaviour:

- Cancel the pending rain transition.
- Keep forest active.
- Do not purge.
- Do not activate rain.

## 3.6 Unknown, menu and loading scenes

When the environment becomes unknown, a menu, loading screen or another excluded state:

- Cancel pending refresh.
- Stop scent release.
- Return to a safe idle state.
- Do not activate a new scent until a valid scene is confirmed.

# 4. Initial configuration

Add configuration through the existing SceneSense configuration mechanism.

Do not create a separate configuration system.

Suggested initial values:

```yaml
scent_experience:
  enabled: true

  scene:
    entry_confirmation_seconds: 2.5
    exit_confirmation_seconds: 3.0
    minimum_confidence: 0.70

  entry:
    enabled: true
    duration_seconds: 2.0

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
```

These values are development defaults only.

Do not represent them as physically validated values.

Validate configuration at startup. Invalid or unsafe values must not silently be accepted.

# 5. Architecture

Implement a dedicated Scent Experience Manager between the existing Decision Engine and device-control layer.

Proposed flow:

```text
Scene Recognition
       |
       v
Scene Stabilizer
       |
       v
Decision Engine
       |
       v
Scent Experience Manager
       |
       v
Scent Scheduler
       |
       v
Device Controller
       |
       v
ESP32 Firmware
```

Responsibilities:

### Scene Recognition

- Identify scene labels.
- Produce confidence information.
- Publish scene observations.

### Scene Stabilizer

- Maintain scene persistence.
- Identify dominant scene.
- Apply hysteresis and confirmation logic.

### Decision Engine

- Determine scene semantics.
- Map scene/environment context to a scent profile.
- Preserve existing prioritization behaviour.

### Scent Experience Manager

- Handle scene entry.
- Handle sustained-scene refresh.
- Handle scent transitions.
- Manage purge sequencing.
- Manage cooldowns.
- Enforce exposure budget.
- Handle pending target changes.

### Scent Scheduler

- Schedule validated scent actions.
- Sequence valve and fan operations.
- Prevent overlapping or conflicting actuator commands.

### Device Controller

- Execute hardware commands.
- Process acknowledgements.
- Handle communication errors.
- Confirm safe output states.

### ESP32

- Operate physical outputs.
- Enforce hardware-safe states.
- Fail closed on communication or controller faults as designed.

The SEM must not directly manipulate GPIO or serial communication.

Reuse existing modules and interfaces wherever possible.

# 6. State machine

Implement these logical states:

```text
IDLE
CONFIRMING
ENTRY_RELEASE
SUSTAINING
REFRESH_RELEASE
TRANSITION_PENDING
PURGING
DEVICE_FAULT
```

Expected transitions:

```text
IDLE
  -> CONFIRMING
  -> ENTRY_RELEASE
  -> SUSTAINING

SUSTAINING
  -> REFRESH_RELEASE
  -> SUSTAINING

SUSTAINING
  -> TRANSITION_PENDING
  -> PURGING
  -> ENTRY_RELEASE
  -> SUSTAINING

TRANSITION_PENDING
  -> SUSTAINING (candidate rejected)

PURGING
  -> PURGING (latest target updated)
  -> ENTRY_RELEASE (purge complete and target valid)

Any active release state
  -> DEVICE_FAULT (device failure)

Any active state
  -> IDLE (unknown/menu/loading or safety stop;
            also gate-off soft-reset on a failed tracked action —
            amendment 2026-12-30, D-018 item 17 / REV-2, which makes the
            ENTRY_RELEASE and REFRESH_RELEASE -> IDLE edges explicit)
```

Use explicit transition validation.

Avoid scattered state mutations across unrelated modules.

# 7. Adaptive refresh rules

A refresh is allowed only when all required conditions are true:

```python
refresh_eligible = (
    current_scene_is_stable
    and current_scene_confidence >= minimum_confidence
    and scene_has_not_changed
    and refresh_cooldown_elapsed
    and exposure_budget_available
    and device_is_healthy
    and not in_menu
    and not in_loading_screen
    and not paused
)
```

Additional requirements:

- Count completed releases, not merely scheduled releases.
- Cancel a pending refresh when a scene transition begins.
- Do not issue duplicate refresh commands for the same eligibility window.
- Reset or update refresh tracking appropriately when a new scent experience begins.
- Enforce a global exposure budget in addition to per-scene cooldown.
- Ensure refresh cannot continue indefinitely.

# 8. Purge behaviour

Purge must be represented as an explicit operation.

It must not be implemented as an arbitrary delay in the scene recognition code.

Expected sequence:

```text
STOP_PREVIOUS_SCENT
       |
       v
CONFIRM_OUTPUT_OFF
       |
       v
START_NEUTRAL_AIRFLOW
       |
       v
PURGE_DURATION
       |
       v
STOP_OR_ADJUST_PURGE_FAN
       |
       v
VERIFY_LATEST_TARGET
       |
       v
START_NEW_SCENT
```

The actual fan behaviour depends on the final mechanical design.

Important:

If the fan continues drawing air through the previous scent cartridge after its valve closes, the purge may continue carrying residual fragrance.

The physical diffuser may require a neutral-air bypass or another method of isolating the scent cartridges.

Do not claim that the purge removes all residual scent.

For the current software phase, implement the purge as a configurable, testable sequence using the existing simulated device interface.

For physical hardware validation, measure actual residual scent and airflow.

# 9. Proposed data contracts

Adapt these contracts to existing SceneSense naming and event conventions.

Do not introduce duplicate event types unnecessarily.

## Scene event

```json
{
  "scene_id": "forest",
  "confidence": 0.91,
  "timestamp": 1798650000.0,
  "stable": true,
  "environment_tags": ["vegetation", "outdoor"]
}
```

## Scent profile

```json
{
  "scene_id": "forest",
  "scent_id": "pine",
  "channel_id": 1,
  "entry_duration_seconds": 2.0,
  "refresh_duration_seconds": 1.0,
  "refresh_interval_seconds": 300
}
```

## Scent action

```json
{
  "action_id": "unique-action-id",
  "action_type": "entry_release",
  "scene_id": "forest",
  "scent_id": "pine",
  "channel_id": 1,
  "duration_seconds": 2.0,
  "priority": "normal",
  "reason": "confirmed_scene_entry"
}
```

## Transition action

```json
{
  "action_id": "unique-action-id",
  "action_type": "transition",
  "from_scene": "forest",
  "to_scene": "rain",
  "from_scent": "pine",
  "to_scent": "petrichor",
  "strategy": "purge",
  "purge_duration_seconds": 8
}
```

Ensure action IDs and duplicate handling follow the existing device protocol.

# 10. Safety and failure handling

Implement the following:

- All scent outputs must be OFF on application startup until the device safe state is established.
- Stop scent release on device error.
- Stop scent release on communication failure.
- Do not replay stale scent commands blindly after reconnect.
- Cancel pending refresh when a transition starts.
- Reject invalid scent channels.
- Prevent simultaneous scent activation in the first product version.
- Enforce maximum release duration.
- Enforce cumulative session exposure limits.
- Ensure a single action cannot bypass safety constraints.
- Treat missing device acknowledgement as an unsuccessful action.
- Do not report a release as completed until device execution is confirmed.
- Amendment (2026-12-30, D-018 item 17, whole-branch review REV-2): when
  fault gating is disabled (`safety.disable_on_device_error: false`), a
  failed tracked action soft-resets SEM scheduling and returns to IDLE —
  SEM must not wedge mid-release nor re-fire a failed exit stop without a
  fresh debounce window. The DEVICE_FAULT path with gating on is unchanged.

The fan must follow a defined safe policy during faults. Do not assume that leaving it running indefinitely is safe.

# 11. Testing requirements

Use deterministic unit tests with a simulated clock.

Avoid tests that depend on real sleeping or arbitrary wall-clock delays.

## Required scenarios

| ID | Scenario | Expected result |
|---|---|---|
| SEM-001 | Initial forest entry | Confirm then entry burst |
| SEM-002 | Forest persists | No continuous release |
| SEM-003 | Refresh interval reached | One refresh if eligible |
| SEM-004 | Refresh cooldown active | No refresh |
| SEM-005 | Forest to rain | Stop, purge, then rain |
| SEM-006 | Forest to rain to snow during purge | Skip rain; activate latest confirmed target |
| SEM-007 | Transition rejected | Stay in previous scene |
| SEM-008 | Unknown scene | Stop scent |
| SEM-009 | Menu detected | Stop scent |
| SEM-010 | Loading detected | Stop scent |
| SEM-011 | Exposure budget exhausted | No refresh |
| SEM-012 | Device error | Enter fault state |
| SEM-013 | Device disconnect during release | Safe handling; no new release |
| SEM-014 | Device reconnect | Verify safe state before resuming |
| SEM-015 | Duplicate event | No duplicate physical release |
| SEM-016 | Application restart | Do not replay stale release |
| SEM-017 | Invalid configuration | Reject invalid settings |
| SEM-018 | Multiple candidate transitions | Only latest confirmed target proceeds |

Add integration tests using the existing simulated ESP32 transport.

Extend Wokwi tests only where real firmware behaviour is involved.

Do not duplicate host-side business logic in firmware just to make the simulation pass.

# 12. Implementation phases

## Phase A — Current development phase

Implement:

- SEM module and interfaces.
- State machine.
- Scene entry handling.
- Adaptive refresh scheduling.
- Purge sequencing.
- Pending target replacement.
- Cooldown and exposure-budget enforcement.
- Error and reconnect handling.
- Configuration.
- Unit tests.
- Integration tests.
- Simulated transport validation.
- Documentation.

All timing values must be configurable.

## Phase B — Physical hardware available

Validate and tune:

- Valve activation and release timing.
- Actual fan airflow.
- Neutral-air purge effectiveness.
- Cartridge isolation.
- Residual scent.
- Release consistency.
- Fan noise.
- Physical transition timing.
- User comfort and exposure.

Update configuration defaults only after measurements and controlled testing.

## Phase C — Product refinement

Potential later features:

- Subtle, Balanced and Immersive profiles.
- User-configurable refresh frequency.
- Game-specific scent profiles.
- User preference learning.
- More advanced scent composition.
- Additional environmental event semantics.

Do not implement these as part of the initial SEM task unless required by existing product scope.

# 13. Definition of done

- [x] Existing architecture inspected.
- [x] SEM module implemented with clear boundaries.
- [x] Existing Decision Engine integration preserved.
- [x] Entry burst works.
- [x] Adaptive refresh works.
- [x] Refresh cooldown works.
- [x] Purge transition works.
- [x] Pending target updates work.
- [x] No simultaneous scent activation.
- [x] Device faults handled safely.
- [x] Exposure budget enforced.
- [x] Configuration is validated.
- [x] Unit tests pass.
- [x] Integration tests pass.
- [x] Existing tests remain passing.
- [x] Wokwi validation updated where applicable.
- [x] Documentation updated.
- [x] Physical calibration items documented as pending.

Verification level (2026-12-30, PM gate): behavioral items are implemented,
unit-tested (FakeClock, deterministic) and integration-tested against the
simulated transport; the Wokwi SIM-013 addition is verified by the CI wokwi
job. NOTHING in this list is physically verified — all timing values are
development-only defaults pending Phase B hardware validation (issue #20).
Evidence: full suite 618 passed / coverage 94.06% (gate ≥87); ruff check +
format clean repo-wide; `DecisionEngine` and `tests/unit/decision/` untouched;
`firmware/` untouched.

# 14. Claude Code execution instructions

Before implementation:

1. Inspect the existing repository.
2. Read project instructions and architecture documentation.
3. Inspect Decision Engine, Scene Stabilizer, event bus, scheduler and device-controller interfaces.
4. Inspect the ESP32 protocol and existing Wokwi tests.
5. Identify existing functionality that already satisfies parts of this specification.
6. Produce a concise implementation plan and list of affected modules.
7. Identify conflicts with current implementation.

Then:

1. Create a GitHub issue for the Scent Experience Manager feature.
2. Break it into implementation and testing tasks.
3. Use the existing PM agent to review the specification and implementation plan.
4. Implement the feature in the appropriate branch.
5. Add tests as part of implementation.
6. Run relevant tests and existing regression suites.
7. Update documentation.
8. Open a PR with test evidence.

Do not create duplicate modules or replace existing working architecture without justification.

Ask the user only when a critical product or hardware decision cannot be resolved from the repository.

Do not claim physical validation for simulated behaviour.

## Required completion report

Report:

- GitHub issue number and title.
- Modules created or modified.
- Architecture decisions.
- Tests executed and results.
- Wokwi results.
- Known limitations.
- Physical validation still pending.
- Recommended next implementation step.

Clearly distinguish implemented, unit-tested, integration-tested, Wokwi-tested and physically verified behaviour.