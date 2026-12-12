# SS-009 Real AI Engine (CLIP Scene Recognition) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the placeholder `AIEngine` (random scenes) with real CLIP zero-shot scene recognition: captured frames classify against the `decision.scene_mappings` vocabulary and flow through the existing stabilizer → decision → scent pipeline.

**Architecture:** Lazy-load `openai/clip-vit-base-patch32` on first prediction (boot stays <1 s; one latched load attempt per run, degrading to `(None, 0.0)` on failure). Vocabulary derives from config passed by bootstrap at construction. numpy/cv2 preprocessing keeps torch/transformers out of module level (CI subset unchanged); tests inject a fake model bundle by monkeypatching `_load_clip_model`.

**Tech Stack:** Python 3.12; torch==2.13.0 + transformers==5.14.1 (lazy imports, local/smoke only); numpy==2.2.6 + opencv-python==5.0.0.93 (CI subset); pytest==9.2.0.

**Spec:** `docs/superpowers/specs/2026-12-12-ai-clip-scene-recognition-design.md`

**Branch:** `feat/ai-clip-scene-recognition` (already created; spec committed as 9fd8860).

## Global Constraints

- Model id exactly `openai/clip-vit-base-patch32` (D1); device = `cuda` if `torch.cuda.is_available()` else `cpu`.
- Prompt template is a single module constant `PROMPT_TEMPLATE = "a video game scene: {}"` (D2); its wording changes only via the Task 6 calibration loop.
- Label vocabulary == `sorted(decision.scene_mappings keys)`, passed by bootstrap as `config={"ai_model": ..., "scene_labels": [...]}` (D2/D6).
- Supported `ai_model` values: `"clip"` only; any other value raises `ValueError` at construction (D4/D6).
- No module-level `torch`/`transformers`/PIL imports anywhere in `app/` or `tests/` — CI installs only pytest, numpy, opencv-python, mss, colorama, PyYAML (FR7; `.github/workflows/ci.yml:33-42`). Module-level `numpy` is fine; `cv2`/`torch`/`transformers`/PIL only inside functions (boot-time + CI discipline).
- No random-scene fallback (anti-goal). Load failure: one actionable error log, then `(None, 0.0)` per frame — latched, no per-frame retry (D4).
- Confidence = softmax over HF `logits_per_image` (already scaled by the model's `logit_scale` ≈100) (D5). Never weaken the stabilizer 0.80 gate or any SS-008 default.
- Inference budget <200 ms/frame on CPU, measured not assumed (D7); boot <1 s (lazy load).
- Explicitly unchanged per spec: `config/loader.py`, `config.yaml`, stabilizer, decision engine, CI workflow. (`app/main.py` gets a one-line except-tuple widening in Task 4 — the only deliberate extension beyond the spec's file list, flagged there with its reason.)
- Every commit message ends with: `Co-Authored-By: Claude Code <noreply@anthropic.com>`
- All commands use the venv interpreter explicitly: `.venv/Scripts/python` (Windows). Test command: `.venv/Scripts/python -m pytest -q` from the repo root.

## Review Focus

Input classes/failure modes the spec implies but happy-path tests don't reach; each is pinned by the named test in the owning task:

1. Non-4-channel frames (test fakes, future capture paths) must pass through preprocessing untouched (D3) → T2 `test_3channel_frame_passes_through`.
2. Tiny or odd-size frames (the 4×4 zero frame existing tests use) must not crash preprocessing and must never be upscaled (D3) → T2 `test_downscale_only_above_512` + T3 `test_frame_reaches_model_and_publishes` (4×4 frame).
3. Weight-download failure / no network must degrade once and stay quiet afterwards — no error spam at 10 fps (D4) → T3 `test_load_failure_latches_and_skips_publish` (loader called exactly once, error logged exactly once across two frames, zero publishes).
4. A bad `ai_model` value must fail at boot with one clear message, not mid-pipeline or as a bare traceback (D4) → T2 `test_unsupported_ai_model_rejected` + T4's `main.py` except-tuple step.
5. Empty `scene_labels` (config=None callers, empty mappings) must short-circuit without ever importing torch — CI and boot safety (D4/D10) → T3 `test_empty_labels_short_circuit` (asserts `"torch" not in sys.modules`).

---

### Task 1: Environment — Install Pinned Requirements (D10 step 1)

**Files:**
- None (environment only; `.venv` is gitignored)

**Interfaces:**
- Consumes: `requirements.txt` pins.
- Produces: working `.venv` (torch, transformers, pillow, numpy, cv2, mss, PyYAML all importable); the baseline test count recorded in Step 3 (Task 7 updates the release-checklist number).

- [ ] **Step 1: Install requirements**

Run: `.venv/Scripts/python -m pip install -r requirements.txt`
Expected: all pins install. If the torch download is prohibitively slow, install CPU wheels first (`.venv/Scripts/python -m pip install torch==2.13.0 --index-url https://download.pytorch.org/whl/cpu`) then re-run the full install.

- [ ] **Step 2: Verify heavy imports**

Run: `.venv/Scripts/python -c "import torch, transformers, cv2, numpy, mss, yaml; print(torch.__version__, transformers.__version__)"`
Expected: `2.13.0 5.14.1`, no ImportError.

- [ ] **Step 3: Baseline suite**

Run: `.venv/Scripts/python -m pytest -q`
Expected: all existing tests pass (release checklist records 117 — record the actual count for Task 7).

- [ ] **Step 4: No commit** — no files change in this task.

---

### Task 2: Engine Core — Constructor, Vocabulary, Preprocessing (FR2, FR5; D2/D3/D4-validation)

**Files:**
- Modify: `app/ai/ai_engine.py`
- Modify: `tests/unit/test_decision_integration.py` (replace the placeholder pin — D8)
- Create: `tests/unit/ai/__init__.py` (empty; mirrors `tests/unit/decision/__init__.py`)
- Test: `tests/unit/ai/test_ai_engine.py`

**Interfaces:**
- Consumes: `config.loader.ConfigLoader` (test-side only), pytest.
- Produces (Tasks 3–6 rely on these exact names):
  - Module constants: `CLIP_MODEL_ID = "openai/clip-vit-base-patch32"`, `PROMPT_TEMPLATE = "a video game scene: {}"`, `SUPPORTED_AI_MODELS = ("clip",)`, `_MAX_SIDE = 512`.
  - `AIEngine(event_bus, config=None, logger=None)` — `config` is a dict with `"ai_model"` (str) and `"scene_labels"` (list[str]); unsupported `ai_model` raises `ValueError` naming the value; attributes `.scene_labels` (list, as given) and `._prompts` (list, `PROMPT_TEMPLATE.format(label)` per label, same order).
  - `AIEngine._preprocess(self, frame_data) -> np.ndarray` — RGB `(H, W, 3)`; 4-channel input → BGRA reorder + alpha drop; 3-channel → passthrough; downscale with cv2 (INTER_AREA) only when longest side > `_MAX_SIDE`; raises `ValueError` for non-3D arrays or channel counts other than 3/4.
  - `predict_scene(frame_data=None)` keeps its placeholder body unchanged in this task. (The empty-labels guard lands in Task 3 together with the pipeline-test replacement, so the suite stays green at every commit.)

Steps:

- [ ] **Step 1: Write the failing tests**

In `tests/unit/ai/test_ai_engine.py`:

```python
"""SS-009 engine core: constructor contract, vocabulary derivation, preprocessing."""

import numpy as np
import pytest

from app.ai.ai_engine import PROMPT_TEMPLATE, AIEngine


def test_unsupported_ai_model_rejected():
    with pytest.raises(ValueError, match="ai_model"):
        AIEngine(None, config={"ai_model": "onnx", "scene_labels": ["Forest"]})


def test_clip_config_accepted():
    ai = AIEngine(None, config={"ai_model": "clip", "scene_labels": ["Forest", "Ocean"]})
    assert ai.scene_labels == ["Forest", "Ocean"]
    assert ai._prompts == [PROMPT_TEMPLATE.format("Forest"), PROMPT_TEMPLATE.format("Ocean")]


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
        ai._preprocess(np.zeros((4, 4), dtype=np.uint8))       # 2D
    with pytest.raises(ValueError):
        ai._preprocess(np.zeros((4, 4, 1), dtype=np.uint8))    # 1 channel
```

In `tests/unit/test_decision_integration.py`, replace `test_placeholder_ai_labels_are_all_mapped` (lines 30-38) with:

```python
def test_ai_vocabulary_matches_scene_mappings():
    # Replaces test_placeholder_ai_labels_are_all_mapped (SS-009 D8): the random-
    # vocabulary pin is dead with the placeholder; labels are now config-derived.
    # Contract preserved: every AI label is mappable, so scent triggers stay reachable.
    # FR2: adding a mapping makes the label recognizable with no code change.
    mappings = dict(ConfigLoader().load()["decision"]["scene_mappings"])
    mappings["Desert"] = {"scent": "DryAir", "intensity": 0.3, "duration": 2.0}
    ai = AIEngine(event_bus=None, config={"ai_model": "clip", "scene_labels": sorted(mappings)})
    assert ai.scene_labels == sorted(mappings)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/ai/test_ai_engine.py tests/unit/test_decision_integration.py -v`
Expected: FAIL — `AIEngine.__init__` takes no `config` kwarg; `_preprocess` does not exist.

- [ ] **Step 3: Implement constants, constructor, `_preprocess`**

In `app/ai/ai_engine.py`: add the four constants; extend `__init__` to `(self, event_bus, config=None, logger=None)` — `config = config or {}`, reject `ai_model not in SUPPORTED_AI_MODELS` with `ValueError(f"ai_model: unsupported value {model!r} (supported: {', '.join(SUPPORTED_AI_MODELS)})")`, store `scene_labels`/`_prompts`, keep the existing init log; add `_preprocess` (numpy channel indexing for BGRA→RGB, function-level `import cv2` for the resize only — cv2 stays out of module level for boot time). Leave `on_frame_captured` and the random `predict_scene` body otherwise untouched.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest tests/unit/ai tests/unit/test_decision_integration.py -v`
Expected: PASS.

- [ ] **Step 5: Full suite stays green**

Run: `.venv/Scripts/python -m pytest -q`
Expected: PASS — the only affected old test is the replaced decision-integration pin; `test_pipeline_integration.py` still passes because `predict_scene` keeps its placeholder body (the empty-labels guard is Task 3's, landing with that test's replacement).

- [ ] **Step 6: Commit**

```bash
git add app/ai/ai_engine.py tests/unit/ai/ tests/unit/test_decision_integration.py
git commit -m "feat(ai): config-driven vocabulary + frame preprocessing (SS-009 T2)

Replaces test_placeholder_ai_labels_are_all_mapped (D8): vocabulary is now
derived from decision.scene_mappings at construction instead of a random
fixed list. Reason: placeholder pin is dead once labels come from config.

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: Inference — Lazy Load, Latched Degradation, Scaled Softmax, Publish Path (FR1, FR3, FR4; D1/D4/D5/D7/D8)

**Files:**
- Modify: `app/ai/ai_engine.py`
- Test: `tests/unit/ai/test_ai_engine.py`, `tests/unit/test_pipeline_integration.py` (replace `test_ai_publishes_scene_detected_on_real_bus`, lines 96-107)

**Interfaces:**
- Consumes: Task 2 constants/constructor/`_preprocess`.
- Produces (Tasks 4–6 rely on these exact names):
  - `AIEngine._load_clip_model(self) -> tuple[model, processor, device]` — the ONLY monkeypatch seam; real body lazy-imports torch/transformers, `CLIPProcessor.from_pretrained(CLIP_MODEL_ID)`, `CLIPModel.from_pretrained(CLIP_MODEL_ID).to(device).eval()`, logs the one-time-download message BEFORE loading (D4).
  - `AIEngine._ensure_model(self) -> bool` — latched at most once per run (`_load_attempted`); on exception sets `_load_failed`, logs ONE actionable error (name + hint + restart), reports to crash_reporter, returns False forever after.
  - `AIEngine._classify(self, image_rgb) -> tuple[str, float]` — `processor(images=image_rgb, text=self._prompts, return_tensors="pt", padding=True)` → move each input with `.to(self._device)` → `self._model(**inputs).logits_per_image[0]` → if the result has `.cpu` (real torch tensor; the fake returns numpy directly — no torch import at this call site) detach/cpu/numpy → `_softmax` → argmax → `(self.scene_labels[best], float(probs[best]))`. Comment at the softmax: HF applies `logit_scale` (~100) inside `logits_per_image` — that is D5.
  - Module helper `_softmax(logits: np.ndarray) -> np.ndarray` — `e = np.exp(x - x.max()); return e / e.sum()`.
  - `predict_scene(frame_data=None) -> tuple[str | None, float]` — order: (1) empty `scene_labels` → `(None, 0.0)` silently (init log already warns when labels are empty); (2) `frame_data is None` → error log + `(None, 0.0)`; (3) `not self._ensure_model()` → `(None, 0.0)`; (4) `image = self._preprocess(frame_data)` then `with self.logger.timeit("ai_inference"): scene, confidence = self._classify(image)`; (5) unexpected exceptions → error log + `crash_reporter.report_exception` + `(None, 0.0)` (house pattern). The random body is deleted.
  - `on_frame_captured(frame)` — passes `frame.image` (fixes fact #1); its two log calls switch from module `ai_logger` to `self.logger`; the per-frame `scene is None` log drops from `error` to `debug` with a one-line comment (D4 anti-spam: the source already logged once). Publish payload and return value unchanged.
  - Fake-bundle test pattern (Task 5 reuses the shape): `_FakeProcessor.__call__(**kw)` records `self.last = kw`, returns `{}`; `_FakeModel.__call__(**kw)` returns `SimpleNamespace(logits_per_image=np.array(...))`. Engine's input `.to(device)` loop is a no-op over the empty dict; FR3 asserts on the processor's recorded `images`.

Steps:

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/ai/test_ai_engine.py`. File header imports: `contextlib`, `logging`, `sys`, `time`, `types.SimpleNamespace`, `numpy as np`, `pytest`, `app.ai.ai_engine` (`PROMPT_TEMPLATE`, `AIEngine`), `app.capture.frame.Frame`, `app.events.event_bus.EventBus`, `config.loader.ConfigLoader`. Define the house `_StubLogger` (the no-op debug/info/warning/error pattern from `test_decision_integration.py`, plus `level = logging.INFO` and a recording `timeit(self, name)` that appends `name` and returns `contextlib.nullcontext()`), the `_FakeProcessor`/`_FakeModel` pair from the Interfaces block, and:

```python
def _fake_bundle(monkeypatch, ai, logits):
    proc = _FakeProcessor()
    model = _FakeModel(np.asarray(logits, dtype=float).reshape(1, -1))
    monkeypatch.setattr(ai, "_load_clip_model", lambda: (model, proc, "cpu"))
    return proc, model


def test_frame_reaches_model_and_publishes(monkeypatch):
    # FR1 + FR3 + Review Focus 2: 4x4 BGRA frame, distinct channel values.
    bus = EventBus(_StubLogger())
    received = []
    bus.subscribe("SceneDetectedEvent", lambda data: received.append(data))
    labels = sorted(ConfigLoader().load()["decision"]["scene_mappings"])  # 5 labels
    ai = AIEngine(bus, config={"ai_model": "clip", "scene_labels": labels})
    img = np.zeros((4, 4, 4), dtype=np.uint8)
    img[:, :, 0], img[:, :, 1], img[:, :, 2], img[:, :, 3] = 11, 22, 33, 44
    proc, _ = _fake_bundle(monkeypatch, ai, [[0.0, 0.0, 9.0, 0.0, 0.0]])
    ai.on_frame_captured(Frame(image=img, width=4, height=4, timestamp=time.time()))
    assert len(received) == 1
    assert received[0]["scene"] == labels[2]
    assert 0.0 < received[0]["confidence"] <= 1.0
    np.testing.assert_array_equal(proc.last["images"], img[:, :, [2, 1, 0]])
    assert [PROMPT_TEMPLATE.format(l) for l in labels] == proc.last["text"]


def test_uniform_logits_give_uniform_confidence(monkeypatch):
    # D5 sanity: 5 equal logits -> ~1/5 each; pins softmax-over-labels math.
    ai = AIEngine(None, config={"ai_model": "clip", "scene_labels": list("abcde")})
    _fake_bundle(monkeypatch, ai, [[0.0] * 5])
    scene, conf = ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8))
    assert scene in set("abcde") and abs(conf - 0.2) < 0.01


def test_scaled_logits_peak_above_gate(monkeypatch):
    # D5: a clear winner on SCALED logits clears the 0.80 stabilizer gate.
    ai = AIEngine(None, config={"ai_model": "clip", "scene_labels": list("abcde")})
    _fake_bundle(monkeypatch, ai, [[0.0, 0.0, 0.0, 0.0, 20.0]])
    scene, conf = ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8))
    assert scene == "e" and conf > 0.99


