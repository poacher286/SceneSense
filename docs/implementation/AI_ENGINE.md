# SceneSense AI Engine

> **Version:** 1.0  
> **Status:** Phase 1 Design  
> **Module:** `ai`

---

# Current State (SS-009, 2026-12-12)

What actually ships today:

- **Model:** `openai/clip-vit-base-patch32` via transformers, lazy-loaded on the
  first prediction (boot stays <1 s); one load attempt per run. A GPU-class
  failure — a cuda load failure, or an inference failure while on cuda — gets
  exactly one CPU retry before the D4 latch (D-014): one device-aware ERROR +
  one crash report, then recognition continues on CPU or latches off for the
  run; other failures log once and degrade to `None` per frame (no random
  fallback). Note: the ~10 s CPU reload registers as one inference sample, so
  one 5 s metrics line can show inference max ≈10 s.
- **Vocabulary:** `sorted(decision.scene_mappings keys)`, passed by bootstrap at
  construction — adding a mapping makes the label recognizable, no code change.
- **Confidence:** softmax over HF `logits_per_image` (scaled by `logit_scale`
  ≈100); ambiguous frames fall below the stabilizer's per-label enter
  threshold (default 0.35, unanimous across the window; SS-011) by design.
  There is no avg-confidence gate — the old 0.80 avg gate was retired by the
  SS-011 stabilizer redesign (see `SCENE_STABILIZER.md` Current State).
- **Sink labels (D-010/#79):** top-level `sink_labels` config (default
  `["a flat illustration or user interface"]`) — warm-rejection CLIP prompts
  that join the softmax denominator but are **dropped from the published score
  vector**. Used **verbatim**, never through `PROMPT_TEMPLATE` (a sink
  describes non-scene imagery and must not be phrased as game footage). No
  renormalization: the sink absorbs residual softmax mass and scene scores
  keep their diluted values, so with sinks present `scores` sums to **< 1**
  (1 minus the sink mass; measured: `forest.jpg` ≈0.19) — `sink_labels: []`
  reproduces pre-#79 behavior exactly, sum-to-1 included. Stabilizer,
  decision engine, cooldown, and secondary firing never see a sink key.
  Escape hatch: edit `sink_labels` in repo-level `config.yaml` (the durable
  place — a settings-UI save whole-file-replaces `config.local.yaml` and
  drops hand-edited keys the UI does not manage). Dilution is global and
  uncapped with no runtime warning: **re-run the #79 gate after any wording
  edit** (measured sensitivity and the full rule live in CONFIGURATION.md).
- **Tests:** fake model bundle via monkeypatched `_load_clip_model` — CI never
  imports torch or downloads weights.
- **Smoke/calibration:** `scripts/ai_smoke.py` (display or `--image` mode) — all
  five scenes clear the stabilizer's enter-threshold gate (default 0.35; the
  script reads `stabilizer.scene_enter_threshold`) with the default template (Forest 0.994, Ocean
  0.987, Rain 0.992, Snow 0.898, Fire 0.921; mean 0.96), ~90 ms/frame inference
  on CPU, one-time model load ~6–13 s cached (~33 s first-ever download).

---

# Table of Contents

1. Purpose
2. Goals
3. Responsibilities
4. High-Level Architecture
5. AI Pipeline
6. Model Selection
7. Semantic Scene Recognition
8. Scene Labels
9. Inference Pipeline
10. Confidence Scoring
11. Prompt Engineering
12. Performance Optimization
13. Events
14. Configuration
15. Error Handling
16. Testing
17. Future Improvements

---

# Purpose

The AI Engine is responsible for understanding **what the player is currently experiencing**.

Unlike traditional game integrations, SceneSense has no knowledge of:

- The game title
- The game engine
- The level
- The map

Instead, it infers the current environment directly from screen pixels.

```
Frame

↓

AI Engine

↓

Scene Prediction
```

The output is a semantic description of the environment rather than raw image classifications.

---

# Goals

The AI Engine should:

- Be game-independent
- Support thousands of games
- Require zero game integration
- Operate in real time
- Produce confidence scores
- Be replaceable with future models

---

# Responsibilities

The AI Engine is responsible for:

- Image preprocessing
- AI inference
- Scene classification
- Confidence calculation
- Publishing prediction events

