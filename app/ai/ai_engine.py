import logging
from contextlib import nullcontext
from datetime import UTC, datetime

import numpy as np

from app.logger import Logger
from app.logger.crash_reporter import get_crash_reporter

# Initialize logger with module path
ai_logger = Logger("app.ai.ai_engine")

# SS-009 constants (spec D1/D2/D3/D6).
CLIP_MODEL_ID = "openai/clip-vit-base-patch32"
# single constant; wording tuned by calibration (D9). 2026-12-15 (D-002, #41):
# "game footage: {}" cuts warm-imagery Fire FPs 9 -> 2 and lifts Forest 2/5 ->
# 3/5; the accepted trade is true Fire 5/6 -> 3/6 (sh_1 flips to Forest 0.356,
# uni_2 to Rain 0.414; strong fires keep >= 0.744). Table: docs/DECISIONS.md.
PROMPT_TEMPLATE = "game footage: {}"
# Warm-rejection sink seam (D-010/#79): top-level `sink_labels` prompts join
# the softmax competition but are dropped from the published score vector —
# residual mass gets somewhere to go instead of inflating a scene label
# (D-001). Sinks are used verbatim, never through PROMPT_TEMPLATE.
SUPPORTED_AI_MODELS = ("clip",)
_MAX_SIDE = 512  # downscale ceiling; the processor resizes to 224 anyway


def _softmax(logits: np.ndarray) -> np.ndarray:
    # Numerically stable softmax over the label axis.
    e = np.exp(logits - logits.max())
    return e / e.sum()


