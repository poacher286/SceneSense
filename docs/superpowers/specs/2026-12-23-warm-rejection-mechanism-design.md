SPEC: APPROVED (2026-12-23, round-1 QA+Dev review closed; ledger
`docs/agent-workflow/79/discussions.md`)

# Warm-rejection mechanism — sink label through an `ai` vocabulary seam (#79)

## Objective

Reduce warm any-label false positives — non-scene imagery firing scene labels
and emitting scents — without regressing ground-truth activations, without
raising Fire-specific warm FPs, without touching the shipped enter/exit
thresholds (0.35/0.20, D-004 owner-gated) and without a dependency-stack
change (D-008 ruling 1).

Measured scope of the delivered effect (QA round 1, bound carried from the
spike): warm any-label FP 14/16 → **11/16**. The illustration-class
photograph (`forest.jpg`) is killed by the sink itself; the Fire-class warm FP
(`val_3`) drops below enter; but menu/UI-class imagery (`bf_4`, `sh_0`, `sh_3`,
`rog_0`, `uni_1`, …) **largely still fires** — the sink never wins on those
assets, and every wording strong enough to compete with UI imagery regresses
the Forest GT borderline (measured bound, see Approaches 4 and Risks). This
meets issue #79's gate (strict decrease, no GT regression) and no more.

## Problem statement

Measured 2026-12-23 (37-asset local calibration library, shipped `AIEngine`
prompt path, enter 0.35, CPU baseline `scores_b32_cpu_reground.json` — the
file this spec's gate reproduces against): warm any-label false positives are
**14/16** — `bf_4` Forest 0.788, `sh_0` Forest 0.779, `forest.jpg` Forest
0.640, `ods_0` Ocean 0.421 and ten more. D-004's recorded warm-FP metric is Fire-specific
(2/16); the any-label figure is the product-visible one: the diffuser emits
scents for imagery that is not a scene. D-001's mechanism finding applies to
every label, not just Fire: warm renders go to whichever scene label absorbs
the residual softmax mass, because a five-label set has nowhere else for that
mass to go.

## User scenarios

1. A player browses a flat illustration or photograph on a second monitor
   while the app watches: the sink competes for the softmax mass and the
   scene scores drop below enter — measured on `forest.jpg` (Forest 0.640 →
   0.124, sink 0.806). **Not delivered for menu/store/launcher imagery**:
   `rog_0`, `sh_3` and the rest of the UI class still fire (the sink takes
   only 0.002–0.23 of their softmax); a stronger sink regresses the Forest GT
   borderline (Approaches 4, Risks).
2. A candle-lit interior (`val_3`-class) stops firing Smoke (Fire 0.411 →
   0.325 measured); a true fire render still fires Smoke unchanged.
3. After warm imagery stops firing, returning to a previously-active scene
   re-fires instead of being suppressed as a duplicate (the clear path no
   longer anchors `_current_scene`) — a trajectory change the rules layer
   makes honestly; pinned by an integration test.
4. An owner who disagrees with the sink wording can edit `sink_labels`. The
   durable place is repo-level `config.yaml`; `config.local.yaml` is
   whole-file-replaced by every settings-UI save and drops hand-edited keys
   the UI does not manage (same exposure as `scene_mappings` today). Any
   wording edit dilutes every scene score — QA measured one unrelated prompt
   ("a photo of a rock") pushing `sh_1` below enter — so re-run the gate
   after any edit (CONFIGURATION.md carries the warning).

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
  mass; scene scores keep their diluted values). **Contract change (QA79-03):
  with sinks present the published `scores` vector no longer sums to 1** — it
  sums to 1 minus the sink mass (measured: `forest.jpg` sums to ~0.19;
  sink-dominant frames approach 0). `SceneDetectedEvent.confidence` and the
  event payload's `scores` docstring ("per-label vector {label: prob}") are
  updated to say so; with `sink_labels: []` the sum-to-1 invariant holds as
  today. No downstream consumer treats the vector as a distribution (the
  stabilizer thresholds and the decision engine compare per-label values), so
  dilution is safe — but the contract must be written down, and both
  directions pinned by tests.
