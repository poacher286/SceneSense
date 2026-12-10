# Decision Engine Implementation Plan (SS-007)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the bus-only decision engine: consume `StableSceneDetectedEvent`, apply the rule pipeline (validate → duplicate → transition → map → cooldown), and publish `SceneChangedEvent` + `ScentTriggered` with per-scent cooldown — no device code.

**Architecture:** One `DecisionEngine` class with isolated rule methods (mirrors `SceneStabilizer`'s shape), wired into `Bootstrap` by a new `initialize_decision_engine()` following the `initialize_stabilizer()` pattern. Config lives in a `"decision"` section of `config/loader.py`; the engine merges its own `DEFAULT_CONFIG`. Stdlib only; runs on the pipeline thread via the synchronous bus (no locks, no threads).

**Tech Stack:** Python 3.12 (stdlib only: `time.monotonic`, `datetime`, `logging`), pytest, existing `EventBus`.

**Spec:** `docs/superpowers/specs/2026-12-10-decision-engine-design.md` (SS-007, approved 2026-12-10) — the plan argues from the spec; read both.

**Execution context:** branch `feat/decision-engine` (off main @ 5819b32; spec commits 09c549d, 894953d, 3397f1a). Suite at branch point: 117 passed.

---

## Global Constraints

- Bus strings are exact and pinned: input `"StableSceneDetectedEvent"`; outputs `"SceneChangedEvent"` (new) and `"ScentTriggered"` (**no** "Event" suffix — pinned by `bootstrap.py:129` and spec D2).
- Payload shapes (exact dicts, fresh `datetime.now(timezone.utc)` timestamps):
  - `SceneChangedEvent`: `{"previous_scene": str | None, "current_scene": str, "timestamp": datetime}`
  - `ScentTriggered`: `{"scene": str, "scent": str, "intensity": float, "duration": float, "timestamp": datetime}`
- Mapping table (exact values, `SCENT_MAPING.md`): Forest→Pine 0.35/2.0, Rain→Petrichor 0.45/3.0, Ocean→SeaBreeze 0.30/2.0, Snow→ColdMint 0.25/2.0, Fire→Smoke 0.50/2.0.
- Config defaults (exact, spec D6): `cooldown_seconds` 15, `ignore_duplicates` True, `default_intensity` 0.40, `default_duration` 2.5.
- Cooldown semantics: per resolved **scent**; suppress while `elapsed < cooldown_seconds`; fire when `elapsed >= cooldown_seconds`; anchored to the scent's **last actual emission** (a suppressed attempt does not reset the timer); the first emission of a scent always passes (no prior record).
- Rule order (spec D3): validate → duplicate → transition → map → cooldown → publish. With `ignore_duplicates: False`, a duplicate scene is re-evaluated (map + cooldown re-run, scent may fire) but is **not** a transition — no `SceneChangedEvent`.
- The engine callback has **no internal try/except** (spec D7 — `EventBus.publish` already isolates subscriber exceptions, `event_bus.py:114-120`).
- Intensity scale is 0.0–1.0 everywhere in this plan (spec D10); the device's 0–100 scale is out of scope.
- Stdlib only — no new dependencies (NFR5). No locks, no threads (NFR6).
- Python 3.12; all 117 existing tests stay green. Existing tests may be **extended** (fixture params, added assertions) but never weakened. CI gates: `python -m compileall -q app tests`, `python -m ruff check --select E9,F63,F7,F82 app tests`, `python -m pytest -q`.
- TDD: every test watched failing before its implementation; never commit red.
- Commit messages end with: `Co-Authored-By: Claude Code <noreply@anthropic.com>`

## Review Focus

The spec implies these input classes / failure modes that no task's base test list exercises; each is pinned by a test added to the owning task below.

1. **Malformed stable-scene payloads** (`"scene"` missing, `None`, non-str, empty) → engine logs a warning and ignores; the pipeline never sees an exception. → `test_invalid_payload_warns_and_never_raises` (Task 2, Cycle A).
2. **Cooldown boundary** — a scene resolving to the same scent at *exactly* `cooldown_seconds` after the last emission must re-fire (suppression is `elapsed < cooldown`, not `<=`). → `test_cooldown_boundary_exactly_at_threshold_fires` (Task 2, Cycle B).
3. **Mapping entries omitting intensity/duration** → fall back to `default_intensity` 0.40 / `default_duration` 2.5 instead of crashing. → `test_missing_config_keys_fall_back_to_defaults` (Task 2, Cycle B).
4. **Empty or all-invalid `scene_mappings`** → engine constructs with warnings and ignores every scene; never raises. → `test_empty_mappings_engine_ignores_all` (Task 2, Cycle B).

---

## File Structure

| File | Action | Responsibility |
|------|--------|----------------|
| `app/decision/decision_engine.py` | Create | `DecisionEngine`: consumes stable-scene dicts, applies rules, publishes the two bus events. Single responsibility: the scene→scent decision. |
| `app/events/events.py` | Modify | Documented payload shapes: `ScentTriggered` gains `intensity`/`duration` defaults; `SceneChanged` docstring → published. |
| `config/loader.py` | Modify | `"decision"` config section: mapping table + defaults (data only). |
| `app/bootstrap.py` | Modify | Wiring: lifecycle (`initialize_decision_engine()`), subscriptions, degraded-banner generalization, `SceneChangedEvent` placeholder subscriber (D11). |
| `tests/unit/decision/__init__.py` | Create | Empty — mirrors `tests/unit/stabilizer/__init__.py` (subpackage import convention). |
| `tests/unit/decision/test_decision_engine.py` | Create | Engine behavior: 13 tests in two TDD cycles (rules, then cooldown/validation/defaults). |
| `tests/unit/test_decision_integration.py` | Create | Real-bus wiring: loader config → engine → both outputs; placeholder-AI vocabulary ⊆ mapping keys. |
| `tests/unit/test_bootstrap_boot.py` | Modify | Boot fixture gains `decision_engine_factory`; 4 new tests + 1 assertion added to an existing test. |
| `docs/development/TASKS.md` | Modify | Task #7 status, Current Project Status block, #12 test count, Completed Tasks entry (Task 5). |

---

### Task 1: Config + Event Surface

**Files:**
- Modify: `config/loader.py` (add section after `"stabilizer"`, currently `:20-25`)
- Modify: `app/events/events.py` (`SceneChanged` `:19-25`, `ScentTriggered` `:27-31`)
- Test: `tests/unit/test_config.py` (Create — new file, one focused test)
- Test: `tests/unit/test_events.py` (Modify — append one test)

**Interfaces:**
- Consumes: nothing prior.
- Produces: `ConfigLoader().load()["decision"]` with keys `cooldown_seconds`, `ignore_duplicates`, `default_intensity`, `default_duration`, `scene_mappings` (Tasks 2–4 consume this section verbatim); `ScentTriggered(scene, intensity=0.40, duration=2.5)`.

- [ ] **Step 1: Write the failing tests**

`tests/unit/test_config.py`:

```python
"""Config loader tests (SS-007 T1/FR6)."""

from config.loader import ConfigLoader


def test_decision_section_ships_mapping_table():
    decision = ConfigLoader().load()["decision"]
    assert decision["cooldown_seconds"] == 15
    assert decision["ignore_duplicates"] is True
    assert decision["default_intensity"] == 0.40
    assert decision["default_duration"] == 2.5
    assert decision["scene_mappings"] == {
        "Forest": {"scent": "Pine", "intensity": 0.35, "duration": 2.0},
        "Rain": {"scent": "Petrichor", "intensity": 0.45, "duration": 3.0},
        "Ocean": {"scent": "SeaBreeze", "intensity": 0.30, "duration": 2.0},
        "Snow": {"scent": "ColdMint", "intensity": 0.25, "duration": 2.0},
        "Fire": {"scent": "Smoke", "intensity": 0.50, "duration": 2.0},
    }
```

`tests/unit/test_events.py` — append:

```python
def test_scent_triggered_has_intensity_duration_defaults():
    # SS-007 FR8: defaults match the D6 config defaults; positional construction stays valid.
    event = ScentTriggered(scene="Forest")
    assert event.intensity == 0.40
    assert event.duration == 2.5
    assert ScentTriggered("Forest", 0.5, 3.0).duration == 3.0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/unit/test_config.py tests/unit/test_events.py -v`
Expected: `test_decision_section_ships_mapping_table` FAILS with `KeyError: 'decision'`; `test_scent_triggered_has_intensity_duration_defaults` FAILS with `AttributeError` (no `intensity` attribute).

- [ ] **Step 3: Implement the config section and dataclass fields**

`config/loader.py` — add a comma after the `"stabilizer"` section's closing brace (`:25`), then append the section before the outer dict's closing brace (exact data, spec FR6/D5):

```python
            "decision": {                         # Scent trigger rules (SS-007; DECISION_ENGINE.md + SCENT_MAPING.md)
                "cooldown_seconds": 15,           # Per-scent re-trigger cooldown
                "ignore_duplicates": True,        # Skip re-triggers for same scene
                "default_intensity": 0.40,        # Fallback if a mapping entry omits intensity
                "default_duration": 2.5,          # Fallback if a mapping entry omits duration
                "scene_mappings": {               # SCENT_MAPING.md table (YAML deviation: dict here, spec D5)
                    "Forest": {"scent": "Pine", "intensity": 0.35, "duration": 2.0},
                    "Rain": {"scent": "Petrichor", "intensity": 0.45, "duration": 3.0},
                    "Ocean": {"scent": "SeaBreeze", "intensity": 0.30, "duration": 2.0},
                    "Snow": {"scent": "ColdMint", "intensity": 0.25, "duration": 2.0},
                    "Fire": {"scent": "Smoke", "intensity": 0.50, "duration": 2.0},
                },
            },
```

`app/events/events.py` — replace the `SceneChanged` docstring and the `ScentTriggered` class (exact code):

```python
@dataclass(slots=True)
class SceneChanged:
    """Published on the bus as "SceneChangedEvent" (SS-007 FR3; D2 convention).

    Bus payload dict adds: {"previous_scene", "current_scene", "timestamp"}.
    """

    previous_scene: str | None
    current_scene: str


@dataclass(slots=True)
class ScentTriggered:
    """Published on the bus as "ScentTriggered" (no "Event" suffix — pinned by
    bootstrap.py:129 and SS-007 D2).

    Bus payload dict: {"scene", "scent", "intensity", "duration", "timestamp"}.
    intensity/duration defaults match the SS-007 D6 config defaults.
    """

    scene: str
    intensity: float = 0.40
    duration: float = 2.5
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/unit/test_config.py tests/unit/test_events.py -v`
Expected: PASS (both files).

- [ ] **Step 5: Commit**

```bash
git add config/loader.py app/events/events.py tests/unit/test_config.py tests/unit/test_events.py
git commit -m "feat(decision): add decision config section and ScentTriggered intensity/duration (SS-007 T1)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: Decision Engine Core (two TDD cycles)

**Files:**
- Create: `app/decision/decision_engine.py`
- Create: `tests/unit/decision/__init__.py` (empty)
- Create: `tests/unit/decision/test_decision_engine.py`

**Interfaces:**
- Consumes: Task 1's `ConfigLoader().load()["decision"]` (the unit-test base config); `EventBus.publish(event_name: str, data: dict, metrics: bool = True)`; `EventBus.subscribe(event_name: str, callback)`.
- Produces (Tasks 3–4 consume):
  - `DecisionEngine(event_bus, config: dict | None = None, logger=None, now_fn=time.monotonic)`
  - `on_stable_scene(data: dict) -> None` — bus callback for `"StableSceneDetectedEvent"`; no internal try/except (D7)
  - `DEFAULT_CONFIG` (module-level dict) and `DecisionEngine.config` (merged dict) — Task 3+ tests assert on `config` keys
  - Bus outputs exactly as pinned in Global Constraints

- [ ] **Step 1: Write the Cycle A failing tests (core rules)**

Create `tests/unit/decision/__init__.py` (empty file). Create `tests/unit/decision/test_decision_engine.py`:

```python
"""Decision engine unit tests (SS-007 T2)."""

import logging
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.decision.decision_engine import DecisionEngine
from app.events.event_bus import EventBus
from config.loader import ConfigLoader

DECISION_CONFIG = ConfigLoader().load()["decision"]


class FakeClock:
    """Injectable monotonic clock (spec D4): deterministic cooldown tests, zero sleeps."""

    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds: float):
        self.now += seconds


