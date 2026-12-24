"""SS-009 engine: constructor contract, vocabulary, preprocessing, inference path."""

import contextlib
import logging
import math
import sys
import time
from types import SimpleNamespace

import numpy as np
import pytest

from app.ai.ai_engine import PROMPT_TEMPLATE, AIEngine
from app.capture.frame import Frame
from app.events.event_bus import EventBus
from config.loader import ConfigLoader


class _StubLogger:
    # House no-op stub (test_decision_integration.py pattern) plus a recording
    # timeit (D7): the engine wraps inference in logger.timeit("ai_inference").
    level = logging.INFO

    def __init__(self):
        self.timed = []
        self.levels = []

    def debug(self, message, *args, **extra):
        pass

    def info(self, message, *args, **extra):
        pass

    def warning(self, message, *args, **extra):
        pass

    def error(self, message, *args, **extra):
        pass

    def timeit(self, name, level=logging.INFO):
        self.timed.append(name)
        self.levels.append(level)
        return contextlib.nullcontext()


class _RecordingLogger(_StubLogger):
    # Records formatted error messages — the D4/D-014 anti-spam pins count
    # them and assert the device names they carry.
    def __init__(self):
        super().__init__()
        self.errors = []

    def error(self, message, *args, **extra):
        self.errors.append(message % args if args else message)


class _FakeProcessor:
    """Records the kwargs the engine passed; returns {} so the engine's
    device-move loop is a no-op (the real processor returns torch tensors)."""

    def __init__(self):
        self.last = None

    def __call__(self, **kwargs):
        self.last = kwargs
        return {}


class _FakeModel:
    """Returns fixed logits_per_image like HF CLIPModel; numpy in, numpy out —
    no torch at the engine's call site."""

    def __init__(self, logits):
        self.logits = logits

    def __call__(self, **kwargs):
        return SimpleNamespace(logits_per_image=self.logits)


def _fake_bundle(monkeypatch, ai, logits):
    proc = _FakeProcessor()
    model = _FakeModel(np.asarray(logits, dtype=float).reshape(1, -1))
    monkeypatch.setattr(ai, "_load_clip_model", lambda: (model, proc, "cpu"))
    return proc, model


# --- Task 2: constructor, vocabulary, preprocessing -------------------------


def test_unsupported_ai_model_rejected():
    with pytest.raises(ValueError, match="ai_model"):
        AIEngine(None, config={"ai_model": "onnx", "scene_labels": ["Forest"]})


def test_init_sink_count_line_uses_injected_logger():
    # Scan T3-6: the line bypassed self.logger via the module-level ai_logger,
    # so it ignored the injected logger's level (level: ERROR never applied).
    class _InfoRec(_StubLogger):
        def __init__(self):
            super().__init__()
            self.infos = []

        def info(self, message, *args, **extra):
            self.infos.append(message % args if args else message)

    rec = _InfoRec()
    AIEngine(
        None,
        config={"scene_labels": ["Forest"], "sink_labels": ["fire"]},
        logger=rec,
    )
    assert any("1 sink labels" in i for i in rec.infos)


def test_clip_config_accepted():
    ai = AIEngine(
        None, config={"ai_model": "clip", "scene_labels": ["Forest", "Ocean"]}
    )
    assert ai.scene_labels == ["Forest", "Ocean"]
    assert ai._prompts == [
        PROMPT_TEMPLATE.format("Forest"),
        PROMPT_TEMPLATE.format("Ocean"),
    ]


def test_3channel_frame_passes_through():
    img = np.zeros((2, 3, 3), dtype=np.uint8)
    img[0, 0] = (10, 20, 30)
    assert AIEngine(None)._preprocess(img)[0, 0].tolist() == [10, 20, 30]


def test_bgra_to_rgb_known_array():
    img = np.zeros((2, 3, 4), dtype=np.uint8)
    img[:, :, 0], img[:, :, 1], img[:, :, 2], img[:, :, 3] = 11, 22, 33, 44  # B G R A
    out = AIEngine(None)._preprocess(img)
    assert out.shape == (2, 3, 3)
    np.testing.assert_array_equal(out, img[:, :, [2, 1, 0]])  # RGB order, alpha dropped


