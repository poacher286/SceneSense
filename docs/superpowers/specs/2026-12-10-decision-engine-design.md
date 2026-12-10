# Spec: Decision Engine — Scent Trigger Rules (Bus-Only)

**Date:** 2026-12-10  
**Author:** SceneSense Development Team — Generated with Claude Code  
**Spec ID:** SS-007 (SS-006 is taken by `SCENE_STABILIZER.md` per the SS-005 Q3/H1 renumbering; SS-007 verified as the next free ID on 2026-12-10)  
**Related:** `docs/implementation/DECISION_ENGINE.md`, `docs/implementation/SCENT_MAPING.md`, SS-005 spec (2026-12-10-boot-repair-and-pipeline-wiring-design.md), `docs/hardware/PROTOCOL.md` (deferred)

---

## Project Overview

Implement the decision engine: the rule layer that consumes stabilized scene events from the bus and decides when a scent should fire — publishing `SceneChangedEvent` on real scene transitions and `ScentTriggered` (scene → scent, intensity, duration) subject to per-scent cooldown. This is the last missing link in the Phase 1 pipeline: capture → AI → stabilizer → bus is wired and smoke-verified (SS-005); the decision engine is what turns "the screen shows a forest" into "emit a scent request".

**Why this exists:** `StableSceneDetectedEvent` is published today and nothing consumes it. The only `ScentTriggered` subscriber is a no-op lambda "for metrics" (`bootstrap.py:126-132`). The two design docs (`DECISION_ENGINE.md`, `SCENT_MAPING.md`) already prescribe the rules and the mapping table; this spec implements them, scoped to the bus only — no device code.

**Scope decision (user, 2026-12-10):** bus-only. The device/serial path (SerialController, PROTOCOL.md commands, ESP32 firmware) stays deferred to a later workstream.

---

## Background: Verified Current State

All facts below verified against `main` @ 5819b32 on 2026-12-10.

| # | Location | Fact |
|---|----------|------|
| 1 | `app/stabilizer/scene_stabilizer.py:116-122` | Stabilizer publishes `StableSceneDetectedEvent` as a **dict** payload `{"scene": str, "confidence": float, "votes": int, "timestamp": datetime}` — and only when the dominant scene changes (`:103`) |
| 2 | `app/events/event_bus.py:93-150` | `publish(event_name: str, data: dict, metrics: bool = True)`; subscriber exceptions are caught, ERROR-logged, and collected (`:114-120`) — one bad subscriber never kills the publisher or the pipeline; publishing with no subscribers logs a warning and returns an error string (`:107-109`) |
| 3 | `app/bootstrap.py:126-132` | No-op `ScentTriggered` subscriber pinned via `ScentTriggered.__name__` (bus string has **no** "Event" suffix) |
| 4 | `app/bootstrap.py:162-196` | `initialize_stabilizer()` is the house pattern for optional modules: lazy import, try/except → `self.stabilizer = None`, unconditional subscribe so degraded boots don't spam "no subscribers" (`:175-177`), DEGRADED banner (`:58-61`) |
| 5 | `app/ai/ai_engine.py:51` | Placeholder AI emits exactly `["Forest", "Ocean", "Rain", "Fire", "Snow"]` — a 1:1 match with the `SCENT_MAPING.md` table, so the engine is exercisable end-to-end today without real CLIP |
| 6 | `app/domain/scene.py:18-28` | `StableSceneDetectedEvent` frozen dataclass exists; its docstring already reads "→ Decision Engine" |
| 7 | `app/events/events.py:19-31` | `SceneChanged(previous_scene, current_scene)` is defined but marked "not yet published"; `ScentTriggered(scene: str)` carries no intensity/duration yet |
| 8 | `app/decision/__init__.py` | Module directory exists, `__init__.py` is empty — the slot is reserved |
| 9 | `app/device/serial_controller.py` | 16-line shell (logger + crash_reporter only); no subscribe/send code |
| 10 | Docs conflict | `DECISION_ENGINE.md` names outputs `SceneChangedEvent` + `ScentRequestedEvent(scent, intensity, duration)`; the code already pins the string `"ScentTriggered"` (fact 3). `DECISION_ENGINE.md` also configures defaults `default_intensity 0.40 / default_duration 2.5` while `SCENT_MAPING.md` says `0.35 / 2.0` |

---

## Requirements

