STATUS: APPROVED

# Fire-on-warm false positives: lever ruling and issue reconciliation (issues #34, #41)

Date: 2026-12-15. Owner: PM. Scope: recognition cluster #34 (activation gap) and #41
(Fire fires on warm / non-fire imagery). **No runtime behaviour change in this change** —
see Approaches for why every candidate change is ruled out by measurement.

## Objective

Close out the two open recognition questions with measured evidence instead of opinion:

1. Rule on the #41 product question — is Fire-on-warm a mood feature or noise?
2. Measure every proposed engineering lever against the local calibration library, record
   the trade each one costs, and state the criterion used to rule a lever out, so the next
   engineer does not re-run the spikes and does not have to guess what was decided.
3. Reconcile the stale numbers in the #34 / #41 bodies against the shipped pipeline.

## Problem statement

SS-011 shipped per-label CLIP score vectors, a stabilizer with one global enter/exit pair
(0.35 / 0.20) and the prompt template `"{} in a video game environment"`. With that
configuration 9 of the 15 AC renders whose curated ground truth is none of the five scenes
score Fire >= 0.35; the stabilizer enters Fire on them and the decision engine fires the
Smoke scent.

This is not hypothetical: the 2026-12-13 live run logged
`Stable scene: Fire (confidence=0.70 ...)` followed by
`Scent triggered: Smoke for Fire (intensity=0.5, duration=2.0s)` at 16:40:36Z on a warm
desktop with no fire content, and Smoke fired 7 times in the following 5 minutes
(16:40:36, 16:42:11, 16:42:39, 16:43:18, 16:44:28, 16:44:48, 16:45:16Z) while Fire and
Forest oscillated between 0.26 and 0.95. (Evidence: `logs/scenesense/app.log`, gitignored —
quoted here because the log rotates.) The still-render count of 9 therefore understates
live behaviour.

Every candidate fix proposed in #41 has to be measured against a 37-asset local library
(30 AC renders + 7 royalty-free photos, curated ground truth; local-only, never committed).

## Product ruling (policy)

**Fire-on-warm is noise, not a mood feature.** A scene may enter as `Fire` only when the
frame actually contains fire.

- Visual inspection during this run confirms the offenders are not fire scenes: `ods_1` is
  a golden-hour vista over a Greek city, `val_4` / `ods_0` / `rog_2` are warm-lit exteriors,
  `sh_3` is an inventory menu with gold UI accents, `syn_0` / `ods_3` are neutral interiors.
- Two of the nine are fire-*adjacent* judgement calls and are recorded as such rather than
  papered over: `val_3` (0.720) is a torch-lit stone hall and `uni_1` (0.538) is a grey
  city with chimney smoke plumes. Neither contains a flame the player would expect to
  smell, and Smoke is the mapped scent, so both still count as noise — but a future
  re-ground-truthing could reasonably move them.
- The mechanism is not "warm colour is near fire" in CLIP space. The vocabulary run shows
  warm renders go to whichever warm label exists (`Sunset` tops `ods_1`, `ods_2`, `sh_1`,
  `sh_4`, `syn_3`, `val_2`, `bf_4`; `Torch` tops `uni_0`, `uni_1`, `uni_2`, `val_1`,
  `val_2`, `val_4`, `forest.jpg`, `bf_1`). Fire wins on a none-of-fire palette only because
  it is the sole fire-adjacent label in a five-label set: it absorbs the residual softmax
  mass that has nowhere else to go.
- The cost is one-sided: a 2.0 s Smoke burst at intensity 0.50 (the strongest mapping),
  behind a 15 s per-scent cooldown plus `ignore_duplicates`, on consumable cartridges.

## Measured evidence (2026-12-15, CPU, `openai/clip-vit-base-patch32`)

