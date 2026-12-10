# Scene Stabilizer Implementation

**Date:** 2026-11-22  
**Spec ID:** SS-006  
**Status:** Complete

> Note: Spec ID renumbered from SS-004 (SS-004 was double-claimed; renumbered per SS-005 Q3).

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
        "buffer_size": 5,                # Rolling buffer window
        "minimum_votes": 3,              # Min votes for stable scene
        "confidence_threshold": 0.80,   # Avg confidence required
        "enable_vote_weighting": False,  # Future enhancement
    }
}
```

### Field Descriptions

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `buffer_size` | int | 5 | Number of predictions to retain in rolling window |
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
    "buffer_size": 5,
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
