# SceneSense Config YAML + Latency Quick-Win Design (SS-008)

> **Status:** 🟡 Draft — awaiting approval (2026-12-10)
> **Predecessor:** SS-007 Decision Engine (merged, PR #16) — its parked D5 items close here.

## Project Overview

Make the configuration system real: a single optional `config.yaml` overlaid on the shipped code defaults, with fail-fast validation; make the `minimum_votes` stabilizer setting actually enforced; raise the default `capture_fps` to 10 so the Phase-1 "<500 ms end-to-end" criterion is met by the vote-phase math; and close the two items SS-007 parked pending this work.

## Background (verified facts, 2026-12-10)

| # | Fact | Where |
|---|------|-------|
| 1 | `ConfigLoader.load()` returns one hardcoded dict; no file is read | `config/loader.py:1-40` |
| 2 | `CONFIGURATION.md` is an ~800-line vision doc (multi-file layout, manager, hot reload, cloud sync); its examples disagree with shipped defaults | `docs/implementation/CONFIGURATION.md:284-286` (0.35/2 vs actual 0.40/2.5), :302-318 (int durations) |
| 3 | `minimum_votes` is loaded, logged, and never enforced — `process()` emits on bare plurality, ties alphabetical | `app/stabilizer/scene_stabilizer.py:88-100`, `app/stabilizer/prediction_buffer.py:77` |
| 4 | `_resolve_scent` publishes `None` for present-but-None mapping values; validation already treats None as absent (SS-007 parked minor) | `app/decision/decision_engine.py:86-92` vs `:120,125` |
| 5 | PyYAML 6.0.3 already in requirements; `python-dotenv` also present (future env overrides) | `requirements.txt` |
| 6 | Pipeline is single-threaded synchronous at `capture_fps` (default 5 → 200 ms frames); vote phase at 3-of-5 ≈ 400-800 ms → Phase-1 <500 ms criterion unmet | `app/bootstrap.py:_pipeline_loop`, stabilizer config |
| 7 | Known flake family: wall-clock timing tests (`TestPerformance::test_process_latency`, ~1-in-5) — new latency proof must be arithmetic, not sleeps | `tests/unit/stabilizer/test_scene_stabilizer.py:237-257` |

## Scope

**Goals:** optional root `config.yaml` overlaid on defaults; fail-fast validation with clear messages; shipped yaml synced with defaults; `capture_fps` default 10 with a computed latency-budget proof; `minimum_votes` enforced; SS-007 parked closures (None semantics, CONFIGURATION.md honesty); docs/task list updated.

**Non-goals:** multi-file config layout, config manager, hot reloading, env-var overrides (TASKS.md #2 stays partially open — dotenv noted for later), config UI, CLIP, pipeline restructuring (queue/async/GPU), `serial_port` default change.

**Anti-goals:** silently ignoring invalid config; adding sleep-based timing tests; rewriting CONFIGURATION.md wholesale; weakening existing tests.

## Design Decisions

- **D1 — File location & resolution:** single `config.yaml` at the repo root. The loader resolves it relative to the repo root (`Path(__file__).resolve().parent.parent`), never CWD, so the app behaves identically however it is launched. Missing file → pure code defaults (the file is optional).
- **D2 — Shipped file:** the repo ships a `config.yaml` containing the current defaults (self-documenting; users edit it directly). A sync test asserts the shipped file's parsed content equals the loader defaults dict — one source of truth, guarded against drift.
- **D3 — Overlay semantics:** recursive dict merge, YAML wins per key; scalars and lists replace wholesale; nested sections merge key-by-key (partial section overrides work). Validation runs on the merged result.
- **D4 — Validation:** unknown keys → WARNING (logged, not fatal). Invalid values → `ConfigError(ValueError)` raised at load with the key path and reason (fail fast at boot, never silently). Pinned rules: `capture_fps` int 1-60; `serial_port` str|null; `ai_model` non-empty str; `logging_config.level` in {DEBUG, INFO, WARNING, ERROR, CRITICAL}, `max_file_size_mb` > 0, `keep_last_files` ≥ 1; `stabilizer.buffer_size` int ≥ 2, `minimum_votes` int ≥ 1 and ≤ buffer_size, `confidence_threshold` float 0-1, `enable_vote_weighting` bool; `decision.cooldown_seconds` number ≥ 0, `ignore_duplicates` bool, `default_intensity` number 0-1, `default_duration` number > 0, `scene_mappings` dict of scene → {`scent` non-empty str, `intensity` number 0-1|null, `duration` number >0|null}.
- **D5 — Latency:** default `capture_fps` 5 → **10** (user's pick, option 1). Budget math at 10 fps: frame interval 100 ms; a clean A→B switch reaches `minimum_votes` 3 on the 3rd new-scene frame → vote phase 200-300 ms + capture-phase offset ≤ 100 ms + negligible decision/bus overhead → typical end-to-end ~300-450 ms, meeting <500 ms. Proof is **arithmetic, not wall-clock**: a test drives the real stabilizer with a synthetic 10 fps-cadence sequence and asserts emission by frame 3 plus the interval arithmetic (3×interval + interval ≤ 0.5 s). No sleeps (D-background #7). Existing tests referencing the 5 fps default get their expectation updated — never weakened.
- **D6 — minimum_votes enforcement:** in `SceneStabilizer.process()`, after dominant-scene selection, if `votes[dominant] < minimum_votes` → debug-log and return None (keep sampling). Alphabetical tie-break stays (determinism), but sub-minimum windows never emit. Clean transitions are unaffected (3 ≥ 3); noisy windows delay instead of firing early — the documented behavior finally matches the code. Any existing test that encoded the plurality bug is updated with the reason stated in its commit/report; never silently.
- **D7 — None semantics closure (SS-007 parked):** `_resolve_scent` treats a present-but-`None` mapping value as absent and falls back to the entry-level default, using the same `is not None` test validation uses (NOT `entry.get(k) or default`, which would swallow a valid `0.0`). One regression test: explicit `None` intensity → payload carries `default_intensity`.
- **D8 — CONFIGURATION.md honesty:** add a "Current State (SS-008)" section near the top describing reality (single optional `config.yaml`, defaults ← overlay ← validation, shipped synced file); fix the wrong examples (:284-286 defaults → 0.40/2.5; int-duration examples marked valid under D4); mark the multi-file/manager/hot-reload/cloud sections explicitly as VISION, not implemented. No wholesale rewrite.
- **D9 — Dependencies:** PyYAML only, already pinned in requirements. No new packages, no locks, no threads (NFR continuity with SS-007).

## Requirements

- **FR1:** `ConfigLoader().load()` returns defaults overlaid with root `config.yaml` when present; identical results when absent.
- **FR2:** invalid config fails fast at load with `ConfigError` naming the key path and reason; unknown keys log a warning and are ignored.
- **FR3:** shipped `config.yaml` parses to exactly the defaults dict (sync test).
- **FR4:** default `capture_fps` is 10.
- **FR5:** a computed test proves the vote phase at 10 fps fits the 500 ms budget (D5 math).
- **FR6:** `process()` emits only when the dominant scene has ≥ `minimum_votes` votes; below-minimum windows return None.
- **FR7:** mapping entries with explicit `None` intensity/duration publish the entry-level defaults.
- **FR8:** CONFIGURATION.md states current reality and no longer shows conflicting defaults.
- **FR9:** all 141 existing tests stay green, except expectations D5/D6 explicitly change (each with reason; never weakened).
- **FR10:** CI gates green: `compileall`, ruff subset, full suite.

## NFRs

Stdlib + PyYAML only. No new threads/locks. Config resolution CWD-independent. Boot failure on invalid config is loud and actionable (single error message, key path). Docs updated alongside code (TASKS.md #2 status, #6/#12 notes, Completed Tasks entry).

## Files to Create / Modify

- **Create:** `config.yaml` (repo root, shipped defaults); `tests/unit/config/` test package (loader overlay + validation tests).
- **Modify:** `config/loader.py` (file read, merge, validation, `ConfigError`, fps default 10); `app/stabilizer/scene_stabilizer.py` (D6 gate); `app/decision/decision_engine.py` (D7 one-liner); `tests/unit/stabilizer/test_scene_stabilizer.py` (D5/D6 coverage + expectation updates); `tests/unit/decision/test_decision_engine.py` (D7 regression test); `tests/unit/test_config.py` (expectation updates); `docs/implementation/CONFIGURATION.md` (D8); `docs/development/TASKS.md` (status hygiene).

## Success Criteria

1. Editing `config.yaml` (e.g. `capture_fps`, a mapping entry) changes runtime behavior without code edits.
2. An invalid value stops boot with a message naming the key and reason.
3. A 2-of-5 plurality window no longer emits a stable scene; 3 votes does.
4. The latency-budget test proves the <500 ms vote-phase claim arithmetically.
5. CONFIGURATION.md's current-state section matches shipped behavior; TASKS.md #2 reflects YAML+validation done, env overrides open.

## Approval Status

🟡 Awaiting approval — 2026-12-10.