# SceneSense Memory / Quantization Evaluation

> **Version:** 1.0
> **Date:** 2027-01-02
> **Status:** Research — spike complete, decision recorded (D-020). No app code
> changed; no dependency added. All measurement ran from the calibration
> workspace (`scenesense-calibration/harness/memory_spike.py`, never committed)
> against the repo's real `AIEngine` on the production config.
> **Module:** `research`

**Purpose.** `python -m app.main` was estimated at ~0.9–1.1 GB RSS, dominated by
CLIP ViT-B/32 fp32 weights (~600 MB). Issue #141 asked whether dynamic int8 or
bf16 weights could cut the footprint without regressing recognition or latency.
This report records the measured baseline, both variants against gates G1–G6,
and the go/no-go decision. **Both variants failed the gates — no-go
(D-020).**

---

## 1. Method

- **Harness:** `memory_spike.py` (calibration workspace) drives the repo's real
  `AIEngine` via `sys.path` on the production config: 7 scene labels
  (`decision.scene_mappings`), 1 sink label, template `game footage: {}`
  (D-002), diluted softmax (D-010). Variants inject through the engine's
  lazy-load seam (pre-seeded `_model`/latch fields); `fp32` uses the natural
  lazy load — the production path. 10-case selftest gates the comparison logic
  (percentile, RSS trend, injection latches, int8 packing, bf16 shim dtype +
  input casting, flip/drift/crossing/recall detectors).
- **Environment:** system Python, torch 2.13.0+cpu, transformers 5.14.1,
  Windows 11, CPU-only. psutil dev-only (never a runtime dep).
- **Frames:** the 30 `ac_renders` jpgs (cv2 BGR→RGB), cycled; ground truth
  `labels.json` — 15 of 30 labeled, labels ∈ Fire/Forest/Ocean/Rain/Snow.
- **Runs (campaign 2027-01-02):** 300-frame measure runs per variant
  (`mem_fp32_baseline.json`, `mem_int8_run.json`, `mem_bf16_run.json`), a
  30-render × 3-config accuracy run (`mem_acc_v1.json`), a 12-minute fp32 leak
  window (`mem_leak_fp32.json`). Smoke runs corroborated within ~1%.

## 2. Baseline (fp32, measured)

| metric | value |
|---|---|
| RSS post-load / steady | 1093.9 / 1100.4 MB |
| latency p50 / p95 | 106.2 / 107.6 ms |
| model load | lazy, inside first frame |

Confirms the spec's 0.9–1.1 GB estimate. Inference-bound throughput ≈ 9.4
fps — close to the 10 fps production cadence. Leak (12-min window at
continuous inference): see §5.

## 3. Variants

| variant | steady RSS | Δ vs fp32 | p50 / p95 | load |
|---|---|---|---|---|
| fp32 (baseline) | 1100.4 MB | — | 106.2 / 107.6 ms | lazy |
| int8 (`quantize_dynamic`, qint8 over 146 Linear) | 1342.6 MB | **+242 MB (worse)** | 83.0 / 84.0 ms (−22%) | 11.7 s |
| bf16 (weights bf16, fp32-logit shim) | 896.0 MB | −204 MB | 528.1 / 530.8 ms (**5.0×**) | 10.7 s |

### int8 — faster, but memory went UP and accuracy collapsed

- **Memory paradox, root-caused.** The quantized model's storage is genuinely
  small — module introspection: 123.3 MB packed int8 weights + 111.2 MB
  non-Linear params = 234 MB vs 605 MB fp32. But `quantize_dynamic`
  deep-copies the fp32 model first (transient peak ~1.8 GB measured), and the
  Windows heap does not return the churn: steady RSS lands *above* fp32.
  `inplace=True` was probed and is worse (~1186 MB steady in a controlled
  probe). On this host and this load path, int8 delivers no RSS reduction.
- **Accuracy: catastrophic.** Top-1 agreement with fp32 on only **15/30**
  renders, with a systematic bias toward `Cave` (8 of 15 flips land on Cave);
  **2 correct→incorrect** flips (`bf_0` Ocean→Cave, `syn_2` Rain→Forest);
  max |Δ probability| **0.5016** (`bf_4`/Forest); **7** stabilizer-threshold
  crossings on ground-truth scores (e.g. `bf_0` Ocean 0.627→0.224 crosses
  enter; `syn_2` Rain 0.473→0.109 crosses enter *and* exit; `val_2` Ocean
  0.661→0.342 crosses enter). Recall 9/15 vs fp32's 10/15.
- Latency improved (−22%) — irrelevant given the above.

### bf16 — real memory saving, fatal latency

- **Memory:** −204 MB steady (896.0 vs 1100.4 MB) — consistent with halved
  weights, though still above the ≤600 MB target (torch/transformers runtime
  dominates the remainder).
- **Latency: 528.1 ms p50 — 5.0× fp32, and 2.6× over the 200 ms budget.**
  CPU bf16 compute has no optimized kernels in this torch build; the gate
  decides, and it decides badly.
