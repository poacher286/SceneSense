STATUS: DRAFT

# Warm-rejection mechanism — sink label through an `ai` vocabulary seam (#79)

## Objective

Reduce warm any-label false positives — non-scene imagery (menus, store cards,
key art, photographs) firing scene labels and emitting scents — without
regressing ground-truth activations, without raising Fire-specific warm FPs,
without touching the shipped enter/exit thresholds (0.35/0.20, D-004 owner-gated)
and without a dependency-stack change (D-008 ruling 1).

## Problem statement

Measured 2026-12-23 (37-asset local calibration library, shipped `AIEngine`
prompt path, enter 0.35): warm any-label false positives are **14/16** —
`bf_4` Forest 0.789, `sh_0` Forest 0.779, `forest.jpg` Forest 0.640, `ods_0`
Ocean 0.422 and ten more. D-004's recorded warm-FP metric is Fire-specific
(2/16); the any-label figure is the product-visible one: the diffuser emits
scents for imagery that is not a scene. D-001's mechanism finding applies to
every label, not just Fire: warm renders go to whichever scene label absorbs
the residual softmax mass, because a five-label set has nowhere else for that
mass to go.

## User scenarios

1. A player alt-tabs to a storefront, menu or launcher: no scent fires (today
   `rog_0`-class imagery fires Snow; `sh_3`-class menu UI fires Snow).
2. A player browses a photo or illustration on a second monitor while the app
   watches: no scent fires (today `forest.jpg`, a forest photograph, fires
   Forest 0.640).
3. A candle-lit interior (`val_3`-class) stops firing Smoke (Fire 0.411 →
   0.325 measured); a true fire render still fires Smoke unchanged.
4. An owner who disagrees with the sink wording can edit `sink_labels` in
   `config.local.yaml` (or empty it); an empty list restores exactly today's
   behavior. Caveat: a settings-UI save rewrites `config.local.yaml`
   whole-file and drops hand-edited keys the UI does not manage (same
   exposure as `scene_mappings` today) — re-check the key after any UI save.

## Functional requirements

- FR1 — New top-level config key `sink_labels` (list of strings, default
  `["a flat illustration or user interface"]`, synced in `config.yaml`). Each
  entry is a CLIP text prompt used **verbatim** (not run through
  `PROMPT_TEMPLATE` — a sink describes non-scene imagery and must not be
  phrased as game footage).
- FR2 — `AIEngine` builds its prompt set as the scene prompts (from
  `sorted(scene_mappings keys)`, unchanged) **plus** the sink prompts. The
  softmax denominator covers all prompts; the **sink entries are dropped from
  the published score vector** — no renormalization (the sink absorbs softmax
  mass; scene scores keep their diluted values).
- FR3 — With the default empty-vocabulary guard unchanged: no scene labels →
  `predict_scene` returns None (existing behavior). Sink labels alone never
  produce events.
- FR4 — `SceneStabilizer` and `DecisionEngine` never see a sink label: no
  event, no active-set member, no primary, no secondary. Scent firing,
  Goal-4 secondaries, `ignore_duplicates` and the per-scent cooldown are
  byte-identical in behavior (their inputs simply carry no sink keys).
- FR5 — Config validation follows the loader patterns: `sink_labels` must be a
  list of non-empty strings (house pattern `isinstance(v, str) and v` — a
  whitespace-only entry is a valid string and passes); duplicates rejected
  with a `ConfigError` naming the key path. `sink_labels` is excluded from
  `SCENESENSE_*` env leaves via the existing explicit path-skip convention
  (same treatment as `decision.scene_mappings`). `DEFAULT_CONFIG` ↔
  `config.yaml` drift test stays green.
- FR6 — Bootstrap passes `sink_labels` through to the `AIEngine` config dict
  alongside `scene_labels` (direct key access — `load()` guarantees it).

## Non-functional requirements

- NFR1 — No new dependency; transformers/CLIP ViT-B/32 path untouched.
- NFR2 — One extra text prompt per frame: the text encoder batch grows by one
  string (5→6 prompts). Text-side cost is negligible against the 200 ms
  inference budget; no extra forward pass.
- NFR3 — Empty `sink_labels` reproduces today's prompt set and published
  vectors exactly (regression-tested).
- NFR4 — CI never imports torch; tests use fake model bundles (existing
  pattern in `tests/unit/ai/test_ai_engine.py`).

## Acceptance criteria (measurement gate — local-only)

Re-score the 37-asset library through the shipped path, before/after, same
session, CPU, repo venv (harness pattern per D-009; calibration directory is
local-only, never committed). Success = all of:

1. Warm any-label FP **strictly decreases** (baseline 14/16).
2. GT activations at enter do not regress: Fire 2/4, Forest 3/5, Ocean 6/7,
   Rain 2/2, Snow 6/7.
3. Fire-specific warm FP does not rise (baseline 2/16).
4. (Product guard added by this spec, from the spike evidence) no GT render
   gains a **new** spurious secondary activation (a non-truth label crossing
   enter that did not before) — the gate metrics alone do not see this.

**Measured result (2026-12-23, this branch, `sink_c1` wording):** warm
any-label FP **14/16 → 11/16**; Fire warm FP **2/16 → 1/16**; GT activations
**identical** (Fire 2/4, Forest 3/5, Ocean 6/7, Rain 2/2, Snow 6/7); no new
spurious secondaries; `sh_1` Forest 0.356 → 0.353 (D-004's documented fragile
borderline, moved by −0.003, well inside the ~0.03 harness noise floor).
Harness validity control: the shipped five-label set re-scored through the
spike machinery reproduces `scores_b32_cpu_reground.json` to max |delta|
**0.000000**.

