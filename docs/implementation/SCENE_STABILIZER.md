# Scene Stabilizer Implementation

**Date:** 2026-11-22  
**Spec ID:** SS-006  
**Status:** Complete

> Note: Spec ID renumbered from SS-004 (SS-004 was double-claimed; renumbered per SS-005 Q3).

---

# Current State (SS-012, 2026-12-23)

What actually ships today (`app/stabilizer/scene_stabilizer.py`):

- **Active-scene-set tracker, not majority voting** (SS-011). A rolling window of
  per-label score vectors (deque, `buffer_size` frames). A label enters when its
  score is `>= scene_enter_threshold` (0.35) in ALL window frames and exits when
  `< scene_exit_threshold` (0.20) in ALL frames — unanimous quorum with a
  hysteresis band between the two thresholds. An event is published only when the
  active set changes; the `entered`/`exited` lists ride in the payload.
- **Dominance drift (SS-012).** When a window update leaves the set unchanged and
  a non-anchor label's window average reaches `avg[anchor] + dominance_margin`
  (δ, default 0.10), the stabilizer publishes a bounded drift event: same shape,
  `primary` = the new top label (window-average max, ties by name),
  `entered`/`exited` empty, `dominance_shift=True`. The anchor ratchets to the
  new primary. Set-change and drift are mutually exclusive — one window update
  never publishes both.
- **Amendment of SS-011's "rank flips publish nothing" rule.** SS-011 shipped the
  anti-flicker contract: rank flips inside the active set publish nothing
  (`test_alternating_confident_noise_emits_no_events` survives unchanged). SS-012
  amends it (owner-sanctioned): a flip whose window-top crosses the δ band beyond
  the anchor DOES publish — as a drift event, δ-bounded so within-band wobble
  stays silent. Calibration (2026-12-23): zero wobble leaks across the GT
  library; genuine crossfade crossings fire exactly one bounded drift each.
- **Anchor hysteresis.** The anchor is the last published primary; it re-sets on
  every set change and ratchets on every drift. Drift is only checked while the
  anchor is still in the active set; when the set empties the anchor resets
  (None), so a vanished scene leaves no stale anchor to drift from.
- **Payload fields.** `StableSceneDetectedEvent` and its bus payload carry
  `primary`, `entered`, `exited`, `scores` (window averages), plus SS-012's
  `dominance_shift: bool` (True only for drift events) and `enter_threshold:
  float` — the ramp-start single source of truth the decision engine uses for
  presence scaling. `scene`/`confidence` mirror `primary` for backward
  compatibility.

**Everything below describes the original SS-006 design** (majority voting,
`minimum_votes`, confidence filtering) — superseded by SS-011/SS-012 above.

---

## Overview

The Scene Stabilizer smooths raw AI predictions into stable scene events to prevent flickering during scene transitions. It uses a rolling buffer with majority voting and confidence filtering.

---

## Architecture

```
AI Engine (predicts scenes) → SceneDetectedEvent
                              ↓
                        [Scene Stabilizer]
                              ↓
                    StableSceneDetectedEvent
                              ↓
                      Decision Engine
```

### Component Responsibilities

| Component | Responsibility |
|-----------|----------------|
| **PredictionBuffer** | Stores last N predictions, computes majority votes |
| **SceneStabilizer** | State machine with cooldown logic for scene transitions |

---

## Files Created

```
app/
├── stabilizer/
│   ├── __init__.py                    # Module exports
│   ├── prediction_buffer.py           # Rolling buffer with FIFO eviction
│   └── scene_stabilizer.py            # State machine with cooldown
├── domain/
│   ├── prediction.py                  # ScenePrediction dataclass
│   └── scene.py                       # StableScene, StableSceneDetectedEvent
```

---

## Configuration

Add to `config/loader.py`:

```python
{
    "stabilizer": {
        "buffer_size": 3,                # Rolling buffer window
        "minimum_votes": 3,              # Min votes for stable scene
        "confidence_threshold": 0.80,   # Avg confidence required
        "enable_vote_weighting": False,  # Future enhancement
    }
}
```

### Field Descriptions

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `buffer_size` | int | 3 | Number of predictions to retain in rolling window |
| `minimum_votes` | int | 3 | Minimum votes needed for scene stability |
| `confidence_threshold` | float | 0.80 | Average confidence threshold (0-1) |
| `enable_vote_weighting` | bool | False | Weight votes by confidence (future) |

---

## Event Flow

```python
# AI Engine publishes raw predictions:
ai.event_bus.publish("SceneDetectedEvent", {
    "scene": "Forest",
    "confidence": 0.85,
})

# Stabilizer processes and publishes stable events:
stabilizer.process(scene) → StableSceneDetectedEvent(...)
```

---

## Usage Example

```python
from app.stabilizer import SceneStabilizer

config = {
    "buffer_size": 3,
    "minimum_votes": 3,
    "confidence_threshold": 0.80,
}

stabilizer = SceneStabilizer(
    event_bus=event_bus,
    logger=logger,
    config=config,
)

# Process predictions:
for prediction in ai_predictions:
    event = stabilizer.process(prediction.scene)
    if event:
        logger.info(f"Stable scene detected: {event.scene}")
```

---

## Performance Targets

| Metric | Target |
|--------|--------|
| Latency per prediction | < 1ms |
| Memory per instance | < 1KB |
| Buffer operations | O(1) amortized |

---

Co-Authored-By: Claude Code <noreply@anthropic.com>
