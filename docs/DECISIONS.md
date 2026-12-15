# SceneSense decision record

Living record of product and engineering rulings that are not obvious from the code.
Newest first. Each entry: the decision, the date, the evidence, and what would reopen it.

---

## D-003 — Issue #29 remaining subtasks: test-side scenario sims, budget-only perf assertions (#29)

**Date:** 2026-12-15. **Status:** decided by the PM; shipped on
`feat/issue29-sim-perf-tests`.

**Decision.** The hardware-simulation and performance-test subtasks ship as
test-only changes with three pinned rulings:

1. **No `app/` surface.** Scenario behaviour for the device-controller tests
   lives in test-side subclasses of the real `SimulatedTransport`
   (`tests/integration/test_simulated_device_scenarios.py`), injected via the
   existing `SerialController(transport=...)` seam or class-patched for the
   Bootstrap-route FR1. A `transport_factory` seam or app-side behavior knobs
   were rejected: injection + subclassing already covers every scenario
   (verified by QA experiments), and the real class is the behavioral
   contract firmware #20 must mirror — the tests exercise it directly.
2. **Strict sims record, never raise.** The controller classifies a raised
   `ValueError` as a dead port (`_write`) and `_run` swallows everything
   else, so a raising sim produces a silent disconnect instead of a test
   failure. Sims record protocol violations in `strict_errors`; every
   scenario asserts it empty.
3. **Perf tests assert budgets, not tightened numbers.** Wall-clock
   assertions exist only at the product criteria (SS-008's 0.5 s
   end-to-end; the capture-FPS pacing window) with a >=1.6x margin rule and
   timestamp-based loop counting. They live in `tests/integration/` (repo
   convention), not a new `tests/performance/` directory; real-display and
   real-CLIP timing stay manual (SS-010/SS-009).

**Evidence.** Round-1 reviews (QA + Dev, both with executed experiments;
ledger `docs/agent-workflow/29/discussions.md`): FR9 measured 0.25-0.27 s
against the 0.5 s budget (~1.9x margin, coverage-invariant); FR8's
slow-then-fast design separates shipped pacing (~5 fast-phase iterations per
0.5 s) from a deadline-replay burst (~12); negative checks proved the
same-id/fresh-id, nack-definitive, FR9 and FR10 assertions bite. Full suite
340 passed; coverage 90.97% vs the 87 floor; ruff baseline unchanged at 83.

**Reopen if.** Firmware #20 needs the sim itself to model busy/replace
semantics in `app/`; or the new wall-clock tests prove structurally flaky
(the remedy is wider margins or arithmetic conversion, never deleting the
gate); or a perf budget changes in config (FR10 then fails by design).

**Related:** issue #29 (closes with this PR), #19/PR #37 (controller),
#20 (firmware adopts `SimulatedTransport` as its reference behavior).

---

## D-002 — Adopt the `game footage: {}` prompt template; checkpoint deferred to GPU (#41, #34, #46)

**Date:** 2026-12-15. **Status:** decided by the product owner; shipped on
`fix/fire-warm-fp-template`.

