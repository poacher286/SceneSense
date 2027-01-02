# Memory-Reduction Spike (#141) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure and validate two memory-reduction variants (dynamic int8, bf16 weights) of the CLIP scene-recognition path — RSS, latency, accuracy against the fp32 baseline — and record a go/no-go integration decision, without touching app code.

**Architecture:** A single spike script in the calibration workspace (`C:/Users/poach/scenesense-calibration/harness/memory_spike.py`, house convention: positional-argv CLI, `-I`, JSON output tagged by `out_tag`) drives the repo's real `AIEngine` via `sys.path`. Variant models are injected through the engine's lazy-load seam (pre-seeded `_model`/latch fields — zero app-code changes). Pure comparison/gate logic lives in named functions exercised by a `selftest` mode. Durable output: a research report + DECISIONS.md entry committed to the repo.

**Tech Stack:** torch 2.13.0+cpu (`torch.ao.quantization.quantize_dynamic`), transformers 5.14.1, psutil (dev-only), OpenCV, system Python interpreter.

**Spec:** `docs/superpowers/specs/2027-01-02-memory-reduction-141-design.md`

## Global Constraints

- No changes to `app/`, `config/`, `tests/`, `firmware/`, `simulation/` — variant injection is spike-local only.
- Spike script and all run outputs live in `C:/Users/poach/scenesense-calibration/` (workspace, never committed). Only Task 5 commits repo files.
- Interpreter: system `python` (production-faithful; torch 2.13.0+cpu, transformers 5.14.1 confirmed). psutil is installed dev-only (`python -m pip install psutil`) and never added to requirements.txt.
- House CLI style: positional argv, `sys.exit("usage: ...")` on wrong argc, `sys.path.insert(0, str(repo))` before repo imports, `-I` invocation.
- Frames source for measure/leak/accuracy: the 30 jpgs in `<calibration>/ac_renders/`, cycled; ground truth in `<calibration>/labels.json` (15 of 30 labeled; labels ∈ Fire, Forest, Ocean, Rain, Snow).
- Churn-on-video comparison is deferred (spec): no real gameplay clips exist yet; the current test clip is a distortion artifact.
- Gates — exact values (from spec):
  - **G1 top-1 stability:** variant top-1 == fp32 top-1 on ≥ 29/30 renders; any flip must not turn a labeled render correct→incorrect.
  - **G2 recall:** per-label recall over the 15 labeled renders ≥ fp32 (no drop).
  - **G3 drift:** max |Δ probability| across all (render × scene-label) pairs < 0.05; zero crossings of stabilizer thresholds (enter 0.35 / exit 0.20) on ground-truth-label scores.
  - **G4 latency:** variant p50 ≤ fp32 p50 × 1.10 and ≤ 200 ms.
  - **G5 memory:** steady-state RSS reported; target ≤ 600 MB.
  - **G6 leak:** RSS growth < 50 MB over a 12-minute window.
- Decision rule: a variant passing G1–G4 is integration-eligible (follow-up PR — out of scope here). G5/G6 inform the choice. If both variants fail G1–G4, record the failure and keep ONNX deferred.

## Review Focus

- Quantization shifts scores just enough to cross a stabilizer threshold (enter 0.35 / exit 0.20) with no top-1 flip — a silent behavior change. → Pinned by G3's crossings check; selftest case `test_threshold_crossing` in Task 3.
- bf16 tensors break `AIEngine._classify`'s `.numpy()` (numpy has no bf16 dtype). → The variant shim must hand back fp32 logits; selftest case `test_shim_logits_fp32` in Task 2.
- RSS readings conflate load-time peak with steady state (or transient page-cache noise). → Milestone definitions pinned in Task 1's JSON schema; selftest `test_rss_trend` distinguishes flat from growing.
- Only 15/30 renders carry ground-truth labels — small denominators invite overclaiming. → Task 5's report format prints the denominator next to every gate verdict.
- Spike interpreter drifts from production. → Task 1 selftest asserts torch/transformers import + CPU-only; interpreter pinned in Global Constraints.