def test_downscale_only_above_512():
    small = np.zeros((4, 4, 4), dtype=np.uint8)
    assert AIEngine(None)._preprocess(small).shape == (4, 4, 3)
    big = np.zeros((1080, 1920, 4), dtype=np.uint8)
    assert max(AIEngine(None)._preprocess(big).shape[:2]) == 512


def test_rejects_bad_shapes():
    ai = AIEngine(None)
    with pytest.raises(ValueError):
        ai._preprocess(np.zeros((4, 4), dtype=np.uint8))  # 2D
    with pytest.raises(ValueError):
        ai._preprocess(np.zeros((4, 4, 1), dtype=np.uint8))  # 1 channel


# --- Task 3: lazy load, latch, scaled softmax, publish path ------------------


def test_frame_reaches_model_and_publishes(monkeypatch):
    # FR1 + FR3 + Review Focus 2: 4x4 BGRA frame, distinct channel values.
    bus = EventBus(_StubLogger())
    received = []
    bus.subscribe("SceneDetectedEvent", lambda data: received.append(data))
    labels = sorted(ConfigLoader().load()["decision"]["scene_mappings"])  # 7 labels
    assert "Beach" in labels and "Cave" in labels  # D-012: shipped vocabulary
    ai = AIEngine(bus, config={"ai_model": "clip", "scene_labels": labels})
    img = np.zeros((4, 4, 4), dtype=np.uint8)
    img[:, :, 0], img[:, :, 1], img[:, :, 2], img[:, :, 3] = 11, 22, 33, 44
    proc, _ = _fake_bundle(monkeypatch, ai, [[0.0, 0.0, 9.0, 0.0, 0.0, 0.0, 0.0]])
    ai.on_frame_captured(Frame(image=img, width=4, height=4, timestamp=time.time()))
    assert len(received) == 1
    assert received[0]["scene"] == labels[2]
    assert 0.0 < received[0]["confidence"] <= 1.0
    np.testing.assert_array_equal(proc.last["images"], img[:, :, [2, 1, 0]])
    assert [PROMPT_TEMPLATE.format(l) for l in labels] == proc.last["text"]


def test_publishes_scores_vector(monkeypatch):
    # SS-011: the event payload carries the full per-label vector; scene/confidence
    # stay for backward compat (design: Recognition).
    bus = EventBus(_StubLogger())
    received = []
    bus.subscribe("SceneDetectedEvent", lambda data: received.append(data))
    labels = ["Fire", "Forest", "Ocean", "Rain", "Snow"]
    ai = AIEngine(bus, config={"ai_model": "clip", "scene_labels": labels})
    _fake_bundle(monkeypatch, ai, [[0.0, 0.0, 9.0, 0.0, 0.0]])
    img = np.zeros((4, 4, 4), dtype=np.uint8)
    ai.on_frame_captured(Frame(image=img, width=4, height=4, timestamp=time.time()))
    assert len(received) == 1
    assert received[0]["scores"][labels[2]] > 0.99
    assert abs(sum(received[0]["scores"].values()) - 1.0) < 1e-6
    assert received[0]["scene"] == labels[2]  # backward-compat fields kept
    assert abs(received[0]["confidence"] - received[0]["scores"][labels[2]]) < 1e-9


def test_uniform_logits_give_uniform_confidence(monkeypatch):
    # D5 sanity: 5 equal logits -> ~1/5 each; pins softmax-over-labels math.
    ai = AIEngine(None, config={"ai_model": "clip", "scene_labels": list("abcde")})
    _fake_bundle(monkeypatch, ai, [[0.0] * 5])
    scores = ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8))
    assert set(scores) == set("abcde")
    assert all(abs(v - 0.2) < 0.01 for v in scores.values())


def test_scaled_logits_winner_takes_most(monkeypatch):
    # D5: a clear winner on SCALED logits takes nearly the whole probability mass.
    ai = AIEngine(None, config={"ai_model": "clip", "scene_labels": list("abcde")})
    _fake_bundle(monkeypatch, ai, [[0.0, 0.0, 0.0, 0.0, 20.0]])
    scores = ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8))
    assert scores["e"] > 0.99


