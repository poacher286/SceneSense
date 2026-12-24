"""End-to-end latency benchmark for the shipped scene-recognition path (CPU vs GPU).

Usage (from the repo root):
    python scripts/gpu_benchmark.py --frames 20        # shipped device (cuda if available)
    python scripts/gpu_benchmark.py --force-cpu        # force the CPU selection branch
    python scripts/gpu_benchmark.py --image a.jpg b.jpg  # real assets instead of synthetic frames

Not part of CI. Measures model-load time plus per-frame `predict_scene` latency
(mean/p50/p95/max) for the recorded numbers in docs/hardware/GPU_LATENCY.md.
Synthetic frames are deterministic (seeded, 1920x1080 RGB) so runs are comparable
across machines and devices. The CPU path is forced with --force-cpu, which flips
the shipped selection branch (torch.cuda.is_available(), ai_engine.py) to False —
the same branch a no-GPU host takes. CUDA_VISIBLE_DEVICES hiding is NOT usable
here: on torch 2.13.0+cu130/Windows is_available() stays True even at zero
visible devices, so hiding via CVD leaves the engine selecting the cuda branch.

shortcut: synthetic frames stand in for game footage; latency is size- not
content-driven, but re-run with --image on real renders before trusting a
content-sensitive claim (e.g. after a preprocessing change).
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent)
)  # repo root for app/config

import numpy as np
import torch

from app.ai.ai_engine import AIEngine
from config.loader import ConfigLoader


def build_engine():
    # Same wiring as scripts/ai_smoke.py (SS-009 D6): config-derived vocabulary, no bus.
    cfg = ConfigLoader().load()
    ai_config = {
        "ai_model": cfg.get("ai_model"),
        "scene_labels": sorted(cfg["decision"]["scene_mappings"].keys()),
        # D-010: mirror bootstrap.initialize_ai — the shipped path classifies
        # against the sink prompts too; recorded latency must match it.
        "sink_labels": cfg["sink_labels"],
    }
    return AIEngine(event_bus=None, config=ai_config)


def synthetic_frames(count):
    out = []
    for i in range(count):
        rng = np.random.default_rng(i)  # deterministic across runs
        out.append(rng.integers(0, 256, (1080, 1920, 3), dtype=np.uint8))
    return out


def main():
    ap = argparse.ArgumentParser(description="scene-recognition latency benchmark")
    ap.add_argument("--frames", type=int, default=20, help="timed frames (default 20)")
    ap.add_argument(
        "--image",
        action="append",
        default=[],
        help="benchmark these images instead (repeatable)",
    )
    ap.add_argument(
        "--force-cpu",
        action="store_true",
        help="force the CPU selection branch (simulate a no-GPU host)",
    )
    args = ap.parse_args()

    if args.force_cpu:
        torch.cuda.is_available = lambda: False

    if args.image:
        import cv2

        images = []
        for path in args.image:
            bgr = cv2.imread(path)
            if bgr is None:
                sys.exit(f"cannot read image: {path}")
            images.append(bgr[:, :, ::-1])  # cv2 reads BGR; the engine wants RGB
    else:
        images = synthetic_frames(args.frames)

    if len(images) < 2:
        sys.exit(
            "need at least 2 images to time (the first absorbs model load): "
            "pass --frames >= 2 or more --image files"
        )

    engine = build_engine()

    t0 = time.perf_counter()
    first = engine.predict_scene(images[0])
    load_ms = (time.perf_counter() - t0) * 1000.0
    if first is None:
        sys.exit("predict_scene returned None — model load failed (weights cached?)")
    # The engine's actual choice, not is_available(): the latter is unreliable
    # on torch 2.13.0+cu130/Windows (True at zero visible devices).
    device = engine._device

    timings = []
    for img in images[1:]:
        t1 = time.perf_counter()
        if engine.predict_scene(img) is None:
            sys.exit("predict_scene returned None mid-run")
        timings.append((time.perf_counter() - t1) * 1000.0)

    arr = np.array(timings)
    print(
        f"device: {device} ({torch.cuda.get_device_name(0) if device == 'cuda' else 'no CUDA'})"
    )
    print(f"torch: {torch.__version__}  cuda-build: {torch.version.cuda}")
    print(f"frames timed: {len(arr)}  (first frame absorbed model load)")
    print(f"model load: {load_ms:.0f} ms")
    print(
        f"per-frame ms: mean {arr.mean():.1f}  p50 {np.percentile(arr, 50):.1f}  "
        f"p95 {np.percentile(arr, 95):.1f}  max {arr.max():.1f}"
    )


if __name__ == "__main__":
    main()