def test_load_failure_latches_and_skips_publish(monkeypatch):
    # FR4 + Review Focus 3: loader raises; two frames -> zero publishes,
    # loader called exactly once, exactly one error log.
    errors = []

    class _CountingLogger:
        level = logging.INFO

        def debug(self, message, *a, **k): pass
        def info(self, message, *a, **k): pass
        def warning(self, message, *a, **k): pass
        def error(self, message, *a, **k): errors.append(message)

    stub = _CountingLogger()
    bus = EventBus(stub)
    received = []
    bus.subscribe("SceneDetectedEvent", lambda data: received.append(data))
    ai = AIEngine(bus, config={"ai_model": "clip", "scene_labels": ["Forest"]},
                  logger=stub)
    monkeypatch.setattr(ai.crash_reporter, "report_exception", lambda e: None)
    calls = []

    def _fail():
        calls.append(1)
        raise RuntimeError("no network")

    monkeypatch.setattr(ai, "_load_clip_model", _fail)
    img = np.zeros((4, 4, 4), dtype=np.uint8)
    assert ai.predict_scene(img) == (None, 0.0)
    ai.on_frame_captured(Frame(image=img, width=4, height=4, timestamp=time.time()))
    assert received == []      # nothing published
    assert len(calls) == 1     # latched: one load attempt for the whole run
    assert len(errors) == 1    # one actionable error, no per-frame spam


