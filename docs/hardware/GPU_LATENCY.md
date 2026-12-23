# GPU latency benchmark — recorded numbers

Recorded 2026-12-23 on the development machine: NVIDIA GeForce RTX 5070 Ti,
torch 2.13.0+cu130 (CUDA build 13.0), Python 3.12. Harness:
`scripts/gpu_benchmark.py` (not part of CI).

## Method

Deterministic synthetic 1920x1080 RGB frames (seeded per frame index) so runs are
comparable across machines and devices; 60 frames per run, the first frame absorbed
model load. Timed quantity is `predict_scene` end-to-end, which includes the shared
CPU-side preprocessing (resize + normalize) in **both** runs — the device delta below
is therefore the inference device, not preprocessing.

The CPU path is forced with `--force-cpu`, which flips the shipped selection branch
(`torch.cuda.is_available()`, `app/ai/ai_engine.py`) to False — the same branch a
no-GPU host takes. `CUDA_VISIBLE_DEVICES` hiding is not usable on this stack:
torch 2.13.0+cu130/Windows reports `is_available() == True` even at zero visible
devices, which would leave the engine selecting the cuda branch.

## Results (60 frames, steady state)

| path | model load | mean | p50 | p95 | max |
|---|---|---|---|---|---|
| cuda (RTX 5070 Ti) | 14 868 ms | 35.2 ms | **35.1 ms** | 37.1 ms | 39.7 ms |
| cpu (forced) | 10 348 ms | 85.9 ms | **85.8 ms** | 87.9 ms | 89.2 ms |

## Observations

- GPU inference is ≈2.4x faster per frame than the CPU path on this machine
  (35.1 vs 85.8 ms p50). The CPU path stays inside the 200 ms AI budget
  (`docs/research/LATENCY.md`), so GPU is a headroom lever, not a correctness fix.
- The first GPU load observed (before the sm_120 kernel cache warmed) took ~30 s;
  steady-state loads are ~15 s GPU / ~10 s CPU, weights served from the local
  HuggingFace cache.
- Per-frame variance is small once clocks are warm (p95 within ~5 ms of p50) —
  recorded on an idle machine; re-runs under load are noisier (a reviewer's
  re-run on a busy machine saw a 304 ms CPU frame), so treat the table as the
  clean-machine record.

## Re-running

```bash
python scripts/gpu_benchmark.py --frames 60              # GPU path (shipped auto-detection)
python scripts/gpu_benchmark.py --frames 60 --force-cpu  # CPU selection branch
python scripts/gpu_benchmark.py --image a.jpg b.jpg      # real assets instead of synthetic
```

Re-run with real renders before trusting any content-sensitive claim; synthetic
frames stand in for game footage because latency is size- not content-driven.