### Functional Requirements

#### FR1: Consume stable scenes
**Given:** a booted app with the decision engine initialized  
**When:** `StableSceneDetectedEvent` is published on the bus  
**Then:** the engine processes the dict payload (`scene`, `confidence`, `votes`, `timestamp`) via its bus callback.

#### FR2: Rule pipeline
The engine applies, in order, per `DECISION_ENGINE.md`:
1. **Validate:** `scene` is a non-empty string present in the configured `scene_mappings`. Missing/invalid/unknown scene → DEBUG/WARNING log + ignore (never crash, never emit).
2. **Duplicate:** scene equals the engine's current scene → ignore (when `ignore_duplicates` is true, the default). With the flag false the scene is re-evaluated, not dropped — but it is still not a transition (see D3).
3. **Transition:** scene differs from current (including the first-ever scene, where current is `None`) → accepted transition.
4. **Map:** resolve `scene_mappings[scene]` → `{scent, intensity, duration}` (falling back to `default_intensity`/`default_duration` when a mapping entry omits them).
5. **Cooldown:** if the resolved scent fired within `cooldown_seconds` (default 15, monotonic clock), suppress the `ScentTriggered` publish — the transition itself still stands (see D3).

#### FR3: Publish scene changes
On every accepted transition the engine publishes `"SceneChangedEvent"` with dict payload:
```python
{"previous_scene": str | None, "current_scene": str, "timestamp": datetime}  # UTC
```
The `SceneChanged` dataclass in `events.py` finally gets published; its "not yet published" docstring is updated.