def test_timeit_wraps_inference(monkeypatch):
    # D7: inference runs inside logger.timeit("ai_inference").
    ...  # _StubLogger (recording timeit) as engine logger + fake bundle;
    ...  # assert "ai_inference" in the stub's recorded names after one prediction


def test_predict_without_frame_returns_none():
    # Frame check precedes model load (Interfaces order) — no bundle needed.
    ...  # ai with labels; ai.predict_scene(None) == (None, 0.0); one error logged


def test_empty_labels_short_circuit():
    # Review Focus 5: config=None -> no labels -> (None, 0.0) and torch NEVER imports.
    ai = AIEngine(None)
    assert ai.predict_scene(np.zeros((4, 4, 4), dtype=np.uint8)) == (None, 0.0)
    assert "torch" not in sys.modules
```

(The `...` lines are the assertion intent above — write each as a full test using the established `_StubLogger`/`_fake_bundle` patterns; every name and value is pinned in this block and the Interfaces section.)

Replace `test_ai_publishes_scene_detected_on_real_bus` in `tests/unit/test_pipeline_integration.py`:

```python
def test_ai_publishes_scene_detected_on_real_bus(monkeypatch):
    # Replaces the placeholder-random pin (SS-009 D8): the engine now classifies
    # real frames, so the test injects a fake model bundle instead — CI never
    # touches torch or weights. Same contract: published scene in vocabulary,
    # confidence a float.
    from types import SimpleNamespace

    bus = EventBus(_StubLogger())
    received = []
    bus.subscribe("SceneDetectedEvent", lambda data: received.append(data))
    labels = ["Fire", "Forest", "Ocean", "Rain", "Snow"]
    ai = AIEngine(bus, config={"ai_model": "clip", "scene_labels": labels})
    monkeypatch.setattr(
        ai, "_load_clip_model",
        lambda: (
            lambda **kw: SimpleNamespace(logits_per_image=np.array([[0.0, 7.0, 0.0, 0.0, 0.0]])),
            lambda **kw: {},
            "cpu",
        ),
    )
    frame = Frame(
        image=np.zeros((4, 4, 4), dtype=np.uint8), width=4, height=4, timestamp=time.time()
    )
    ai.on_frame_captured(frame)
    assert len(received) == 1
    assert received[0]["scene"] == "Forest"
    assert isinstance(received[0]["confidence"], float)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/ai tests/unit/test_pipeline_integration.py -v`
Expected: FAIL — `_load_clip_model`/`_classify` do not exist; random body still publishes arbitrary labels.

- [ ] **Step 3: Implement the inference path**

Per the Interfaces block: delete the random body; add `_softmax` (module level, numpy only); add `_load_clip_model`, `_ensure_model` (latch flags as instance attrs set in `__init__`: `_load_attempted = False`, `_load_failed = False`, `_model/_processor/_device = None`); add `_classify` (the `.cpu` hasattr guard carries a one-line seam comment); rewrite `predict_scene` in the pinned order with the empty-labels guard; fix `on_frame_captured` (pass `frame.image`, `self.logger`, debug-level None log).

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest tests/unit/ai tests/unit/test_pipeline_integration.py -v`
Expected: PASS.