---

### Task 1: Spike skeleton + measurement core (fp32)

**Files:**
- Create: `C:/Users/poach/scenesense-calibration/harness/memory_spike.py` (workspace — never committed)

**Interfaces:**
- Consumes: repo `app.ai.ai_engine.AIEngine` + `config.loader.ConfigLoader` (via `sys.path.insert(0, repo)`); calibration `ac_renders/*.jpg`, `labels.json`.
- Produces (Tasks 2–4 build on these):
  - CLI: `selftest` | `measure <variant> <calibration_dir> <repo_root> <out_tag>` | `leak <variant> <minutes> <calibration_dir> <repo_root> <out_tag>` (Task 3 adds `accuracy <calibration_dir> <repo_root> <out_tag>`)
  - `build_engine(repo_root) -> AIEngine` — production config: `scene_labels = sorted(cfg["decision"]["scene_mappings"])` (7 labels), `sink_labels` from config (video_validator.py pattern)
  - `inject_variant(engine, model, processor)` — pre-seeds `_model`, `_processor`, `_device="cpu"`, `_torch`, `_load_attempted=True`, `_load_failed=False` so `predict_scene` never re-loads
  - `load_variant(name, model_id) -> (model, processor)` — Task 2 extends it with `int8`/`bf16`; `fp32` needs no injection (natural lazy load = the production path)
  - `sample_rss() -> int` (bytes, psutil), `percentile(values, p) -> float`, `rss_trend(samples) -> dict`
  - Output `<calibration_dir>/mem_<out_tag>.json`: `{variant, frames, rss_boot_mb, rss_post_load_mb, rss_steady_mb, latency_p50_ms, latency_p95_ms, model_load_s}` + for leak: `{samples, growth_mb, flat}`

- [ ] **Step 1: Install psutil, verify the interpreter**

```
python -m pip install psutil
python -I -c "import psutil, torch, transformers; print('ok', torch.__version__, transformers.__version__)"
```

Expected: `ok 2.13.0+cpu 5.14.1`. If `-I` cannot see psutil (user-site install), drop `-I` from every command in this plan — verified safe: no stdlib-name collisions in the harness dir.

- [ ] **Step 2: Write the failing selftest cases** (inside the script, dispatched by `selftest`): `test_percentile` (known list → exact p50/p90), `test_rss_trend` (flat synthetic samples → growth ≈ 0; rising samples → growth detected), `test_injection_latches` (fake engine object → `inject_variant` leaves `_load_attempted=True`, `_load_failed=False`).

- [ ] **Step 3: Run `python -I memory_spike.py selftest`** — Expected: FAIL (`percentile`/`rss_trend`/`inject_variant` not defined).

