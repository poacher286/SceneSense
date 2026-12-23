STATUS: APPROVED

# SS-012 Mixture Decision Semantics Design

**Date:** 2026-12-23 · **Status:** APPROVED (owner, 2026-12-23) · **Builds on:** SS-011 (2026-12-12, shipped: active-scene-set tracking, Goal 4 secondary fires) — evolves SS-011's settled emission rule and the SS-007 decision rules as described below; D-010 (warm rejection) and D-009 (vocabulary gate) constraints preserved. SS-010 (capture hardening) is unaffected — the frame feed stays ~10 Hz.

## Intent and why

SS-011 made recognition mixture-aware (per-label score vectors, an active scene set, enter/exit hysteresis, Goal 4 secondary fires), but the decision layer on top still treats "label entered" as a binary fact and emits static bursts. Three gaps are recorded in the repo:

1. **Intensity never tracks the scene.** Every fire uses the mapping's static intensity (`_resolve_scent`, app/decision/decision_engine.py); a light drizzle and a downpour smell identical. PHASE2-SCOPE deferred confidence-modulated intensity to Phase 3 "since it is only meaningful with hardware (#20) and UX" — this design deliberately front-runs that deferral: the software contract is defined now, hardware gates only implementation.
2. **Mixtures can starve each other.** The cooldown keys on scent; a scene whose scent is in cooldown is silently dropped (D-009's recorded finding: a firing label sharing a cartridge starves under the shared 15 s cooldown). There is no priority and no deferral.
3. **Gradual drift inside the set is silent.** Rank flips publish nothing by design (SS-011 anti-flicker), so dominance can shift substantially with no re-announcement until a label enters or exits.

The owner asked for all three as one decision-layer design (2026-12-23) and chose Approach A. A second reason to do it now: the ESP32 firmware (#20) is unbuilt — the event contract defined here is what the firmware will implement, and defining it later means re-plumbing. Landing this redesign also satisfies D-009 reopen condition 2 ("the multi-label / gradual-scene decision redesign lands"), making the Beach/Cave vocabulary gate re-runnable at the owner's discretion — that is a separate decision, not automatic.

## Goals

1. **Intensity tracks presence:** `ScentTriggered.intensity` reflects how strongly the scene is present (measured window-average score), not only the per-mapping constant.
2. **No silent starvation:** competing fires are ordered by explicit priority; a cooldown-suppressed fire is deferred and re-evaluated on later events instead of silently dropped while its scene stays active.
3. **Drift is audible:** a dominance shift beyond a margin band re-announces (with its own hysteresis), giving the layer a chance to re-anchor and modulate.
4. **Complete contract for #20:** additive event fields so the firmware can later do presence-aware sequencing/blending without host re-plumbing; the wire protocol and `SerialController` stay unchanged (intensity/duration already flow to `build_activate`).
5. **Preserved:** SS-011's anti-flicker contract (boundary noise → silence), SS-007 rules (validation, per-scent cooldown, duplicate suppression), SS-010 latency criteria and the performance-budget tests, the enter/exit thresholds (sh_1's +0.0032 margin is the binding constraint — D-004/D-010), the published score vector (D-010 dilution semantics; the #79 gate numbers stay valid), local-first, zero new dependencies, no extra forward passes.

## Non-goals

- No vocabulary expansion (labels stay Forest, Rain, Ocean, Snow, Fire — D-009 gate).
- No hardware blending / simultaneous multi-scent (#20 + Phase 4); software emits sequential commands, and the mixture rides in events for later firmware work.
- No changes to the AI engine, prompts, or the published score path (D-010 sink mechanics untouched — this design triggers no gate re-run by itself).
- No owner scent/cartridge assignment changes (D-008: assignment stays the owner's call; the mechanism ships with priorities unassigned).
- No new threads or timers in the decision engine (it stays event-driven and single-threaded as today).
- No UI work (the settings window is untouched; a dashboard is a separate item).

## Anti-goals

- Flicker returning: every new emission rule carries hysteresis; alternating boundary noise must still produce zero events (the SS-010 tuning contract carries over to the drift band).
- Breaking SS-007 decision rules or the per-scent cooldown semantics (the cooldown stays scent-keyed, 15 s default).
- Event spam: drift re-announcement is bounded by the δ band and anchor re-setting, never per-frame.
- Changing the enter/exit thresholds or the published score vector (D-004 sh_1 margin; D-010 dilution contract).
- Committing calibration assets or copyrighted game renders to the repo (local-only discipline continues).

## Constraints

- Python 3.12; stdlib + existing dependencies (numpy / opencv-python / mss / PyYAML / PySide6); torch/transformers stay inside the AI path, which this design does not touch.
- Inference budget: reuse the window-average score vector the stabilizer already computes; no additional encoder passes.
- Config additions must sync `DEFAULT_CONFIG` (config/loader.py) and `config.yaml` (drift guard, SS-008 D2); validation follows the existing stabilizer/decision sections (loader.py:277+).
- Stabilizer and decision engine run on the AI thread (EventBus dispatches synchronously); state machines stay single-threaded, no new locks, nothing blocking.
- `tests/integration/test_performance_budget.py` criteria hold (SS-008 <500 ms vote phase, SS-010 overrun rule).
- Device layer: `SerialController` requires only the `scent`/`intensity`/`duration` keys (serial_controller.py:43) and ignores unknown payload keys — additive optional fields are safe.

## Approaches (considered)

- **A. Amplitude enrichment on the existing skeleton (chosen — owner: "go with A").** Keep the event-driven fire skeleton; add (1) an intensity modulation by a presence scale computed from the window-average scores at fire time, (2) priority ordering plus bounded deferral with re-evaluation on later events for cooldown-suppressed fires, (3) dominance-drift emission in the stabilizer with its own margin-band hysteresis, flowing through the existing primary rules.
- **B. Continuous decision stream.** Publish on every meaningful change; rate-limit in the decision engine. Rejected: set-change-only emission and the unanimous quorum exist precisely because per-frame emission oscillates on boundary noise (SS-011 Ruling 1; the SS-010 tuning contract). The safe variant (publish only on band crossings) is Approach A's drift rule with extra machinery; the full variant resurrects the flicker anti-goal.
- **C. Firmware-side blending.** Software stays as-is; the payload carries the mixture and the ESP32 sequences it. Rejected: it delivers none of the three behaviors asked for now (intensity tracking and drift are software-side), and #20 is hardware-gated.

## Design

### Stabilizer (app/stabilizer/scene_stabilizer.py) — dominance-drift emission

- The active set stays exactly as shipped (one window, unanimous enter/exit, set-change-only emission). One rule is added: **when the active set is unchanged but window-average dominance shifts beyond `dominance_margin` (δ), publish an event carrying the new primary with empty `entered`/`exited`** — a *drift event*.
  - Rule: at a window update where `entered` and `exited` are both empty and the set is non-empty, if some label L ≠ current primary has `avg[L] >= avg[primary] + δ`, publish a drift event with primary = the highest-scoring active label (existing tie-break) and re-anchor the δ reference to it. *(Settled — flagged for approval)*
  - Hysteresis: after publishing, the anchor is the new primary; a further crossing requires another δ-sized swing, so within-band wobble publishes nothing. δ is evaluated on the same 3-frame window averages enter/exit use — the noise-robustness discipline carries over.
  - A drift event is a `StableSceneDetectedEvent` with `entered=()`, `exited=()`; the payload dict and dataclass gain `dominance_shift: bool = False` so consumers can distinguish drift events. *(Settled — flagged for approval; additive field, backward compatible)*
  - This amends SS-011's settled emission rule ("a primary-only change publishes nothing") with owner sanction: the owner's all-three mandate includes audible drift. The anti-spam rationale that produced the old rule (rank wobble on genuinely mixed scenes) is handled by δ plus anchor re-setting instead of by silence.
- Enter/exit thresholds, window semantics, warmup, the empty-set clear path, and degraded-inference behavior: unchanged.

### Decision engine (app/decision/decision_engine.py) — modulation, priority, deferral

**Intensity modulation:**
- At fire time, compute a presence scale for the fired scene from the event's window-average score: `scale = clamp((avg − ramp_start) / (saturation − ramp_start), 0, 1)`. The effective intensity is `base × (floor + (1 − floor) × scale)`, where `base` is the mapping's `intensity` (or `default_intensity` when omitted — existing behavior).
- Requirement: `ramp_start` must equal the stabilizer's enter threshold (single source of truth — builder's call whether it rides in the event payload or is mirrored as a config leaf; a mirrored leaf must be drift-guarded and validated against divergence). *(Settled — flagged for approval)*
- The mapping `intensity` stays the per-scent perceptual constant (Smoke 0.50 vs ColdMint 0.25 keeps its meaning); modulation scales it. Sink dilution legitimately lowers presence scale on UI-heavy frames — consistent with D-010's spirit — and calibration target 3 verifies true scenes with overlays are not unfairly penalized.
- The fire payload keeps `intensity` (effective value) and gains an optional `presence` key carrying the raw scale (0..1) — observability plus the #20 blending contract. `SerialController` ignores unknown keys. *(Settled — flagged for approval)*

**Priority + deferral (arbitration):**
- `scene_mappings` entries gain an optional `priority` (int, default 0; higher fires first). Within-event secondary ordering becomes (priority desc, score desc, name asc), replacing pure score-desc. Ties at the default reproduce today's ordering exactly. The shipped `config.yaml` carries no priority keys: the mechanism ships tested, assignment is the owner's later call (D-008 lineage). *(Settled — flagged for approval)*
- **Deferral is path-agnostic** *(settled in builder-check triage — flagged for approval)*: ANY fire suppressed by the per-scent cooldown — a Goal-4 secondary fire or a primary-path fire (scene promoted, or menu re-entry within cooldown) — adds its scene to a **bounded pending list** instead of vanishing. The motivating cases are both paths: a secondary whose scent is cooling (D-009's shared-cartridge starvation) and a scene promoted to primary whose scent a recent fire of the same cartridge blocks.
- The pending list holds **one entry per scene** (scene + scent + resolved values; cap ~8, oldest dropped on overflow); a re-suppressed scene updates its existing entry rather than stacking.
- Pending entries are re-evaluated on every subsequent stable event (set-change or drift). An entry becomes eligible when **its scene is still active** (primary status is irrelevant — a pended scene that is or later becomes primary keeps its pending entry) **and the cooldown has lifted**. Eligible entries fire in (priority desc, insertion order) and **re-fire through a direct scent channel**: `ScentTriggered` is published without routing through the primary path — no SceneChanged, no dedup. The scene was already announced when it entered or was promoted; the late fire is scent-level recovery, not a re-announcement, so `ignore_duplicates` never gates it (dedup keeps governing scene-change announcements exactly as shipped).
- Two pending entries sharing one scent are gated uniformly by the cooldown at fire time: the first fires and anchors; the second stays pending for a later event. (Whether distinct scenes *should* share a scent is D-008 assignment territory, unchanged by this design.)
- A pending entry **expires when its scene exits**; the whole list clears when the active set empties (menu/loading return = fresh transition, consistent with SS-011 Ruling 2). No timers: drift events supply re-evaluation ticks. A perfectly static scene keeps the lower-priority scent deferred — the cartridge is honestly occupied by the higher-priority fire.

### AI engine / published path — unchanged

`_classify`, prompts, sink mechanics, and dilution semantics are untouched (D-010). The #79 gate numbers (warm any-label 11/16, Fire 1/16, GT identical) remain the recorded baseline; nothing in this design changes scores.

### Config (config/loader.py + config.yaml)

- `stabilizer.dominance_margin` (δ): float 0..1, tentative default 0.10 (calibration target). Validation follows the `scene_enter_threshold` pattern.
- `decision.intensity_floor`: float 0..1, tentative default 0.6 (calibration target).
- `decision.intensity_saturation`: float above the enter threshold, tentative default 0.75 (calibration target) — the score at which the presence scale reaches 1.
- `_entry_problem` (mapping validation) extends: optional `priority` must be an int (any sign; default 0).
- All new keys sync `DEFAULT_CONFIG` and `config.yaml` (drift guard). The ramp start rides in the payload (see above) — no second enter-threshold config key unless the builder chooses the mirrored-leaf mechanism, in which case it is drift-guarded and divergence-validated.

### Device / firmware contract (#20 byproduct)

- Wire protocol unchanged: `activate` keeps carrying cartridge, intensity 0..100 (SerialController already maps 0..1 → 0..100), duration.
- Host-side ordering: priority defines fire order; distinct scents never contend beyond serial-queue sequencing (queue max 32, oldest-dropped — unreachable at ≤5 labels per event).
- Same-scent contention: cooldown suppression plus deferral replaces the silent drop; the firmware never sees two activates for one cartridge inside the cooldown window.
- Future blending: the optional `presence` field plus drift events give #20 everything needed for presence-aware sequencing or blending without host re-plumbing. Simultaneous blending remains Phase 4.

### Calibration and tests

- **Shipped-test migration (sanctioned by the builder check):** the drift rule changes two committed tests' exact event lists — `test_rank_flip_inside_set_emits_nothing` (a bounded drift publication now fires mid-stream once one label's window average crosses another's + δ) and `test_crossfade_events` (one extra bounded drift publication mid-crossfade). Path-agnostic deferral changes two more: `test_menu_reentry_within_cooldown_fires_scene_change_not_scent` and `test_shared_cooldown_spans_primary_and_secondaries` keep their suppression-at-the-moment behavior but gain a deferred re-fire outcome on later events. The alternating-noise robustness test survives untouched (the active set stays empty, so the drift check never runs).
- **CI (committed):** score-stream tests in the established precedent style (tests/unit/stabilizer/test_scene_stabilizer.py, tests/unit/decision/, tests/integration/):
  - Drift band: zero publications within the band; exactly one per crossing; anchor re-setting; alternating boundary noise still produces zero events (SS-010 contract carries over).
  - Intensity: monotonic ramp (floor at ramp start, 1.0 at saturation), unchanged mapping base, `presence` key present and bounded.
  - Priority: priority-desc ordering beats score order; ties preserve score-desc then name.
  - Deferral: cooldown suppression → pending → re-fire on a later event after expiry; expiry on scene exit; clear on empty set; cap drops oldest.
  - Drift event → primary path: SceneChanged fires, the scent fire respects cooldown, dedup applies.
  - Config validation + drift-sync tests for the new keys.
- **Calibration run (local, unattended, 37-asset library at `C:/Users/poach/scenesense-calibration/` + crossfade replays):** choose δ, floor, saturation against targets: (1) **same-label multi-asset sequences** (several labeled renders of one scene replayed back-to-back as one scene) produce zero drift publications — within-scene asset-to-asset score variation must stay inside the band. A single static render is vacuous for this target (constant window averages can never cross), so sequences must vary assets. The dominance-crossing stress for δ comes from the crossfade replays (target 2): δ must be large enough that within-scene wobble never crosses the band and small enough that genuine gradual shifts do; (2) crossfade replays produce set-change emissions as today plus bounded drift publications; (3) intensity ordering is sensible across the library (a stronger presence scores higher, overlays do not unfairly penalize true scenes); (4) published score sums are unchanged versus the pre-design baseline (dilution untouched).
- **User-present display session** (SS-011 precedent): crossfade + mixed-scene E2E through the running app with a throwaway harness (not committed).

## Success criteria

1. The same scene replayed at strong vs weak presence produces measurably different intensities (calibrated, monotonic).
2. Same-scent contention: the second scene fires via deferral once the cooldown lifts and the scene is still active — it never silently vanishes while active.
3. Dominance drift beyond δ re-anchors primary (SceneChanged) with bounded publications; within-band wobble publishes nothing.
4. Shipped contracts hold: alternating noise → zero events; enter/exit thresholds untouched; published scores untouched (#79 gate baseline stands); SS-007 rule tests pass against the adapted payload; performance-budget tests green.
5. `SerialController` and the wire protocol unchanged; full suite + lint green.

## Decisions made in conversation

From the owner (2026-12-23):
- All three gaps (intensity tracking, arbitration, drift), as one decision-layer design.
- Approach A chosen ("go with A").

Settled by the designer during drafting — **all flagged for approval; the owner may veto any:**
- Drift events flow through the existing primary rules (re-fire bounded by the same per-scent cooldown) rather than a separate modulation-only channel.
- Priorities ship unassigned (all default 0 — today's ordering preserved exactly); assignment is the owner's later call.
- Deferral is event-driven only (no timer thread); the pending list is bounded, expires on scene exit, and clears on empty-set clear.
- Intensity = mapping base × (floor + (1 − floor) × presence scale), an absolute ramp from the enter threshold to a calibrated saturation; the mapping intensity stays the per-scent perceptual constant.
- Payload additions are optional and additive: `dominance_shift` flag, `presence` scale, ramp-start single-sourcing (mechanism left to the builder).
- All numeric defaults are tentative pending the calibration run.

Settled by the designer during builder-check triage — **all flagged for approval; the owner may veto any:**
- Deferral is path-agnostic (primary-path and secondary suppressions both pend) and pending re-fires go through a direct scent channel — no SceneChanged, no dedup gate, cooldown re-checked at fire time. A suppressed fire for a scene that stays active recovers once the cooldown lifts; the late fire is scent-level recovery, not a re-announcement.
- Pending list: one entry per scene (re-suppression updates); eligible entries fire in (priority desc, insertion order); two pendings sharing a scent are gated uniformly by the cooldown (whether distinct scenes should share a scent stays a D-008 assignment decision).
- Calibration target 1 reworded: static single-render replays are vacuous for the drift test; same-label multi-asset sequences carry the within-scene stress, crossfade replays carry the dominance-crossing stress for δ.
- Four shipped tests change their exact event lists under the amended rules (named in Calibration and tests); the moment-of-suppression behavior they pin is unchanged.

## Left to the builder (plan phase)

- Exact δ / floor / saturation constants after the calibration run.
- Pending-list data structure and drift-anchor bookkeeping details.
- Ramp-start mechanism: payload-carried value vs drift-guarded mirrored config leaf.
- Test migration/extension specifics for the adapted payload and the amended emission rules (four shipped tests change — see Calibration and tests).
- A short edge-case enumeration pass on the pending list before tests are written (e.g., fires suppressed during window warmup).