It is **not** responsible for:

- Capturing the screen
- Stabilizing predictions
- Triggering scents
- Hardware communication

---

# High-Level Architecture

```
Captured Frame

↓

Preprocessing

↓

Vision Model

↓

Prompt Matching

↓

Confidence Scores

↓

Best Scene

↓

SceneDetectedEvent
```

---

# AI Pipeline

```
Frame

↓

Resize

↓

Normalize

↓

Vision Encoder

↓

Embedding

↓

Compare With Labels

↓

Confidence Scores

↓

Top Prediction
```

---

# Why Semantic Scene Recognition?

Traditional object detection answers:

> "What objects exist?"

Examples:

- Tree
- Car
- Rock
- Person

SceneSense instead asks:

> "What environment does this represent?"

Examples:

- Forest
- Ocean
- Snow
- Rain
- Fire

This higher-level understanding maps naturally to scents.

---

# Model Selection

Phase 1 uses a zero-shot vision-language model.

Recommended options:

| Model | Status |
|---------|--------|
| CLIP | ✅ Recommended |
| SigLIP | Future |
| Florence-2 | Future |
| BLIP | Future |

The architecture abstracts model implementation so replacements require minimal changes.

---

# Why CLIP?

Advantages:

- Zero-shot classification
- Excellent semantic understanding
- No custom training required
- Mature ecosystem
- Fast inference
- Cross-platform

---

# AI Components

```
AI

├── Model Loader
├── Image Preprocessor
├── Prompt Generator
├── Inference Engine
├── Confidence Calculator
└── Prediction Publisher
```

---

# Folder Structure

```
ai/

pipeline/
    inference.py
    preprocessing.py
    prompts.py

models.py

labels/

clip_adapter.py
```

---

# Scene Labels

Instead of classes like:

```
Dog

Cat

Chair
```

SceneSense uses semantic prompts.

Examples:

```
A dense green forest

A rainy environment

A snowy landscape

An ocean view

A burning environment
```

The AI compares the image against these descriptions.

---

# Prompt Engineering

Example prompts:

```
"A lush green forest"

"A tropical beach"

"A cold snowy mountain"

"A peaceful ocean"

"A room filled with smoke"

"A cave"

"A rainy landscape"

"A city at night"
```

Well-designed prompts significantly improve recognition quality.

---

# Supported Scenes (Phase 1)

```
Forest

Rain

Ocean

Snow

Fire
```

Additional labels will be added in later phases.

---

# Image Preprocessing

Before inference:

```
Captured Frame

↓

Resize

↓

RGB Conversion

↓

Normalization

↓

Tensor

↓

Model
```

Recommended size:

```
512 × 512
```

---

# Inference Pipeline

```
Frame

↓

Vision Encoder

↓

Image Embedding

↓

Prompt Embeddings

↓

Cosine Similarity

↓

Confidence Scores

↓

Prediction
```

The highest confidence prediction becomes the current scene candidate.

---

# Confidence Scoring

Example output:

```
Forest      0.91

Rain        0.83

Ocean       0.21

Snow        0.09
```

The top prediction is published with its confidence score.

---

# Prediction Payload

