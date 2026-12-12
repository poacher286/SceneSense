# SS-011 Mixed-Scene Recognition Design

**Date:** 2026-12-12 · **Status:** draft for approval · **Supersedes:** the single-label output decision of SS-009 (D5 argmax winner); evolves the SS-006-era stabilizer majority design and the SS-007 decision rules as described below. SS-010 (capture hardening) is unaffected — the frame feed stays ~10 Hz.

## Intent and why

Real game scenes are mixtures — rain *in* a forest, snow *over* a forest, fire accents inside another scene — and transitions are gradual; games blend from one scene to another over time rather than cutting. The current pipeline cannot represent either fact: `_classify` (app/ai/ai_engine.py) softmaxes five prompts and keeps only the argmax winner, so a mixed frame splits probability mass across labels and nothing clears the stabilizer's 0.80 gate — the app goes silent in exactly the most common scenes. This was observed as the parked accuracy gap (Forest peaks at 0.71 on game renders, mislabeled Fire; a rain render reads 0.477). The fix is an output-shape change: score every label each frame, track each label's presence over time, and let the scene be a *set* with a dominant member, not one winner.

## Goals

1. **Mixtures expressed:** per-frame per-label scores; a stabilized *active scene set* with enter/exit events.
2. **Gradual transitions handled:** each label enters and exits exactly once per transition; no oscillation at boundaries (hysteresis).
3. **Parked gap closed:** Forest and Rain activate on real game renders with calibrated thresholds.
4. **Scent behavior:** a dominant-scene change drives `SceneChanged` + scent as today; additionally, each *newly entered* scene fires its own scent subject to the existing per-scent cooldown ("rain starting in a forest" smells like rain, without spam). *(My proposal from the conversation; user picked approach A without overriding this — flagged for confirmation.)*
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
- Publish `StableSceneDetectedEvent` on any active-set change: `{primary, entered[], exited[], scores}` where `primary` is the highest-scoring active label (None if the set is empty). `scene`/`confidence` fields for the dominant label are kept for backward compatibility.
- First event after warmup fires when the active set goes empty → non-empty.

### Decision (app/decision/decision_engine.py)

- `on_stable_scene` consumes the new payload. `SceneChanged` + the existing transition/duplicate rules apply to `primary` exactly as today.
- Scent: resolve and fire for **each newly entered scene** (primary first, then secondaries by score). The existing per-scent `cooldown_seconds` (15 default) bounds repetition — this is what makes a mid-forest rainstorm smell like rain at most once per cooldown.
- Exited scenes take no action; their scent simply stops re-firing.

### Config (config/loader.py + config.yaml)

- New `stabilizer.scene_enter_threshold` (calibration-tentative ~0.35) and `stabilizer.scene_exit_threshold` (~0.20); validated floats in 0..1 with `enter > exit`; drift-synced.
- `buffer_size` (3) is reused as the per-label window length. `enable_vote_weighting` stays as-is (unused) or is dropped — builder's call.

### Calibration (one-time, local assets only)

- Tune enter/exit thresholds on: the AC game renders (local-only, copyrighted — **never committed**), the user's royalty-free calibration photos, and synthetic blends (`cv2.addWeighted` crossfades like the SS-009 E2E). Note: job-tmp copies of these assets do not persist — calibration sessions must re-acquire or keep them in a durable local folder outside the repo.
- Targets: every one of the five labels activates on ≥ 80% of its real renders; a crossfade replay produces exactly one enter + one exit per label; an alternating-noise replay produces zero events.
- Thresholds land as config defaults; the *mechanism* is tested with synthetic score streams (no images, no torch in CI).

## Success criteria

1. Forest and Rain renders activate on the harness (the parked gap, measured).
2. Immediate cut → stable event ≤ 0.5 s at 10 fps (SS-010 criterion preserved).
3. Gradual crossfade: exactly one enter + one exit per label, zero oscillation.
4. Alternating boundary noise: zero events (SS-010 tuning behavior carries over).
5. Full suite + lint green; existing decision-engine rule tests pass against the adapted payload.

## Left to the builder (plan phase)

- Exact threshold constants after the calibration run.
- Tracker data structure (five per-label windows vs one vector window — both satisfy the tests; pick the simpler).
- Event field names and the migration of existing stabilizer/decision tests to the new payload.

## Decisions made in conversation

- Approach A chosen by the user ("go with A").
- Scent policy for mixtures: dominant-change semantics **plus** newly-entered secondaries firing their own scent under the existing cooldown — my proposal, not explicitly confirmed; see Goal 4 flag.