class _StubLogger:
    # EventBus.publish reads logger.level unconditionally (house pattern,
    # test_pipeline_integration.py). Engine logs go to _RecordingStubLogger.
    level = logging.INFO

    def debug(self, message, *args, **extra):
        pass

    def info(self, message, *args, **extra):
        pass

    def warning(self, message, *args, **extra):
        pass

    def error(self, message, *args, **extra):
        pass


class _RecordingStubLogger:
    """Captures engine log calls; formats %-style args like stdlib."""

    level = logging.INFO

    def __init__(self):
        self.warnings = []
        self.debugs = []

    def debug(self, message, *args, **extra):
        self.debugs.append(message % args if args else message)

    def info(self, message, *args, **extra):
        pass

    def warning(self, message, *args, **extra):
        self.warnings.append(message % args if args else message)

    def error(self, message, *args, **extra):
        self.warnings.append(message % args if args else message)


def _stable(scene, confidence=0.9, votes=5):
    return {
        "scene": scene,
        "confidence": confidence,
        "votes": votes,
        "timestamp": datetime.now(timezone.utc),
    }


@pytest.fixture
def make_engine():
    """Factory: real EventBus + real engine + fake clock + recording logger.

    The fixture wires the subscription exactly as bootstrap does at runtime
    (subscriber IS the callback, D5), so tests publish on the bus like production.
    """

    def _make(config=None):
        bus = EventBus(_StubLogger())
        spy = _RecordingStubLogger()
        clock = FakeClock(start=1000.0)
        changes = []
        scents = []
        bus.subscribe("SceneChangedEvent", changes.append)
        bus.subscribe("ScentTriggered", scents.append)
        engine = DecisionEngine(
            bus,
            config=config if config is not None else DECISION_CONFIG,
            logger=spy,
            now_fn=clock,
        )
        bus.subscribe("StableSceneDetectedEvent", engine.on_stable_scene)
        return SimpleNamespace(
            bus=bus, spy=spy, clock=clock, changes=changes, scents=scents, engine=engine
        )

    return _make


