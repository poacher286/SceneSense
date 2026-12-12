# SceneSense Real AI Engine — CLIP Scene Recognition Design (SS-009)

> **Status:** 🟡 Draft — awaiting review (2026-12-12)
> **Predecessor:** SS-008 Config YAML + latency (merged, PR #17); SS-007 Decision Engine (merged, PR #16).
> **Issue:** #18 `[Phase 1 §5] AI Engine (SS-009)`.

## Project Overview

Replace the placeholder `AIEngine` (random scenes from a fixed list) with real CLIP zero-shot scene recognition: captured frames are classified against the scene vocabulary, and the result flows through the already-wired stabilizer → decision engine → scent pipeline. This is the last fake piece of the Phase-1 software pipeline; it closes the "AI recognizes environments" success criterion on the software side.

## Background (verified facts, 2026-12-12)

| # | Fact | Where |
|---|------|-------|
| 1 | `predict_scene()` ignores the frame, returns a random label from 5 fixed strings; `on_frame_captured` calls `predict_scene()` **without passing the frame** | `app/ai/ai_engine.py:38-63` |
| 2 | `AIEngine` receives no config; bootstrap builds `AIEngine(event_bus, logger)` | `app/bootstrap.py:172-176` |
| 3 | `torch==2.13.0`, `transformers==5.14.1`, `pillow` pinned in requirements but **not installed in the local `.venv`** (7 packages total); CI deliberately skips them | `requirements.txt`, `.venv` pip list, `.github/workflows/ci.yml:36-42` |
| 4 | CI gate comment: app/tests must not import torch/transformers at module level ("keep in sync when adding a module-level dependency") | `.github/workflows/ci.yml:33-36` |
| 5 | Decision engine ignores scenes with no mapping (rule 1b) — classifying unmapped labels is dead work | `app/decision/decision_engine.py:44-46` |
| 6 | Stabilizer gates: full buffer (5) + dominant ≥ `minimum_votes` (3) + **avg** confidence ≥ `confidence_threshold` (0.80) | `app/stabilizer/scene_stabilizer.py:68-108` |
| 7 | `Frame.image` is BGRA from mss (debug save converts `COLOR_BGRA2BGR`) | `app/capture/capture.py:53-69, 87-89` |
| 8 | Pipeline is one daemon thread, capture → AI sequential, self-throttling — slow inference lowers FPS naturally, no threading change needed | `app/bootstrap.py:293-304` |
| 9 | Latency budget: AI inference <200 ms (Phase-1 end-to-end <500 ms) | `docs/research/LATENCY.md:171` |
| 10 | Release checklist requires boot <1 s (2026-12-10 smoke) — eager model load at init would break it | `docs/development/TASKS.md:547` |
| 11 | Two tests pin placeholder behavior: vocabulary ⊆ mapping keys (100 random draws); bus publish asserts scene ∈ the 5 placeholder labels | `tests/unit/test_decision_integration.py:30-38`, `tests/unit/test_pipeline_integration.py:96-107` |
| 12 | Research recommends CLIP ViT-B/32 for Phase 1 (zero-shot, offline, ~300 MB, mature); suggested confidence threshold 85% vs shipped stabilizer default 80% | `docs/research/AI_MODELS.md:493-509, 601-611` |
| 13 | ADR-0003: semantic scene recognition, local-only processing, vocabulary expands without architecture change | `docs/adr/0003-semantic-scene-recognition.md` |

## Scope

**Goals:** real CLIP inference from captured frames; label vocabulary derived from `decision.scene_mappings`; clean degradation when the model can't load; config wiring through bootstrap; unit tests with a fake model (CI needs no weights); a manual smoke script against a real display; docs/task-list hygiene.

**Non-goals:** new config sections or keys; GPU optimization beyond auto-detect; model fine-tuning; scene labels beyond the mappings; UI; ONNX/OpenVINO/DirectML backends; Florence-2/SigLIP; async AI thread; weather/time-of-day recognition (Phase 2+).

**Anti-goals:** random-scene fallback on model failure (random scenes can trigger real scents); module-level torch/transformers imports (breaks CI); weakening the stabilizer/decision gates or the 0.80 default to make predictions "pass"; embedding frame data in events.

## Design Decisions

- **D1 — Model:** `openai/clip-vit-base-patch32` via `transformers` (`CLIPModel` + `CLIPProcessor`). Zero-shot classification: embed the frame, embed one text prompt per label, similarity → softmax → winning label + probability. Device: `cuda` if `torch.cuda.is_available()` else `cpu`. Weights download once from the HuggingFace cache (~few hundred MB), then fully offline — local-first preserved (ADR-0004).
- **D2 — Labels:** the vocabulary **is** `decision.scene_mappings` keys, passed in by bootstrap at construction (no separate label list to drift; add a mapping → it becomes recognizable). Prompt template is a single constant (e.g. `"a video game scene: {label}"`), exact wording tunable during the smoke test — prompt choice materially affects zero-shot accuracy.
- **D3 — Frame path:** `on_frame_captured` passes `Frame.image` into `predict_scene(frame)` (fixing fact #1). Preprocess in numpy/cv2 (both already in the CI subset): BGRA→RGB, optional downscale to ≤512 px longest side (cheap on 4K; the processor resizes to 224 anyway). Hand the array to the processor — verify `transformers` 5.x ndarray support against the installed version; fall back to PIL (`pillow` is pinned) only if required — that import lives inside the lazy-load region too (pillow is not in the CI subset). The BGRA→RGB conversion tolerates non-4-channel arrays (test fakes, future capture paths).
- **D4 — Lazy load + degradation:** torch/transformers imported **inside** the model-load function (fact #4); model loads on first prediction, not at init — boot stays <1 s (fact #10). First-run weight download blocks the pipeline thread until done: log it clearly ("downloading CLIP weights, one-time"); subsequent runs are instant. Load is attempted **at most once per run** — a failure latches, no per-frame retry (at capture_fps 10 that would be error spam plus repeated network blocks stalling capture). A bad `ai_model` value is rejected at construction with one clear error (SS-008 validation only checks non-empty string). On load failure: error-log an actionable message, return `(None, 0.0)` — the existing `scene is None` path in `on_frame_captured` then skips publishing. App keeps running; no random fallback (anti-goal). Recovery path = restart; weights are cached after the first success. *(Latch policy: builder-check call, mine.)*
- **D5 — Confidence:** softmax probability of the winning label (0..1 float), computed over **scaled** similarities — the model's `logit_scale` (~100 for openai ViT-B/32), standard CLIP zero-shot. A raw-cosine softmax over 5 labels peaks ~0.25–0.45 and would never clear the 0.80 avg gate — a dead-on-arrival feature (builder-check finding). Ambiguous frames (blur, unusual angles, HUD-heavy menus) land below the gate and are suppressed — that is the gate doing its job, not a bug. Calibration is verified in the smoke test on real frames; if clear scenes systematically miss 0.80, adjust the **prompt template** (or a temperature constant) — never lower the gate or the shipped default (research suggests 85%; shipped default stays 80%, it is SS-008-tested).
- **D6 — Config wiring:** `AIEngine(event_bus, config=None, logger=None)` — bootstrap passes `{"ai_model": ..., "scene_labels": sorted(scene_mappings keys)}`. `ai_model: "clip"` selects the CLIP engine; any other value → D4 degradation path with a clear message. **No changes to `DEFAULT_CONFIG`, `config.yaml`, or validation** — the SS-008 drift-guard test is untouched.
- **D7 — Timing:** wrap inference in the logger's `timeit` hook; the smoke script prints per-frame milliseconds against the <200 ms budget (fact #9). No new threads (fact #8).
- **D8 — Tests:** fake-model injection (mechanism — constructor arg or monkeypatch — is the builder's call, must keep torch out of CI). Replace `test_placeholder_ai_labels_are_all_mapped` with a label-derivation test (vocabulary == mapping keys by construction); update `test_ai_publishes_scene_detected_on_real_bus` to inject the fake (same contract: published scene ∈ labels, confidence float). New: degradation path (load failure → no publish, no crash), BGRA→RGB correctness on a known array, frame actually reaches the model. Existing tests never weakened — the two replacements carry their reason in the commit.
- **D9 — Smoke script + calibration loop (user decision, 2026-12-12):** manual script (proposed `scripts/ai_smoke.py`; location is the builder's call) — captures N frames from the real display, runs the **real** engine, prints label/confidence/ms per frame. Downloads weights on first run. Not part of CI. The calibration loop **is part of this task**: after implementation, run the script on the user's machine, iterate the prompt template (D2) until clear scenes clear the 0.80 gate (D5), and record measured per-frame ms in docs/PR. Fallback: if the weight download fails or is prohibitively slow, or no test content is available, ship script + instructions and mark calibration a follow-up (SC1/2/5 deferred).
- **D10 — Environment:** the local `.venv` has only 7 packages — even numpy/cv2/mss/PyYAML are absent, so the local test suite cannot run at all until requirements are installed (builder-check verified). Installing pinned requirements is **step 1 of the plan** (torch/transformers: CPU wheel acceptable; CUDA auto-detected if present). `tests/unit/ai/` gets an `__init__.py`, mirroring `tests/unit/{decision,stabilizer}/`.
- **D11 — Docs:** TASKS.md (§5 status, milestone row, release-checklist line, Completed Tasks entry); short "Current State (SS-009)" note in `docs/implementation/AI_ENGINE.md` (SS-008 D8 pattern); issue #18 closes on merge.

## Requirements

- **FR1:** with `ai_model: "clip"` and weights available, `on_frame_captured(frame)` publishes `SceneDetectedEvent` with `scene` ∈ mapping keys and `confidence` a float in (0, 1].
- **FR2:** the label vocabulary equals `scene_mappings` keys, derived at construction; adding a mapping makes the label recognizable with no code change (test).
- **FR3:** the captured frame reaches the model (test asserts the fake model receives `frame.image`).
- **FR4:** model-load failure → no event published, actionable error logged, pipeline keeps running (test).
- **FR5:** BGRA input is converted correctly before inference (test on a known array).
- **FR6:** all existing tests stay green except the two placeholder pins D8 explicitly replaces (each with reason; never weakened).
- **FR7:** CI gate green with the **unchanged** dependency subset (lazy imports; `compileall` + ruff critical + pytest).
- **FR8:** the calibration loop runs on a real display with the real model (user decision 2026-12-12): clear scenes clear the 0.80 gate after prompt iteration, and measured per-frame ms is recorded (<200 ms target, or the real number documented). The D9 fallback applies if weights/content are unavailable.
- **FR9:** docs updated per D11.

## NFRs

No new dependencies (torch/transformers/pillow already pinned). No new threads or locks. Inference target <200 ms on CPU (measured, not assumed). Weights cached locally after first download. No image data in events (Frame reference only — house rule). Degradation never crashes the pipeline thread. Boot stays <1 s (lazy load).

## Files to Create / Modify

- **Create:** `tests/unit/ai/test_ai_engine.py` (mirrors source structure per CLAUDE.md); `scripts/ai_smoke.py` (location per D9).
- **Modify:** `app/ai/ai_engine.py` (real engine); `app/bootstrap.py` (pass config to AIEngine); `tests/unit/test_decision_integration.py` + `tests/unit/test_pipeline_integration.py` (D8 replacements); `docs/development/TASKS.md`; `docs/implementation/AI_ENGINE.md`.
- **Unchanged (explicitly):** `config/loader.py`, `config.yaml`, stabilizer, decision engine, CI workflow.

## Success Criteria

1. Real display + a recognizable scene (forest/ocean/rain image or game) → stable scene → `ScentTriggered` with the mapped scent (end-to-end manual check).
2. Ambiguous/noisy frames do not fire (visible in smoke output: low confidence, no stable event).
3. Weight-download failure degrades cleanly: error logged, no scents, app alive (test).
4. CI green with the unchanged subset; the two replaced tests carry reasons.
5. Smoke script reports per-frame inference ms on the user's machine (<200 ms target, or the real number documented).

## Approval Status

✅ Approved — 2026-12-12. Design approach approved in chat (2026-12-11); smoke scope resolved as the full loop (2026-12-12). Builder check complete: all 13 facts verified, minor findings folded in (D3, D4, D5, D9, D10). User reviewed via plannotator (no changes requested) and approved the written spec in chat (2026-12-12). Next: commit, then `writing-plans`.