def test_load_failure_latches_and_skips_publish(monkeypatch):
    # FR4 + Review Focus 3: loader raises; two frames -> zero publishes,
    # loader called exactly once, exactly one error log.
    errors = []

    class _CountingLogger:
        level = logging.INFO

        def debug(self, message, *a, **k):
            pass

        def info(self, message, *a, **k):
            pass

        def warning(self, message, *a, **k):
            pass

        def error(self, message, *a, **k):
            errors.append(message)

    stub = _CountingLogger()
    bus = EventBus(stub)
    received = []
    bus.subscribe("SceneDetectedEvent", lambda data: received.append(data))
    ai = AIEngine(
        bus, config={"ai_model": "clip", "scene_labels": ["Forest"]}, logger=stub
    )
    monkeypatch.setattr(ai.crash_reporter, "report_exception", lambda e: None)
    calls = []

    def _fail():
        calls.append(1)
        raise RuntimeError("no network")

    monkeypatch.setattr(ai, "_load_clip_model", _fail)
    img = np.zeros((4, 4, 4), dtype=np.uint8)
    assert ai.predict_scene(img) is None
    ai.on_frame_captured(Frame(image=img, width=4, height=4, timestamp=time.time()))
    assert received == []  # nothing published
    assert len(calls) == 1  # latched: one load attempt for the whole run
    assert len(errors) == 1  # one actionable error, no per-frame spam


def test_predict_failure_latches_logging(monkeypatch):
    # Final review (Important): a DETERMINISTIC predict-time failure — e.g. a
    # 2-D grayscale frame that makes _preprocess raise on every call — must log
    # and crash-report ONCE per run, not once per frame at capture rate (the
    # D4 anti-spam rationale covers the predict path too).
    errors = []
    reports = []

    class _CountingLogger:
        level = logging.INFO

        def debug(self, message, *a, **k):
            pass

        def info(self, message, *a, **k):
            pass

        def warning(self, message, *a, **k):
            pass

        def error(self, message, *a, **k):
            errors.append(message)

    ai = AIEngine(
        None,
        config={"ai_model": "clip", "scene_labels": ["Forest"]},
        logger=_CountingLogger(),
    )
    monkeypatch.setattr(
        ai.crash_reporter, "report_exception", lambda e: reports.append(e)
    )
    _fake_bundle(monkeypatch, ai, [[0.0, 0.0]])  # model loads; the frame is the failure
    gray = np.zeros((4, 4), dtype=np.uint8)  # 2-D -> _preprocess raises
    assert ai.predict_scene(gray) is None
    assert ai.predict_scene(gray) is None
    assert len(errors) == 1
    assert len(reports) == 1


def test_preprocess_latch_does_not_silence_inference_failure(monkeypatch):
    # Tier 2 (shared latch): a frame-class preprocess failure and an inference
    # failure must not share one one-shot. Today a single bad frame consumes
    # _predict_failed, so a later sustained inference failure (model/device
    # corruption) goes silent forever.
    stub = _RecordingLogger()
    ai = AIEngine(
        None, config={"ai_model": "clip", "scene_labels": ["Forest"]}, logger=stub
    )
    reports = []
    monkeypatch.setattr(
        ai.crash_reporter, "report_exception", lambda e: reports.append(e)
    )
    _fake_bundle(monkeypatch, ai, [[0.0, 0.0]])
    gray = np.zeros((4, 4), dtype=np.uint8)  # 2-D -> _preprocess raises
    good = np.zeros((4, 4, 4), dtype=np.uint8)

    assert ai.predict_scene(gray) is None  # preprocess failure -> log #1
    assert ai.predict_scene(gray) is None  # its own latch: silent

    def _boom(image):
        raise RuntimeError("inference exploded")

    monkeypatch.setattr(ai, "_classify", _boom)
    assert ai.predict_scene(good) is None  # inference failure -> log #2
    assert ai.predict_scene(good) is None  # its own latch: silent
    assert len(stub.errors) == 2
    assert len(reports) == 2