#### FR4: Publish scent triggers
When a transition passes the cooldown gate, the engine publishes `"ScentTriggered"` with dict payload:
```python
{"scene": str, "scent": str, "intensity": float, "duration": float, "timestamp": datetime}  # UTC
```
The bus string stays `"ScentTriggered"` (existing pin wins over the docs' `ScentRequestedEvent` — see D2). The `ScentTriggered` dataclass gains `intensity`/`duration` fields **with defaults** (backward-compatible, D7 pattern from SS-005).

#### FR5: Per-scent cooldown
Cooldown is keyed by resolved **scent** (not scene): `Forest→Pine`, then `Rain→Petrichor`, then `Forest→Pine` again within the window suppresses only the second Pine. Cooldown state is in-memory (docs: no persistence).

#### FR6: Mapping configuration
`config/loader.py` gains a `"decision"` section carrying the `SCENT_MAPING.md` table verbatim (Forest→Pine 0.35/2.0, Rain→Petrichor 0.45/3.0, Ocean→SeaBreeze 0.30/2.0, Snow→ColdMint 0.25/2.0, Fire→Smoke 0.50/2.0) plus `cooldown_seconds`, `ignore_duplicates`, `default_intensity`, `default_duration`. At init, mapping entries with invalid `scent` (empty/non-str), `intensity` (outside 0.0–1.0), or `duration` (≤ 0) are WARNING-logged and skipped; the engine runs with the valid remainder.

#### FR7: Bootstrap wiring
`Bootstrap.initialize_decision_engine()` mirrors `initialize_stabilizer()`: lazy import, try/except → `self.decision = None`, **unconditional** subscribe of a `_handle_stable_scene` guard that no-ops when degraded. The ready banner names every degraded component (see D9). The existing no-op `ScentTriggered` subscriber is left untouched.

#### FR8: Events module updated
`app/events/events.py`: `ScentTriggered` gains `intensity: float = 0.40`, `duration: float = 2.5` (defaults per D8); docstrings document the exact bus payload shapes per D2 convention.

### Non-Functional Requirements

- **NFR1:** O(1) dict lookups per event, < 1 ms (docs target); no I/O in the hot path.
- **NFR2:** Log-and-continue: no engine failure may crash the pipeline (bus subscriber isolation + degraded boot).
- **NFR3:** Deterministic and testable: injectable clock (`now_fn`), no sleeps or wall-clock dependence in cooldown tests.
- **NFR4:** All 117 existing tests remain passing; new tests per Success Criteria.
- **NFR5:** Stdlib only — no new dependencies.
- **NFR6:** Runs single-threaded by construction (synchronous bus on the pipeline thread) — introduces no locks and no threads.

---

## Design Decisions

### D1: One class, isolated rule methods (user picked "go with A")
**Option A:** a single `DecisionEngine` class (~150 lines) with small private rule methods (`_is_known`, `_is_duplicate`, `_cooldown_active`, `_resolve_scent`, …), mirroring `SceneStabilizer`'s shape.  
**Option B:** pluggable rule objects / a rule DSL.  
**Option C:** pure-function core with a stateful shell.

**Decision:** **Option A** (user, 2026-12-10). B is what `DECISION_ENGINE.md` itself defers to "Future Improvements" — no second consumer exists today (YAGNI). C fights the grain: current-scene and per-scent cooldown timers are inherent instance state per the docs. A keeps the engine testable (each rule isolated) while matching the house pattern.

### D2: Bus strings and payload shapes are pinned
Input `"StableSceneDetectedEvent"`; outputs `"SceneChangedEvent"` (new — "Event" suffix per the `SceneDetected` convention) and `"ScentTriggered"` (**no** suffix — the string is already pinned by `bootstrap.py:129` and the dataclass name; the docs' `ScentRequestedEvent` predates the code and loses). Payloads are plain dicts exactly as specified in FR3/FR4, with fresh UTC `datetime` timestamps (house convention: `scene_stabilizer.py:120`, `ai_engine.py:80`). The dataclasses in `events.py` remain documentation of shape; the bus carries dicts.

### D3: Scene state advances on every valid transition; scent emission is cooldown-gated (my interpretation — docs ambiguous)
`DECISION_ENGINE.md` lists rules in the order validate → duplicate/transition → cooldown → mapping → publish, but a *per-scent* cooldown can only be checked after mapping resolves the scent (its own rule-4 example — Forest→Pine, 5 s, Forest→Pine suppressed — requires mapping first). So the operative order is validate → duplicate → transition → **map** → **cooldown** → publish. When cooldown suppresses the scent, the transition **still stands**: `_current_scene` advances and `SceneChangedEvent` fires. Without this, the next identical event would look like a fresh transition and the cooldown clock would never start.

**Flag-off case (pinned after builder check):** with `ignore_duplicates: False`, a duplicate scene skips the drop but is **not** a transition: mapping and cooldown re-run, `ScentTriggered` may fire (cooldown-gated), and `SceneChangedEvent` does **not** fire — the scene did not change, and an X→X "change" event would misinform every future consumer (the deferred device controller above all). The stabilizer never emits consecutive duplicates (`scene_stabilizer.py:103`), so this path is reachable only via direct publishers and tests — which is why it is pinned here rather than left to accident.

### D4: Injectable monotonic clock
`DecisionEngine(..., now_fn=time.monotonic)`. Cooldowns compare `now_fn()` against per-scent fire times. Monotonic (not wall-clock): a system clock adjustment must not resurrect or permanently block a cooldown. Tests inject a fake clock — deterministic, zero sleeps (NFR3). Payload timestamps remain human-readable UTC datetimes (D2); the cooldown clock and payload timestamps are deliberately different sources.

The cooldown timer anchors to the scent's **last actual emission**; a suppressed attempt does not reset it (otherwise continuous flicker between two mapped scenes would suppress the second scent forever).

### D5: Mappings live in the loader.py config dict (deviation from SCENT_MAPING.md)
`SCENT_MAPING.md` planned a YAML mapping file. The house config pattern is the `ConfigLoader` dict (`config/loader.py`, stabilizer section precedent), and YAML file loading is itself an unbuilt TASKS #2 item. Decision: the mapping table ships as a `"decision"` config section; the YAML-file idea is noted as a future deviation-closure, not built now.

### D6: Defaults conflict resolved toward DECISION_ENGINE.md (my call)
`DECISION_ENGINE.md` configures `default_intensity 0.40 / default_duration 2.5`; `SCENT_MAPING.md` says `0.35 / 2.0`. The engine's own doc governs engine config: **0.40 / 2.5**. Defaults are fallback-only (mapping entries may omit them); all five shipped mappings carry explicit values, so the conflict is inert in practice. There is **no fallback scent**: unknown scenes are ignored with a warning (FR2 rule 1), consistent with `SCENT_MAPING.md`'s `fallback_scent: null`.

### D7: Failure handling leans on existing bus isolation (no double guard)
`EventBus.publish` already catches subscriber exceptions, ERROR-logs, and continues (`event_bus.py:114-120`). The engine's callback therefore gets **no** internal try/except — a second guard would be dead code. Known limitation, accepted: an exception mid-callback can leave state half-advanced; at POC scale (5 scents, in-memory state) the next event self-corrects. Init failure follows the SS-005 Q1 degraded-boot pattern (D9).

### D8: v1 observability is logs + bus metrics; no counter API (my call)
`DECISION_ENGINE.md` sketches a metrics table (scenes processed, triggers emitted, suppressions by reason). v1 ships structured logs — INFO on accepted transitions/triggers, DEBUG on each suppression with its reason — plus the EventBus's existing per-event `publish_count` metrics, which come free. A custom counters API is deferred until something consumes it.

### D9: Degraded boot names the component (banner logic generalized)
Decision-engine init failure → ERROR log + `self.decision = None` + app continues (Q1 pattern). The ready banner becomes: `SceneSense is ready.` when nothing is degraded, else `SceneSense is ready (DEGRADED: <comma-joined component names> unavailable).` — one code path covering stabilizer-only, engine-only, and both. Existing tests assert on substrings ("SceneSense is ready.", "DEGRADED") and stay green.

### D10: Intensity scale is 0.0–1.0 here; 0–100 is the device's problem
`SCENT_MAPING.md` and the mapping table use 0.0–1.0. `PROTOCOL.md` specifies intensity 0–100 on the wire. The conversion belongs to the future device controller (out of scope); the engine never sees the 0–100 scale.

### D11: Placeholder no-op subscriber for "SceneChangedEvent" in v1 (my call — pinned after builder check)
Nothing consumes `"SceneChangedEvent"` in v1 (the device controller is deferred), and `EventBus.publish` WARNING-logs every publish with no subscribers (`event_bus.py:107-109`) — with the placeholder AI's random scenes that is noise on every transition, muddying the manual acceptance run. Bootstrap therefore adds a one-line no-op placeholder subscriber mirroring the existing `"ScentTriggered"` one (`bootstrap.py:126-132`); it also keeps bus metrics flowing, since a no-subscriber publish returns before metrics are recorded. It gets removed when the device controller subscribes for real.

### Out of scope (explicitly deferred)
- Device/serial path: SerialController stays a shell; PROTOCOL.md commands unimplemented (user scope decision: bus-only).
- ESP32 firmware.
- Rule DSL / pluggable rules (docs' own "Future Improvements"; D1).
- YAML mapping file (D5 deviation).
- Custom metrics counters (D8).
- Cooldown/state persistence (in-memory only, per docs).
- UI dashboard.

---

## Open Questions (Resolved 2026-12-10)

1. **Q1:** Scope — full device path (engine → SerialController → ESP32) or bus-only?  
   *Resolution:* **Bus-only** (user). Device work is a separate future workstream; the engine's outputs are the contract it will consume.
2. **Q2:** Approach — A (single class, isolated rule methods), B (pluggable rule objects), or C (pure-function core)?  
   *Resolution:* **A** (user: "go with A"). See D1.

3. **Builder check (fresh-eyes subagent, 2026-12-10):** returned three questions — `ignore_duplicates: False` semantics, the SS-006 ID collision (confirmed: `SCENE_STABILIZER.md:4`), and `"SceneChangedEvent"` no-subscriber warning noise. All three settled as calls in this document (D3 flag-off clause, SS-007 header, D11); none changed what gets built, so none became a user question. The check's remaining findings were builder-decidable and left as such (cooldown anchor pinned in D4; `tests/unit/decision/__init__.py`, config coercion, and wiring position left to the builder).

---

## Success Criteria

### Unit tests required (new)

- [ ] `tests/unit/decision/test_decision_engine.py`:
  - first stable scene → `SceneChangedEvent` (`previous_scene: None`) + `ScentTriggered` (Forest → Pine 0.35/2.0)
  - same scene again → no events (duplicate suppression)
  - Forest → Ocean → `SceneChangedEvent` Forest→Ocean + `ScentTriggered` SeaBreeze
  - unknown scene → no events, warning logged, engine still alive
  - cooldown: Forest → Ocean → Forest within window → both `SceneChangedEvent`s fire, second Pine suppressed; after window elapses (fake clock) → Pine re-fires
  - per-scent independence: Pine cooldown does not block Petrichor
  - `ignore_duplicates: False` → duplicate scene: no `SceneChangedEvent`, mapping + cooldown re-run, `ScentTriggered` fires only once the cooldown has elapsed (D3)
  - invalid mapping entry (intensity 1.5, duration 0, empty scent) skipped at init with warning; valid entries work
  - missing config keys → defaults applied (D6/D8 values)
- [ ] `tests/unit/test_decision_integration.py`: real `EventBus`, real engine — publish `StableSceneDetectedEvent` dicts, observe both output events with exact payload shapes; placeholder-AI labels ⊆ mapping keys holds
- [ ] `tests/unit/test_bootstrap_boot.py` additions: happy boot wires the engine (publish a stable event → `ScentTriggered` observed); degraded boot (engine factory raises) → banner names it, `app.decision is None`, stable events don't crash; banner lists all degraded components

### Acceptance checks

- [ ] Full suite green (117 existing + new); `python -m compileall -q app tests` clean; `python -m ruff check --select E9,F63,F7,F82 app tests` clean (CI gate subset)
- [ ] CI lint + test jobs green on the PR
- [ ] Manual: `python -m app.main` — with the placeholder AI (labels match mapping keys 1:1), `ScentTriggered` publishes appear in logs within ~1 minute of runtime (cooldown 15 s), no ERROR records in the happy path

---

## Files to Create/Modify

| File | Action | Reason |
|------|--------|--------|
| `app/decision/decision_engine.py` | **New** | The engine (D1: one class, isolated rule methods; D4: `now_fn`) |
| `app/events/events.py` | Modify | `ScentTriggered` += `intensity`/`duration` with defaults; `SceneChanged` docstring → published as `"SceneChangedEvent"`; payload shapes documented (FR3, FR4, FR8) |
| `config/loader.py` | Modify | `"decision"` config section: mapping table + cooldown/defaults (FR6, D5) |
| `app/bootstrap.py` | Modify | `initialize_decision_engine()`, `_handle_stable_scene()` guard, banner generalization (FR7, D9); no-op subscriber untouched |
| `tests/unit/decision/test_decision_engine.py` | **New** | Rule/cooldown/mapping/validation tests |
| `tests/unit/test_decision_integration.py` | **New** | Real-bus end-to-end test |
| `tests/unit/test_bootstrap_boot.py` | Modify | Wiring + degraded-boot tests |
| `docs/development/TASKS.md` | Modify | Task #7 Decision Engine → 🟢 with evidence (at integration, housekeeping convention) |

---

## Task List

### Phase 1 — Engine core (TDD)

- [ ] **T1** `config/loader.py`: `"decision"` section (FR6, D5); `app/events/events.py`: dataclass/docstring updates (FR8)
- [ ] **T2** `app/decision/decision_engine.py`: constructor (config merge + defaults D6, mapping validation FR6, `now_fn` D4), `on_stable_scene(data)` implementing rules FR2 in D3 order, publishes FR3/FR4 — RED→GREEN against `tests/unit/decision/test_decision_engine.py`
- [ ] **Gate:** engine unit tests green in isolation (real EventBus or recorded publishes, fake clock)

### Phase 2 — Wiring

- [ ] **T3** `app/bootstrap.py`: `initialize_decision_engine()` + `_handle_stable_scene()` + banner (FR7, D9); boot tests (wiring, degraded, banner)
- [ ] **T4** `tests/unit/test_decision_integration.py`: stable scene → both outputs on the real bus; placeholder-label coverage assertion
- [ ] **Gate:** manual run — `python -m app.main`, observe `ScentTriggered` in logs within ~1 minute; Ctrl+C still exits 0

### Phase 3 — Hygiene

- [ ] **T5** Full suite + compileall + ruff gate subset; `docs/development/TASKS.md` #7 refresh
- [ ] **Gate:** CI lint + test green on the PR

---

## Approval Status

**Status:** ✅ **Approved 2026-12-10** — user approved the spec ("approved"). Builder check complete; its three questions settled inline (Open Questions #3). Q1/Q2 are user-decided; the spec-ID bump to SS-007, D3 (incl. the flag-off clause), the D4 emission-anchor line, D6, D8, D9, and D11 stood as my calls at approval.

Next steps (SS-005 precedent):
1. Invoke `writing-plans` skill → detailed implementation plan
2. User approves the implementation approach
3. Implementation begins with TDD: Phase 1 → gates → Phase 2 → Phase 3