# SS-011 Mixed-Scene Recognition Design

**Date:** 2026-12-12 · **Status:** draft for approval · **Supersedes:** the single-label output decision of SS-009 (D5 argmax winner); evolves the SS-006-era stabilizer majority design and the SS-007 decision rules as described below. SS-010 (capture hardening) is unaffected — the frame feed stays ~10 Hz.

## Intent and why

Real game scenes are mixtures — rain *in* a forest, snow *over* a forest, fire accents inside another scene — and transitions are gradual; games blend from one scene to another over time rather than cutting. The current pipeline cannot represent either fact: `_classify` (app/ai/ai_engine.py) softmaxes five prompts and keeps only the argmax winner, so a mixed frame splits probability mass across labels and nothing clears the stabilizer's 0.80 gate — the app goes silent in exactly the most common scenes. This was observed as the parked accuracy gap (Forest peaks at 0.71 on game renders, mislabeled Fire; a rain render reads 0.477). The fix is an output-shape change: score every label each frame, track each label's presence over time, and let the scene be a *set* with a dominant member, not one winner.

## Goals

1. **Mixtures expressed:** per-frame per-label scores; a stabilized *active scene set* with enter/exit events.
2. **Gradual transitions handled:** each label enters and exits exactly once per transition; no oscillation at boundaries (hysteresis).
3. **Parked gap closed:** Forest and Rain activate on real game renders with calibrated thresholds.
4. **Scent behavior:** a dominant-scene change drives `SceneChanged` + scent as today; additionally, each *newly entered* scene fires its own scent subject to the existing per-scent cooldown ("rain starting in a forest" smells like rain, without spam). *(Confirmed by the user 2026-12-12: each entered scene fires; dominant-only was offered and rejected.)*
5. **Preserved:** local-first, zero-shot CLIP (no new dependencies), no extra forward passes per frame, SS-010 latency criteria (cut → stable ≤ 0.5 s at 10 fps), suite + lint green.

## Non-goals