- [ ] **Step 4: Implement the skeleton** — CLI dispatch (`measure`/`leak` wired; `accuracy` prints "not yet implemented" until Task 3); `build_engine`; `inject_variant`; `sample_rss`; `percentile`; `rss_trend`; `measure` mode (cycle `ac_renders/*.jpg`, cv2 BGR→RGB per score_assets' `load_rgb`, 300 frames, `perf_counter` per `predict_scene`; milestones: `rss_boot` = script start, `rss_post_load` = after first successful inference, `rss_steady` = after all 300); `leak` mode (wall-clock bounded by `minutes`, `sample_rss` every 5 s, `growth_mb` = last − first sample, `flat` = growth < 50 MB).

- [ ] **Step 5: Run selftest** — Expected: PASS (3 cases).

- [ ] **Step 6: Smoke run**

```
python -I memory_spike.py measure fp32 "C:/Users/poach/scenesense-calibration" "C:/Users/poach/IdeaProjects/SceneSense" smoke_fp32
```

Expected: `mem_smoke_fp32.json` with all keys; `frames=300`; `latency_p50_ms` in a plausible 80–200 range (sanity, not a gate); `rss_steady_mb` ≈ 900–1200 (sanity).

- [ ] **Step 7: No commit** (workspace artifact). Note the smoke numbers for the Task 4 campaign.

---

### Task 2: Variants — dynamic int8 + bf16 shim

**Files:**
- Modify: `C:/Users/poach/scenesense-calibration/harness/memory_spike.py`

**Interfaces:**
- Consumes: Task 1's `build_engine`, `inject_variant`, `measure` mode.
- Produces: `load_variant` extended —
  - `int8`: `quantize_dynamic(CLIPModel.from_pretrained(model_id), {torch.nn.Linear}, dtype=torch.qint8)` (from `torch.ao.quantization`).
  - `bf16`: `CLIPModel.from_pretrained(model_id, torch_dtype=torch.bfloat16)` — if transformers 5.14 deprecates `torch_dtype`, use `dtype=torch.bfloat16` — wrapped in an input-cast shim: forward casts every floating-point tensor input to bf16, calls the model, and returns `types.SimpleNamespace(logits_per_image=out.logits_per_image.float())` (AIEngine reads `.logits_per_image[0]` then `.detach().cpu().numpy()` — numpy cannot take bf16).
  - Processor: one `CLIPProcessor.from_pretrained(model_id)`, shared by both variants.
  - Variant `measure` injects via `inject_variant`; `fp32` keeps the natural lazy load.

- [ ] **Step 1: Write the failing selftest cases** — `test_int8_smaller` (`quantize_dynamic` on a toy `nn.Linear(64, 64)` → quantized weight `numel() * element_size()` < fp32 nbytes), `test_shim_logits_fp32` (shim wrapping a toy module emitting bf16 logits → shim output `.logits_per_image.dtype == torch.float32`), `test_shim_casts_inputs` (shim passes an fp32 image tensor through; the wrapped module receives bf16).

- [ ] **Step 2: Run selftest** — Expected: FAIL.

- [ ] **Step 3: Implement `load_variant` int8/bf16 + shim; wire variant injection into `measure`.**

- [ ] **Step 4: Run selftest** — Expected: PASS (6 cases total).

- [ ] **Step 5: Smoke runs** — `measure int8 ... smoke_int8` and `measure bf16 ... smoke_bf16` (300 frames each). Expected: JSONs written; note `rss_steady_mb` vs the fp32 smoke (int8 expected ~300–500 MB lower, bf16 ~250–350 MB lower); latencies recorded — bf16 may be slower on CPU; G4 decides later, no gate here.

- [ ] **Step 6: No commit.** Note the numbers.

---

### Task 3: Accuracy mode + gate evaluation

**Files:**
- Modify: `C:/Users/poach/scenesense-calibration/harness/memory_spike.py`

**Interfaces:**
- Consumes: Tasks 1–2 (engine, variants, render loading).
- Produces:
  - `score_library(engine, calibration_dir) -> dict[str, dict[str, float]]` — all 30 `ac_renders` through `predict_scene`. Sanity per vector: published sum ≤ 1 and > 0 (sink dilution — score_assets' sum==1 check does NOT apply when `sink_labels` are present, D-010).
  - `compare(fp32_vecs, var_vecs, labels_gt, scene_labels, enter=0.35, exit=0.20) -> dict` — per-render top-1 + flips (flagging correct→incorrect on labeled renders), per-label recall fp32 vs variant (15 labeled renders), max |Δ| + its (render, label) argmax, threshold-crossing count on ground-truth-label scores, verdicts G1/G2/G3.
  - `accuracy` mode: score the library once with fp32; per variant (`int8`, `bf16`): score + compare; write `<calibration_dir>/mem_<out_tag>.json` = `{variant: {gates: {G1: ..., G2: ..., G3: ...}, flips: [...], max_shift: ...}}`.

- [ ] **Step 1: Write the failing selftest cases** (synthetic vectors) — `test_flip_detection` (fp32 top-1=A, variant top-1=B → flip recorded; `gt=[A]` → `correct_to_incorrect=True`), `test_drift_bound` (Δ=0.06 on one label → `max_shift ≥ 0.05` → G3 fail), `test_threshold_crossing` (gt-label score 0.36→0.31 → crossings=1 → G3 fail), `test_recall_drop` (variant misses a labeled render fp32 hits → G2 fail).

- [ ] **Step 2: Run selftest** — Expected: FAIL.

- [ ] **Step 3: Implement `score_library` + `compare` + the `accuracy` mode.**

- [ ] **Step 4: Run selftest** — Expected: PASS (10 cases total).

- [ ] **Step 5: Full accuracy run**

```
python -I memory_spike.py accuracy "C:/Users/poach/scenesense-calibration" "C:/Users/poach/IdeaProjects/SceneSense" acc_v1
```

Expected: `mem_acc_v1.json` with per-variant gate verdicts; ~30 renders × 3 configs ≈ 20 s. This is the real accuracy evidence for Tasks 4–5 — re-run only if the script changes afterward.

- [ ] **Step 6: No commit.**

---

### Task 4: Measurement campaign (RSS / latency / leak)

**Files:**
- None new — runs the script, records outputs in the workspace.

- [ ] **Step 1: Baseline** — `measure fp32 <calib> <repo> fp32_baseline` → `mem_fp32_baseline.json` (300 frames ≈ 40 s + load).

- [ ] **Step 2: Variants** — `measure int8 <calib> <repo> int8_run` and `measure bf16 <calib> <repo> bf16_run`.

- [ ] **Step 3: Leak (model-side)** — `leak fp32 12 <calib> <repo> leak_fp32` → 12-min wall, RSS every 5 s. Expected: `growth_mb < 50` (G6). Inference-bound rate (~8 fps) is close enough to the 10 fps production cadence; note any throttle in the report.

- [ ] **Step 4: Leak (app-level, optional)** — launch the app per `simulation/e2e/README.md` (any fullscreen image; `SCENESENSE_SERIAL_PORT` per the runbook), sample RSS by PID via psutil every 5 s for 12 min, stop. If the app cannot run in this environment (headless/display), skip and record: G6 evaluated model-side only; event-bus/SEM accumulation is not driven by the spike — if growth is observed in normal use, file a separate issue per #141.

- [ ] **Step 5: Consolidate** — write `mem_campaign_2027-01-02.json` (workspace) merging every run JSON + the full gate evaluation (G1–G3 from accuracy, G4–G5 from measure, G6 from leak). No commit.

---

### Task 5: Report + decision + issue + PR

**Files:**
- Create: `docs/research/MEMORY_QUANTIZATION_EVAL.md`
- Modify: `docs/DECISIONS.md` (D-020 entry — D-019 is taken by the 2026-12-30 CI manual-only ruling; read the surrounding entries first and follow their format exactly)

- [ ] **Step 1: Write the report** — baseline numbers; per-variant table (steady RSS, latency p50/p95, G1–G4 verdicts — every verdict prints its denominator, e.g. "29/30", "15 labeled"); leak findings (model-side + app-level if run); recommendation; ONNX deferral note. Honesty rule: state what was NOT measured (app-level accumulation if skipped; bf16 CPU-kernel caveats).

- [ ] **Step 2: DECISIONS.md D-019** — the decision (integrate which variant / none), gates summary, reopen conditions (ONNX revisit; D-014 GPU path returning — quantization interacts with device choice).

- [ ] **Step 3: Comment on issue #141** — `gh issue comment 141 --body-file <workspace file>`: results summary + links to the report and decision.

- [ ] **Step 4: Commit repo artifacts** (branch `spike/memory-reduction-141`):

```
git add -- docs/research/MEMORY_QUANTIZATION_EVAL.md docs/DECISIONS.md
git commit -m "docs(research): memory-quantization eval + D-020 (issue #141)"
```

(The design doc and this plan are already committed on the branch.)

- [ ] **Step 5: Push + PR** — `git push -u origin spike/memory-reduction-141`; `gh pr create` (docs-only branch; body links issue #141, summarizes gates + decision). Do NOT merge — the user merges.