class AIEngine:
    """AI Engine for scene recognition.

    Publishes raw predictions via SceneDetectedEvent (raw),
    and stabilizes via SceneStabilizer to publish StableSceneDetectedEvent.

    Event flow:
        FrameCaptured → AI Inference → SceneDetectedEvent(scene=..., confidence=..., scores=...)
                                   ↓
                    [Scene Stabilizer subscribes]
                                   ↓
                    StableSceneDetectedEvent (after cooldown)
    """

    def __init__(self, event_bus, config=None, logger=None):
        self.event_bus = event_bus
        self.logger = logger or ai_logger
        self.crash_reporter = get_crash_reporter(logger=self.logger)

        # D6: bootstrap passes {"ai_model": ..., "scene_labels": sorted(mapping keys)}.
        config = config or {}
        model_id = config.get("ai_model", "clip")
        if model_id not in SUPPORTED_AI_MODELS:
            raise ValueError(
                f"ai_model: unsupported value {model_id!r} "
                f"(supported: {', '.join(SUPPORTED_AI_MODELS)})"
            )
        self.scene_labels = list(config.get("scene_labels") or [])
        self.sink_labels = list(config.get("sink_labels") or [])
        self._prompts = [
            PROMPT_TEMPLATE.format(label) for label in self.scene_labels
        ] + self.sink_labels

        # Lazy-load latch state (D4): the model loads on first prediction and is
        # attempted at most once per run (D-014 adds exactly one forced-CPU
        # retry for a cuda load failure — see _ensure_model).
        self._model = None
        self._processor = None
        self._device = None
        # Device the last load attempt targeted (D-014 fallback trigger):
        # recorded by _load_clip_model before the failure-prone load; None on
        # the fake-bundle path and if the torch import itself fails (no
        # fallback — today's latch).
        self._load_device = None
        # torch module captured at lazy load (D-006): _classify needs
        # torch.no_grad() but must not import torch at module level — the CI
        # subset excludes it. None on the fake-bundle path (nullcontext).
        self._torch = None
        self._load_attempted = False
        self._load_failed = False
        self._predict_failed = (
            False  # log/report a predict-time failure once (D4 anti-spam)
        )
        # Tier 2: preprocess (frame-class) and inference failures get SEPARATE
        # one-shots — sharing one latch let a single bad frame silence a later
        # sustained inference failure forever.
        self._preprocess_failed = False

        if not self.scene_labels:
            self.logger.warning(
                "AI Engine initialized with NO scene labels — predictions return None"
            )
        # Sink count only (not text): operator signal that the mechanism is on.
        ai_logger.info(
            "AI Engine initialized with event bus (%d sink labels)",
            len(self.sink_labels),
        )

    def subscribe(self, event_name: str, callback):
        """Subscribe to SceneDetectedEvent output."""
        self.event_bus.subscribe(event_name, callback)

    def _preprocess(self, frame_data) -> np.ndarray:
        """BGRA→RGB (tolerates 3-channel, D3) + downscale to ≤512 px (only if larger).

        cv2 is imported function-level: it is in the CI subset, but a
        module-level import would add ~300 ms to boot (budget <1 s, fact #10).
        """
        image = np.asarray(frame_data)
        if image.ndim != 3:
            raise ValueError(f"expected HxWx[C] image, got shape {image.shape}")
        if image.shape[2] == 4:
            image = image[:, :, [2, 1, 0]]  # BGRA -> RGB, drop alpha
        elif image.shape[2] != 3:
            raise ValueError(f"expected 3 or 4 channels, got {image.shape[2]}")
        height, width = image.shape[:2]
        longest = max(height, width)
        if longest > _MAX_SIDE:
            import cv2

            scale = _MAX_SIDE / longest
            image = cv2.resize(
                image,
                (round(width * scale), round(height * scale)),
                interpolation=cv2.INTER_AREA,
            )
        return image

    def predict_scene(self, frame_data=None) -> dict[str, float] | None:
        """Real CLIP inference (SS-009/SS-011): per-label score vector or None.

        Order (plan T3 Interfaces): labels guard -> frame guard -> latched
        model load -> preprocess -> timed classify.
        """
        try:
            if not self.scene_labels:
                # Empty vocabulary (config=None callers, empty mappings):
                # short-circuit without ever importing torch (CI/boot safety).
                return None
            if frame_data is None:
                self.logger.error("predict_scene called without a frame")
                return None
            if not self._ensure_model():
                return None  # load failure already logged once (D4 latch)
            # D-014: _preprocess is device-independent (pure numpy/cv2) — its
            # failures are frame-class on every device and never trigger the
            # CPU fallback; they degrade per-frame as they always have (D4).
            image = self._preprocess(frame_data)
        except Exception as e:  # noqa: BLE001 — deliberate: guard/load/preprocess failures must degrade to None, never crash the pipeline
            # D4 anti-spam covers the predict path too: a deterministic failure
            # (e.g., an odd frame shape) would otherwise log + write a crash
            # report at capture rate. First occurrence only; later frames
            # degrade silently to None. Its own latch: inference failures
            # below must not inherit this one (Tier 2).
            if not self._preprocess_failed:
                self._preprocess_failed = True
                self.logger.error("AI prediction failed: %s", e)
                self.crash_reporter.report_exception(e)
            return None

        try:
            # DEBUG: at capture rate this line is ~9 INFO lines/s (SS-010);
            # inference p50/max on the 5 s metrics line carries it at INFO.
            with self.logger.timeit("ai_inference", level=logging.DEBUG):
                scores = self._classify(image)
            return scores
        except Exception as e:  # noqa: BLE001 — deliberate: inference failure degrades to None, never crashes the pipeline
            # D-014: an inference failure while the model is on cuda is
            # GPU-class (OOM, driver glitch) — exactly one CPU reload; the
            # failing frame degrades to None either way. The ERROR/crash
            # report fires once the reload outcome is known, so a both-fail
            # run logs exactly one error. predict_scene has a single caller on
            # one AI thread (bootstrap._ai_loop) — the flag-free cuda guard
            # rests on that (QA-GPUF-06).
            if self._device == "cuda":
                try:
                    self._model, self._processor, self._device = self._load_clip_model(
                        device="cpu"
                    )
                    self.logger.error(
                        "AI inference failed on device 'cuda' (%s: %s) — "
                        "reloaded the model on CPU once; recognition "
                        "continues (D-014)",
                        type(e).__name__,
                        e,
                    )
                    self.crash_reporter.report_exception(e)
                except Exception as cpu_e:  # noqa: BLE001 — D-014: reload failed -> the existing load latch takes over
                    self._load_failed = True
                    self.logger.error(
                        "AI inference failed on 'cuda' (%s: %s) and the 'cpu' "
                        "reload failed (%s: %s) — scene recognition is off "
                        "for this run.",
                        type(e).__name__,
                        e,
                        type(cpu_e).__name__,
                        cpu_e,
                    )
                    self.crash_reporter.report_exception(e)
                return None
            # Non-cuda device: today's per-frame None degradation (D4).
            if not self._predict_failed:
                self._predict_failed = True
                self.logger.error("AI prediction failed: %s", e)
                self.crash_reporter.report_exception(e)
            return None

    def _load_clip_model(self, device=None):
        """One-time lazy CLIP load (D4). torch/transformers are imported HERE —
        never at module level (CI subset excludes them; boot budget <1 s).
        `device` forces the device (D-014's one-shot CPU retry); None = auto."""
        import torch
        from transformers import CLIPModel, CLIPProcessor

        self._torch = torch  # D-006: no_grad seam for _classify (fake path: None)
        device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        # D-014: record the attempted device AFTER the imports and BEFORE the
        # failure-prone load — _ensure_model's retry decision reads it (order
        # pinned by test_real_loader_records_device_before_failure). Import
        # failure leaves it None -> no retry (a cpu retry would re-fail the
        # same import); an offline failure on a cuda host DOES buy one wasted
        # retry — accepted (spec Approaches: no fragile heuristics).
        self._load_device = device
        self.logger.info(
            "Loading CLIP model %s — the first run downloads weights once "
            "(~300 MB), then everything is offline",
            CLIP_MODEL_ID,
        )
        processor = CLIPProcessor.from_pretrained(CLIP_MODEL_ID)
        model = CLIPModel.from_pretrained(CLIP_MODEL_ID).to(device).eval()
        return model, processor, device

    def _ensure_model(self) -> bool:
        """Load at most once per run; a failure latches — no per-frame retry
        (at 10 fps that would be error spam plus repeated network blocks).
        D-014: a cuda load failure gets exactly one forced-CPU retry before
        the latch — the handler runs at most once per run behind
        _load_attempted, so the retry is structurally one-shot."""
        if self._load_attempted:
            return not self._load_failed
        self._load_attempted = True
        try:
            self._model, self._processor, self._device = self._load_clip_model()
            return True
        except Exception as e:  # noqa: BLE001 — deliberate: D4 load latch + D-014 one-shot CPU fallback; failure degrades recognition
            if self._load_device == "cuda":
                # GPU-class load failure (broken driver, OOM): the ERROR +
                # crash report fire once the retry outcome is known, so a
                # both-fail run logs exactly one load error (D4 count).
                try:
                    self._model, self._processor, self._device = self._load_clip_model(
                        device="cpu"
                    )
                    self.logger.error(
                        "AI model load failed on device 'cuda' (%s: %s) — fell "
                        "back to CPU once; recognition continues (D-014)",
                        type(e).__name__,
                        e,
                    )
                    self.crash_reporter.report_exception(e)
                    return True
                except Exception as cpu_e:  # noqa: BLE001 — D-014: cpu retry failed -> fall through to the latch
                    self._load_failed = True
                    self.logger.error(
                        "AI model load failed on 'cuda' (%s: %s) and on the "
                        "'cpu' retry (%s: %s) — scene recognition is off for "
                        "this run. Check network / HuggingFace cache, then "
                        "restart.",
                        type(e).__name__,
                        e,
                        type(cpu_e).__name__,
                        cpu_e,
                    )
                    self.crash_reporter.report_exception(e)
                    return False
            self._load_failed = True
            self.logger.error(
                "AI model load failed on device '%s' (%s: %s) — scene "
                "recognition is off for this run. Check network / HuggingFace "
                "cache, then restart.",
                self._load_device or "unknown",
                type(e).__name__,
                e,
            )
            self.crash_reporter.report_exception(e)
            return False

    def _classify(self, image_rgb) -> dict[str, float]:
        # HF applies the model's logit_scale (~100) inside logits_per_image —
        # that scaled softmax is D5. SS-011 reuses this exact vector as the
        # per-label score vector (no extra forward passes, design Constraints).
        inputs = self._processor(
            images=image_rgb, text=self._prompts, return_tensors="pt", padding=True
        )
        inputs = {k: v.to(self._device) for k, v in inputs.items()}
        # D-006/§4.3: suppress gradients on the forward pass — otherwise every
        # frame builds an autograd graph (GPU memory risk at capture rate).
        ctx = self._torch.no_grad() if self._torch is not None else nullcontext()
        with ctx:
            logits = self._model(**inputs).logits_per_image[0]
        if hasattr(logits, "cpu"):  # seam: real torch tensor; fake bundles return numpy
            logits = logits.detach().cpu().numpy()
        probs = _softmax(np.asarray(logits, dtype=float))
        # Sink prompts compete in the softmax but never publish (D-010/#79):
        # dilution, not renormalization — scene scores keep their diluted
        # values, so the published vector sums to < 1 when sinks are present.
        n = len(self.scene_labels)
        return dict(zip(self.scene_labels, (float(p) for p in probs[:n])))

    def on_frame_captured(self, frame):
        """Callback invoked when new frame captured."""
        scores = self.predict_scene(frame.image)
        if scores is None:
            # debug, not error: load/prediction failures were already logged
            # once at their source — per-frame error logging would spam at 10 fps (D4).
            self.logger.debug("No scene prediction for frame; skipping publish")
            return
        top = max(scores, key=scores.get)
        self.logger.debug(
            "AI prediction: scene=%s, confidence=%.2f",
            top,
            scores[top],
            method="on_frame_captured",
        )
        self.event_bus.publish(
            "SceneDetectedEvent",
            {
                "scene": top,
                "confidence": scores[top],
                "scores": scores,
                "timestamp": datetime.now(tz=UTC),
            },
        )
        return (top, scores[top])