- No model fine-tuning or training; no vocabulary expansion (labels stay Forest, Rain, Ocean, Snow, Fire).
- No simultaneous/sequential scent *blending* on hardware — the ESP32 firmware (#20) is unbuilt; the mixture rides in events so blending can be added later without re-plumbing.
- No per-label threshold overrides — one global enter/exit pair first.
- No UI work (#28 owns the dashboard).

## Anti-goals

- Flicker returning: hysteresis is mandatory; the SS-010 tuning tests' spirit (boundary noise → silence) must carry over.
- Breaking SS-007 decision rules (validation, per-scent cooldown, duplicate suppression) or the SS-010 capture contract.
- Committing copyrighted Assassin's Creed screenshots (or any downloaded calibration images) to the repo — local-only assets.

## Constraints

- Python 3.12; stdlib + existing numpy / opencv-python / mss / PyYAML; torch + transformers only inside the AI path (CI subset excludes them — tests use fake bundles, never real images).
- Inference budget: reuse the five-label probability vector `_classify` already computes; no additional encoder passes.
- Config additions must sync `config.yaml` and `DEFAULT_CONFIG` (drift guard, SS-008 D2).
- The stabilizer is called from the AI thread; keep its state machine single-threaded as today (no new locks).

## Approaches (considered)

- **A. Mixture-aware pipeline (chosen — user: "go with A").** Per-label presence tracking on the existing softmax probability vector with per-label enter/exit hysteresis. The scene is an active set; the dominant member is the highest-scoring active label.
- **B. Single-label + threshold retune.** Lower/recalibrate the global gate. Rejected: cannot express mixtures, and the mislabels (Forest→Fire) are structural to winner-take-all, not threshold-shaped.
- **C. Fine-tuned multi-label model.** Rejected: dataset + training weight the zero-shot choice avoids. Research confirms the training-free middle ground is viable — data-free multi-label recognition with CLIP via prompt tuning (arXiv:2403.01209), CLIP-based zero-shot multi-label decoders (arXiv:2406.14830), multi-label zero-shot scoring of what is *present in a clip* (arXiv:1709.05107). Approach A sits in this lineage.
- Within A: the softmax probability vector (chosen — already computed, and mass-sharing is useful: an absent label simply carries little mass) vs raw-cosine + anti-prompt scoring (deferred: extra prompt engineering and calibration; revisit only if A's calibration stalls).

## Design

### Recognition (app/ai/ai_engine.py)

- `_classify` returns the per-label score vector (`dict[label, prob]`) instead of `(argmax, confidence)`. Model, prompts, and `PROMPT_TEMPLATE` unchanged; no extra forward passes.
- `SceneDetectedEvent` payload gains `scores: {label: prob}`; `scene`/`confidence` (top label) are kept during migration so existing subscribers keep working.

### Stabilization (app/stabilizer/)

- Replace single-dominant majority voting with a **per-label presence tracker**: a rolling window of length `buffer_size` (3, per the SS-011 tuning) of that label's scores.
- A label **enters** when its score is ≥ `scene_enter_threshold` in a majority of window frames; **exits** when < `scene_exit_threshold` in a majority. `enter > exit` forms the hysteresis band that kills boundary flicker.
- Publish `StableSceneDetectedEvent` **only on active-set change** (some label entered or exited): `{primary, entered[], exited[], scores}` where `primary` is the highest-scoring active label computed over the window (None if the set is empty). `scene`/`confidence` fields for the dominant label are kept for backward compatibility.
- **A primary-only change publishes nothing** *(settled — flagged for approval)*: a rank flip inside the set (rain overtaking forest) emits no event — per-frame rank wobble on a genuinely mixed scene would otherwise spam events (the SS-011 anti-goal), and the secondary's scent already fired on its entry (Goal 4), so there is nothing to re-announce. `SceneChanged` fires only when a published event's `primary` differs from the previous one.
- First event after warmup fires when the active set goes empty → non-empty.

### Decision (app/decision/decision_engine.py)

- `on_stable_scene` consumes the new payload. `SceneChanged` + the existing transition/duplicate rules apply to `primary` exactly as today.
- Scent: resolve and fire for **each newly entered scene** (primary first, then secondaries by score). The existing per-scent `cooldown_seconds` (15 default) bounds repetition — this is what makes a mid-forest rainstorm smell like rain at most once per cooldown.
- Exited scenes take no action; their scent simply stops re-firing.
- **An empty active set clears the current scene** *(settled — flagged for approval)*: when `primary` becomes None the engine resets `_current_scene`, so re-entry after a menu, loading screen, or HUD-heavy frame is a fresh transition (fires scent) instead of a suppressed duplicate. A menu is not a scene; silence on return would read as broken.
- Degraded inference never empties the set: a latched load failure (or a per-frame `None` score) feeds nothing into the windows, so no enter/exit is computed (SS-009 D4 behavior preserved).

### Config (config/loader.py + config.yaml)

- New `stabilizer.scene_enter_threshold` (calibration-tentative ~0.35) and `stabilizer.scene_exit_threshold` (~0.20); validated floats in 0..1 with `enter > exit`; drift-synced.
- `buffer_size` (3) is reused as the per-label window length.
- **`confidence_threshold` (0.80) and `minimum_votes` are retired** *(settled — flagged for approval)*: the per-label enter/exit pair replaces both gates; keeping the 0.80 gate layered on top would resurrect the mixed-scene silence this design exists to fix. Both keys leave `DEFAULT_CONFIG`, `config.yaml`, and `_validate`; `PredictionBuffer` and its tests are deleted. This supersedes the SS-008 D6 enforcement mechanism (recorded here, not silently); the shipped-config drift guard (SS-008 D2) stays. User overlays carrying the old keys hit the existing unknown-key warning path. The SS-010 tuning tests (`TestShippedConfigNoiseRobustness` and friends) migrate to the new tracker's mechanism — the noise-robustness contract carries over, the plumbing changes.
- `enable_vote_weighting` stays as-is (unused) or is dropped — builder's call.

### Calibration (one-time, local assets only)

- **Assets first** *(settled — flagged for approval)*: copy the royalty-free calibration photos and the AC renders out of job-tmp (they do not persist across job cleanup) into a durable local folder outside the repo — proposed: `C:/Users/poach/scenesense-calibration/` (user-correctable) — and run a ground-truth labeling pass over the AC renders (visual inspection, recorded in a `labels.json` inside that folder, **never committed**) so "≥ 80% of real renders" is a measured number, not a vibe.
- Tune enter/exit thresholds on: the labeled AC game renders (local-only, copyrighted — **never committed**), the royalty-free calibration photos, and synthetic blends (`cv2.addWeighted` crossfades like the SS-009 E2E). Calibration runs unattended: torch + the cached CLIP model are in the venv.
- Targets: every one of the five labels activates on ≥ 80% of its labeled real renders; a crossfade replay produces exactly one enter + one exit per label; an alternating-noise replay produces zero events.
- Thresholds land as config defaults; the *mechanism* is tested with synthetic score streams — committed CI pytest in the `stabilizer_sim.py` precedent's style (drives the real stabilizer with synthetic score vectors; no images, no torch). Real-display verification (SS-009/SS-010-style E2E: cut + crossfade on screen through the running app) is a **user-present session task** in the plan, with a throwaway harness (not committed).

## Success criteria

1. Forest and Rain renders activate on the harness (the parked gap, measured).
2. Immediate cut → stable event ≤ 0.5 s at 10 fps (SS-010 criterion preserved).
3. Gradual crossfade: exactly one enter + one exit per label, zero oscillation — proven by the committed CI score-stream tests and re-verified in a user-present display session.
4. Alternating boundary noise: zero events (the SS-010 tuning contract carries over to the new tracker).
5. Full suite + lint green; existing decision-engine rule tests pass against the adapted payload.

## Left to the builder (plan phase)

- Exact threshold constants after the calibration run.
- Tracker data structure (five per-label windows vs one vector window — both satisfy the tests; pick the simpler).
- Event field names and the migration of existing stabilizer/decision tests to the new payload.

## Decisions made in conversation and builder check

From the user:
- Approach A chosen ("go with A").
- Goal 4 scent policy confirmed: every newly entered scene fires its own `ScentTriggered` (primary first, bounded by the shared per-scent cooldown); dominant-only offered and rejected.

Settled by the designer during builder-check triage — **all flagged for approval; the user may veto any**:
- Emission rule: publish on active-set change only; primary-only (rank-wobble) changes publish nothing; `SceneChanged` follows published events' primary. (Resolves a Goal-4-vs-stabilizer divergence the builder check found.)
- Empty active set clears the decision engine's current scene (menu/loading return = fresh transition); degraded inference never empties the set.
- `confidence_threshold`/`minimum_votes` + `PredictionBuffer` retired (the enter/exit pair replaces them; SS-008 D6 superseded, recorded); SS-010 tuning tests migrate, contract carries over.
- Calibration assets: copy out of job-tmp to a durable local folder outside the repo (proposed path above), ground-truth-label the AC renders locally, run calibration unattended; mechanism tests = committed CI score-stream pytest; display E2E = user-present session with a throwaway harness.

No open questions remain; the doc is ready for approval.