- [ ] **Step 5: Full suite green**

Run: `.venv/Scripts/python -m pytest -q`
Expected: PASS (boot tests silence `on_frame_captured` before start — no model load anywhere in CI/local runs).

- [ ] **Step 6: Commit**

```bash
git add app/ai/ai_engine.py tests/unit/ai/test_ai_engine.py tests/unit/test_pipeline_integration.py
git commit -m "feat(ai): lazy CLIP inference with latched degradation (SS-009 T3)

Replaces test_ai_publishes_scene_detected_on_real_bus (D8): injects a fake
model bundle instead of pinning random-label behavior. Reason: inference is
real now; CI must stay torch-free. Scaled-softmax confidence per D5;
load-once latch + (None, 0.0) degradation per D4.

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: Bootstrap + Entry-Point Wiring (D6; D4 rejection UX)

**Files:**
- Modify: `app/bootstrap.py` (`initialize_ai`, lines 172-176)
- Modify: `app/main.py` (except tuple — one line; flagged extension beyond the spec's file list: D4 demands "one clear error", and `main.py` currently catches only `ConfigError`, so a bad `ai_model` would surface as a raw traceback)
- Test: `tests/unit/test_bootstrap_boot.py`

**Interfaces:**
- Consumes: Task 2 constructor contract; the `boot` fixture in `test_bootstrap_boot.py` (already silences `AIEngine.on_frame_captured` — no model load in boot tests).
- Produces: `Bootstrap.initialize_ai()` builds `AIEngine(self.event_bus, config={"ai_model": self.config.get("ai_model"), "scene_labels": sorted(self.config["decision"]["scene_mappings"].keys())}, logger=self.logger)` (`self.config` is the loaded dict — same pattern as `initialize_stabilizer`, line 183). `main()` prints one clear message and exits 1 for `ConfigError` OR `ValueError` from `start()`.

Steps:

- [ ] **Step 1: Write the failing test**

In `tests/unit/test_bootstrap_boot.py`:

```python
def test_ai_receives_config_vocabulary(boot):
    # D6: bootstrap derives the label vocabulary from decision.scene_mappings.
    from config.loader import ConfigLoader

    expected = sorted(ConfigLoader().load()["decision"]["scene_mappings"].keys())
    assert boot.ai.scene_labels == expected
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python -m pytest tests/unit/test_bootstrap_boot.py::test_ai_receives_config_vocabulary -v`
Expected: FAIL — `AIEngine` has no `scene_labels` attribute (config not passed).

- [ ] **Step 3: Implement the wiring**

Rewrite `initialize_ai` per the Interfaces block; change `main.py`'s `except ConfigError as e:` to `except (ConfigError, ValueError) as e:` (message text unchanged — "Configuration error: ai_model: unsupported value 'onnx' ..." reads correctly).

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest tests/unit/test_bootstrap_boot.py -v` then `.venv/Scripts/python -m pytest -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/bootstrap.py app/main.py tests/unit/test_bootstrap_boot.py
git commit -m "feat(boot): wire AI config from scene_mappings + clear exit on bad ai_model (SS-009 T4)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 5: Smoke Script (D9)

**Files:**
- Create: `scripts/ai_smoke.py` (new `scripts/` dir)

**Interfaces:**
- Consumes: `AIEngine` (Task 3, `event_bus=None` is fine — `predict_scene` never touches the bus), `ConfigLoader`, `app.capture.ScreenCapture` (display mode; `ScreenCapture(logger=None).capture_once()` → `Frame`).
- Produces (Task 6's calibration tool): `python scripts/ai_smoke.py [--frames N] [--interval SEC] [--image PATH ...]` printing per-frame `scene / conf / ms / gate` lines and a summary (per-scene counts, mean confidence, % ≥ stabilizer gate, mean/max ms vs the 200 ms budget).

Steps:

- [ ] **Step 1: Write the script**

Behavior (not body): `sys.path.insert(0, str(Path(__file__).resolve().parent.parent))` first so `app`/`config` import when run as `python scripts/ai_smoke.py`; argparse with `--frames` (default 10), `--interval` (default 1.0), `--image` (`action="append"`); engine built from `ConfigLoader().load()` exactly as Task 4's bootstrap does; gate from `cfg["stabilizer"]["confidence_threshold"]`. Display mode: capture one frame per iteration, `time.sleep(args.interval)` between. Image mode: `cv2.imread` returns **BGR** — flip to RGB (`img[:, :, ::-1]`) before handing to the engine; each `--image` classified once. Per frame: `t0 = time.perf_counter()` around `engine.predict_scene(image)`; print `frame 01  scene=Forest  conf=0.812  142.3 ms  PASS (>=0.80)` or `below gate`. Summary block per Interfaces. No module-level torch/transformers imports (house rule); no event bus.

- [ ] **Step 2: Verify mechanics (first real inference — downloads weights once, ~300 MB, D4)**

Run: `.venv/Scripts/python scripts/ai_smoke.py --frames 3`
Expected: 3 rows with scene/conf/ms, no crash; the engine logs the one-time download message on the first frame. **D3 checkpoint:** if transformers 5.14.1's processor rejects the numpy `images=` array, switch `_classify`'s processor call to a lazy-region `from PIL import Image; Image.fromarray(image_rgb)` and re-run (pillow is pinned; import stays function-level). If the weight download fails or is prohibitively slow → invoke the D9 fallback: ship script + instructions, mark calibration (Task 6) a follow-up, note it for the PR body, and skip to Task 7.

- [ ] **Step 3: Verify image mode**

Run: `.venv/Scripts/python scripts/ai_smoke.py --image <any-local-image.jpg>`
Expected: one classified row; BGR→RGB flip visible in sane confidences (a photo of a forest-ish image should not score "Snow" top at high confidence — sanity only, calibration is Task 6).

- [ ] **Step 4: Lint/compile check**

Run: `.venv/Scripts/python -m ruff check scripts && .venv/Scripts/python -m compileall -q scripts`
Expected: clean.

- [ ] **Step 5: Commit**

```bash
git add scripts/ai_smoke.py
git commit -m "feat(scripts): CLIP smoke/calibration script (SS-009 T5)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 6: Calibration Loop (D9/FR8; SC1/2/5) — requires the user present