def test_timeit_wraps_inference(monkeypatch):
    # D7: inference runs inside logger.timeit("ai_inference").
    stub = _StubLogger()
    ai = AIEngine(
        None, config={"ai_model": "clip", "scene_labels": list("ab")}, logger=stub
    )
    _fake_bundle(monkeypatch, ai, [[0.0, 3.0]])
    ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8))
    assert "ai_inference" in stub.timed


def test_inference_timeit_requests_debug_level(monkeypatch):
    # SS-010 review: an INFO "Operation completed" line logs at capture rate
    # (~9/s) — the spec demotes all three per-frame lines to DEBUG. The
    # engine must request DEBUG for the inference timeit; the aggregate
    # inference p50/max on the 5 s metrics line carries the timing at INFO.
    stub = _StubLogger()
    ai = AIEngine(
        None, config={"ai_model": "clip", "scene_labels": list("ab")}, logger=stub
    )
    _fake_bundle(monkeypatch, ai, [[0.0, 3.0]])
    ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8))
    assert stub.levels == [logging.DEBUG]


def test_predict_without_frame_returns_none():
    # Frame check precedes model load (Interfaces order) — no bundle needed.
    errors = []

    class _ErrLogger(_StubLogger):
        def error(self, message, *a, **k):
            errors.append(message)

    ai = AIEngine(
        None,
        config={"ai_model": "clip", "scene_labels": ["Forest"]},
        logger=_ErrLogger(),
    )
    assert ai.predict_scene(None) is None
    assert len(errors) == 1


def test_empty_labels_short_circuit():
    # Review Focus 5: config=None -> no labels -> None and torch NEVER imports.
    ai = AIEngine(None)
    assert ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8)) is None
    assert "torch" not in sys.modules


# --- D-006/§4.3: GPU supported path (device selection, gradient suppression) --


def test_load_clip_model_picks_cuda_device(monkeypatch):
    # §4.3: device is auto-detected at load — cuda when available, else cpu.
    # Fake torch/transformers via sys.modules; the CI subset never imports the
    # real ones. The torch ref is also the no_grad seam (_classify).
    picked = {}

    class _LoadedModel:
        def to(self, device):
            picked["device"] = device
            return self

        def eval(self):
            return self

    class _FakeCLIPModel:
        @staticmethod
        def from_pretrained(model_id):
            return _LoadedModel()

    class _FakeCLIPProcessor:
        @staticmethod
        def from_pretrained(model_id):
            return object()

    def _install_torch_stub(available):
        fake_torch = SimpleNamespace(
            cuda=SimpleNamespace(is_available=lambda: available)
        )
        monkeypatch.setitem(sys.modules, "torch", fake_torch)
        monkeypatch.setitem(
            sys.modules,
            "transformers",
            SimpleNamespace(CLIPModel=_FakeCLIPModel, CLIPProcessor=_FakeCLIPProcessor),
        )
        return fake_torch

    ai = AIEngine(None, config={"ai_model": "clip", "scene_labels": ["a"]})
    fake_torch = _install_torch_stub(True)
    _, _, device = ai._load_clip_model()
    assert device == "cuda"
    assert picked["device"] == "cuda"
    assert ai._torch is fake_torch  # no_grad seam captured at load

    ai2 = AIEngine(None, config={"ai_model": "clip", "scene_labels": ["a"]})
    _install_torch_stub(False)
    _, _, device2 = ai2._load_clip_model()
    assert device2 == "cpu"


def test_classify_runs_forward_under_no_grad(monkeypatch):
    # D-006/§4.3: the forward pass runs inside torch.no_grad() — without it
    # every frame builds an autograd graph (GPU memory risk at capture rate).
    events = []

    class _Ctx:
        def __enter__(self):
            events.append("no_grad-enter")

        def __exit__(self, *a):
            events.append("no_grad-exit")

    class _SpyModel:
        def __call__(self, **kwargs):
            events.append("forward")
            # 2-D like HF's logits_per_image (the engine takes [0] of it);
            # _FakeModel reshapes the same way.
            return SimpleNamespace(logits_per_image=np.asarray([[0.0, 20.0]]))

    ai = AIEngine(None, config={"ai_model": "clip", "scene_labels": list("ab")})
    monkeypatch.setattr(
        ai,
        "_load_clip_model",
        lambda: (_SpyModel(), _FakeProcessor(), "cpu"),
    )
    ai._torch = SimpleNamespace(no_grad=lambda: _Ctx())
    scores = ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8))
    assert scores["b"] > 0.99
    assert events == ["no_grad-enter", "forward", "no_grad-exit"]


