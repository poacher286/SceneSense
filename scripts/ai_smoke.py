"""SS-009 smoke/calibration script: real CLIP inference against the display or image files.

Usage (from the repo root):
    python scripts/ai_smoke.py --frames 10           # capture from the primary display
    python scripts/ai_smoke.py --image a.jpg b.jpg  # classify local images instead

Not part of CI. The first run downloads the CLIP weights once (~300 MB);
after that everything is offline (local-first, ADR-0003/0004).
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent)
)  # repo root for app/config

from app.ai.ai_engine import AIEngine
from config.loader import ConfigLoader

MS_BUDGET = 200.0  # AI inference < 200 ms on CPU (docs/research/LATENCY.md:171)


def build_engine():
    # Same wiring as Bootstrap.initialize_ai (SS-009 D6), minus the event bus:
    # predict_scene never publishes.
    cfg = ConfigLoader().load()
    ai_config = {
        "ai_model": cfg.get("ai_model"),
        "scene_labels": sorted(cfg["decision"]["scene_mappings"].keys()),
        "sink_labels": cfg["sink_labels"],  # match shipped wiring (QA79-07; D-010/#79)
    }
    gate = cfg["stabilizer"]["scene_enter_threshold"]
    return AIEngine(event_bus=None, config=ai_config), gate


def main():
    ap = argparse.ArgumentParser(
        description="CLIP scene-recognition smoke/calibration run"
    )
    ap.add_argument(
        "--frames",
        type=int,
        default=10,
        help="display-mode frames to capture (default 10)",
    )
    ap.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="seconds between captured frames (default 1.0)",
    )
    ap.add_argument(
        "--image",
        action="append",
        default=[],
        help="classify this image file instead of the display (repeatable)",
    )
    args = ap.parse_args()

    engine, gate = build_engine()
    scenes = {}
    confidences = []
    timings = []

    def record(tag, image):
        t0 = time.perf_counter()
        scores = engine.predict_scene(image)
        ms = (time.perf_counter() - t0) * 1000.0
        timings.append(ms)
        if scores is None:
            print(f"{tag}: no prediction (degraded — see the error above)  {ms:.1f} ms")
            return
        top = max(scores, key=scores.get)
        confidence = scores[top]
        scenes[top] = scenes.get(top, 0) + 1
        confidences.append(confidence)
        verdict = f"PASS (>={gate:.2f})" if confidence >= gate else "below gate"
        print(f"{tag}  scene={top}  conf={confidence:.3f}  {ms:.1f} ms  {verdict}")

    if args.image:
        import cv2

        for path in args.image:
            img = cv2.imread(path)
            if img is None:
                sys.exit(f"cannot read image: {path}")
            record(
                f"image {path}", img[:, :, ::-1]
            )  # cv2 reads BGR; the engine wants RGB
    else:
        from app.capture.capture import ScreenCapture

        capture = ScreenCapture(logger=None)
        for i in range(args.frames):
            if i:
                time.sleep(args.interval)
            frame = capture.capture_once()
            if frame is None:
                print(f"frame {i + 1:02d}: capture returned None")
                continue
            record(f"frame {i + 1:02d}", frame.image)

    total = len(timings)
    print("\n--- summary ---")
    print(f"frames timed: {total}  (gate {gate:.2f}, budget {MS_BUDGET:.0f} ms)")
    for scene, count in sorted(scenes.items()):
        print(f"  {scene}: {count}")
    if confidences:
        mean_conf = sum(confidences) / len(confidences)
        pass_rate = 100.0 * sum(c >= gate for c in confidences) / len(confidences)
        print(f"mean confidence: {mean_conf:.3f}   >= gate: {pass_rate:.0f}%")
    if timings:
        mean_ms = sum(timings) / len(timings)
        max_ms = max(timings)
        within = "within" if max_ms < MS_BUDGET else "OVER"
        print(
            f"inference ms: mean {mean_ms:.1f}  max {max_ms:.1f}  ({within} {MS_BUDGET:.0f} ms budget)"
        )


if __name__ == "__main__":
    main()