**Files:**
- Modify: `app/ai/ai_engine.py` (`PROMPT_TEMPLATE` wording only)

**Interfaces:**
- Consumes: Task 5 script; user-provided scene content.
- Produces: final `PROMPT_TEMPLATE` + recorded numbers (per-scene mean conf, mean/max ms) that Tasks 7-8 write into docs and the PR body.

Steps:

- [ ] **Step 1: Gather content (ask the user)**

Request 5 images — forest / ocean / rain / snow / fire (photos or game screenshots, one per label) — or have the user display content fullscreen while the script captures it. If no content is available → D9 fallback: mark SC1/2/5 deferred in the PR body and TASKS.md notes, skip Steps 2-5.

- [ ] **Step 2: Per-scene run**

Run: `.venv/Scripts/python scripts/ai_smoke.py --image <forest> --image <ocean> --image <rain> --image <snow> --image <fire>`
Expected: one row per image; record label, confidence, ms per scene.

- [ ] **Step 3: Iterate the prompt template until the gate clears**

While any clear scene's confidence < 0.80 (D5): adjust `PROMPT_TEMPLATE` (single constant — e.g. add environment qualifiers), re-run Step 2 for the affected scenes. Cap: ~5 iterations; keep the best wording. Record each iteration's numbers.

- [ ] **Step 4: End-to-end manual check (SC1/SC2)**