# --- Cycle A: core rules ---


def test_first_stable_scene_publishes_change_and_scent(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert len(e.changes) == 1
    assert e.changes[0]["previous_scene"] is None
    assert e.changes[0]["current_scene"] == "Forest"
    assert isinstance(e.changes[0]["timestamp"], datetime)
    assert len(e.scents) == 1
    assert e.scents[0]["scene"] == "Forest"
    assert e.scents[0]["scent"] == "Pine"
    assert e.scents[0]["intensity"] == 0.35
    assert e.scents[0]["duration"] == 2.0
    assert isinstance(e.scents[0]["timestamp"], datetime)


def test_duplicate_scene_ignored(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert len(e.changes) == 1
    assert len(e.scents) == 1


def test_transition_publishes_change_and_new_scent(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    e.bus.publish("StableSceneDetectedEvent", _stable("Ocean"))
    assert [c["current_scene"] for c in e.changes] == ["Forest", "Ocean"]
    assert e.changes[1]["previous_scene"] == "Forest"
    assert e.scents[1]["scent"] == "SeaBreeze"
    assert e.scents[1]["intensity"] == 0.30
    assert e.scents[1]["duration"] == 2.0


def test_unknown_scene_warns_and_ignores(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Desert"))
    assert e.changes == []
    assert e.scents == []
    assert any("Desert" in w for w in e.spy.warnings)


def test_invalid_payload_warns_and_never_raises(make_engine):
    # Review Focus #1: malformed payloads are logged and ignored, never fatal.
    e = make_engine()
    for bad in ({}, {"scene": None}, {"scene": 42}, {"scene": ""}):
        e.bus.publish("StableSceneDetectedEvent", bad)
    assert e.changes == []
    assert e.scents == []
    assert e.spy.warnings
```

- [ ] **Step 2: Run Cycle A tests to verify they fail**

Run: `python -m pytest tests/unit/decision/test_decision_engine.py -v`
Expected: collection error — `app.decision.decision_engine` does not exist yet (the correct red for a new module).

- [ ] **Step 3: Implement the engine (Cycle A scope)**

Create `app/decision/decision_engine.py`:

```python
"""Decision engine: stable scenes in, scent requests out (SS-007).

Consumes "StableSceneDetectedEvent" dicts; applies the rule pipeline
(validate -> duplicate -> transition -> map -> cooldown -> publish, spec D3);
publishes "SceneChangedEvent" and "ScentTriggered" (D2). Bus-only: never
touches devices (out of scope). No internal try/except — EventBus isolates
subscriber exceptions (D7).
"""

import logging
import time
from datetime import datetime, timezone

DEFAULT_CONFIG = {
    "cooldown_seconds": 15,
    "ignore_duplicates": True,
    "default_intensity": 0.40,
    "default_duration": 2.5,
    "scene_mappings": {},
}


class DecisionEngine:
    """Rule layer between the stabilizer and scent outputs (SS-007 D1)."""

    def __init__(self, event_bus, config: dict | None = None, logger=None,
                 now_fn=time.monotonic):
        # Cycle A: config merge only; mapping validation + empty-mapping warning
        # arrive in Cycle B (Step 8) when their tests demand them.
        self.config = {**DEFAULT_CONFIG, **(config or {})}
        self.event_bus = event_bus
        self.logger = (
            logger if logger is not None
            else logging.getLogger("app.decision.decision_engine")
        )
        self.now_fn = now_fn
        self._current_scene: str | None = None
        self._last_scent_emit: dict[str, float] = {}
```

`on_stable_scene(self, data: dict) -> None` — the flow is pinned by spec D3 (this is the algorithm the spec fixes; Cycle B adds the cooldown gate, shown commented):

```python
    def on_stable_scene(self, data: dict) -> None:
        scene = data.get("scene") if isinstance(data, dict) else None
        if not isinstance(scene, str) or not scene:
            self.logger.warning(f"Ignoring stable scene with invalid payload: {data!r}")
            return                                              # rule 1a (Review Focus #1)
        if not self._is_known(scene):
            self.logger.warning(f"Ignoring unknown scene (no mapping): {scene}")
            return                                              # rule 1b
        if self._is_duplicate(scene):
            if self.config["ignore_duplicates"]:
                self.logger.debug(f"Duplicate scene suppressed: {scene}")
                return                                          # rule 2
            # flag off: re-evaluate, NOT a transition (D3) — falls through
        resolved = self._resolve_scent(scene)                    # rule 4
        if scene != self._current_scene:                         # rule 3: accepted transition
            previous = self._current_scene
            self._current_scene = scene
            self.event_bus.publish("SceneChangedEvent", {
                "previous_scene": previous,
                "current_scene": scene,
                "timestamp": datetime.now(timezone.utc),
            })
            self.logger.info(f"Scene changed: {previous} -> {scene}")
        scent = resolved["scent"]
        now = self.now_fn()
        # --- Cycle B inserts the cooldown gate here, before the publish: ---
        # if self._cooldown_active(scent, now):
        #     self.logger.debug(f"Scent suppressed by cooldown: {scent}")
        #     return
        self._last_scent_emit[scent] = now                       # emission anchor (D4)
        self.event_bus.publish("ScentTriggered", {
            "scene": scene,
            "scent": scent,
            "intensity": resolved["intensity"],
            "duration": resolved["duration"],
            "timestamp": datetime.now(timezone.utc),
        })
        self.logger.info(
            f"Scent triggered: {scent} for {scene} "
            f"(intensity={resolved['intensity']}, duration={resolved['duration']}s)"
        )
```

Rule methods (D1 — isolated, each testable alone): `_is_known(scene) -> bool`, `_is_duplicate(scene) -> bool` (`scene == self._current_scene`), `_resolve_scent(scene) -> dict` (Cycle A: the mapping entry's values returned directly as `{"scent", "intensity", "duration"}`), `_cooldown_active(scent, now) -> bool` (Cycle B).

- [ ] **Step 4: Run Cycle A tests + full suite to verify they pass**

Run: `python -m pytest -q`
Expected: PASS — 124 passed (117 baseline + 2 from Task 1 + 5 Cycle A).

- [ ] **Step 5: Commit**

```bash
git add app/decision/decision_engine.py tests/unit/decision/
git commit -m "feat(decision): DecisionEngine core rules — validate, duplicate, transition, map, publish (SS-007 T2 Cycle A)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

- [ ] **Step 6: Write the Cycle B failing tests (cooldown, validation, defaults)**

Append to `tests/unit/decision/test_decision_engine.py`:

```python
# --- Cycle B: cooldown, validation, defaults ---


def test_cooldown_suppresses_same_scent_within_window(make_engine):
    # D3: every transition stands (3 changes); the second Pine is suppressed.
    e = make_engine()
    for scene in ("Forest", "Ocean", "Forest"):
        e.bus.publish("StableSceneDetectedEvent", _stable(scene))
    assert len(e.changes) == 3
    assert [c["current_scene"] for c in e.changes] == ["Forest", "Ocean", "Forest"]
    assert [s["scent"] for s in e.scents] == ["Pine", "SeaBreeze"]


def test_cooldown_expires_with_fake_clock(make_engine):
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    e.bus.publish("StableSceneDetectedEvent", _stable("Ocean"))
    e.clock.advance(15.1)
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert len(e.changes) == 3
    assert [s["scent"] for s in e.scents] == ["Pine", "SeaBreeze", "Pine"]


def test_cooldown_boundary_exactly_at_threshold_fires(make_engine):
    # Review Focus #2: suppression is elapsed < cooldown; exactly at the edge it fires.
    e = make_engine()
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    e.bus.publish("StableSceneDetectedEvent", _stable("Ocean"))
    e.clock.advance(15.0)
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert [s["scent"] for s in e.scents] == ["Pine", "SeaBreeze", "Pine"]


def test_per_scent_cooldown_independent(make_engine):
    # Pine's cooldown must not block Petrichor (and vice versa).
    e = make_engine()
    for scene in ("Forest", "Rain", "Forest", "Rain"):
        e.bus.publish("StableSceneDetectedEvent", _stable(scene))
    assert len(e.changes) == 4
    assert [s["scent"] for s in e.scents] == ["Pine", "Petrichor"]


def test_flag_off_duplicate_reevaluates_without_change_event(make_engine):
    # D3: flag off -> duplicate re-evaluated (scent may fire) but NOT a transition.
    e = make_engine(config={**DECISION_CONFIG, "ignore_duplicates": False})
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert len(e.changes) == 1
    assert len(e.scents) == 1  # second Pine still within cooldown
    e.clock.advance(15.1)
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert len(e.changes) == 1  # flag-off duplicate never fires SceneChangedEvent
    assert [s["scent"] for s in e.scents] == ["Pine", "Pine"]


def test_invalid_mapping_entries_skipped_with_warning(make_engine):
    config = {
        "scene_mappings": {
            "Forest": {"scent": "Pine", "intensity": 0.35, "duration": 2.0},
            "Rain": {"scent": "Petrichor", "intensity": 1.5, "duration": 3.0},
            "Ocean": {"scent": "", "intensity": 0.30, "duration": 2.0},
            "Snow": {"scent": "ColdMint", "intensity": 0.25, "duration": 0},
        }
    }
    e = make_engine(config=config)
    assert any("Rain" in w for w in e.spy.warnings)
    assert any("Ocean" in w for w in e.spy.warnings)
    assert any("Snow" in w for w in e.spy.warnings)
    for scene in ("Rain", "Ocean", "Snow"):
        e.bus.publish("StableSceneDetectedEvent", _stable(scene))
    assert e.changes == []
    assert e.scents == []
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert [s["scent"] for s in e.scents] == ["Pine"]


def test_missing_config_keys_fall_back_to_defaults(make_engine):
    # Review Focus #3: entry-level fallback + top-level defaults (D6).
    config = {"scene_mappings": {"Forest": {"scent": "Pine"}}}
    e = make_engine(config=config)
    assert e.engine.config["cooldown_seconds"] == 15
    assert e.engine.config["ignore_duplicates"] is True
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert e.scents[0]["intensity"] == 0.40
    assert e.scents[0]["duration"] == 2.5


def test_empty_mappings_engine_ignores_all(make_engine):
    # Review Focus #4: empty mappings -> constructs with a warning, ignores everything.
    e = make_engine(config={"scene_mappings": {}})
    e.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
    assert e.changes == []
    assert e.scents == []
    assert e.spy.warnings
```

- [ ] **Step 7: Run Cycle B tests to verify they fail**

Run: `python -m pytest tests/unit/decision/test_decision_engine.py -v`
Expected: FAIL — cooldown tests fail (Cycle A code publishes unconditionally: the second Pine fires); flag-off, validation, defaults, and empty-mappings tests fail on missing warnings/fallbacks.

- [ ] **Step 8: Implement the Cycle B scope**

Changes to `app/decision/decision_engine.py` (the tests pin the behavior; no verbatim body required):

- `__init__` validates `scene_mappings` into `self._mappings` (a dict of valid entries only), used by `_is_known` and `_resolve_scent` from now on. An entry is valid iff: it is a dict; `scent` is a non-empty `str`; `intensity`, when present, is a float in `0.0..1.0`; `duration`, when present, is > 0. Invalid → `logger.warning` naming the scene key and the reason; entry skipped. Empty or missing `scene_mappings` → one `logger.warning` ("no scene mappings configured") and the engine still constructs.
- `_resolve_scent` fills omitted `intensity`/`duration` from `self.config["default_intensity"]` / `["default_duration"]`.
- `_cooldown_active(scent, now)`: `last = self._last_scent_emit.get(scent)`; suppress iff `last is not None and now - last < self.config["cooldown_seconds"]`. **Pin:** the `last is not None` guard makes the first emission pass — a naive `now - None` raises TypeError.
- `on_stable_scene` gates the `ScentTriggered` publish on `_cooldown_active` (the commented slot from Cycle A); the emission anchor `self._last_scent_emit[scent] = now` updates **only on actual publish** (suppressed attempts do not reset it, D4).

- [ ] **Step 9: Run Cycle B tests + full suite to verify they pass**

Run: `python -m pytest -q`
Expected: PASS — 132 passed (124 + 8 Cycle B tests); the engine test file alone shows 13 passed.

- [ ] **Step 10: Commit**

```bash
git add app/decision/decision_engine.py tests/unit/decision/test_decision_engine.py
git commit -m "feat(decision): per-scent cooldown, mapping validation, config defaults (SS-007 T2 Cycle B)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: Bootstrap Wiring

**Files:**
- Modify: `app/bootstrap.py` (`__init__` `:15-27`, `start()` `:29-61`, `initialize_event_bus` `:122-134`, new methods after `initialize_stabilizer` `:196`)
- Test: `tests/unit/test_bootstrap_boot.py` (Modify: boot fixture `:58-95`, existing test `:105-114`, append 4 tests)

**Interfaces:**
- Consumes: Task 2's `DecisionEngine(event_bus, config=None, logger=None, now_fn=time.monotonic)` and `on_stable_scene(data: dict)`; Task 1's `config["decision"]` section.
- Produces: `Bootstrap.decision` attribute (`None` when degraded), `Bootstrap.initialize_decision_engine()`, `Bootstrap._handle_stable_scene(data)`; banner contract: `SceneSense is ready.` when healthy, `SceneSense is ready (DEGRADED: <comma-joined components> unavailable).` otherwise; boot fixture's `decision_engine_factory` param (Task 3's own tests consume it).

- [ ] **Step 1: Write the failing tests**

`tests/unit/test_bootstrap_boot.py` — add `from datetime import datetime, timezone` to the imports; extend the `boot` fixture signature and add the patch block beside the existing `stabilizer_factory` block (`:68-72`):

```python
    def _boot(log_level=None, stabilizer_factory=None, decision_engine_factory=None):
        # ... existing mss patches unchanged ...
        if decision_engine_factory is not None:
            monkeypatch.setattr(
                "app.decision.decision_engine.DecisionEngine", decision_engine_factory
            )
```

Append the new tests:

```python
def test_decision_engine_wired_on_happy_boot(boot):
    app = boot()
    changes = []
    scents = []
    app.event_bus.subscribe("SceneChangedEvent", changes.append)
    app.event_bus.subscribe("ScentTriggered", scents.append)
    app.event_bus.publish(
        "StableSceneDetectedEvent",
        {"scene": "Forest", "confidence": 0.9, "votes": 5,
         "timestamp": datetime.now(timezone.utc)},
    )
    assert len(changes) == 1
    assert changes[0]["previous_scene"] is None
    assert changes[0]["current_scene"] == "Forest"
    assert len(scents) == 1
    assert scents[0]["scent"] == "Pine"
    assert scents[0]["intensity"] == 0.35
    assert scents[0]["duration"] == 2.0


def test_degraded_boot_when_decision_engine_fails(boot, capsys, caplog):
    def broken_factory(*args, **kwargs):
        raise RuntimeError("decision exploded")

    with caplog.at_level(logging.INFO):
        app = boot(decision_engine_factory=broken_factory)
    out = capsys.readouterr().out
    assert "DEGRADED" in out
    assert "decision engine" in out
    assert app.decision is None
    assert any(
        r.levelno >= logging.ERROR
        and "Failed to initialize decision engine" in r.getMessage()
        for r in caplog.records
    )
    # Green pin: a degraded boot must not raise when stable scenes arrive.
    app.event_bus.publish(
        "StableSceneDetectedEvent",
        {"scene": "Forest", "confidence": 0.9, "votes": 5,
         "timestamp": datetime.now(timezone.utc)},
    )


def test_banner_names_both_degraded_components(boot, capsys):
    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    boot(stabilizer_factory=broken, decision_engine_factory=broken)
    out = capsys.readouterr().out
    assert "DEGRADED" in out
    assert "stabilizer" in out
    assert "decision engine" in out


def test_scene_changed_publish_is_warning_free(boot, caplog):
    # SS-007 D11: the placeholder subscriber keeps v1 publishes warning-free.
    app = boot()
    changes = []
    app.event_bus.subscribe("SceneChangedEvent", changes.append)
    with caplog.at_level(logging.WARNING):
        app.event_bus.publish(
            "StableSceneDetectedEvent",
            {"scene": "Forest", "confidence": 0.9, "votes": 5,
             "timestamp": datetime.now(timezone.utc)},
        )
    assert len(changes) == 1  # red today: the engine is not wired yet
    assert not any("No subscribers" in r.getMessage() for r in caplog.records)
```

Also add one assertion to the existing `test_happy_path_initializes_all_modules` (`:105-114`):

```python
    assert app.decision is not None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/unit/test_bootstrap_boot.py -v`
Expected: the 4 new tests FAIL (no engine wired: `scents` empty; `app.decision` attribute missing → `AttributeError`; banner never names "decision engine"; `changes` empty); all pre-existing tests still PASS.

- [ ] **Step 3: Implement the bootstrap wiring**

`app/bootstrap.py` — four edits:

1. `__init__` — add beside `self.stabilizer = None` (`:25`):

```python
        self.decision = None  # DecisionEngine instance (SS-007)
```

2. `start()` — add the init call after `self.initialize_stabilizer()` (`:44`), and replace the banner block (`:58-61`) with the generalized form (spec D9):

```python
        self.initialize_decision_engine()  # SS-007: after stabilizer
```

```python
        degraded = []
        if self.stabilizer is None:
            degraded.append("stabilizer")
        if self.decision is None:
            degraded.append("decision engine")
        if degraded:
            print(f"\nSceneSense is ready (DEGRADED: {', '.join(degraded)} unavailable).\n")
        else:
            print("\nSceneSense is ready.\n")
```

3. `initialize_event_bus` — add the D11 placeholder after the `ScentTriggered` block (`:132`):

```python
        # Placeholder subscriber: v1 has no SceneChangedEvent consumer yet;
        # without it every transition logs a "No subscribers" warning (SS-007 D11).
        # Remove when the device controller subscribes for real.
        try:
            self.event_bus.subscribe("SceneChangedEvent", lambda data: None)
            self.logger.debug("Subscribed to SceneChangedEvent placeholder")
        except Exception as e:
            self.logger.error(f"Failed to subscribe SceneChangedEvent placeholder: {e}")
```

4. New methods after `initialize_stabilizer` (exact code — mirrors that method's shape, FR7):

```python
    def initialize_decision_engine(self):
        """Initialize decision engine after stabilizer (SS-007 FR7)."""
        try:
            from app.decision.decision_engine import DecisionEngine

            # Subscribe unconditionally so degraded boots (decision=None)
            # ignore stable scene events instead of spamming "no subscribers"
            # warnings (same rationale as the SceneDetectedEvent subscription
            # in initialize_stabilizer).
            self.event_bus.subscribe("StableSceneDetectedEvent", self._handle_stable_scene)

            self.decision = DecisionEngine(
                event_bus=self.event_bus,
                logger=self.logger,
                config=self.config.get("decision", {}),
            )

            self.logger.info("Decision engine initialized")

        except ImportError as e:
            self.logger.error(f"Could not import DecisionEngine: {e}")
            self.decision = None
        except Exception as e:
            self.logger.error(f"Failed to initialize decision engine: {e}", exc_info=True)
            self.decision = None

    def _handle_stable_scene(self, data: dict) -> None:
        """Route stable scenes to the decision engine (no-op when degraded)."""
        if self.decision is not None:
            self.decision.on_stable_scene(data)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest -q`
Expected: PASS — 136 passed (132 + 4 new boot tests). The existing banner tests stay green: happy boot prints `SceneSense is ready.` (no "DEGRADED"), and the stabilizer-degraded test's `"DEGRADED" in out` still matches the generalized banner.

- [ ] **Step 5: Commit**

```bash
git add app/bootstrap.py tests/unit/test_bootstrap_boot.py
git commit -m "feat(bootstrap): wire decision engine with degraded-boot banner (SS-007 T3)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: Integration Tests

Test-only task — the behavior it verifies shipped in Tasks 1–3, so the expected result is PASS; a failure here is a regression to fix in the owning task before proceeding.

**Files:**
- Create: `tests/unit/test_decision_integration.py`

**Interfaces:**
- Consumes: everything prior — `DecisionEngine`, the loader `"decision"` section, `AIEngine.predict_scene()`, `EventBus`.
- Produces: nothing (verification only).

- [ ] **Step 1: Write the integration tests**

```python
"""Decision engine integration: loader config -> engine -> real bus outputs (SS-007 T4)."""

import logging
from datetime import datetime, timezone

from app.ai.ai_engine import AIEngine
from app.decision.decision_engine import DecisionEngine
from app.events.event_bus import EventBus
from config.loader import ConfigLoader


class _StubLogger:
    # EventBus.publish reads logger.level unconditionally (house pattern,
    # test_pipeline_integration.py).
    level = logging.INFO

    def debug(self, message, *args, **extra):
        pass

    def info(self, message, *args, **extra):
        pass

    def warning(self, message, *args, **extra):
        pass

    def error(self, message, *args, **extra):
        pass


def test_placeholder_ai_labels_are_all_mapped():
    # Pin: the placeholder AI's vocabulary stays a subset of the mapping keys,
    # so runtime scent triggers are reachable without real CLIP (SS-007 gate).
    # Real random, 100 draws: an unmapped label would surface with near-certainty
    # (miss probability for one extra label ~ (5/6)^100 ~ 1e-8).
    mapping_keys = set(ConfigLoader().load()["decision"]["scene_mappings"].keys())
    ai = AIEngine(event_bus=None)
    scenes = {ai.predict_scene()[0] for _ in range(100)}
    assert scenes <= mapping_keys


def test_stable_scene_flows_to_both_outputs_real_bus():
    bus = EventBus(_StubLogger())
    changes = []
    scents = []
    bus.subscribe("SceneChangedEvent", changes.append)
    bus.subscribe("ScentTriggered", scents.append)
    engine = DecisionEngine(bus, config=ConfigLoader().load()["decision"])
    bus.subscribe("StableSceneDetectedEvent", engine.on_stable_scene)

    # Forest -> Ocean -> Forest inside the 15s cooldown (real clock, ms-scale
    # test runtime): every transition stands; the second Pine is suppressed.
    for scene in ("Forest", "Ocean", "Forest"):
        bus.publish(
            "StableSceneDetectedEvent",
            {"scene": scene, "confidence": 0.9, "votes": 5,
             "timestamp": datetime.now(timezone.utc)},
        )

    assert [c["current_scene"] for c in changes] == ["Forest", "Ocean", "Forest"]
    assert changes[0]["previous_scene"] is None
    assert [s["scent"] for s in scents] == ["Pine", "SeaBreeze"]
    # Exact payload shapes (FR3/FR4).
    assert set(changes[0].keys()) == {"previous_scene", "current_scene", "timestamp"}
    assert set(scents[0].keys()) == {
        "scene", "scent", "intensity", "duration", "timestamp"
    }
    assert isinstance(scents[0]["timestamp"], datetime)
    assert scents[0]["intensity"] == 0.35
    assert scents[0]["duration"] == 2.0
```

Note: `AIEngine(event_bus=None)` is safe — `predict_scene()` never touches `event_bus`; its INFO log line goes to the module logger (pytest captures console output).

- [ ] **Step 2: Run the integration tests**

Run: `python -m pytest tests/unit/test_decision_integration.py -v`
Expected: PASS — 2 tests. If either fails, the regression lives in Tasks 1–3; fix there before proceeding.

- [ ] **Step 3: Run the full suite**

Run: `python -m pytest -q`
Expected: PASS — 138 passed (117 baseline + 21 new). Known pre-existing flake: `TestPerformance::test_process_latency` fails ~1 run in 5 — re-run once if it hits; never fix it (house ruling).

- [ ] **Step 4: Commit**

```bash
git add tests/unit/test_decision_integration.py
git commit -m "test(decision): real-bus integration — loader config through engine to both outputs (SS-007 T4)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 5: Gates + TASKS.md Hygiene

**Files:**
- Modify: `docs/development/TASKS.md` (4 edits below)

**Interfaces:**
- Consumes: everything prior (the complete, verified branch state).
- Produces: a branch ready for `superpowers:finishing-a-development-branch` (out of this plan's scope).

- [ ] **Step 1: Run the three CI gates locally**

```bash
python -m compileall -q app tests
python -m ruff check --select E9,F63,F7,F82 app tests
python -m pytest -q
```

Expected: compileall silent (exit 0); ruff "All checks passed!"; pytest 138 passed.

- [ ] **Step 2: Ruff-hygiene check on touched files (not CI-gated)**

Run: `python -m ruff check app/decision config/loader.py app/events/events.py tests/unit/decision tests/unit/test_config.py tests/unit/test_decision_integration.py`
Expected: no findings in the new files. `app/bootstrap.py` carries ~10 pre-existing style findings — do NOT fix them (house baseline rule); if the gate subset in Step 1 passes, bootstrap is fine as-is.

- [ ] **Step 3: Update `docs/development/TASKS.md` (4 edits)**

1. Task #7 status block (`:273-275`) — replace `🔴 — next up; designs documented (DECISION_ENGINE.md, SCENT_MAPING.md)` with:
   `🟢 — implemented (SS-007): rule pipeline, per-scent cooldown, mapping table, bus outputs`
2. Current Project Status block (`:84`) — replace `Pipeline wired: capture → AI → stabilizer → bus; decision engine next` with:
   `Pipeline wired end-to-end: capture → AI → stabilizer → decision engine → bus (SS-007)`
3. Task #12 status (`:375`) — replace `117 tests green` with `138 tests green` (keep the rest of the line).
4. Completed Tasks → Implementation (`:601`, after the SS-005 line) — add:
   `🟢 SS-007 Decision engine (2026-12-10) — rule pipeline, per-scent cooldown, mapping table, SceneChangedEvent + ScentTriggered outputs (bus-only)`

- [ ] **Step 4: Commit**

```bash
git add docs/development/TASKS.md
git commit -m "docs(tasks): mark SS-007 decision engine complete

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

- [ ] **Step 5: Manual acceptance run (spec Success Criteria)**

Run `python -m app.main` for ~60–90 seconds in a real terminal. Expected: placeholder AI cycles scenes (labels match mapping keys 1:1), so `Scene changed:` and `Scent triggered:` INFO lines appear in the console, with cooldown suppressing repeats within 15 s; no ERROR records; Ctrl+C exits cleanly (code 0 — the sliced-wait fix from PR #14). This step is human-verified (the controller reports the observed log lines); it is the last gate before integration.