- **Accuracy: near-miss, but not clean.** Top-1 agreement **28/30** (gate
  needs ≥29/30); both flips benign (`rog_3` Ocean→Snow, `sh_3` Cave→Snow,
  neither correct→incorrect); recall **improved** to 11/15 (vs 10/15);
  max |Δ| 0.0528 (`bf_2`/Beach) — just over the 0.05 bound; **2** threshold
  crossings (`sh_4` Ocean enter 0.379→0.348; `uni_2` Fire exit 0.193→0.202 —
  the exact silent-behavior-change pattern the gate exists to catch).

## 4. Gate verdicts (denominators printed; full JSON in workspace)

| gate | criterion | int8 | bf16 |
|---|---|---|---|
| G1 top-1 stability | ≥29/30 agree, no correct→incorrect flip | **FAIL** — 15/30 agree, 2 bad flips | **FAIL** — 28/30 agree (0 bad flips) |
| G2 recall | ≥ fp32 over 15 labeled renders (hit = top-1 ∈ gt set) | **FAIL** — 9/15 vs 10/15 | pass — 11/15 vs 10/15 |
| G3 drift | max \|Δp\| < 0.05 AND zero threshold crossings (enter 0.35 / exit 0.20) on gt scores | **FAIL** — 0.5016, 7 crossings | **FAIL** — 0.0528, 2 crossings |
| G4 latency | p50 ≤ fp32 p50 × 1.10 and ≤ 200 ms | pass — 83.0 ms | **FAIL** — 528.1 ms |
| G5 memory | steady RSS reported; target ≤ 600 MB | fail target — 1342.6 MB (no reduction realized) | fail target — 896.0 MB (−204 MB, still > 600) |
| G6 leak | RSS growth < 50 MB over 12 min | **pass** (fp32 window, §5: +0.95 MB) | — |

Decision rule (plan): a variant passing G1–G4 is integration-eligible.
**Neither variant passes** — int8 fails G1/G2/G3, bf16 fails G1/G3/G4.

## 5. Leak (G6)

12-minute fp32 window at continuous inference — **6861 frames** (~9.5 fps,
inference-bound rate, close to the 10 fps production cadence), 143 RSS
samples at 5 s intervals: growth **+0.95 MB** (1098.4 → 1099.4 MB; the final
samples are byte-identical). **G6 pass** — the CLIP/torch model path shows no
accumulation over this window, settling the spec's "flat vs growing" question:
flat. Scope: model-side only (§6). The gate could not rescue either variant
(both already failed G1–G4); its role here is the shipping path.

## 6. What was NOT measured

- **App-level accumulation** (event bus, SEM, device controller over a long
  session) — the spike ran model-side only. The optional app-level leak run
  (plan Task 4 Step 4) was skipped: both variants were already disqualified on
  accuracy/latency before leak data could matter, and running the full app
  (capture + display + simulated serial) would have added noise without
  changing the decision. If growth is observed in normal use, file a separate
  issue per #141.
- **bf16 on other hosts:** the 5× latency is a fact of *this* torch build /
  CPU (no optimized bf16 kernels); a different oneDNN version or hardware
  could differ. Not re-verified elsewhere.
- **int8 allocator-churn numbers** come from controlled probes (load /
  quantize / free / infer sequences), not the campaign runs themselves; the
  campaign steady-RSS figure (1342.6 MB) is the honest end-to-end number.
- **Real gameplay footage:** churn-on-video comparison deferred per spec — no
  real clips exist yet; the current test clip is a known distortion artifact.
- **Multi-run statistics:** n=1 per configuration in the campaign (smoke runs
  corroborate within ~1%); no confidence intervals.

## 7. Recommendation and reopen conditions

**No-go (D-020).** Keep the fp32 load path untouched. The memory problem is
real (≈1.1 GB steady) but neither cheap variant buys it safely on this stack:

1. **ONNX Runtime stays deferred** (spec non-goal): it removes most of the
   torch/transformers overhead and is the remaining credible route to a real
   reduction — but it is a new dependency plus a new inference path, which
   needs its own owner decision. Reopen if the ~1.1 GB footprint becomes an
   actual user-facing problem.
2. **torchao, if ever:** `torch.ao.quantization` is deprecated in torch 2.13
   (migration target: torchao `quantize_`). A torchao int8 path would still
   face the accuracy wall measured here (15/30 top-1 agreement suggests
   CLIP ViT-B/32 is quantization-intolerant at the ~100 logit scale) — do not
   reopen int8 on this model without new evidence that accuracy survives.
3. **D-014 GPU path returning** changes the calculus: GPU fp32 runs at
   44.6 ms (D-004) and GPU memory is a separate budget — a memory spike on a
   GPU host should re-run this methodology, not reuse these numbers.

**Related:** D-002 (prompt template), D-004 (CPU/GPU latency baselines, drift
precedent ≤0.0009), D-010 (sink dilution), D-014 (device fallback), D-020
(this decision). Spec: `docs/superpowers/specs/2027-01-02-memory-reduction-141-design.md`;
plan: `docs/superpowers/plans/2027-01-02-memory-reduction-141.md`.