- FR3 — With the default empty-vocabulary guard unchanged: no scene labels →
  `predict_scene` returns None (existing behavior). Sink labels alone never
  produce events.
- FR4 — `SceneStabilizer` and `DecisionEngine` never see a sink label: no
  event, no active-set member, no primary, no secondary. Scent firing,
  Goal-4 secondaries, `ignore_duplicates` and the per-scent cooldown are
  byte-identical in behavior (their inputs simply carry no sink keys).
- FR5 — Config validation follows the loader patterns: `sink_labels` must be a
  list of non-empty strings; an entry that is not a string, is `""`, or is
  whitespace-only is rejected with a `ConfigError` naming the index (QA79-09:
  CLIP normalizes whitespace, so `"   "` is a degenerate no-op prompt — a
  config mistake, not a valid wording; this deliberately refines the
  `scene_mappings` scent pattern, noted in the loader comment). Duplicates
  rejected with a `ConfigError` naming the value. `sink_labels` is excluded
  from `SCENESENSE_*` env leaves via the existing explicit path-skip
  convention (same treatment as `decision.scene_mappings`). `DEFAULT_CONFIG`
  ↔ `config.yaml` drift test stays green.
- FR6 — Bootstrap passes `sink_labels` through to the `AIEngine` config dict
  alongside `scene_labels` (direct key access — `load()` guarantees it).

## Non-functional requirements

- NFR1 — No new dependency; transformers/CLIP ViT-B/32 path untouched.
- NFR2 — One extra text prompt per frame: the text encoder batch grows by one
  string (5→6 prompts). Measured (QA79-13, CPU, n=20, same image): text-encode
  median unchanged at 4.65 ms; full inference call 79.4 → 85.9 ms median
  (inside run-to-run spread), far under the 200 ms budget. No extra forward
  pass.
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
spurious secondaries. `sh_1` Forest moves 0.356 → 0.3532 — a real
deterministic move (same-harness reproducibility is ≤0.001, QA A1: 0.000000;
the ~0.03 figure in D-004 is *cross-implementation* drift, not run-to-run
noise — QA79-05), leaving the GT Forest activation at a **+0.0032 margin**
over enter. That fragility is inherited from D-004 (baseline margin +0.006)
and is an explicit reopen condition below, not a reason to reject the
mechanism — the gate passes as measured.

**Reproducible gate command** (QA79-04; local-only, calibration dir never
committed):

```
.venv/Scripts/python -I harness/gate79_report.py . \
    scores_b32_cpu_reground.json scores_warmrej5_b32_warmrej5.json \
    --variant sink_c1 --baseline scores_b32_cpu_reground.json
```

Harness validity control: the shipped five-label set re-scored through the
spike machinery reproduces `scores_b32_cpu_reground.json` to max |delta|
**0.000000** (QA independently re-ran the same control: 0.000000).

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
- `sink_labels: []` → today's behavior exactly (FR3/NFR3), including the
  sum-to-1 invariant (QA79-03 pin).
