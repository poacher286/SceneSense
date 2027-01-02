# Memory-reduction spike — design (issue #141)

2027-01-02 · branch `spike/memory-reduction-141` · design approved in chat 2027-01-02

## Intent

`python -m app.main` runs at roughly 0.9–1.1 GB RSS: CLIP ViT-B/32 fp32
weights ~600 MB (151M params × 4 B, loaded in `ai_engine._load_clip_model`
with no dtype override) plus PyTorch/transformers runtime ~250–400 MB.
Cut the footprint without regressing recognition or latency. Exact RSS was
never measured — this spike measures, prototypes two cheap variants,
validates against the existing calibration assets, and records a go/no-go
decision.

## Goals

- Measure the baseline: RSS at boot / post-load / steady-state (10–15 min at
  capture rate) + per-frame latency p50/p95; settle the leak question (flat
  vs growing).
- Quantify dynamic-int8 and bf16-weight variants: memory, latency, accuracy
  against the fp32 baseline.
- Record the decision (DECISIONS.md, next free number D-020 — D-019 was taken
  2026-12-30 by the CI manual-only ruling) with the integration go/no-go.

## Non-goals

- No app code changes in this spike — the load path stays untouched until a
  decision exists.
- No ONNX Runtime prototype unless int8 + bf16 miss the gate (new dependency
  + new inference path).
- No model swap (D-005 no-go and the D-014 CPU budget stand).

## Anti-goals

- A memory win that costs recognition accuracy or busts the CPU latency
  budget.
- A new runtime dependency without a recorded decision.

## Constraints

- CPU-only host (torch 2.13.0+cpu); the D-014 cuda→cpu fallback path must
  keep working after any future integration.
- Accuracy gate: top-1 agreement with the fp32 baseline on the 30-render
  calibration library (zero flips on currently-correct renders), recall vs
  `labels.json` unchanged, score drift within a bounded margin (precedent:
  D-004, ≤0.0009 across 46 vectors).
- Latency gate: p50 ≤ ~120 ms (today's CPU path); the 200 ms budget governs
  (D-014 reopen condition).
- Memory gate: baseline first; rough target ≤600 MB steady-state.
- Leak gate: RSS flat over 10–15 min at capture rate.

## Approaches

1. **Dynamic int8 quantization** (primary — picked):
   `torch.ao.quantization.quantize_dynamic` over Linear layers; weights
   ~600 → ~150–200 MB; CPU-supported; typically faster on CPU. Trade: subtle
   score shifts — hence the accuracy gate.
2. **bf16 weights** (secondary): one-arg `torch_dtype=torch.bfloat16` at
   load; weights halved. CPU fp16 compute is largely unsupported, so bf16 is
   the realistic dtype variant. Trade: CPU latency uncertain — the gate
   decides.
3. **ONNX Runtime** (deferred): removes most of the torch overhead; not
   installed today, new dependency + new inference path. Prototyped only if
   1+2 miss the gate.

## How-decided

Owner handed the how; these are the builder's calls, stated for correction:

- Spike-first, not integrate-blind: measurement + validation + decision now;
  integration (config flag + load-path change + tests) is a follow-up PR
  only if the gate passes.
- psutil as a dev-only measurement dependency (not a runtime dep).
- Spike script + run outputs live in the calibration workspace
  (`C:/Users/poach/scenesense-calibration/harness/` — house precedent:
  gpu_checkpoint_spike.py, score_assets.py, video_validator.py; never
  committed); durable results in the repo `docs/research/`; decision in
  DECISIONS.md.
- Validation assets reused as-is: 30-render library + `labels.json` (the
  `score_assets.py` flow is the precedent). The `video_validator.py`
  churn-on-video comparison is deferred until real gameplay clips exist —
  the current test clip is a known distortion artifact.

## What's left to the builder

The implementation plan (next artifact, `docs/superpowers/plans/`):
measurement script, variant prototypes, validation runs, results report.