Unit/integration acceptance: FR1–FR6 behavior pinned by synthetic-fixture
tests (CI cannot read the calibration directory).

## Error handling

- Invalid `sink_labels` (non-list, empty/whitespace-only entry, duplicate) →
  `ConfigError` at boot naming the key path and reason (loader pattern).
- Unknown/misspelled `SCENESENSE_*` env vars keep the existing
  warn-and-ignore path; `sink_labels` is not env-settable by design (FR5).
- An `AIEngine` constructed with sink labels but zero scene labels returns
  None (FR3) — sinks alone are not a vocabulary.

## Edge cases

- Sink prompt identical to a scene prompt string: both entries enter the
  softmax; the scene entry still publishes (strip is positional on sink
  indices, not by name matching). No crash, no rename.
- `sink_labels: []` in `config.local.yaml` → today's behavior exactly (FR3/NFR3).
- User-added sink entries stack in the softmax denominator (each dilutes);
  the settings UI does not manage this key (YAML concern, like
  `scene_mappings`).

## Privacy / security

None new: no new data collection, no frame storage, nothing leaves the
machine. The sink prompt is a static string.

## Performance

One extra text prompt per inference (text encoder batch 5→6). No measurable
budget impact expected; the AI stage budget (<200 ms) is dominated by the
vision tower. No perf test changes.

## Out of scope

- Changing enter/exit thresholds (owner-gated, D-004) — untouched.
- Per-label prompt overrides / wording changes to the five scene labels
  (measured and rejected below; would need a second seam).
- Vocabulary expansion (#63, D-009) — the sink is not a firing label and adds
  no scent.
- Live-oscillation behavior (the gate metric is static imagery); stabilizer
  Ruling-1 unanimity is untouched.
- Settings-UI exposure of `sink_labels`.

## Approaches considered (measured, not pre-decided)

All candidates were scored against the gate on the 37-asset library, same
session, CPU, repo venv, through the shipped preprocessing/softmax shape.
Baseline: 14/16 warm any-label FP, Fire FP 2/16, GT [2,3,6,2,6].

1. **Sink label through an `ai` vocabulary seam — CHOSEN** (wording
   "a flat illustration or user interface"): 11/16 warm FP, Fire FP 1/16, GT
   identical, no spurious secondaries. Mechanism matches D-001's finding: the
   sink gives residual mass somewhere to go, and its wording targets exactly
   the imagery class that false-positives (illustrations, UI). The seam is the
   one PHASE2-SCOPE/D-001 R2 already flagged as the right shape.
2. **Enter-margin rule (top-1 − top-2 ≥ margin) — REJECTED, dead offline.**
   Computed from the recorded baseline vectors, no CLIP run needed: warm FPs
   carry large margins (`rog_0` 0.747, `sh_0` 0.680, `bf_4` 0.662) while GT
   activations sit at thin ones (`sh_1` Forest margin 0.073, `uni_2` 0.140,
   `rog_3` 0.005). Any margin that removes the warm FPs removes GT Forest —
   no separating value exists.
3. **Stabilization hysteresis / vote retuning — REJECTED, structurally
   inert.** The gate metric is static imagery: every stabilizer window frame
   is identical, so enter is a single-frame threshold crossing — no window or
   vote configuration changes any counted score. (It would address live
   oscillation, a different problem, and Ruling-1 unanimity is a shipped
   contract.)
4. **Aggressive sink wordings — REJECTED on GT regression.** "game footage:
   None/No scene/Nothing/not a scene" all drop Forest to 2/5 (dilution kills
   `sh_1` 0.356); a UI-flavored "game footage: a menu, map or interface"
   fires on AC renders' HUD elements (`bf_1` sink 0.637, `sh_4` 0.893 —
   Ocean/Forest GT regress); the strongest non-template sinks ("an
   illustration, poster, menu, map or interface screen", 7/16 warm FP) still
   kill `sh_1` (Forest 0.306/0.252). Sink strength trades directly against
   `sh_1` survival; the chosen wording is the strongest that holds it.
5. **Definitional per-label wordings (D-004's written truth rules) —
   REJECTED.** Measured per label: `fire_def` raises Fire warm FP to 7/16;
   `rain_def` drops Rain to 1/2 (`syn_2` 0.493 → 0.321); `forest_def`
   regresses Ocean 5/7 and Snow 5/7; `ocean_def` regresses Snow 5/7 and
   warm FP to 16/16; `snow_def` alone passes (13/16) but needs a second
   per-label-prompt seam, and combined with the sink it introduces a new
   spurious secondary — `bf_1` (true fire) gains Snow 0.511, i.e. ColdMint
   fires on a burning render. Rejected on the AC-4 guard and seam cost.

## Risks

- **Library overfit (accepted, documented).** The sink wording is tuned on
  the same 37-asset library every prior verdict used (D-005's structural
  note); n=16 warm assets, several removals sit within harness noise
  (`syn_3` 0.347 vs enter, `sh_3` 0.353). Precedent: D-002 shipped a tuned
  template on the same basis. Reopen conditions go in the decision record.
- **`sh_1` fragility inherited, not created.** Baseline Forest activation
  already sits 0.006 above enter (D-004 recorded this); the mechanism moves
  it −0.003. Any future calibration that regresses Forest should check
  `sh_1` first.
- **Sink dilution is global.** Every scene score drops slightly on every
  frame; the gate shows the drops are ≤0.011 on GT renders at this wording.
  A future user-added sink entry re-opens this — document in CONFIGURATION.md.

## Open questions

None blocking. (Settings-UI exposure deferred by scope, not by doubt.)