With a clear scene displayed (or an image fullscreen): run `.venv/Scripts/python -m app.main` in the background, let it run ~15 s, then stop ONLY that process (it was started here). Check `logs/scenesense/app.log` for: AI prediction with the right scene → `StableSceneDetected` (stabilizer logs via `_log_stable_scene`) → decision-engine scent output (ScentTriggered payload itself is covered by SS-007 integration tests; the device is absent so a degraded boot banner is expected). SC2: briefly show ambiguous content (a menu/blur) and confirm low/no stable events. If the app cannot run end-to-end on this machine, record SC1/SC2 as manually deferred (D9 fallback wording).

- [ ] **Step 5: Commit the tuned template (if changed)**

```bash
git add app/ai/ai_engine.py
git commit -m "tune(ai): calibrate CLIP prompt template on real frames (SS-009 T6)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

Run `.venv/Scripts/python -m pytest -q` first — the wording change must not break any test (prompts tests reference `PROMPT_TEMPLATE`, never literal wording).

---

### Task 7: Docs Hygiene (FR9/D11)

**Files:**
- Modify: `docs/development/TASKS.md`
- Modify: `docs/implementation/AI_ENGINE.md`

**Interfaces:**
- Consumes: Task 1 baseline count + Task 6 recorded numbers.
- Produces: none downstream (Task 8 quotes these in the PR body).

Steps:

- [ ] **Step 1: TASKS.md status block (~lines 80-92)**

"Overall Progress: Phase 1 implementation (SS-008 complete)" → "(SS-009 complete)". AI field "Research Complete" → "Real CLIP recognition shipped (SS-009)".

- [ ] **Step 2: Milestones table (line ~108)**

"| AI Scene Recognition | 🔴 — placeholder random scenes; real model deferred |" → "| AI Scene Recognition | 🟢 — real CLIP zero-shot (SS-009, 2026-12-12) |".

- [ ] **Step 3: §5 AI Engine status (line ~226)**

"🔴 — placeholder random scenes wired (ai_engine.py); real CLIP deferred" → "🟢 — real CLIP zero-shot shipped (SS-009): lazy ViT-B/32 load, config-derived vocabulary, latched degradation, smoke-calibrated prompts".

- [ ] **Step 4: Release checklist (lines ~548-551)**

"- [ ] AI model loads (placeholder only)" → "- [x] AI model loads (CLIP ViT-B/32, lazy, SS-009)". "- [ ] Scene recognition working" → "- [x] Scene recognition working (SS-009 smoke-calibrated)" ONLY if Task 6 cleared the gate; otherwise leave unchecked and append "(calibration: follow-up)". "- [x] Unit tests passing (117)" → update the count to the final `.venv/Scripts/python -m pytest -q` total.

- [ ] **Step 5: Completed Tasks (after the SS-008 line, ~line 605)**

"🟢 SS-009 Real AI engine (2026-12-12) — CLIP ViT-B/32 zero-shot scene recognition, scene_mappings-derived vocabulary, lazy-load + latched degradation, smoke script + calibration (mean conf <X>, <Y> ms/frame on CPU)".

- [ ] **Step 6: AI_ENGINE.md current-state note**

Insert after the header block's `---` and before "# Table of Contents", mirroring `docs/implementation/CONFIGURATION.md:9`:

```markdown
# Current State (SS-009, 2026-12-12)