**Decision.** The owner took the D-001 reopen condition: `game footage: {}` is
accepted as a deliberate trade and shipped as `PROMPT_TEMPLATE`. The checkpoint
swap (#46) is deferred to the Phase-2 GPU revisit, not rejected; the ~3.2 GB
probe cache (`clip-vit-large-patch14-336`) was deleted at the owner's request
and is re-downloadable if #46 resumes.

**Measured trade (37-asset local library, enter 0.35, `spike_scores.json`).**
Warm-imagery Fire FPs 9 -> 2 (`val_3` 0.411, `uni_1` 0.536 remain). Forest
2/5 -> 3/5 (`sh_1` Forest 0.030 -> 0.356). True Fire 5/6 -> 3/6: `sh_1`
flips to Forest, `uni_2` to Rain 0.414 — neither render goes silent, both
re-scent; `sh_2` was already below bar. Strong fires keep >= 0.744 (`fire.jpg`
0.902, `val_1` 0.895, `bf_1` 0.744). Unchanged: Ocean 6/7, Rain 2/2, Snow
6/7. AC-only truth activation 14/20 -> 13/20.

**Why this over the alternatives.** One-line change, no new machinery. The
Fire-only thresholds need per-label plumbing for less relief (T=0.40 removes
2 of 9; T~0.80 removes all 9 but costs 3 of 6 true Fires, and `bf_1` survives
by 0.006). The >= 80% Fire-label bar is restated as scene-level activation:
every ground-truth render still fires *a* scent, and the D-001 noise cases
stop smelling like smoke.

**Reopen if.** The GPU checkpoint (#46) is calibrated and beats this trade;
or `val_3`/`uni_1` prove costly live; or the owner prefers per-label
thresholds once that machinery exists anyway.

**Related:** D-001 (ruling + frontier table), issue #41 (closes with this
decision), #34 (Forest gap persists: `bf_0` 0.144, `sh_4` 0.036), #46
(checkpoint deferred — evaluated and closed, see postscript).

**Postscript (2026-12-15) — GPU reopen condition evaluated: NOT met. This
decision stands.**

Checkpoint swap (#46) calibrated on GPU per the reopen condition:
`openai/clip-vit-large-patch14-336` ("L/14-336") and `openai/clip-vit-large-patch14`
224-input ("L/14-224") on an RTX 5070 Ti (16 GB, Blackwell sm_120), torch
2.13.0+cu130, fp32, same template (`game footage: {}`), same 37-asset library,
same ground truth. Validity check: GPU fp32 B/32 scores reproduce the CPU table
above to max drift 0.0009 across all 37 common assets.

- **Latency objection is dead.** Per-frame medians (preprocess included, through
  the real `AIEngine`): B/32 41 ms, L/14-224 50 ms, L/14-336 62 ms (p90 75) —
  all inside the 200 ms budget with 3–5x headroom. fp16 offered no speed benefit
  at these sizes and perturbed scores; fp32 is what was gated on.
- **Recognition regressed.** L/14-336 at enter 0.35: warm-imagery Fire FPs
  2 -> 3 (`val_3` 0.625, `uni_1` 0.422, `ods_1` 0.357), Forest 3/5 -> 2/5
  (`sh_1` flips to Ocean 0.472), Snow 6/7 -> 5/7, true Fire 3/6 -> 4/6
  (`uni_2` back at 0.527). The 224 variant triples the wall (6 FPs).
- **No threshold rescues it.** Sweep 0.25–0.50: enter 0.25 grows warm FPs to
  8/16; enter > 0.625 costs `uni_2` and worsens Forest/Snow. No (enter, exit)
  pair passes — same as the B/32 baseline.
- **Forest's miss is checkpoint-independent.** The renders the swap was supposed
  to rescue stay confidently Ocean on the larger checkpoint (`bf_0` 0.786 ->
  0.904; `sh_4` 0.852 -> 0.803). #34's last lever is closed.

**Verdict: NEGATIVE** — neither candidate beats the trade above; D-002 stands.
Issue #46 closed (measured, not deferred); #34 closed 2026-12-15 at the
Phase 1 closeout — the Forest gap persists with every known lever (prompt,
threshold, vocabulary, wording, checkpoint) exhausted and stands as a
documented, accepted limitation; a different model family, fine-tuning, or
re-grounded truth would be new work (Phase 2 research), not a lever on this
frontier.

Evidence is local-only: calibration harness + GPU score vectors
(`scores_gpu_b32.json`, `scores_gpu_l14_336.json`, `scores_gpu_l14_224.json`
under `C:/Users/poach/scenesense-calibration/harness/`) — never committed, per
the standing local-only rule. Kept side effect: the dev venv now runs CUDA
torch (B/32 inference on this machine 98 -> 41 ms); `requirements.txt`
unchanged (`torch==2.13.0` is PEP 440-satisfied by `2.13.0+cu130`).

---

## D-001 — Fire-on-warm is noise, not a mood feature (#41)

**Date:** 2026-12-15. **Status:** ruled; no fix shipped — every measured lever breaks the
activation bar, and the one lever that does not needs a product decision. *(Superseded by
D-002: the owner made that product decision the same day.)*

**Decision.** A scene may enter as `Fire` only when the frame actually contains fire.
Warm palettes, golden-hour lighting, gold UI accents and torch-lit interiors are not Fire,
and firing Smoke on them is a defect to be fixed, not a mood to accept.

**Evidence.** With the shipped configuration (5-label vocabulary, template
`"{} in a video game environment"`, enter 0.35 / exit 0.20), 9 of the 15 AC renders whose
ground truth is none of the five scenes score Fire >= 0.35 and fire Smoke: `ods_1` 0.786,
`val_3` 0.720, `val_4` 0.581, `sh_3` 0.565, `ods_0` 0.562, `rog_2` 0.543, `uni_1` 0.538,
`syn_0` 0.388, `ods_3` 0.381. Two of them are fire-*adjacent* judgement calls and are
recorded as such: `val_3` is a torch-lit stone hall, `uni_1` a grey city with chimney smoke
plumes. Neither contains a flame the player would expect to smell, and Smoke is the mapped
scent, so both count as noise — but they could move under re-ground-truthing.

Live behaviour is worse than the stills: the 2026-12-13 run logged
`Stable scene: Fire (confidence=0.70 ...)` then `Scent triggered: Smoke for Fire
(intensity=0.5, duration=2.0s)` at 16:40:36Z on a warm desktop with no fire content, and
Smoke fired 7 times in the next 5 minutes while Fire/Forest oscillated 0.26–0.95
(`logs/scenesense/app.log`, gitignored, hence quoted).

**Mechanism.** Not "warm colour is near fire". Warm renders go to whichever warm label
exists (`Sunset` tops `ods_1`/`ods_2`/`sh_1`/`sh_4`/`syn_3`/`val_2`/`bf_4`; `Torch` tops
`uni_0`/`uni_1`/`uni_2`/`val_1`/`val_2`/`val_4`/`forest.jpg`/`bf_1`). Fire wins only
because it is the sole fire-adjacent label in a five-label set: it absorbs the residual
softmax mass that has nowhere else to go.

**The frontier (measured 2026-12-15, 37-asset local library, enter 0.35).**

| Lever | Warm FP (of 9) | True Fire >= 0.35 | Forest | Rain | Cost |
|---|---|---|---|---|---|
| Shipped config | 9 | 5/6 | 2/5 | 2/2 | reference |
| Fire-only enter threshold T ~ 0.80 (clean band 0.786–0.806) | 0 | 3/6 | 2/5 | 2/2 | loses `sh_1` 0.572, `uni_2` 0.532; `bf_1` 0.806 survives by 0.006 |
| Fire-only enter threshold T = 0.40 | 7 | 5/6 | 2/5 | 2/2 | free partial win: drops `ods_3` 0.381 and `syn_0` 0.388 at no cost — but cannot reach zero |
| Template `game footage: {}` | 2 | 3/6 | 3/5 | 2/2 | loses `uni_2`, `sh_1`; gains `sh_1` Forest 0.030 -> 0.356 |
| Per-label Fire wording, narrowed (5 variants) | 0–3 | 2/6 | 1–2/5 | 2/2 | "flames burning": `bf_1` 0.806 -> 0.038, `uni_2` 0.532 -> 0.009 |
| Per-label Fire wording, broadened (3 variants) | 1–6 | 2/6 | 1–2/5 | 2/2 | control: "Wildfire" -> `bf_1` 0.047, "fire or burning flames or glowing embers" -> 0.081 |
| Vocabulary `+Campfire` | 7 | 5/6 by crossing | 2/5 | 1/2 | `syn_2` Rain 0.419 -> 0.202; Fire-on-Fire mean 0.651 -> 0.530 |
| Vocabulary `+Warm interior lighting` | 1 | 4/6 | 1/5 | 1/2 | `uni_2` 0.532 -> 0.345; sink tops `bf_1`, a true fire render |
| Vocabulary all 8 candidates | 0 | 0/6 | 1/5 | 1/2 | `fire.jpg` 0.272, `val_1` 0.120 |
| Checkpoint swap (`clip-vit-large-patch14-336`, 15-render probe) | 5 | 5/6 | not measured | not measured | ~1.7 GB download; ~2.35 s per frame measured (same-session B/32 median ~130 ms) |

Threshold crossings are what the stabilizer acts on (>= enter in ALL window frames), but
they hide margin loss: `+Campfire` keeps 5/6 only by crossing. Compare margins too.

**Criterion used to rule levers out.** A lever is shippable only if it removes the warm
false positives without dropping Fire activation below the project's existing bar — >= 80%
of ground-truth Fire renders at or above enter (SS-011 design bar, #34). Baseline Fire is
5/6 = 83%. No config-level lever both zeroes the warm set and holds Fire at 5/6: of those
that hold 5/6, T=0.40 leaves 7 of 9 warm false positives, `+Campfire` costs Rain and the
margin, and the vocabulary sinks all cost Forest, Rain or true Fire. Stacking levers could
do better but is overfitting on n=6 Fire renders.

**Reproduction.** Local-only harness (never committed), under the user's
`scenesense-calibration/` directory: `harness/spike_vocab_expansion.py` ->
`harness/vocab_run1.txt` + `vocab_scores.json`; `harness/spike_fire_text.py` ->
`harness/fire_text_run1.txt` and `harness/fire_text_run2.txt` ->
`fire_text_scores.json`; the 2026-12-13
`harness/spike_prompt_variants.py` -> `spike_scores.json`. Run with
`.venv/Scripts/python -I <script> <calibration_dir> <out_json>`. The tables above are the
auditable summary; the raw vectors stay local by policy.

**What is blocked.** The lever that could satisfy the bar is a checkpoint swap — deferred,
not rejected, and not yet calibrated. A 15-render probe (Dev review, 2026-12-15, not a
calibration run) scored `openai/clip-vit-large-patch14-336` against B/32 in one session:
warm FP 9 -> 5 with true Fire unchanged at 5/6, so a bigger checkpoint does separate warm
palettes from flame — partially. The obstacle is latency, measured on this machine at
~2.35 s per frame against a same-session B/32 median of ~130 ms and the 200 ms Phase-1
target in
`docs/research/LATENCY.md`. A 224-input ViT-L/14 candidate would cut the vision cost
roughly in half but was not tested. Download size (~1.7 GB: HF API metadata 2026-12-15,
`model.safetensors` 1711 MB plus a duplicate 1711 MB `.bin`), an inference path ~12x over
budget (~12x), and a full calibration run are a product-owner decision; tracked as issue
#46, not started.

**Reopen if.** A candidate checkpoint is calibrated on a larger library and separates warm
palettes from flame without costing recall; or the product wants a warm-scene scent as a
feature; or the owner accepts losing `sh_1`/`uni_2` and opts for the ~0.80 Fire-only
threshold or the `game footage: {}` template as a deliberate trade.

**Related:** issue #41 (ruling recorded there), issue #34 (activation gap — same checkpoint
question; Forest misses are semantic misreads that survive every wording),
`docs/superpowers/specs/2026-12-15-fire-warm-fp-levers-design.md`.