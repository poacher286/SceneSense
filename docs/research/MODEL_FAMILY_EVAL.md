# SceneSense Model Family Evaluation

> **Version:** 1.0
> **Date:** 2026-12-23
> **Status:** Research — evaluate-only brief. No commitment, no measurement on the
> library, no code or dependency change. External facts accessed 2026-12-23.
> **Module:** `research`

**Purpose.** SS-009's spec deferred "Florence-2/SigLIP" to "Phase 2+"; PHASE2-SCOPE §4.1
scoped the bounded model-family recognition spike (issue #59), and D-004 ran it:
OpenCLIP ViT-B-32-laion2b was measured in-environment and **lost** (D-002 stands);
SigLIP2 — the named primary candidate — was **not measurable** inside the pinned
dependency stack (all four routes tried; probed to transformers 5.27.1). D-004 handed
the family question to the owner as a dependency decision, with recorded reopen
conditions. This brief is the evaluate-only update: what changed since D-004, what
each candidate would buy against the recorded gaps, and what would unblock a
measured spike. **No library measurement was run here** — the spike stays gated.

---

## 1. Shipped baseline (facts with sources)

- **Model:** CLIP ViT-B/32 (`openai/clip-vit-base-patch32`), zero-shot, template
  `game footage: {}` (D-002), sink labels for warm rejection (D-010). 151,277,440
  params total (D-005 record); ~300 MB (AI_MODELS.md estimate).
- **Measured:** CPU p50 100.5 ms (p90 113.5), CUDA 44.6 ms — D-004 harness;
  GPU 35.1 / CPU 85.8 ms — GPU_LATENCY.md. Budgets: <200 ms inference, <500 ms
  end-to-end (PERFORMANCE.md / LATENCY.md).
- **Accepted trade floor (D-002):** warm-imagery Fire FPs 9 → 2, Forest 2/5 → 3/5;
  accepted loss Fire 5/6 → 3/6 (`uni_2`: a real fire scored 0.212 vs the worst warm
  render at 0.536).
- **D-014:** one-shot GPU→CPU fallback; reopen condition (1) — a heavier model that
  busts the CPU budget makes the fallback non-viable.
- **Library:** 37 assets, re-grounded (D-004/#60); denominators Fire 4, Rain 2,
  Forest 5; renders owner-gated (#56).

## 2. Candidate status at 2026-12-23

### SigLIP2 — named primary; still measurement-blocked, root cause now documented upstream

- **What:** Google, Feb 2025 (arXiv 2502.14786); multilingual dual-encoder family,
  sigmoid pairwise loss; ViT-B (86M vision tower) / L / So400m / g; NAFlex
  (variable-resolution) and FixRes (fixed-resolution, SigLIP-v1-backwards-compatible)
  variants. Registry: `siglip2-base-patch16-224` ≈ 375M params total, ~1.5 GB fp32 /
  ~0.8 GB fp16 weights — heavier than the shipped CLIP.
- **License: Apache-2.0** (model cards verified 2026-12-23) — commercial use,
  modification, redistribution with notices. Licensing is not a blocker for any
  candidate in this brief (CLIP/Florence-2/OpenCLIP: MIT).
- **Proxy evidence (NOT library evidence):** ImageNet zero-shot — SigLIP2 B/16-224
  **78.2**; SigLIP v1 B/16-224 76.2; OpenAI CLIP B/16-224 68.3 (big_vision / TULIP
  ICCVW-2025 tables). The shipped ViT-B/32 sits a class below the B/16 rows. D-004's
  caveat stands unchanged: scene-level evidence is thin and proxy (ImageNet/
  object-level, remote-sensing work — not game renders); thresholds are per-family,
  never assumed.
- **Measurement blocker — updated.** transformers is still at **v5.27.1** (latest
  release, ~Dec 2026 — the same version D-004 probed): nothing moved dependency-side.
  The upstream root cause is now documented: **transformers issue #49139 (2026-09-27)**
  — all 15 `google/siglip2-*` repos, including the named `siglip2-base-patch16-224`,
  carry `model_type: "siglip"` in their config while the Hub tokenizer config names
  **GemmaTokenizer**, so `AutoTokenizer` never picks the SigLIP tokenizer ("it has
  never worked through Auto, so it's not a regression"). This mechanism is consistent
  with D-004's degenerate measurements (scene prompts at pairwise cosine
  0.9964–0.9997; all scores ~1e-4): D-004's "text tower is blind to the labels"
  finding stands as a measurement, but #49139 supplies a better explanation — the
  tokenizer mismatch, not the tower. With a correct tokenizer, SigLIP-family prompt
  discrimination is **unmeasured**, not known-blind. The upstream fix pattern
  (adding `siglip2` to `MODELS_WITH_INCORRECT_HUB_TOKENIZER_CLASS`) reaches only the
  two NAFlex repos; the named 224 checkpoint stays broken through Auto.

### SigLIP v1 — dominated, real route cost

`google/siglip-base-patch16-224`: Apache-2.0; v1 repos are not affected by #49139,
but transformers needs **sentencepiece** for the v1 tokenizer (not in the pinned
dependency set — D-004 route 4: a new package, owner-gated). Proxy evidence puts v1
below v2 at the size class (INet B/16: 76.2 vs 78.2). The scope doc names SigLIP2
the default "better SigLIP"; v1 is a fallback route only.

### OpenCLIP — one variant measured and lost; one unmeasured and doubtful

- **ViT-B-32-laion2b:** measured in-environment by D-004 — fails the bar (9 warm FPs
  vs the baseline's 2; Rain and Snow regress; worse warm-vs-Fire margin). D-002
  stands. Recorded history, not reopened here.
- **ViT-L-14-DFN** (the scope doc's optional side-check): never measured. Doubtful
  on two axes: L/14-class CPU cost (~2-4× B/32) would bust the 200 ms fallback
  budget (D-014 interaction), and `open_clip_torch` is a new dependency with the
  scope doc's isolation caveat (a separate venv is mandatory or the D-002 baseline
  environment moves). Not recommended as the next probe absent an owner decision.

### Florence-2 — live path non-viable; offline-adjuvant role survives

- **What:** Microsoft seq2seq vision foundation model (DaViT encoder + transformer
  decoder); base 0.23B / large 0.77B; **MIT**; native in transformers since v4.56 —
  the pinned 5.14.1 includes it, so installation is not a barrier (unlike SigLIP2).
- **Fit re-check — §4.1's disposition confirmed and sharpened:** the prompt-based
  task set (caption / OD / OCR / grounding / segmentation) contains **no zero-shot
  classification task**; the community-verified job table marks custom-class
  detection ❌ (43.4 mAP after fine-tuning) and zero-shot detection with confidence
  scores ❌. SceneSense needs fixed-label confidence scores at capture rate;
  caption→text mapping is non-deterministic with output-length-variable latency.
- **Latency (published, order-of-magnitude):** CPU ~2 s per caption (base, laptop),
  1-3 s DETAILED_CAPTION (modern x86), 2.1 s for OD (M4 Pro); GPU: 652 ms caption
  (base, L4), ~0.14 s (T4 fp16). Against the shipping targets — CPU fallback
  viability and <200 ms inference — CPU is **5-15× over budget**; GPU captioning is
  borderline and output-dependent. Live path: non-viable on both devices.
- **Surviving role:** **offline auto-labeling adjuvant** — pre-labeling candidate
  renders for library expansion (#56, owner-gated), human judgement retained
  (local-only + copyrighted-render constraints; D-001 small-n discipline). This
  supersedes AI_MODELS.md v1.0's "Recommended Future Model: Florence-2" (pointer
  added there).

### Qwen-VL class — unchanged

§4.1's disposition stands: vision-prefill + TTFT (~0.3-1 s+) and hallucination risk
are the wrong shape for real-time fixed-label classification. No successor facts
change it.

### Landscape note (named, not a survey)

New same-class entrants since the scope doc: **TULIP** (ICCVW 2025; INet B/16 79.5,
nominally above SigLIP2's 78.2) and **MetaCLIP PE-Core-L-14-336** (83.5, larger
class). Neither has game-render evidence or shipped-stack verification; SigLIP2
remains the named primary. No SigLIP3 or Florence successor surfaced in searches at
this date.

## 3. What a family swap would and would not buy

**Would not buy:**

- **Data scarcity.** The denominators (Fire 4, Rain 2, Forest 5) are a library
  problem; no backbone fixes small-n. Render sourcing (#56) stays the precondition
  for any verdict.
- **The fine-tuning gate.** D-005's deferred NO-GO is backbone-independent;
  ProLIP-class tuning "transfers to SigLIP" (D-005 record), so a swap does not
  close §4.4 either.

**Might buy** (proxy-level only — must be measured on the library, D-004's rule):

- Finer zero-shot separation (the warm-vs-cool palette question; the OpenCLIP
  data-recipe bet was measured and lost — SigLIP2's de-biased multilingual recipe
  is a different, untested bet).
- Fire recall on real renders (`uni_2`-class misses) — unmeasurable until renders
  exist.
- Better prompt discrimination with a correct tokenizer (§2, SigLIP2).

**Costs if adopted** (integration, not a config change):

- **Scoring seam:** shipped `_classify` softmaxes `logits_per_image`; SigLIP is
  sigmoid-native. The scope doc's spike method already requires family-appropriate
  scoring and threshold-free margin metrics.
- **Sink mechanism (D-010):** warm rejection works by sink labels competing in the
  softmax (dilution, not renormalization). Sigmoid scoring has no competition — the
  sink concept does not map; warm rejection needs a family-specific redesign.
- **Stabilizer thresholds:** enter 0.35 / exit scales are CLIP-calibrated; a swap
  needs per-family recalibration (scope §4.2 contemplates per-candidate thresholds).
- **Device-switch safety:** GPU↔CPU drift ≤0.0009 was measured for CLIP
  (D-004/D-006); a swap requires re-measurement before a mid-run switch stays
  score-safe.
- **D-014 fallback viability:** SigLIP2 B/16 ≈ 1.7× B/32 FLOPs (scope estimate) →
  CPU ~130-170 ms against the 200 ms budget — may fit, must be measured; headroom
  over budget shrinks from ~2.3× to ~1.2-1.4×. If it busts, the one-shot CPU
  fallback loses its viability (D-014 reopen condition (1)).
- **Memory footprint:** ~0.8 GB fp16 weights vs CLIP's ~300 MB — fine on target
  hardware, noted for the record.

## 4. Routes to a measured spike (owner decision menu)

All routes keep the spike **isolated** — nothing lands in `requirements.txt` or
shipped code until a candidate clears the bar and the owner accepts the dependency
(D-004's deliverable rule); weights stay in the local HF cache only.

| Route | Unblocks | Cost / risk |
|---|---|---|
| **A. Isolated venv + explicit tokenizer wiring** (spike-only pins) | Measures the named `siglip2-base-patch16-224` today | Manual workaround around #49139: architecture-compatible model class + explicitly instantiated SigLIP tokenizer (the exact working pairing is a pick-up verification item — D-004's degenerate runs localize the mismatch). D-004's harness and method reuse as-is (sigmoid scoring branch per scope §4.1 Method). |
| **B. Upstream fix lands + NAFlex checkpoint** | `siglip2-*-naflex` through Auto | Needs a transformers bump past 5.27.1 (fix not in latest at this date) plus a checkpoint swap (NAFlex ≠ the named 224). Watch #49139. |
| **C. `sentencepiece` + SigLIP v1** | v1 measurement | New package (owner-gated); dominated by v2 on proxies. |
| **D. `open_clip_torch` isolated venv** | OpenCLIP-family variants (its README lists SigLIP/SigLIP2 checkpoints) | New dependency + isolation friction (torch drift would move the D-002 baseline environment). |

**Common gates (unchanged from D-004):** library readiness — re-grounded renders,
denominators able to move a verdict (Fire, then Rain priority), and screen assets
for domain fit before scoring (D-004 follow-ups #2/#3, owner-gated via #56).

## 5. Recommendation (evaluate-only — no commitment)

1. **Keep the shipped CLIP ViT-B/32.** No adoption case exists today: the only
   measured alternative lost (D-004); the named primary is still measurement-blocked
   at the latest transformers (5.27.1), root cause documented upstream (#49139) and
   unfixed for the named checkpoint.
2. **Route A is the only one worth an owner decision** if/when the family question
   reopens — it measures the named candidate with zero shipped-stack change. Gate it
   on library readiness first: a spike on a stale library re-measures noise (D-004's
   corrected-margin lesson).
3. **Florence-2 stays offline-only** (auto-labeling adjuvant for library expansion);
   the live path is non-viable on CPU (5-15× budget) and output-dependent on GPU.
4. **Watch, don't chase:** #49139 (upstream tokenizer fix) and TULIP-class entrants;
   neither is actionable until they land or change.

**Reopen if** (aligns with D-004, updated): (1) an owner picks a measurement route
(§4) and library renders can move a denominator; (2) the upstream tokenizer fix
lands and reaches the checkpoint of interest; (3) a `uni_2`-class recall loss proves
costly live; (4) the shipped model shows a recognition gap that proxy evidence
suggests a family swap addresses (D-004's gate, unchanged).

## 6. Sources (accessed 2026-12-23)

- **Repo records:** PHASE2-SCOPE.md §4.1/§4.4; DECISIONS.md D-002/D-004/D-005/D-010/
  D-014; `docs/research/AI_MODELS.md` v1.0; `docs/implementation/AI_ENGINE.md`;
  `docs/hardware/GPU_LATENCY.md`; PERFORMANCE.md; LATENCY.md.
- **Upstream:** transformers issue #49139 (2026-09-27, tokenizer class mismatch);
  issue #36845 (Siglip2Model is NAFlex-only); transformers releases (v5.27.1 latest).
- **SigLIP2:** arXiv 2502.14786; HF model cards (apache-2.0; ~375M params, 1.5 GB);
  big_vision INet table; TULIP (ICCVW 2025) comparison tables; OpenCLIP README.
- **Florence-2:** arXiv 2311.06242 (CVPR 2024); HF cards (MIT; base 0.23B / large
  0.77B); native transformers support since v4.56 (florence-2-cookbook); Roboflow L4
  latency; tinymodels M4 Pro measurement (2124 ms OD); curiosity.ai CPU ballpark.
- **Licenses verified from HF model cards** (siglip2-base-patch16-224,
  siglip2-base-patch16-naflex, siglip-base-patch16-224: apache-2.0; Florence-2-base:
  mit).