- User-added sink entries stack in the softmax denominator (each dilutes;
  there is **no cap** — QA measured N sinks driving every published score
  toward 0 with no warning). Documentation is the guard (CONFIGURATION.md),
  not runtime enforcement (QA counter-question 4: document, don't build).
- Trajectory change (QA edge case 6): a warm asset that stops firing no
  longer anchors `_current_scene`, so alt-tabbing back to a previously
  active scene re-fires instead of being duplicate-suppressed. The decision
  engine's rules are unchanged; its inputs changed. Pinned by a synthetic
  integration test (fake bundle → real stabilizer → real decision engine,
  injected `now_fn`).
- Secondary firing order uses diluted scores (`decision_engine.py` sorts
  entered secondaries by `-scores.get(s, 0.0)`). Within one event the
  dilution is a uniform factor, so order cannot flip from dilution alone —
  a flip needs per-frame sink-mass variation changing the window-average
  ratio of two labels entering the same event together (reviewer's probe:
  order identical with and without sinks). Same exposure class as D-009's
  reopen condition (2); recorded in D-010, no code change.
- Boot signal (QA counter-question 3): the AI-engine init log line gains the
  sink **count** (not the text) so an operator can see the mechanism is on.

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
   `sh_1` survival. QA79-14 precision: among the four measured c-series
   wordings, c3/c4 also hold `sh_1` (+0.0052/+0.0048) but remove fewer warm
   FPs (12/16 each) — the chosen wording is the **best warm-FP reduction
   among wordings that hold `sh_1`**, not the strongest holder. QA's
   dilution controls (A5) additionally show generic dilution does not
   reproduce 11/16 with GT intact (`ctrl_neutral1/2`: 13/16 with Forest 2/5;
   `ctrl_scene6`: 11/16 but Forest 2/5 + Ocean 5/7) — the wording is
   load-bearing, and AC 1 alone cannot discriminate; AC 2+AC 4 jointly can.
5. **Definitional per-label wordings (D-004's written truth rules) —
   REJECTED.** Measured per label: `fire_def` raises Fire warm FP to 7/16;
   `rain_def` drops Rain to 1/2 (`syn_2` 0.493 → 0.321); `forest_def`
   regresses Ocean 5/7 and Snow 5/7; `ocean_def` regresses Snow 5/7 and
   warm FP to 16/16; `snow_def` alone passes (13/16) but needs a second
   per-label-prompt seam, and combined with the sink it introduces a new
   spurious secondary — `bf_1` (true fire) gains Snow 0.511, i.e. ColdMint
   fires on a burning render. Rejected on the AC-4 guard and seam cost.

## Risks

- **The verdict rests on a +0.0032 margin on one asset** (`sh_1` Forest at
  enter). It is not run-to-run noise (same-harness reproducibility ≤0.001;
  QA's control: 0.000000) — a wording, preprocessing, model or library change
  of ~0.003 flips Forest GT 3/5 → 2/5. The fragility is inherited (baseline
  margin +0.006, D-004 recorded `sh_1` as the fragile borderline) but the
  mechanism consumes most of it. Any future calibration that regresses
  Forest must check `sh_1` first (explicit D-010 reopen condition).
- **No CI protection for the gate.** AC 1–4 cannot run in CI (no torch, no
  calibration library). Upstream changes that silently invalidate D-010 and
  must force a local gate re-run: `PROMPT_TEMPLATE`, `_preprocess`/`_MAX_SIDE`,
  `CLIP_MODEL_ID`, the enter threshold, library membership, and **any
  `sink_labels` edit** (QA trigger list; D-010 records it).
- **Library overfit (accepted, documented).** The sink wording is tuned on
  the same 37-asset library every prior verdict used (D-005's structural
  note); n=16 warm assets, and two of the three removals sit within ~0.03 of
  enter (`syn_3` 0.358 → 0.347, `val_3` 0.411 → 0.325), while `sh_3` remains
  a warm FP at 0.353 — three thousandths from flipping either way.
  Precedent: D-002 shipped a tuned template on the same basis. Do **not**
  cite D-009's 11/16 as corroboration — same count, different removed-asset
  set, and QA's controls show generic dilution does not reproduce it
  (QA79-12).
- **Sink dilution is global and uncapped.** Every scene score drops slightly
  on every frame; the gate shows the drops are ≤0.011 on GT renders at this
  wording. A future user-added sink entry re-opens this with no runtime
  warning — CONFIGURATION.md carries the measured sensitivity
  (one unrelated prompt regresses Forest GT) and the re-run-the-gate rule.

## Open questions

None blocking. (Settings-UI exposure deferred by scope, not by doubt.)