def test_classify_without_torch_ref_still_runs(monkeypatch):
    # Fake-bundle path: _load_clip_model is patched out, so ai._torch stays
    # None — _classify must fall back to nullcontext and never need torch
    # (the CI subset excludes it).
    ai = AIEngine(None, config={"ai_model": "clip", "scene_labels": list("ab")})
    _fake_bundle(monkeypatch, ai, [[0.0, 20.0]])
    assert ai._torch is None
    scores = ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8))
    assert scores["b"] > 0.99


# --- D-014: GPU→CPU one-shot fallback (owner ruling 2026-12-23) -------------
# Stub coupling (plan Test strategy): the retry seam calls the loader with
# device="cpu", so stubs take def _stub(device=None) and faithfully replicate
# the real loader's _load_device recording before raising/returning.


def test_gpu_load_failure_falls_back_to_cpu_once(monkeypatch):
    # AC1: a cuda load failure gets exactly one forced-CPU retry; success ->
    # recognition continues, ONE error (names cuda + exception class) + ONE
    # crash report carrying the GPU-class exception.
    stub = _RecordingLogger()
    bus = EventBus(stub)
    received = []
    bus.subscribe("SceneDetectedEvent", lambda data: received.append(data))
    ai = AIEngine(
        bus, config={"ai_model": "clip", "scene_labels": ["Forest"]}, logger=stub
    )
    reports = []
    monkeypatch.setattr(
        ai.crash_reporter, "report_exception", lambda e: reports.append(e)
    )
    calls = []

    def _loader(device=None):
        calls.append(device)
        if device is None:  # auto attempt resolves cuda (the broken-driver case)
            ai._load_device = "cuda"
            raise RuntimeError("simulated driver failure")
        return _FakeModel(np.asarray([[20.0]])), _FakeProcessor(), "cpu"

    monkeypatch.setattr(ai, "_load_clip_model", _loader)
    img = np.zeros((4, 4, 4), dtype=np.uint8)
    ai.on_frame_captured(Frame(image=img, width=4, height=4, timestamp=time.time()))
    assert received and received[0]["scene"] == "Forest"  # recognition continued
    assert calls == [None, "cpu"]  # auto attempt, then exactly one forced retry
    assert ai._device == "cpu"
    assert len(stub.errors) == 1 and "cuda" in stub.errors[0]
    assert len(reports) == 1 and isinstance(reports[0], RuntimeError)


def test_gpu_and_cpu_load_failure_latches(monkeypatch):
    # AC2+AC4: both load attempts fail -> the existing latch stands
    # (recognition off), ONE error (names cuda AND cpu with both exception
    # classes) + ONE crash report carrying the GPU-class exception.
    stub = _RecordingLogger()
    bus = EventBus(stub)
    received = []
    bus.subscribe("SceneDetectedEvent", lambda data: received.append(data))
    ai = AIEngine(
        bus, config={"ai_model": "clip", "scene_labels": ["Forest"]}, logger=stub
    )
    reports = []
    monkeypatch.setattr(
        ai.crash_reporter, "report_exception", lambda e: reports.append(e)
    )
    calls = []

    def _loader(device=None):
        calls.append(device)
        ai._load_device = device or "cuda"  # faithful recording (plan)
        if device == "cpu":
            raise OSError("simulated retry failure")
        raise RuntimeError("simulated first-attempt failure")

    monkeypatch.setattr(ai, "_load_clip_model", _loader)
    img = np.zeros((4, 4, 4), dtype=np.uint8)
    assert ai.predict_scene(img) is None
    ai.on_frame_captured(Frame(image=img, width=4, height=4, timestamp=time.time()))
    assert received == []  # recognition off for the run
    assert calls == [None, "cpu"]  # the retry happened exactly once, no more
    assert len(stub.errors) == 1
    for token in ("cuda", "cpu", "RuntimeError", "OSError"):
        assert token in stub.errors[0]
    assert len(reports) == 1 and isinstance(reports[0], RuntimeError)