What actually ships today:

- **Model:** `openai/clip-vit-base-patch32` via transformers, lazy-loaded on the
  first prediction (boot stays <1 s); one load attempt per run — failures latch,
  log once, and degrade to `(None, 0.0)` (no random fallback).
- **Vocabulary:** `sorted(decision.scene_mappings keys)`, passed by bootstrap at
  construction — adding a mapping makes the label recognizable, no code change.
- **Confidence:** softmax over HF `logits_per_image` (scaled by `logit_scale`
  ≈100); ambiguous frames fall below the stabilizer's 0.80 avg gate by design.
- **Tests:** fake model bundle via monkeypatched `_load_clip_model` — CI never
  imports torch or downloads weights.
- **Smoke/calibration:** `scripts/ai_smoke.py` (display or `--image` mode) —
  <record Task 6 numbers here>.
```

- [ ] **Step 7: Commit**

```bash
git add docs/development/TASKS.md docs/implementation/AI_ENGINE.md
git commit -m "docs: SS-009 task-list hygiene + AI_ENGINE.md current state

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 8: Push + PR (memory rule: user merges; main is protected)

**Files:**
- None (git/gh operations)

**Interfaces:**
- Consumes: Tasks 1-7 outputs (final test count, calibration numbers).
- Produces: open PR closing issue #18 on merge.

Steps:

- [ ] **Step 1: Full local gate**

Run: `.venv/Scripts/python -m pytest -q` (green) and `.venv/Scripts/python -m ruff check app tests` (CLAUDE.md lint; if it flags pre-existing issues outside this branch's changes, fall back to the CI subset `--select E9,F63,F7,F82` and note it).

- [ ] **Step 2: Push**

Run: `git push -u origin feat/ai-clip-scene-recognition`

- [ ] **Step 3: Open the PR**

No template exists in `.github/`. Title: "SS-009 Real AI Engine — CLIP scene recognition". Body: spec path; what/why (last fake piece of the Phase-1 pipeline); per-task summary; final test count; calibration numbers from Task 6 (or the D9-fallback note); "Closes #18"; end with:
`🤖 Generated with [Claude Code](https://claude.com/claude-code)`

- [ ] **Step 4: Watch CI**

After push, confirm the GitHub Actions run goes green (lint + test with the unchanged dependency subset — FR7/SC4). Fix forward on the branch if red.

- [ ] **Step 5: Do NOT merge.** Report the PR link to the user; they merge (issue #18 closes on merge per D11). Leave `report.html` untracked — it is not part of this work.