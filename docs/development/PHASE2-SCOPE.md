# SceneSense Phase 2 Scope

> **Version:** 1.0
> **Status:** Approved 2026-12-15 — the PR #58 merge was the approval; the §8 issues were
> created the same day (#59–#64). The first slice (#59 + #60) ran 2026-12-15; verdict in
> `docs/DECISIONS.md` (D-004).
> **Date:** 2026-12-15
> **Module:** `development`
> **Type:** Docs-only scoping. No product code, dependencies, config, tests, or CI change.

This document is the authoritative Phase 2 scope. It restates the goal, lists the in-scope
items with the repo's P0–P3 priority convention and a rationale each, names the explicit
non-goals, records dependencies and risks, recommends a first slice, and lists the proposed
GitHub issues. It is grounded in what Phase 1 actually shipped and in the D-001/D-002
decision record (`docs/DECISIONS.md`), not in aspiration.

---

# Table of Contents

1. Phase 2 goal, restated
2. Where Phase 1 left us (grounding)
3. Reconciling the roadmap docs
4. In-scope items (P0–P3)
5. Explicit non-goals
6. Recommended first slice
7. Dependencies and risks
8. GitHub issues (#59–#64, created 2026-12-15)
9. TASKS.md alignment and the Appendix A status
10. Judgment calls for the owner to scrutinize

---

# 1. Phase 2 goal, restated

Phase 1 shipped a working end-to-end pipeline — capture → CLIP recognition → scene
stabilization → decision engine → event bus → device/simulation — and accepted one known
limitation: the Forest activation gap. The recognition frontier for the shipped model
(ViT-B/32) on the local calibration library is **exhausted**: every config-level lever
(threshold, prompt template, Fire wording, vocabulary) and the GPU checkpoint swap (L/14-336
and L/14-224) were measured and ruled out by D-001 and D-002. The Forest gap stands as a
documented, accepted limitation.

**Phase 2 is "Smarter Recognition": improve and broaden how well SceneSense understands the
scene, beyond the exhausted ViT-B/32 frontier — while preserving the pipeline, the latency
budget (<200 ms inference / <500 ms end-to-end), local-first privacy, and the
no-heavy-dependency-without-owner-sign-off posture.**

This is the thread D-002's postscript hands directly to Phase 2:

> "a different model family, fine-tuning, or re-grounded truth would be new work (Phase 2
> research), not a lever on this frontier."

Phase 2 is **not** the productization phase (profiles, plugins, SDK, dashboard overhaul) and
is **not** blocked by, or dependent on, the hardware track (#20).

---

# 2. Where Phase 1 left us (grounding)

Facts verified against the shipped code and the decision record on 2026-12-15 (main @
`c584e5f`):

- **Pipeline shipped end-to-end.** Capture (mss + resize + rate-correct loop + drop-oldest
  frame slot) → `AIEngine` → `SceneStabilizer` → `DecisionEngine` → `EventBus` →
  `SerialController` / `SimulatedTransport`. Host-side device controller is merged and
  simulation-verified (PR #37). Firmware + hardware are the only open Phase 1 work (#20).
- **Mixed-scene recognition (SS-011) shipped.** The AI engine returns a per-label score
  vector (`predict_scene` → `dict[label, prob]`); the stabilizer is an **active-scene-set
  tracker** applying one global enter/exit pair (0.35 / 0.20) to every label; the decision
  engine fires scent for the dominant scene **and** for each newly-entered secondary scene
  (Goal 4), bounded by the shared per-scent cooldown. *Consequence: software-side scene
  blending is already done — it is not a Phase 2 item.*
- **The recognition vocabulary is config-driven.** `AIEngine` builds its prompts from
  `sorted(decision.scene_mappings keys)` (`bootstrap.py`); adding a mapping makes a label
  recognizable with no code change — but each mapping must carry a non-empty `scent`, and
  the five scents are fixed cartridges (Pine, Petrichor, SeaBreeze, ColdMint, Smoke; D-001
  frontier note R2). A "recognize-but-never-fire" sink label would need an `ai.scene_labels`
  seam distinct from the mappings (noted as out-of-scope in the fire-warm-fp spec).
- **The recognition frontier is exhausted for ViT-B/32** (D-001, D-002). Measured on the
  37-asset local library (30 AC renders + 7 royalty-free photos; ground truth Fire 6, Forest 5,
  Rain 2, Ocean 7, Snow 7 — small n):
  - Shipped template `"{} in a video game environment"` → warm-Fire false positives 9.
  - Template `game footage: {}` (shipped per D-002) → warm FPs 9 → 2, Forest 2/5 → 3/5, at
    the cost of true Fire 5/6 → 3/6. This is the accepted trade.
  - Threshold, Fire wording (narrowed and broadened), and vocabulary expansions each cost
    true-Fire recall, Rain, or margin — D-001's ruling: "no config-level lever both zeroes the
    warm set and holds Fire at 5/6" (the then-operative ≥80% Fire-activation bar; baseline
    83%). D-002 later accepted Fire 3/6 as part of the shipped trade (see §4.1).
  - GPU checkpoint swap (L/14-336, L/14-224 on an RTX 5070 Ti) measured **negative** — neither
    beats the shipped trade; Forest's miss is checkpoint-independent.
- **GPU already auto-detected in code.** `AIEngine._load_clip_model` sets
  `device = "cuda" if torch.cuda.is_available() else "cpu"`. On the dev machine the venv runs
  CUDA torch (`torch==2.13.0` is PEP 440-satisfied by the local `2.13.0+cu130`); B/32
  inference measured 98 ms (CPU) → 41 ms (GPU). `requirements.txt` still pins the
  CPU-nominal `torch==2.13.0`; GPU is a dev-machine capability, not a supported/tested path.
- **Test/CI posture.** ~340 tests, coverage gate (87% floor on `app` + `config`), CI lint +
  test on every PR. The CI test job installs a curated dependency subset and the AI tests use
  fake model bundles — **CI never imports torch or downloads weights**; real-CLIP timing is a
  manual, user-present task (SS-009/SS-010 precedent).
- **Calibration asset.** A local-only calibration library + harness live outside the repo (the
  `scenesense-calibration` directory; local-only, never committed). It reproduces
  `AIEngine._classify` exactly and is the measurement asset Phase 2 reuses and extends.

---

# 3. Reconciling the roadmap docs

The roadmap is described inconsistently across four docs. This scope resolves the conflict;
the resolutions are judgment calls flagged again in §10.

| Doc | Calls Phase 2 … |
|---|---|
| `docs/development/TASKS.md` | "Smarter Recognition": native capture, GPU, dynamic FPS, weather, time-of-day, better confidence, scene blending, scent intensity scaling, **user profiles**, custom scent mappings |
| `README.md` | "AI Improvements": better models, event detection, faster inference, more environments |
| `docs/vision/ROADMAP.md` | "Intelligence": more environments, weather, lighting, event detection, better AI |
| `docs/research/REFERENCES.md` (+ `LATENCY.md`) | Both put native capture + GPU in Phase 2; `REFERENCES.md` alone puts **Florence-2 in Phase 3** (`LATENCY.md` Phase 3 = predictive, no Florence-2) |

**Resolution adopted here:**

- Phase 2's identity is the **TASKS.md heading ("Smarter Recognition") and D-002's handoff**
  — recognition quality and coverage of the *environment* labels. This is the most recent,
  most authoritative statement of the recognition direction.
- **Productization moves to Phase 3.** "User profiles" and "custom scent mappings (UI)" leave
  Phase 2 — they are product/config work, consistent with `docs/vision/ROADMAP.md` Phase 3
  ("Productization"), `README.md` Phase 3 ("Platform Features"), and `docs/vision/NON_GOALS.md`
  (no plugin system / accounts now). The `scene_mappings` *mechanism* already exists; surfacing
  it in a UI is Phase 3.
- **Transient event detection (explosion, vehicle, weapon, etc.) moves to Phase 3.** TASKS.md
  already places these under "Phase 3 — Gameplay Awareness"; they need temporal/motion
  understanding (`docs/research/AI_MODELS.md` Phase 5), which is a distinct capability from
  Phase 2's environment recognition. `README.md`/`docs/vision/ROADMAP.md` list "event
  detection" under Phase 2; this scope deliberately defers it to keep Phase 2 focused.
- **"Scene blending" is removed from Phase 2 as already shipped** (SS-011, software side).
  Hardware simultaneous/sequential blending is #20 + Phase 4.
- **Two other old TASKS.md Phase 2 bullets are accounted for, not dropped silently:** "Better
  confidence models" folds into §4.1 (model family) and §4.4 (fine-tuning); "Scent intensity
  scaling" is largely present already (the decision engine emits per-mapping `intensity` /
  `duration`) — confidence-modulated intensity is deferred to Phase 3 with the productization
  work, since it is only meaningful with hardware (#20) and UX.
- **Performance enablement (GPU) stays in Phase 2** because it is the enabler for the heavier
  models Phase 2's recognition work needs, and it is an explicit Phase 2 item in
  `docs/research/{REFERENCES,LATENCY}.md`. Native-capture APIs and dynamic FPS are deprioritized
  (see §4) because capture is not the pipeline bottleneck.

---

# 4. In-scope items (P0–P3)

Priority convention (from `docs/development/TASKS.md`): **P0** Critical · **P1** High ·
**P2** Medium · **P3** Low. Phase 2 has **no P0** items — nothing in it is critical/blocking
(Phase 1 is complete except the hardware-gated #20). Items are priority-ordered; only §4.1 is
the recommended *first* slice (§6) — the rest are sequenced by dependency, not a fixed order.

### 4.1 — Model-family recognition spike · **P1** · the core lever

Evaluate a **different model family** against the existing local calibration library — scored
against the shipped (D-002) baseline re-measured in the same run — and record a D-002-style
measured verdict.

- **Why P1.** This is D-002's #1 named direction and the heart of "Smarter Recognition." The
  frontier was exhausted *within the CLIP family* (bigger ViT-L/14 checkpoints); a genuinely
  different family with different training data is the untested question.
- **Candidates (named, not a survey — 2026 landscape):**
  - **SigLIP2 ViT-B/16-224** (Google) — the primary candidate and the direct family swap:
    sigmoid pairwise loss (no softmax contrastive), **no new package** (verified present in the
    pinned `transformers==5.14.1`: `Siglip2Model` / `Siglip2Processor`), same image-tower cost
    class as CLIP (~1.7x the FLOPs of B/32 at 224 px — ~10 ms-class on an RTX 5070 Ti, well under
    the 200 ms budget). SigLIP2 (Feb 2025) is now the default "better SigLIP." (Code-level caveat:
    the harness still needs a per-family scoring branch — see Method.)
  - **OpenCLIP** (LAION-community) — a cheap *optional* side-check bake-off: `ViT-B/32-laion2B`
    and `ViT-L/14-DFN` (via `open_clip_torch`, MIT). Different training corpus / data recipe
    (filtering, not LAION per se); plausibly better at separating warm vs cool palettes, but
    **not a promised win**. *Isolation caveat:* `open_clip_torch` is a pip install that could pull
    a different torch/transformers and invalidate the D-002 baseline the spike compares against —
    run it in a separate venv, or drop it and keep the spike SigLIP-only (which needs no isolation).
  - **Florence-2 and Qwen-VL were evaluated for fit and do not fit:** Florence-2 has no
    classification head (caption/detect then text-map — non-deterministic, variable latency)
    and is awkward for 5 fixed labels; Qwen-VL (Qwen3-VL / Qwen3.5, 2025-26) is dominated by
    vision-prefill + TTFT (~0.3-1 s+) and hallucination risk — wrong shape for real-time
    5-label classification. They may be useful *offline* (e.g. auto-labeling calibration
    images), not in the live path. Out of the spike's scope.
- **Method.** Reuse the existing harness and the existing 37-asset library, with the D-002
  accepted trade as the comparison floor. **The harness needs a per-family scoring branch:** the
  shipped `_classify` softmaxes CLIP's `logits_per_image`, but SigLIP/SigLIP2 are sigmoid-native
  (their intended probability is `sigmoid(logits_per_image)`, not a softmax over the label set).
  So a candidate is scored with its own native scoring and compared on a **family-appropriate
  metric** — threshold-free warm-FP-vs-true-Fire margin / rank separation (D-001's "report
  margins, not crossings" rule), with per-candidate thresholds calibrated as §4.2 contemplates —
  *not* CLIP's 0.35/0.20 applied to a sigmoid output. Time on CPU where it fits **and** on the
  dev machine's already-available CUDA torch (B/32 98 → 41 ms) — running a spike on GPU needs no
  dependency change; §4.3 is about *shipping* GPU support to all users, a separate concern.
- **Go/no-go acceptance (concrete).** In the **same run on the same (re-grounded) library**, score
  (a) the shipped baseline — ViT-B/32 + `game footage: {}` — and (b) each candidate, using the
  **shipped template as the primary row** (a family-specific template is a secondary row, never
  the comparison basis; template choice alone moves warm FPs 9 → 2, D-001). A candidate is worth
  adopting only if it is **strictly better than the same-run baseline** — fewer warm FPs and/or
  higher per-label activation (e.g. recovering Forest) — with **no label regressing**, re-deriving
  the warm-FP set per candidate (it shifts under re-grounding), and per-frame inference **< 200 ms
  on CPU** (governing budget — see §7); a GPU-only fit is a *conditional* verdict, not a fail
  (shipping it needs §4.3). Report margins, not just crossings (D-001). *D-002's published numbers
  (warm FPs 2, Fire 3/6, Forest 3/5, Ocean 6/7, Rain 2/2, Snow 6/7) are a historical reference,
  not the comparison basis — re-grounding changes the denominators; the ≥80% Fire bar is likewise
  superseded (D-002 accepted Fire 3/6).*
- **Deliverable.** A documented verdict (the repo's decision-record style), **not** a shipped
  model swap. *Spike artifact vs shipped dependency:* running a candidate downloads its weights
  into the **local HF cache only** (transient and disposable, like the ruled-out L/14 probe;
  never committed); **nothing lands in `requirements.txt` or shipped code** until a candidate
  clears the bar *and* an owner accepts the dependency.
- **Caveat that makes the spike necessary.** SigLIP2's scene-level evidence is thin and proxy
  (ImageNet/object-level benchmarks; remote-sensing scene work, not game renders), and its
  threshold behavior on *this* library is unmeasured — it must be run on the library, not
  assumed. This is exactly why the spike is a measurement, not a swap.
- **Grounding.** D-002 postscript ("different model family … Phase 2 research"); SS-009
  deferred "Florence-2/SigLIP" to "Phase 2+"; `docs/research/AI_MODELS.md` names SigLIP as
  CLIP's successor and `docs/implementation/AI_ENGINE.md` lists OpenCLIP among future models
  (OpenCLIP has no `docs/research/` grounding — an externally-named candidate).

### 4.2 — Re-ground + modestly expand the local calibration library · **P1** · measurement foundation

Harden the measurement asset every recognition verdict stands on.

- **Why P1.** D-001 itself rules that stacking levers is "overfitting on n=6 Fire renders,"
  and the fire-warm-fp spec says "the checkpoint decision should be re-measured on a larger
  library before anything ships." Every Phase 2 verdict (including §4.1's) is only as
  trustworthy as this library.
- **Scope.** Modest expansion — more ground-truth renders per label (especially Fire, Forest,
  Rain, which have n=2–6) and a cleaner ground-truth labeling pass; the two fire-adjacent
  judgement calls (`val_3`, `uni_1`) re-examined. **Local-only** — no image or raw score is
  ever committed (NFR2 precedent).
- **Deliverable.** A larger, re-labeled local library + a recalibrated **single global** enter/exit
  pair (the shipped stabilizer applies one pair to every label — per-label thresholds are unscoped
  machinery D-002 left open), recorded as a **decision record** — no images or raw scores are
  committed; the library stays outside the repo. Re-derive the harness's hard-coded warm-FP set
  when renders are added (it drifts otherwise). *P1 here means "gating prerequisite," not shipped
  product:* its output is a trustworthy measurement, not a user-facing feature.
- **Grounding.** D-001 "re-grounded truth"; fire-warm-fp spec "re-ground-truthing could
  reasonably move them" + the larger-library caveat.

### 4.3 — GPU inference as a supported, tested capability · **P1** · enabler

Make GPU inference a first-class, reproducible path rather than a dev-machine accident.

- **Why P1.** It is the enabler for the heavier-model and fine-tuning paths (§4.1, §4.4) to
  stay under the 200 ms budget, and it is an explicit Phase 2 item in
  `docs/research/{REFERENCES,LATENCY}.md`. Device selection already auto-detects CUDA, so the
  bulk is dependency/testing/docs — but grad suppression and failure behavior are small
  inference-path changes (see Scope).
- **Scope.** (a) The **dependency decision** — whether to pin a CUDA-capable torch build (or a
  documented install variant) vs the current CPU-nominal `torch==2.13.0`; (b) a **manual,
  user-present GPU timing check** with a documented install/repro path — **not** a CI test (CI
  stays on fake bundles, never imports torch); (c) re-measure and record the inference/E2E budgets
  on GPU. Device selection already exists (`ai_engine.py:146`), so this is **not** new
  device-selection code — but two inference-path items are: **(i) grad suppression** (`_classify`
  runs without `torch.no_grad`, building an autograd graph every frame — cheap on CPU B/32,
  VRAM/time on GPU with a heavier candidate), and **(ii) a defined failure behavior** beyond the
  one-shot latch (a CUDA OOM, or a broken driver that still reports `is_available()`, ends
  recognition for the run with no CPU retry — the likeliest real-user failure). fp16 is ruled out
  by D-002's measurement (no speed benefit, perturbed scores), not deferred.
- **Owner gate.** The dependency change is a product-owner decision (it affects every install);
  scoped here, decided when the item is picked up. Not changed in this run.
- **Grounding.** `ai_engine.py` CUDA auto-detect; D-002 postscript (dev venv runs CUDA torch,
  B/32 98 → 41 ms; `requirements.txt` unchanged); `docs/research/LATENCY.md` Appendix B
  (Phase 2 = GPU acceleration).

### 4.4 — Fine-tuning / prompt-tuning feasibility study · **P2** · evaluate, don't commit

Assess whether training on game-render data is worth it, *after* §4.1/§4.2 are measured.

- **Why P2.** It is D-002's #2 named direction but the heaviest, lowest-confidence lever: it
  needs labeled data that collides with the local-only + copyrighted-render constraint, and a
  16 GB GPU. Scope it as a **feasibility study with a go/no-go gate**, not a commitment.
- **Scope.** A 16 GB RTX 5070 Ti handles all of these on a few hundred images. Options to
  evaluate, cheapest-strongest first: **ProLIP** (2025 — tune only the small visual-projection
  matrix; SOTA-class few-shot, fast, transfers to SigLIP), **CLIP-LoRA / PEFT** (<1% params),
  **CoOp** prompt tuning (frozen backbone), and full ViT-B/32 fine-tune. *(Model-literature
  specifics — exact param counts, training time — are to be verified at pick-up, not asserted
  here.)* With a fixed 5-label set, zero-shot forgetting is irrelevant and **overfitting is the
  real risk**. **Dependency note:** the pinned `transformers==5.14.1` has no PEFT/ProLIP surface,
  so any §4.4 trial needs a new dependency — this is the item most likely to touch
  `requirements.txt`; the go/no-go gate decides whether that is worth it.
- **Go/no-go.** Proceed only if §4.1 + §4.2 leave a recognition gap worth training on.
- **Grounding.** D-002 postscript ("fine-tuning … Phase 2 research"); SS-011 rejected
  fine-tuning as Phase-1 scope but cited the training-free prompt-tuning lineage
  (arXiv:2403.01209, 2406.14830).

### 4.5 — Vocabulary / label expansion beyond the 5 core scenes · **P2** · coverage payoff

Broaden recognized scenes (more environments; weather; time-of-day/lighting) once the model
question is answered.

- **Why P2.** The recognition mechanism is cheap — the vocabulary is config-driven
  (`sorted(scene_mappings keys)`), so a new label needs a mapping, not code — but it is
  **quality-gated on §4.1/§4.2**: D-001's mechanism shows the label set shifts the softmax
  competition (Fire absorbs residual mass because it is the only fire-adjacent label), so
  expanding labels on an unverified model could worsen false positives. Sequence it after the
  model-family verdict.
- **Hard constraint.** The five scents are fixed cartridges and the decision engine keys the
  cooldown on **scent, not scene** — so a 6th *firing* label must reuse one of five scents, and two
  labels sharing a scent then starve each other under the shared 15 s cooldown. Scent assignment
  for new labels is therefore an **owner product decision**, not just "calibration"; ROADMAP's
  Phase 2 environment list (Desert, Beach, Cave, …) has no natural scent among the five. A
  "recognize-but-never-fire" sink label additionally needs an `ai.scene_labels` seam (D-001 R2) —
  unscoped engineering, its own item if pursued. **Landed 2026-12-23 via #79 (D-010):** the
  warm-rejection sink shipped as a top-level `sink_labels` config key (verbatim prompts,
  competing in the softmax, never published) instead of an `ai.scene_labels` seam — gate passed
  (warm any-label FP 14/16 → 11/16, GT identical). §4.5's expansion gating and the owner
  scent-assignment decision are unchanged.
- **Grounding.** SS-011 deferred vocabulary expansion; `docs/vision/ROADMAP.md` Phase 2 lists
  weather/lighting/more environments; `README.md` Phase 2 "more environments."

### 4.6 — Native capture APIs + dynamic capture FPS · **P3** · evaluate only

- **Why P3 (Low).** The repo's only measured capture figure is mss grab + NumPy copy **p50 56 ms
  / p90 72 ms** (4K, pre-SS-010; `docs/implementation/PERFORMANCE.md`) against an implementation
  target of **<50 ms** (`SCREEN_CAPTURE.md` / `PERFORMANCE.md`) — the <30 ms figure exists only in
  research `LATENCY.md`, and no post-SS-010 real-display capture measurement is recorded. Even at
  56 ms, **AI inference (87–130 ms CPU) dominates**, so capture is not the bottleneck and the P3
  demotion holds. Replacing mss with platform-native capture (e.g. Windows DXGI/Desktop
  Duplication) or adding dynamic FPS is speculative until capture is the *measured* bottleneck.
  Evaluate-only; promote if profiling says so. *Caveat:* mss is cross-platform; any native-capture
  work must preserve that or be explicitly Windows-scoped.
- **Grounding.** `docs/implementation/PERFORMANCE.md` (measured capture p50 56 ms; <50 ms target);
  `docs/research/{REFERENCES,LATENCY}.md` list native capture under Phase 2 performance.

---

# 5. Explicit non-goals

Phase 2 deliberately does **not** include:

- **Hardware track #20 (ESP32 firmware / diffuser).** Separate track; no Phase 2 software item
  depends on it — software runs against `SimulatedTransport`. (#20 firmware adopts
  `SimulatedTransport` as its reference behavior per D-003.)
- **Productization:** user profiles, plugin system, developer SDK, dashboard overhaul,
  custom-scent-mapping UI. → Phase 3 (`docs/vision/ROADMAP.md`, `README.md`,
  `docs/vision/NON_GOALS.md`).
- **Transient event detection** (explosion, vehicle, weapon, character state, motion). →
  Phase 3 "Gameplay Awareness" / temporal understanding.
- **Cloud inference, telemetry, gameplay recording, accounts.** Violates Local First
  (ADR-0003/0004, `docs/vision/NON_GOALS.md`, `docs/vision/ROADMAP.md` out-of-scope).
- **Object detection, segmentation, emotion recognition.** Semantic scene understanding only
  (`docs/vision/NON_GOALS.md`).
- **Committing calibration images or copyrighted AC renders.** Local-only policy (D-001/NFR2).
- **Closing the Forest gap as a committed goal.** It is an accepted limitation (D-002). Phase 2
  may *reopen* it via a new model family, but does not promise closure.
- **Hardware scene blending / simultaneous multi-scent.** #20 + Phase 4. (Software mixture is
  shipped via SS-011.)
- **Any dependency change in this run.** Dependencies (CUDA torch, candidate models) are scoped
  here and decided when their items are picked up.

---

# 6. Recommended first slice

**Slice 4.1 + a modest re-ground pass: run the bounded model-family recognition spike (§4.1,
SigLIP2 first, one OpenCLIP variant second) CPU-first against the existing local library, paired
with a modest re-ground/labeling pass (§4.2) so the read is trustworthy. One deliverable: a
D-002-style measured verdict on whether a different model family moves the Forest / warm-FP
picture.**

Why this first:

- **Highest leverage on the core question.** It directly tests D-002's #1 named direction —
  the only untested lever left after the CLIP-family frontier was exhausted.
- **Bounded and reversible.** A few named candidates, the existing harness, the existing
  go/no-go bar, CPU-first. The output is a *verdict*, not a commitment — no model is swapped
  and no heavy dependency is added until a candidate clears the bar and an owner accepts it.
- **No owner decision needed to start.** Unlike GPU enablement (§4.3, a dependency decision) or
  fine-tuning (§4.4, a data/privacy question), the spike can begin immediately.
- **It informs everything after it.** If a different family wins on CPU within budget, GPU
  enablement and fine-tuning may be unnecessary. If the winner needs GPU headroom, §4.3 becomes
  the next build slice. Either way the spike tells us what to build next.

Why **not** a build-first slice (e.g. GPU enablement): GPU is *enablement*, not a recognition
improvement, and the inference code already auto-detects CUDA. The first probe is not blocked on
§4.3: B/32 CPU inference is measured at 98 ms (D-002 postscript) to ~130 ms (the D-001 /
fire-warm-fp same-session median), and SigLIP2-B/16 is ~1.7x that — which **may or may not fit
the 200 ms CPU budget; the spike measures it.** It can also time on the dev machine's
already-working CUDA torch with **no** dependency change, so a GPU-only fit is a *conditional*
verdict, not a blocker. Building *shipped* GPU support (§4.3, a dependency decision affecting
every install) before knowing a heavier model even helps is premature; it becomes the next slice
only if the spike's winner needs it shipped.

Why **not** re-ground as a standalone preceding slice: re-grounding is required before a
*committed* model swap or fine-tune, but not for a *directional* probe — D-001/D-002 themselves
used the existing 37-asset library for directional reads. Pairing a *modest* re-ground with the
spike keeps the first slice bounded and fast, and hardens the verdict.

---

# 7. Dependencies and risks

- **Hardware track #20 (coexistence).** Phase 2 software is hardware-independent and runs
  against `SimulatedTransport`; no item below depends on firmware. The two tracks proceed in
  parallel. #20 firmware must keep matching `SimulatedTransport` behavior (D-003) so Phase 2's
  bus-only changes remain verifiable host-side.
- **GPU enablement status.** CUDA torch works on the dev machine (B/32 98 → 41 ms) but
  `requirements.txt` pins the CPU-nominal `torch==2.13.0`; GPU is not a supported/tested path.
  §4.3 makes it one — a **dependency decision requiring owner sign-off**. CI must stay on fake
  bundles (the CI subset excludes torch); GPU timing stays a manual, user-present check
  (SS-009/SS-010 precedent), so GPU work cannot be CI-gated and carries a "works on my machine"
  risk for other installs.
- **Calibration-library reuse.** The library + harness are local-only (the
  `scenesense-calibration` directory); never committed. §4.1/§4.2/§4.4 all depend on it; if it
  is lost or not re-labeled, Phase 2 verdicts lose their measurement foundation. Committed docs
  reference it by name, not by personal home path (privacy convention).
- **Small-n / overfitting risk.** Ground truth is small (Fire 6, Forest 5, Rain 2). §4.2
  mitigates; until then, treat any single-render margin as noise (D-001).
- **Latency-budget risk + a budget-source discrepancy.** Heavier families may bust the budget —
  Florence-2's own research target is <500 ms (`docs/research/PERFORMANCE.md`), and VLMs
  (Qwen-VL class) are heavier still. §4.1 gates candidates on the budget; §4.3 is the fallback
  enabler. *Note:* the governing budget is **<200 ms inference / <500 ms end-to-end**
  (`docs/research/{LATENCY,PERFORMANCE}.md` — the numbers D-001/D-002 and the performance-budget
  tests use); `docs/vision/GOALS.md` states looser vision targets (<100 ms inference, <1 s E2E).
  This scope uses the LATENCY/PERFORMANCE numbers; reconciling GOALS.md is a separate docs task.
- **Data / privacy risk (fine-tuning).** A fine-tune dataset of game renders collides with the
  local-only + copyrighted-render constraint. §4.4 must stay local-only or use royalty-free
  data; no dataset leaves the machine.
- **Disk / HF cache.** The dev machine already holds ~6.5 GB of HF cache (the ruled-out L/14
  checkpoints; deletion is the owner's call, not this scope). A model-family spike adds more
  cache; note disk growth as a minor consideration, not a blocker.
- **Label-expansion / cartridge collision.** Fixed five-cartridge set means new scene labels
  need scent mappings (and possibly an `ai.scene_labels` seam for sink labels) — §4.5 budgets
  for it.

---

# 8. GitHub issues (#59–#64, created 2026-12-15)

These map 1:1 to the in-scope items. This run created no issues; **the owner approved the
scope and the six were created the same day as #59–#64** (table below — #59 was later
closed as unmeasurable, #61 completed via PR #71).

| Issue | Title | Priority | Maps to |
|-------|-------|----------|---------|
| #59 | `[Phase 2][P1] Model-family recognition spike: SigLIP2 + OpenCLIP vs the D-002 trade` | P1 | §4.1 (first slice) |
| #60 | `[Phase 2][P1] Re-ground + modestly expand the local calibration library (local-only)` | P1 | §4.2 |
| #61 | `[Phase 2][P1] GPU inference: supported, tested path + torch dependency decision` | P1 | §4.3 |
| #62 | `[Phase 2][P2] Fine-tuning / prompt-tuning feasibility study (go/no-go)` | P2 | §4.4 |
| #63 | `[Phase 2][P2] Vocabulary / label expansion beyond the 5 core scenes` | P2 | §4.5 |
| #64 | `[Phase 2][P3] Native capture APIs + dynamic capture FPS evaluation` | P3 | §4.6 |

Suggested issue bodies carry: the grounding (D-001/D-002 numbers, SS-011 status), the
go/no-go criterion, the local-only / no-dependency-change constraints, and the hardware-track
#20 coexistence note. At issue-creation time the labelling decision was made: the repo still
has **no `phase-2` label** (only the nine GitHub defaults), so the items were **filed
unlabeled**, carrying the phase in the title text (`[Phase 2][P#]`).

---

# 9. TASKS.md alignment and the Appendix A status

- **TASKS.md Phase 2 section** is updated in this same change so its task list matches the
  scoped items above (priorities + rationale pointers), replacing the old mixed list. Items
  moved out of Phase 2 (user profiles, custom-scent-mapping UI → Phase 3; transient event
  detection → Phase 3; scene blending → shipped/Phase 4) are noted there.
- **Appendix A ("Phase Overview"), Phase 2 row: kept at ⚪ Planned.** Scoping a phase is
  planning it, not executing it; the status column tracks execution (Phase 1 is 🟡 because it
  is partly built). Phase 2 execution begins when the first slice (§6) starts. This call is
  noted in the PR for the owner to overturn if they prefer "scoping = started."

---

# 10. Judgment calls for the owner to scrutinize

These are the decisions in this scope that are *not* forced by the repo and that the owner
should confirm or overturn:

1. **Phase 2 identity = "Smarter Recognition" (recognition quality/coverage).** Adopted over
   the README/vision-ROADMAP "AI improvements + some productization" reading. Moves profiles,
   custom-mapping UI, and transient event detection out of Phase 2.
2. **First slice = model-family spike (research), not a build.** Chosen over GPU-enablement-
   first or re-ground-first. Reversible and bounded, but it is a *verdict*, not shipped code.
3. **GPU enablement is P1 but dependency-gated.** It needs an owner decision on the torch CUDA
   build; it is not auto-included.
4. **Fine-tuning scoped as evaluate-only (P2), not a build.** Deferred behind §4.1/§4.2.
5. **Label expansion (P2) is quality-gated on the model verdict**, not done first — because
   D-001 shows label-set changes shift the softmax competition.
6. **Native capture + dynamic FPS demoted to P3** (capture is not the bottleneck), despite two
   research docs listing native capture under Phase 2.
7. **Appendix A Phase 2 stays ⚪ Planned** (scoping ≠ execution).

None of these is a Critical-severity decision (no privacy/security change, no irreversible
operation, no breaking change, no cost commitment): each is reversible and within
engineering/product-owner judgment. They are surfaced here because they shape the phase.