def test_gpu_predict_failure_reloads_cpu_once_then_recovers(monkeypatch):
    # AC3+AC5: first-frame inference failure on cuda -> exactly one CPU
    # reload; the failing frame publishes NOTHING; later frames work on CPU
    # (no second reload, device never revisited).
    stub = _RecordingLogger()
    bus = EventBus(stub)
    received = []
    bus.subscribe("SceneDetectedEvent", lambda data: received.append(data))
    ai = AIEngine(
        bus,
        config={"ai_model": "clip", "scene_labels": ["Forest", "Ocean"]},
        logger=stub,
    )
    reports = []
    monkeypatch.setattr(
        ai.crash_reporter, "report_exception", lambda e: reports.append(e)
    )
    loads = []

    class _BoomModel:
        def __call__(self, **kwargs):
            raise RuntimeError("simulated gpu inference failure")

    def _loader(device=None):
        loads.append(device)
        ai._load_device = device or "cuda"
        if device is None:
            return _BoomModel(), _FakeProcessor(), "cuda"
        return _FakeModel(np.asarray([[0.0, 20.0]])), _FakeProcessor(), "cpu"

    monkeypatch.setattr(ai, "_load_clip_model", _loader)
    img = np.zeros((4, 4, 4), dtype=np.uint8)
    assert ai.predict_scene(img) is None  # frame 1: cuda inference failed
    assert received == []  # AC5: the failing frame published nothing
    ai.on_frame_captured(Frame(image=img, width=4, height=4, timestamp=time.time()))
    assert len(received) == 1 and received[0]["scene"] == "Ocean"  # CPU recovered
    ai.on_frame_captured(Frame(image=img, width=4, height=4, timestamp=time.time()))
    assert len(received) == 2  # later frames keep working
    assert loads == [None, "cpu"]  # exactly one reload
    assert ai._device == "cpu"
    assert len(stub.errors) == 1 and "cuda" in stub.errors[0]
    assert len(reports) == 1 and isinstance(reports[0], RuntimeError)


def test_cpu_load_failure_error_names_device(monkeypatch):
    # AC4+FR5: the device-aware latch message — a cpu-selected load failure
    # names the device (today's message is device-blind).
    stub = _RecordingLogger()
    ai = AIEngine(
        None, config={"ai_model": "clip", "scene_labels": ["Forest"]}, logger=stub
    )
    monkeypatch.setattr(ai.crash_reporter, "report_exception", lambda e: None)

    def _loader(device=None):
        ai._load_device = "cpu"  # the real loader records before failing
        raise OSError("simulated offline failure")

    monkeypatch.setattr(ai, "_load_clip_model", _loader)
    assert ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8)) is None
    assert ai._load_failed  # the latch stands
    assert len(stub.errors) == 1
    assert "cpu" in stub.errors[0]


def test_gpu_predict_failure_with_failed_cpu_reload_latches(monkeypatch):
    # AC6: inference-path fall-through — the GPU predict fails AND the forced
    # CPU reload fails -> the existing load latch: recognition off, ONE error
    # (names cuda then cpu, both exception classes) + ONE report (the
    # GPU-class exception).
    stub = _RecordingLogger()
    bus = EventBus(stub)
    received = []
    bus.subscribe("SceneDetectedEvent", lambda data: received.append(data))
    ai = AIEngine(
        bus, config={"ai_model": "clip", "scene_labels": ["Forest"]}, logger=stub
    )
    reports = []
    monkeypatch.setattr(
        ai.crash_reporter, "report_exception", lambda e: reports.append(e)
    )
    loads = []

    class _BoomModel:
        def __call__(self, **kwargs):
            raise RuntimeError("simulated gpu inference failure")

    def _loader(device=None):
        loads.append(device)
        ai._load_device = device or "cuda"
        if device == "cpu":
            raise OSError("simulated cpu reload failure")
        return _BoomModel(), _FakeProcessor(), "cuda"

    monkeypatch.setattr(ai, "_load_clip_model", _loader)
    img = np.zeros((4, 4, 4), dtype=np.uint8)
    assert ai.predict_scene(img) is None
    ai.on_frame_captured(Frame(image=img, width=4, height=4, timestamp=time.time()))
    assert received == []  # recognition off: latched
    assert loads == [None, "cpu"]  # one reload attempt, no further load calls
    assert len(stub.errors) == 1
    for token in ("cuda", "cpu", "RuntimeError", "OSError"):
        assert token in stub.errors[0]
    assert len(reports) == 1 and isinstance(reports[0], RuntimeError)