`ScenePrediction` was a Phase 1 design object. It is retired
(`app/domain/prediction.py` removed in #109) — predictions ship as plain
bus-payload dicts instead.

`AIEngine` publishes `SceneDetectedEvent` with:

```python
{
    "scene": str,                  # top label of the frame
    "confidence": float,           # its softmax score
    "scores": dict[str, float],    # full per-label score vector
    "timestamp": datetime,
}
```

The Scene Stabilizer consumes the `scores` vector and publishes
`StableSceneDetectedEvent` (`primary`, `entered`, `exited`, `scores`,
`scene`, `confidence`, `timestamp`, `dominance_shift`, `enter_threshold` —
SS-011/SS-012).

---

# Events

The AI Engine publishes:

```
SceneDetectedEvent (raw, per frame — dict payload, see Prediction Payload)
```

The stabilizer (fed by bootstrap's `SceneDetectedEvent` subscriber) then
publishes:

```
StableSceneDetectedEvent (set-change or dominance-drift)
```

Subscribers:

- Scene Stabilizer (via bootstrap, on `SceneDetectedEvent`)
- Decision Engine (`StableSceneDetectedEvent`)
- Logger (bootstrap's stable-scene log line, on `StableSceneDetectedEvent`)
- Dashboard (`StableSceneDetectedEvent`)

---

# Performance Optimization

## Batch-Free Inference

Process one frame at a time.

Lower latency is preferred over throughput.

---

## Resize Early

Smaller images reduce inference time.

---

## Cached Prompt Embeddings

Text prompts never change.

Generate embeddings once during startup.

```
Startup

↓

Create Prompt Embeddings

↓

Cache

↓

Reuse
```

---

## Skip Duplicate Frames

If the capture module reports no meaningful screen change, AI inference can be skipped.

---

# Threading

AI runs independently from screen capture.

```
Capture Thread

↓

Frame Queue

↓

AI Thread

↓

Prediction Queue
```

This prevents capture from blocking during inference.

---

# Configuration

The AI Engine reads top-level keys — there is no `ai:` section, and no
`confidence_threshold` or `image_size` config exists:

```yaml
ai_model: clip

sink_labels:

  - "a flat illustration or user interface"
```

`ai_model` selects the model family (`clip` today; the model id
`openai/clip-vit-base-patch32` is a code constant). `sink_labels` are the
warm-rejection prompts (D-010). Device selection (cuda when available, else
cpu) and the downscale ceiling (`_MAX_SIDE = 512`) are code internals, not
configuration. Full reference: `docs/implementation/CONFIGURATION.md`.

---

# Logging

Useful logs include:

```
Model Loaded

Inference Started

Inference Finished

Prediction Published

Low Confidence

Inference Failed
```

Do not log every tensor or embedding.

---

# Error Handling

Possible failures:

- Model missing
- GPU unavailable
- Invalid image
- Inference timeout

Recovery:

```
Log

↓

Skip Frame

↓

Continue
```

The AI Engine should never terminate the application.

---

# Metrics

Expose:

| Metric | Description |
|----------|-------------|
| Inference Time | Average milliseconds |
| FPS | AI processing rate |
| Model | Current model |
| Device | CPU/GPU |
| Predictions | Total processed |
| Errors | Total failures |

---

# Testing

## Unit Tests

- Prompt generation
- Confidence calculation
- Label loading
- Preprocessing

---

## Integration Tests

- Capture → AI
- AI → Stabilizer

---

## Performance Tests

Measure:

- Average inference time
- Peak memory
- CPU utilization
- GPU utilization

---

# Future Improvements

Possible future enhancements:

## Better Models

- Florence
- SigLIP
- OpenCLIP
- Custom fine-tuned models — studied 2026-12-16 and deferred, not rejected: `docs/DECISIONS.md`
  D-005 (the library is too small for a falsifiable trial, and a classifier head would need code
  outside the config-driven label vocabulary derived in `bootstrap.py`)

---

## Multi-Label Recognition

Example:

```
Forest

+

Rain

+

Night
```

Instead of a single scene.

---

## Temporary Event Detection

Examples:

- Explosion
- Gunfire
- Campfire
- Vehicle
- Magic

These would complement, not replace, the environment prediction.

---

## Adaptive Prompt Generation

Prompts could evolve based on user feedback or custom scent packs.

---

## Fine-Tuned Scene Models

Eventually, SceneSense may use a custom-trained model optimized specifically for gaming environments.

---

# Design Principles

The AI Engine should always be:

- Stateless
- Replaceable
- Game-independent
- Deterministic
- Fast
- Easy to benchmark

All downstream modules should consume standardized payload dicts rather than model-specific outputs.

---

# Sequence Diagram

```
Frame captured (capture loop)

↓

Preprocess Frame

↓

Run Inference

↓

Generate Confidence Scores

↓

Publish SceneDetectedEvent (dict payload)
```

---

# Summary

The AI Engine is the perception layer of SceneSense.

It transforms raw pixels into semantic understanding without relying on game-specific integrations.

```
Pixels

↓

Vision Model

↓

Semantic Scene

↓

Confidence

↓

Event Bus
```

By separating perception from decision-making, SceneSense remains flexible, allowing future AI models to be integrated with minimal impact on the rest of the system. This modular design ensures that improvements in computer vision can immediately enhance the immersive experience without requiring changes to the hardware or application architecture.