Harness (local-only, never committed), under `<user home>/scenesense-calibration/`:
`harness/spike_vocab_expansion.py` (+ `vocab_scores.json`, `harness/vocab_run1.txt`) and
`harness/spike_fire_text.py` (+ `fire_text_scores.json`, `harness/fire_text_run2.txt` —
the five narrowed variants are in `fire_text_run1.txt`; the JSON holds all nine since the
re-run overwrote it),
plus the 2026-12-13 `harness/spike_prompt_variants.py` (+ `spike_scores.json`). Both new
scripts reproduce `AIEngine._classify` exactly (downscale to 512, HF `logits_per_image`,
softmax over the variant's label set); QA verified batch-vs-single-image scoring differs by
<= 1.25e-6 and that the shipped-template row equals the 2026-12-13 spike's row bit-for-bit.

### Baseline control (shipped template, enter 0.35)

Activation: Fire 5/6 (miss `sh_2` 0.034), Forest 2/5 (`bf_0` 0.058, `sh_1` 0.030,
`sh_4` 0.009), Ocean 6/7 (`rog_1` 0.020), Rain 2/2, Snow 6/7 (`ods_2` 0.248). AC-only:
Fire 4/5, Forest 0/3, Ocean 5/6, Rain 1/1, Snow 4/5 — 14 of 20 curated AC truth labels
activate. Warm-FP set (Fire >= 0.35, truth none-of-five): `ods_1` 0.786, `val_3` 0.720,
`val_4` 0.581, `sh_3` 0.565, `ods_0` 0.562, `rog_2` 0.543, `uni_1` 0.538, `syn_0` 0.388,
`ods_3` 0.381. True-Fire scores: `val_1` 0.989, `fire.jpg` 0.972, `bf_1` 0.806, `sh_1`
0.572, `uni_2` 0.532, `sh_2` 0.034.

Note on denominators: the warm-FP set is fixed at the baseline's 9 renders in both new
scripts. QA confirmed no variant creates a new warm FP among the other six none-of-five
renders, so the fixed set and the per-variant set agree.

### The frontier (every lever measured, with what it costs)

| Lever | Warm FP (of 9) | True Fire >= 0.35 | Forest | Rain | What it costs |
|---|---|---|---|---|---|
| Shipped config | 9 | 5/6 | 2/5 | 2/2 | reference |
| Fire-only enter threshold T ~ 0.80 (clean band 0.786–0.806) | **0** | 3/6 | 2/5 | 2/2 | loses `sh_1` 0.572 and `uni_2` 0.532; `bf_1` 0.806 survives by 0.006 |
| Fire-only enter threshold T = 0.40 | 7 | 5/6 | 2/5 | 2/2 | free partial win: drops `ods_3` 0.381 and `syn_0` 0.388 at no cost — but cannot reach zero |
| Template `game footage: {}` | 2 | 3/6 | **3/5** | 2/2 | loses `uni_2` 0.212 and `sh_1` 0.179; gains `sh_1` Forest 0.030 -> 0.356 |
| Per-label Fire wording, narrowed (5 variants) | 0–3 | **2/6** | 1–2/5 | 2/2 | e.g. "flames burning": warm FP 2 but `bf_1` 0.806 -> 0.038, `uni_2` 0.532 -> 0.009 |
| Per-label Fire wording, broadened (3 variants: "Wildfire", "fire or burning flames or glowing embers", "a bright fire") | 1–6 | **2/6** | 1–2/5 | 2/2 | control in the opposite direction: `bf_1` -> 0.047 ("Wildfire"), 0.081, 0.319. Narrowing and broadening both destroy true-Fire recall |
| Vocabulary `+Campfire` | 7 | 5/6 by crossing | 2/5 | **1/2** | `syn_2` Rain 0.419 -> 0.202; true-Fire margins fall (`bf_1` 0.806 -> 0.472, mean Fire-on-Fire 0.651 -> 0.530) |
| Vocabulary `+Warm interior lighting` | **1** | 4/6 | **1/5** | **1/2** | `uni_2` 0.532 -> 0.345; the sink clears 0.35 on 15/37 assets and tops `bf_1`, a true fire render |
| Vocabulary all 8 candidates | **0** | **0/6** | 1/5 | 1/2 | `fire.jpg` 0.272, `val_1` 0.120 |
| Checkpoint swap (`openai/clip-vit-large-patch14-336`, 15-render probe) | 5 | 5/6 | n/a | n/a | not a config change: ~1.7 GB download; ~2.35 s per frame measured on this machine |

Checkpoint probe (Dev review, not calibration): `openai/clip-vit-large-patch14-336` was
scored on 15 renders (9 warm-FP + 6 true-Fire) with B/32 in the same session. It takes warm
FP 9 -> 5 (`ods_1` 0.794 -> 0.814, `uni_1` 0.509 -> 0.753, `rog_2` 0.543 -> 0.375, `ods_0`
0.560 -> 0.326, `sh_3` 0.579 -> 0.267, `syn_0` 0.384 -> 0.210, `val_4` 0.569 -> 0.156 drop
out; `val_3` 0.739 -> 0.592 and `ods_3` 0.390 -> 0.497 remain) while true Fire stays 5/6
(misses `sh_2` 0.008, as B/32 does). That is *partial* separation at equal recall —
evidence a better checkpoint can help — but it costs ~2.35 s per frame on this machine
against a same-session B/32 median of ~130 ms, i.e. roughly 12x the 200 ms Phase-1 target
and ~18x the current median. Not calibration: no Forest/Ocean/Rain/Snow run, no threshold
sweep. Probe artifacts (local): `harness/probe_b32_2026-12-15.json`,
`harness/probe_l14336_2026-12-15.json`.

Threshold crossings are what the stabilizer acts on (score >= enter in ALL
window frames), but a near-boundary score is not
a healthy detection. `+Campfire`'s "no true-Fire cost" is a crossing artefact: its
Fire-on-Fire-truth mean falls 0.651 -> 0.530. Any future lever comparison must carry the
margins, not just the crossings.

### Decision criterion (stated, not implicit)

A lever is shippable only if it removes warm false positives **without dropping Fire
activation below the project's existing bar**: >= 80% of ground-truth Fire renders at or
above the enter threshold (SS-011 design bar, quoted in #34). Baseline Fire is 5/6 = 83%.
No config-level lever both zeroes the warm set and holds Fire at 5/6. Of the levers that
hold 5/6, T=0.40 leaves 7 of 9 warm false positives, `+Campfire` costs Rain and the margin,
and the checkpoint probe is not a config change. Under that criterion **no configuration
change to the current checkpoint qualifies**; only a different checkpoint might, and the
probe says it would have to be calibrated before anyone believes that.

Stacking levers (e.g. `game footage: {}` plus a Fire-only threshold of ~0.60 would zero the
warm set while keeping `bf_1` 0.744) is possible but is overfitting on n=6 Fire renders and
is explicitly out of scope.

## Approaches considered

- **A. Per-label Fire enter threshold** (#41 option 2a). Measured, and it does not behave
  as a single switch. A Fire-only T=0.40 removes the two weakest warm renders (`ods_3`
  0.381, `syn_0` 0.388) at zero true-Fire cost — a free partial win — but no threshold
  reaches zero warm FPs without cost: the only band that does is 0.786–0.806 (0.02 wide,
  with `bf_1` 0.806 surviving by 0.006 — one render away from silencing the strongest
  campfire in the library), and it pays with `sh_1` 0.572 and `uni_2` 0.532, taking Fire to
  3/6. **Ruled out** against the zero-warm-FP goal, and recorded as a costed option rather
  than as impossible: the partial win is real but needs per-label threshold machinery
  (config + stabilizer) for two of nine false positives.
- **B. Prompt / wording change** (#41 options 1 and 2b). The 2026-12-13 spike tested 10
  prompt variants (9 single templates plus one 4-template ensemble) for Forest recall; this round re-read its raw vectors for the warm-FP column
  and found `game footage: {}` is in fact the strongest single lever measured (warm FP
  9 -> 2, Forest 2/5 -> 3/5, Rain/Ocean/Snow unchanged) — it costs two true-Fire renders.
  Targeted Fire-wording variants were tested in both directions: narrowing ("flames
  burning", "a campfire with flames", "a forest fire", ...) and broadening ("Wildfire",
  "fire or burning flames or glowing embers", "a bright fire") each drop true Fire to 2/6.
  **Ruled out** on the criterion above. For #34, the best Forest under any *shipped-family*
  template is 3/5; `a photo of {}` reaches 4/5 only at enter 0.25 (where Fire is unchanged
  at 5/6 but the warm false positives rise 6 -> 7), so Forest is not closable by wording
  alone at the shipped threshold.
- **C. Vocabulary expansion / sink labels** (#41 option 2c). Measured across 9 label sets
  (table above). Best warm-FP result costs true Fire and Forest/Rain; the all-candidates
  set zeroes warm FPs and true Fire alike. It would also need a code seam: the vocabulary
  is exactly `sorted(decision.scene_mappings keys)` (`bootstrap.py`), and
  `DecisionEngine` requires each mapping to carry a non-empty `scent` — so a
  recognise-but-never-fire label has no valid mapping today and would need an
  `ai.scene_labels` seam distinct from the mappings (out of scope here). **Ruled out.**
- **D. Checkpoint swap** (#34 option 2). **Deferred, not rejected, and not yet
  calibrated.** The 15-render probe above shows partial separation at equal true-Fire
  recall, so accuracy is not the obstacle — latency is: ~2.35 s per frame measured on this
  machine versus a same-session B/32 median of ~130 ms and a 200 ms Phase-1 target. A
  224-input ViT-L/14 variant would cut the vision cost roughly in half but was not tested.
  `openai/clip-vit-large-patch14-336` is a ~1.7 GB download (HF API metadata 2026-12-15:
  `model.safetensors` 1711 MB plus a duplicate 1711 MB `.bin`; the current checkpoint's
  `pytorch_model.bin` is 605 MB). Download size, an inference path that misses the budget
  by ~12x, and the full calibration run it needs are a product-owner decision.
- **E. Accept as a mood policy.** Rejected by the ruling above.

**Chosen: record the ruling and the measured frontier, reconcile the issue bodies, and
escalate lever D to the product owner.** Nothing in `app/`, `config/` or the tests changes:
A–C each break the activation bar (or, for the partial threshold win, are not worth the
machinery), and D is blocked on a user decision about a ~1.7 GB download and an inference
path ~12x over the latency target.

Scope note (Dev F-02): the claim is "no *measured* lever removes the warm false positives
without paying in true-Fire, Forest or Rain activation" — not a claim about all possible
models or wordings.

## Functional requirements

- FR1: The repo records the #41 ruling (Fire-on-warm = noise) with the evidence behind it,
  including the two fire-adjacent renders and the live-run log lines.
- FR2: The repo records the frontier table — every measured lever, the false positives it
  removes, the true Fires and other labels it costs — plus the decision criterion, so the
  next engineer does not repeat the spikes.
- FR3: Issue #34's body is reconciled: the stale "activation 14/15" claim is corrected to
  the measured per-label table (AC-only 14 of 20 truth labels activate), and the ruled-out
  levers are listed with their numbers.
- FR4: Issue #41 is updated with the ruling and the frontier; the earlier "template changes
  move these mildly" sentence is corrected (`game footage: {}` removes 7 of 9).
- FR5: A follow-up issue carries the checkpoint-swap lever with its measured preconditions
  (download size, the 15-render probe, the measured per-frame latency) and says plainly
  what was *not* measured (full activation, thresholds, a 224-input ViT-L/14 candidate).

## Non-functional requirements

- NFR1: No runtime, config, dependency or CI change; the suite and coverage gate are
  untouched and must stay green.
- NFR2: No calibration asset, raw score vector or harness script is committed. The summary
  tables live in the repo so the reasoning is auditable without the raw files; the raw
  vectors stay local.
- NFR3: Every number in the repo docs is reproducible from the named local harness command
  plus the local library; no number is quoted from a deleted ledger.

## Acceptance criteria

- AC1: A reader of `docs/DECISIONS.md` can state the ruling, name every ruled-out lever
  with its deciding number, and see the criterion that ruled them out.
- AC2: Every quantitative claim in the committed docs names the artifact it came from
  (harness script + JSON under the local calibration directory, the 2026-12-13 spike, or
  the quoted log lines); no committed doc claims verifiability it does not have (NFR2).
- AC3: The branch diff touches only `docs/**`. Checked with `git status --porcelain` plus
  `git diff --stat` after committing — `git diff --stat origin/main...HEAD` alone does not
  see untracked files, and the repo root holds an untracked, not-gitignored `report.html`
  that must not be swept in.
- AC4: #34 and #41 bodies match the shipped pipeline's measured behaviour; #34 stays open
  (activation gap unresolved), #41 carries its ruling.
- AC5: Full suite green on the branch (no code changed — regression guard, not new tests).

## Error handling / edge cases

- The risk this round is quoting a stale or wrong number. Mitigated by re-measuring the
  baseline control first: V0 reproduces the 2026-12-13 spike's `"{} in a video game
  environment"` row exactly (`spike_scores.json`), not the older `scores.json` (old
  template, e.g. `ods_1` 0.908 there vs 0.786).
- Small n: Forest 5, Rain 2, Fire 6 ground-truth renders. One flip moves a label 20-50
  points. The ruling does not rest on a one-render margin (every losing lever loses >= 2
  true Fires or >= 20% of another label), but the checkpoint decision should be re-measured
  on a larger library before anything ships.
- `spike_fire_text.py` hard-codes the warm list rather than deriving it from `labels.json`;
  it will drift if renders are added. Recorded as a harness caveat, not fixed (local tool).
- Denominators: `sh_2` (curated Snow+Fire) scores Fire 0.034 under every lever, so the
  effective Fire-suppression denominator is 5, not 6; counts are reported as measured.
- Both harness scripts take the same two arguments:
  `.venv/Scripts/python -I harness/<script>.py <calibration_dir> <out_json>`.
- The pipeline's own 512 px INTER_AREA downscale happens before the HF processor's BICUBIC
  resize to 224; Dev measured the effect on the normalised pixel mean at ~0.001, so the
  numbers are faithful to the pipeline but are not the model's best view of a 1080p render.

## Privacy / security

No new data collection; no asset leaves the machine (local-first, ADR-0003/0004). Network
access during this work: a HuggingFace API metadata query to size the deferred checkpoint,
and — during Dev's review — the probe itself, which pulled `openai/clip-vit-large-patch14-336`
(~3.4 GB: safetensors + duplicate `.bin`) into the local HF cache. Nothing was committed
and the cache entry is disposable. Committed docs reference the calibration directory by
name, not by a personal home path.

## Performance expectations

No change. A future checkpoint swap must re-measure the < 200 ms CPU inference target
before adoption.

## Out of scope

- Implementing per-label thresholds, a new vocabulary, an `ai.scene_labels` seam, or a
  template change.
- Downloading or evaluating any alternative checkpoint; stacking levers.
- The Forest activation gap itself (#34 stays open; a Forest-specific enter threshold is
  a candidate there and is not evaluated in this change).
- Creating the remaining project knowledge docs (PROJECT_CONTEXT / ARCHITECTURE / ROADMAP).

## Risks

- R1: "No change" can read as "no answer". Mitigated by the frontier table, the follow-up
  issue, and an explicit product question in the PM report.
- R2: The five scents are fixed cartridges (Pine, Petrichor, SeaBreeze, ColdMint, Smoke);
  any sink-label design collides with that. Recorded so the next attempt does not
  rediscover it.
- R3: Numbers come from still renders on a small library; the live log shows a worse
  oscillation than the stills suggest. Recorded in the issue updates.
- R4: The warm-FP set is fixed from the baseline; a future checkpoint could introduce FPs
  on renders that are neutral today. The follow-up issue says to re-derive per variant.