def test_frame_class_failure_on_cuda_never_triggers_fallback(monkeypatch):
    # AC7 (QA-GPUF-02/DEV-GPUF-02): path-based classification — a _preprocess
    # failure is frame-class on EVERY device: a 2-D frame on a cuda engine
    # degrades per-frame (one error + one report) and never triggers the CPU
    # fallback. Regression guard: passes pre-change by design; fails if
    # _preprocess ever moves into the inference try block.
    stub = _RecordingLogger()
    bus = EventBus(stub)
    received = []
    bus.subscribe("SceneDetectedEvent", lambda data: received.append(data))
    ai = AIEngine(
        bus, config={"ai_model": "clip", "scene_labels": ["Forest"]}, logger=stub
    )
    reports = []
    monkeypatch.setattr(
        ai.crash_reporter, "report_exception", lambda e: reports.append(e)
    )
    loads = []

    def _loader(device=None):
        loads.append(device)
        ai._load_device = device or "cuda"
        return _FakeModel(np.asarray([[20.0]])), _FakeProcessor(), "cuda"

    monkeypatch.setattr(ai, "_load_clip_model", _loader)
    gray = np.zeros((4, 4), dtype=np.uint8)  # 2-D -> _preprocess raises
    assert ai.predict_scene(gray) is None
    assert loads == [None]  # NO reload — the fallback was never triggered
    assert len(stub.errors) == 1 and len(reports) == 1  # today's one-shot
    img = np.zeros((4, 4, 4), dtype=np.uint8)
    ai.on_frame_captured(Frame(image=img, width=4, height=4, timestamp=time.time()))
    assert len(received) == 1  # a good frame still publishes — not consumed
    assert ai._device == "cuda"  # the device was never switched


def test_real_loader_records_device_before_failure_prone_load(monkeypatch):
    # F-01 pin (whole-branch review): the D-014 trigger — _load_device must be
    # recorded BEFORE the failure-prone load. Moving the recording below
    # from_pretrained/.to() would silently disable the fallback (a real cuda
    # load failure would leave _load_device None -> no retry) with every
    # fake-bundle test still green; this drives the REAL loader with fake
    # torch/transformers (the :314 device-selection pattern) and makes that
    # refactor red.
    class _BrokenCLIPModel:
        @staticmethod
        def from_pretrained(model_id):
            class _M:
                def to(self, device):
                    raise RuntimeError("simulated .to(device) failure")

                def eval(self):
                    return self

            return _M()

    class _CLIPProcessor:
        @staticmethod
        def from_pretrained(model_id):
            return object()

    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: True)),
    )
    monkeypatch.setitem(
        sys.modules,
        "transformers",
        SimpleNamespace(CLIPModel=_BrokenCLIPModel, CLIPProcessor=_CLIPProcessor),
    )
    ai = AIEngine(None, config={"ai_model": "clip", "scene_labels": ["a"]})
    with pytest.raises(RuntimeError):
        ai._load_clip_model()
    assert ai._load_device == "cuda"  # recorded before the failing .to(device)


# --- #79 warm-rejection sink labels (D-010) --------------------------------

_SINKS = ["a flat illustration or user interface"]


def test_sink_prompts_appended_verbatim_after_scene_prompts(monkeypatch):
    # FR1/FR2: sinks join the prompt set AFTER the templated scene prompts,
    # verbatim (never through PROMPT_TEMPLATE). Pinned via the
    # _FakeProcessor.last["text"] seam — what the model actually receives.
    labels = ["Forest", "Ocean"]
    ai = AIEngine(
        None, config={"ai_model": "clip", "scene_labels": labels, "sink_labels": _SINKS}
    )
    proc, _ = _fake_bundle(monkeypatch, ai, [[0.0] * 3])
    ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8))
    assert proc.last["text"] == [
        PROMPT_TEMPLATE.format("Forest"),
        PROMPT_TEMPLATE.format("Ocean"),
        _SINKS[0],
    ]


def test_sink_dilutes_published_scores_without_renormalization(monkeypatch):
    # FR2/QA79-03: sinks compete in the softmax but are dropped from the
    # published vector — dilution, not renormalization (a renormalizing
    # implementation would return Ocean 1.0 and sum == 1).
    # QA79-10 pin: the logits fixture MUST have length len(prompts) (6) —
    # a copied 5-length fixture on a 6-prompt engine would publish the
    # no-sink vector and pass vacuously.
    labels = ["Fire", "Forest", "Ocean", "Rain", "Snow"]
    logits = [0.0, 0.0, 9.0, 0.0, 0.0, 0.0]  # Ocean dominant; sink present, zero
    ai = AIEngine(
        None, config={"ai_model": "clip", "scene_labels": labels, "sink_labels": _SINKS}
    )
    proc, _ = _fake_bundle(monkeypatch, ai, [logits])
    scores = ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8))
    assert len(proc.last["text"]) == len(logits) == len(labels) + 1  # QA79-10
    assert set(scores) == set(labels)  # FR4: no sink key published
    # Softmax over ALL 6 prompts, then positional strip: the published value
    # is the diluted one, not the renormalized 1.0.
    expected = math.exp(9.0) / (math.exp(9.0) + 5.0)
    assert scores["Ocean"] == pytest.approx(expected)
    assert sum(scores.values()) < 1.0  # QA79-03: diluted, not renormalized


def test_empty_sink_list_keeps_sum_to_one(monkeypatch):
    # QA79-03/NFR3 pin: sink_labels [] reproduces pre-#79 exactly — the
    # published vector is a distribution again. (test_publishes_scores_vector
    # at :157 constructs without sinks and stays green as-is.)
    labels = ["Fire", "Forest", "Ocean", "Rain", "Snow"]
    ai = AIEngine(
        None, config={"ai_model": "clip", "scene_labels": labels, "sink_labels": []}
    )
    _fake_bundle(monkeypatch, ai, [[0.0, 0.0, 9.0, 0.0, 0.0]])
    scores = ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8))
    assert abs(sum(scores.values()) - 1.0) < 1e-6


@pytest.mark.parametrize("sink_config", [{"sink_labels": None}, {}])
def test_missing_sink_labels_key_is_empty_list(sink_config):
    # Pre-#79 shape: direct constructors without the key must keep working
    # (the `or []` defense lives here, not in bootstrap — Dev review F-4).
    ai = AIEngine(
        None,
        config={"ai_model": "clip", "scene_labels": ["Forest"], **sink_config},
    )
    assert ai.sink_labels == []
    assert ai._prompts == [PROMPT_TEMPLATE.format("Forest")]


def test_sink_labels_alone_return_none_without_torch():
    # FR3: sinks are not a vocabulary — the scene_labels guard short-circuits
    # before any torch import (mirrors test_empty_labels_short_circuit).
    ai = AIEngine(
        None, config={"ai_model": "clip", "scene_labels": [], "sink_labels": _SINKS}
    )
    assert ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8)) is None
    assert "torch" not in sys.modules


def test_sink_identical_to_scene_prompt_still_publishes_scene(monkeypatch):
    # Spec edge case: a sink string equal to a scene prompt — both entries
    # enter the softmax; the scene entry still publishes (the strip is
    # positional on sink indices, not by name matching).
    sink = [PROMPT_TEMPLATE.format("Forest")]  # same string as the scene prompt
    ai = AIEngine(
        None,
        config={"ai_model": "clip", "scene_labels": ["Forest"], "sink_labels": sink},
    )
    _fake_bundle(monkeypatch, ai, [[0.0, 20.0]])  # scene slot 0, sink slot 1 wins
    scores = ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8))
    assert list(scores) == ["Forest"]
    assert scores["Forest"] == pytest.approx(1.0 / (math.exp(20.0) + 1.0))
