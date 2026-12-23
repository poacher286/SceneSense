STATUS: APPROVED

# Mixture Decision Semantics (SS-012) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the decision layer above SS-011's active-scene set mixture-aware in its outputs: intensity scales with scene presence, competing scents arbitrate by priority with recoverable deferral, and dominance drift beyond a margin band re-announces.

**Architecture:** Three additive extensions on the shipped pipeline — (1) a config surface (three tuning keys + optional mapping `priority`), (2) stabilizer dominance-drift emission with anchor hysteresis, carrying new `dominance_shift` / `enter_threshold` payload fields, (3) decision-engine intensity modulation, priority ordering, and a bounded pending list with a direct re-fire scent channel. The AI engine, published scores, enter/exit thresholds, SerialController, and the wire protocol are untouched.

**Tech Stack:** Python 3.12; stdlib + existing dependencies; pytest (score-stream unit tests, real-bus integration test).

**Spec:** `docs/superpowers/specs/2026-12-23-mixture-decision-semantics-design.md` (approved by the owner 2026-12-23)

**Branch:** `docs/mixture-decision-semantics` — spec (committed), this plan, and the implementation ride together; open PR #84 carries all of it. Do not open a second PR.

## Global Constraints

- Python 3.12; stdlib + existing deps only (numpy / opencv-python / mss / PyYAML / PySide6) — no new dependencies.
- Untouched: AI engine, prompts, published score vector, enter/exit thresholds (0.35 / 0.20), `SerialController`, `SCENT_TO_CARTRIDGE`, wire protocol.
- Config additions sync `DEFAULT_CONFIG` (config/loader.py) and `config.yaml` — the drift-guard test enforces.
- Stabilizer and decision engine stay single-threaded, event-driven, non-blocking; no new threads or timers.
- `tests/integration/test_performance_budget.py` stays green.
- SS-011 anti-flicker contract: alternating boundary noise → zero events (`test_alternating_confident_noise_emits_no_events` survives UNCHANGED).
- Sanctioned test migration: exactly four shipped tests may change their exact event lists — `test_rank_flip_inside_set_emits_nothing`, `test_crossfade_events` (Task 3), `test_shared_cooldown_spans_primary_and_secondaries`, `test_menu_reentry_within_cooldown_fires_scene_change_not_scent` (Task 6). No other shipped test may change.
- Calibration assets at `C:/Users/poach/scenesense-calibration/` are LOCAL-ONLY — never committed. Calibration harness scripts live in that directory (local), are passed paths as arguments, and any Python reading them runs with `-I` from outside that directory.
- Every commit ends with the trailer `Co-Authored-By: Claude Code <noreply@anthropic.com>`. CI gates before PR: `ruff check .` and `ruff format --check --exclude docs .`.

## File Structure

| File | Responsibility |
|------|----------------|
| `config/loader.py` (modify) | Three new validated keys (`stabilizer.dominance_margin`, `decision.intensity_floor`, `decision.intensity_saturation`) + optional mapping `priority` rule |
| `config.yaml` (modify) | Mirror of the three new keys |
| `app/domain/scene.py` (modify) | `StableSceneDetectedEvent.dominance_shift: bool = False` |
| `app/stabilizer/scene_stabilizer.py` (modify) | Drift emission + anchor tracking; payload gains `dominance_shift` and `enter_threshold` |
| `app/decision/decision_engine.py` (modify) | Presence-scaled intensity, priority ordering, pending/deferral with direct re-fire channel, active-set replica |
| `app/events/events.py` (modify) | `ScentTriggered` docstring: optional `presence` payload key |
| `app/bootstrap.py` (maybe modify) | Fallback default dict in `initialize_stabilizer` — sync ONLY if it mirrors stabilizer keys (check in Task 3) |
| `tests/unit/config/test_loader.py` (modify) | New-key validation + defaults tests |
| `tests/unit/stabilizer/test_scene_stabilizer.py` (modify) | Drift tests + two sanctioned migrations |
| `tests/unit/decision/test_decision_engine.py` (modify) | Modulation / priority / deferral tests + two sanctioned migrations |
| `tests/integration/test_ss012_decision_semantics.py` (create) | Stabilizer → real EventBus → engine wiring |
| `docs/implementation/{CONFIGURATION,SCENE_STABILIZER,DECISION_ENGINE,EVENT_PROCESSING,SCENT_MAPING}.md` (modify) | Knowledge-doc updates (Task 9) |
| `C:/Users/poach/scenesense-calibration/harness/ss012_calibrate.py` (create, LOCAL-ONLY) | Calibration harness (Task 8) |

## Review Focus

Input classes the spec implies that a task's tests must pin (each line's test lives in the owning task):

1. Clear → re-entry with a stale drift anchor: after the empty-set clear, re-entry publishes exactly one set-change event and no drift — the anchor resets. (Task 3: `test_clear_then_reentry_no_stale_drift`)
2. Pended scene exits and re-enters within one cooldown window: the expired entry leaves no zombie; the fresh suppression pends anew and fires exactly once after the cooldown lifts. (Task 6: `test_pended_scene_exit_reentry_no_zombie`)
3. Degenerate saturation config (`intensity_saturation <= ramp start`): the engine returns a defined scale, never a ZeroDivisionError. (Task 4: `test_degenerate_saturation_guard`)
4. Legacy/manual stable payload without `enter_threshold`: the engine falls back to the shipped 0.35 default instead of crashing. (Task 4: `test_payload_without_enter_threshold_falls_back`)
5. Drift exclusivity: a window update that changes the active set never ALSO publishes a drift event (drift check runs only when `entered` and `exited` are both empty). (Task 3: `test_set_change_and_drift_are_exclusive`)

---

### Task 1: Config surface — three tuning keys + mapping priority

**Files:**
- Modify: `config/loader.py`
- Modify: `config.yaml`
- Test: `tests/unit/config/test_loader.py`

**Interfaces:**
- Consumes: nothing (first task).
- Produces: `DEFAULT_CONFIG["stabilizer"]["dominance_margin"] == 0.10`, `DEFAULT_CONFIG["decision"]["intensity_floor"] == 0.6`, `DEFAULT_CONFIG["decision"]["intensity_saturation"] == 0.75`; mapping entries may carry an optional `priority` int (default 0 when absent). Tasks 3, 4, 5, 6 consume these exact names and defaults.

- [ ] **Step 1: Write the failing tests**

In `tests/unit/config/test_loader.py`, follow the file's existing ConfigError-test pattern (load with a bad overlay, assert the message names the key path):

```python
def test_ss012_defaults_present():
    assert DEFAULT_CONFIG["stabilizer"]["dominance_margin"] == 0.10
    assert DEFAULT_CONFIG["decision"]["intensity_floor"] == 0.6
    assert DEFAULT_CONFIG["decision"]["intensity_saturation"] == 0.75

def test_ss012_validation_rejects_bad_values():
    # one case per key, mirroring the existing threshold-validation tests:
    # stabilizer.dominance_margin non-number and out of 0..1
    #   -> ConfigError matching "stabilizer.dominance_margin: must be a number 0..1"
    # decision.intensity_floor non-number and out of 0..1
    #   -> ConfigError matching "decision.intensity_floor: must be a number 0..1"
    # decision.intensity_saturation non-number and out of 0..1
    #   -> ConfigError matching "decision.intensity_saturation: must be a number 0..1"
```

Priority validation test (in the same file or `tests/unit/decision/test_decision_engine.py`, following whichever already tests `_entry_problem` skips):

```python
def test_mapping_priority_must_be_int():
    # a mapping entry {"scent": "Pine", "priority": "high"} and one with
    # {"scent": "Pine", "priority": True} are BOTH rejected: the scene is
    # skipped with a warning naming the entry and "priority".
    # {"scent": "Pine", "priority": 2} is accepted.
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/unit/config/test_loader.py -v -k ss012` and the priority test
Expected: FAIL with KeyError / no warning raised (keys and rule do not exist yet)

- [ ] **Step 3: Implement**

- `config/loader.py` DEFAULT_CONFIG: add to the `"stabilizer"` dict `"dominance_margin": 0.10,  # dominance-drift band δ (SS-012; calibration-tentative)` after `scene_exit_threshold`; add to the `"decision"` dict `"intensity_floor": 0.6,  # presence-scale floor (SS-012; calibration-tentative)` and `"intensity_saturation": 0.75,  # presence scale reaches 1.0 here (SS-012; calibration-tentative)`.
- Validation: in the stabilizer block, mirror the `scene_enter_threshold` pattern exactly (`_is_number` + `0 <= x <= 1`) with message `stabilizer.dominance_margin: must be a number 0..1 (got {x!r})`; same for the two decision keys with their dotted names.
- `decision_engine.py` `_entry_problem` (static method — no access to loader helpers, use inline checks):

```python
priority = entry.get("priority")
if priority is not None and (not isinstance(priority, int) or isinstance(priority, bool)):
    return f"priority must be an integer, got {priority!r}"
```

- `config.yaml`: mirror the three keys under `stabilizer:` and `decision:` with the same one-line comments (drift guard enforces).
- Check whether `config/loader.py` separately validates `scene_mappings` entries at load time (`grep -n "scene_mappings" config/loader.py`): if yes, add the priority rule there in the file's existing message style; if no, the engine-side rule above is the only one.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/unit/config/ tests/unit/decision/test_decision_engine.py -v`
Expected: PASS, including the pre-existing drift-guard test (`yaml.safe_load(config.yaml) == DEFAULT_CONFIG`).

- [ ] **Step 5: Commit**

```bash
git add -- config/loader.py config.yaml tests/unit/config/test_loader.py app/decision/decision_engine.py
git commit -m "feat: SS-012 config surface — dominance_margin, intensity_floor, intensity_saturation, mapping priority

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- config/loader.py config.yaml tests/unit/config/test_loader.py app/decision/decision_engine.py
```

---

### Task 2: Event payload fields — `dominance_shift` + `enter_threshold`

**Files:**
- Modify: `app/domain/scene.py`
- Modify: `app/stabilizer/scene_stabilizer.py` (payload construction only)
- Modify: `app/events/events.py` (docstring only)
- Test: `tests/unit/stabilizer/test_scene_stabilizer.py`

**Interfaces:**
- Consumes: nothing new from Task 1.
- Produces: every `StableSceneDetectedEvent` bus payload dict carries `"dominance_shift": bool` (False on set-change events) and `"enter_threshold": float` (the stabilizer's configured enter value); the dataclass carries `dominance_shift: bool = False`. Tasks 3, 4, 7 consume these exact keys.

- [ ] **Step 1: Write the failing test**

```python
def test_payload_carries_dominance_shift_and_enter_threshold():
    st = _st()
    frames = [_vec(Forest=0.9)] * 3
    ev = None
    for f in frames:
        ev = st.process(f) or ev
    assert ev is not None and ev.dominance_shift is False
    published = [d for name, d in st.event_bus.published if name == "StableSceneDetectedEvent"]
    assert published[-1]["dominance_shift"] is False
    assert published[-1]["enter_threshold"] == 0.35
```

Also assert a manually constructed `StableSceneDetectedEvent(primary=None, entered=(), exited=(), scores={})` defaults `dominance_shift` to False.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/stabilizer/test_scene_stabilizer.py -v -k dominance_shift`
Expected: FAIL (dataclass has no field; payload dict lacks the keys)

- [ ] **Step 3: Implement**

- `app/domain/scene.py`: add `dominance_shift: bool = False` as the last field of `StableSceneDetectedEvent` (after `timestamp`; it has a default, so ordering is safe).
- `app/stabilizer/scene_stabilizer.py`: in the payload dict built in `process()` (the one carrying `primary`/`scene`/`confidence`), add `"dominance_shift": event.dominance_shift` and `"enter_threshold": self.enter_threshold`.
- `app/events/events.py`: extend the `ScentTriggered` docstring's payload list with `"presence"` (optional float 0..1 — presence scale at fire time, SS-012). Docstring only; the dataclass itself is NOT the bus contract and stays as-is.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/unit/stabilizer/ tests/unit/test_events.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add -- app/domain/scene.py app/stabilizer/scene_stabilizer.py app/events/events.py tests/unit/stabilizer/test_scene_stabilizer.py
git commit -m "feat: SS-012 payload fields — dominance_shift flag and enter_threshold carrier

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- app/domain/scene.py app/stabilizer/scene_stabilizer.py app/events/events.py tests/unit/stabilizer/test_scene_stabilizer.py
```

---

### Task 3: Stabilizer dominance-drift emission

**Files:**
- Modify: `app/stabilizer/scene_stabilizer.py`
- Modify: `app/bootstrap.py` (ONLY if its `initialize_stabilizer` fallback dict mirrors stabilizer keys — check first)
- Test: `tests/unit/stabilizer/test_scene_stabilizer.py`

**Interfaces:**
- Consumes: `stabilizer.dominance_margin` (Task 1); payload fields (Task 2).
- Produces: drift events — `StableSceneDetectedEvent` with `dominance_shift=True`, `entered=()`, `exited=()`, `primary` = window-top active label; anchor semantics (`_anchor`) as specified below. Tasks 6, 7 consume drift events.

The rule (from the spec): when a window update leaves the active set unchanged (`entered` and `exited` both empty), the set is non-empty, and the window-top active label `top != anchor` with `avg[top] >= avg[anchor] + dominance_margin`, publish a drift event with primary=top and re-anchor to top. Set-change emissions re-anchor to their primary; a primary-None (clear) emission re-anchors to None.

- [ ] **Step 1: Write the failing tests**

New class in `tests/unit/stabilizer/test_scene_stabilizer.py` (helpers `_st`, `_vec`, MockEventBus exist):

```python
class TestDominanceDrift:
    def test_crossing_band_emits_drift_once(self):
        st = _st()
        for _ in range(3): st.process(_vec(Forest=0.60, Rain=0.55))   # Forest enters
        ev = st.process(_vec(Forest=0.60, Rain=0.71))                  # 0.71 >= 0.60+0.10
        assert ev is not None and ev.dominance_shift is True
        assert ev.primary == "Rain" and ev.entered == () and ev.exited == ()
        assert st.process(_vec(Forest=0.60, Rain=0.72)) is None       # anchor moved to Rain

    def test_within_band_flip_emits_nothing(self):
        st = _st()
        for _ in range(3): st.process(_vec(Forest=0.60, Rain=0.55))
        for _ in range(3): assert st.process(_vec(Forest=0.60, Rain=0.65)) is None  # 0.65 < 0.70

    def test_anchor_ratchets_on_each_drift(self):
        # Forest 0.60 anchor -> Rain drifts to 0.71 (anchor=Rain) ->
        # Forest rises to 0.75: 0.75 < 0.71+0.10 -> nothing;
        # Forest 0.85: >= 0.81 -> drift back to Forest.

    def test_clear_then_reentry_no_stale_drift(self):   # Review Focus 1
        # Forest enters, then all frames drop below exit (clear event, primary None),
        # then Rain enters: exactly ONE set-change event on re-entry, no drift event.

    def test_set_change_and_drift_are_exclusive(self):   # Review Focus 5
        # A window update in which a label exits publishes the set-change event
        # and nothing else; the drift check runs only when entered/exited are empty.
```

Migration 1 — `test_rank_flip_inside_set_emits_nothing` (line ~114): keep the name and intent (a rank flip inside the set publishes nothing), but constrain the flip's score gap to stay inside the δ band (e.g. values within 0.10 of each other); note the δ-band dependency in the docstring. If the current values already cross δ, adjust them.

Migration 2 — `test_crossfade_events` (line ~184): run the test, record the new event list (bounded drift publications now interleave with the set-change emissions), and assert the full list including each event's `dominance_shift` flag. The set-change emissions themselves must be unchanged.

`test_alternating_confident_noise_emits_no_events` must survive untouched (the active set stays empty, so the drift check never runs).

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/unit/stabilizer/test_scene_stabilizer.py -v`
Expected: new drift tests FAIL (no drift emission exists); migrations fail against current behavior only if the old assertions conflict — adjust per Step 1, never by weakening an assertion.

- [ ] **Step 3: Implement**

In `SceneStabilizer`:
- `__init__`: `self.dominance_margin = float(config.get("dominance_margin", 0.10))` and `self._anchor: str | None = None`.
- `process()`: after computing `entered`/`exited`:
  - If either is non-empty → existing set-change path; after building the event set `self._anchor = event.primary` (None when the set empties); publish with `"dominance_shift": False`; return.
  - Else (set unchanged) and `len(self._window) >= self.window_len` and `self._active` and `self._anchor is not None` and `self._anchor in self._active`: compute `avg` (window averages, as the set-change path does); `top = max(self._active, key=lambda l: (avg.get(l, 0.0), l))`; if `top != self._anchor` and `avg.get(top, 0.0) >= avg.get(self._anchor, 0.0) + self.dominance_margin`: build the event with `primary=top, entered=(), exited=(), scores=avg, dominance_shift=True`, set `self._anchor = top`, publish the payload (with `"dominance_shift": True, "enter_threshold": self.enter_threshold`), invoke `on_stable_change`, return the event.
  - Otherwise return None.
- Check `app/bootstrap.py` `initialize_stabilizer` (line ~203): if its `default_config` fallback dict enumerates stabilizer keys, add `"dominance_margin": 0.10` to it; if it does not mirror keys, leave bootstrap untouched.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/unit/stabilizer/ -v`
Expected: PASS including both migrations and the untouched noise test.

- [ ] **Step 5: Commit**

```bash
git add -- app/stabilizer/scene_stabilizer.py app/bootstrap.py tests/unit/stabilizer/test_scene_stabilizer.py
git commit -m "feat: SS-012 stabilizer dominance-drift emission with anchor hysteresis

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- app/stabilizer/scene_stabilizer.py app/bootstrap.py tests/unit/stabilizer/test_scene_stabilizer.py
```

(If bootstrap needed no change, drop it from the add/commit paths.)

---

### Task 4: Decision-engine intensity modulation

**Files:**
- Modify: `app/decision/decision_engine.py`
- Test: `tests/unit/decision/test_decision_engine.py`

**Interfaces:**
- Consumes: `decision.intensity_floor`, `decision.intensity_saturation` (Task 1); payload `enter_threshold` (Task 2).
- Produces: `_presence_scale(self, scene: str, scores: dict, ramp_start: float) -> float` and `_effective_intensity(self, base: float, scale: float) -> float` (exact signatures below); every `ScentTriggered` payload carries `"presence": float` and an effective `intensity`. Tasks 5, 6, 7 consume these.

- [ ] **Step 1: Write the failing tests**

Using the file's existing fixtures (`make_engine`, `FakeClock`, event payload dicts):

```python
def test_presence_scale_endpoints():
    # payload scores {"Rain": 0.35}, enter_threshold 0.35, floor 0.6, saturation 0.75,
    # mapping Rain intensity 0.45 -> scale 0.0, intensity == 0.45*0.6 == 0.27,
    # published payload presence == 0.0
    # payload scores {"Rain": 0.75} -> scale 1.0, intensity == 0.45, presence == 1.0
    # payload scores {"Rain": 0.55} -> scale 0.5, intensity == 0.45*(0.6+0.4*0.5) == 0.36

def test_presence_key_bounded_on_every_fire():
    # primary and secondary fires both publish 0.0 <= presence <= 1.0

def test_degenerate_saturation_guard():   # Review Focus 3
    # config intensity_saturation 0.30 (<= ramp start 0.35):
    # scores at/above ramp -> scale 1.0; below -> 0.0; no exception

def test_payload_without_enter_threshold_falls_back():   # Review Focus 4
    # legacy payload dict without the key -> ramp start 0.35 (module constant),
    # engine fires with the documented default and does not crash
```

Existing tests asserting exact `intensity` values in published payloads will change expectations — they are covered by the sanctioned-migration rule ONLY if they assert the OLD static intensity on a fire; check each: tests that fire with scores below ramp start now see `base*floor`. Update them to the modulated values and note the change in the test docstring; if a test would need scores ABOVE the current values to keep its old number, prefer adjusting the config (floor=1.0 in that test's engine config makes modulation an identity) over changing assertions — record which route each test took.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/unit/decision/test_decision_engine.py -v`
Expected: new tests FAIL (no `presence` key, static intensity)

- [ ] **Step 3: Implement**

Module constant: `_DEFAULT_RAMP_START = 0.35  # mirrors the shipped stabilizer.scene_enter_threshold; the event payload value wins (SS-012 single source of truth)`.

```python
def _presence_scale(self, scene: str, scores: dict, ramp_start: float) -> float:
    saturation = float(self.config["intensity_saturation"])
    avg = float(scores.get(scene, 0.0))
    denom = saturation - ramp_start
    if denom <= 0:
        return 1.0 if avg >= ramp_start else 0.0
    return max(0.0, min(1.0, (avg - ramp_start) / denom))

def _effective_intensity(self, base: float, scale: float) -> float:
    floor = float(self.config["intensity_floor"])
    return base * (floor + (1.0 - floor) * scale)
```

In `on_stable_scene`: extract `ramp_start = data.get("enter_threshold")`; if it is not an `int`/`float` (or is a `bool`), use `_DEFAULT_RAMP_START`. In BOTH fire paths replace `resolved["intensity"]` in the published payload with the effective value and add `"presence": scale` (scale computed from the event's `scores`). Log lines carry the effective intensity as today.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/unit/decision/ tests/integration/ -v`
Expected: PASS (integration payload assertions updated per Step 1's migration rule)

- [ ] **Step 5: Commit**

```bash
git add -- app/decision/decision_engine.py tests/unit/decision/test_decision_engine.py tests/integration/
git commit -m "feat: SS-012 presence-scaled intensity in the decision engine

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- app/decision/decision_engine.py tests/unit/decision/test_decision_engine.py tests/integration/
```

---

### Task 5: Priority ordering for competing fires

**Files:**
- Modify: `app/decision/decision_engine.py`
- Test: `tests/unit/decision/test_decision_engine.py`

**Interfaces:**
- Consumes: mapping `priority` (Task 1).
- Produces: `_priority(self, scene: str) -> int` (mapping value when it is an int, else 0); secondary fire order becomes (priority desc, score desc, name asc). Task 6's re-evaluation ordering consumes `_priority`.

- [ ] **Step 1: Write the failing test**

```python
def test_priority_beats_score_order():
    # engine config scene_mappings: Rain {"scent": "Petrichor", "priority": 1, ...},
    # Forest {"scent": "Pine", "priority": 0, ...}; one event with both entering,
    # Forest scoring higher -> published ScentTriggered order is Rain, then Forest.
    # Tie on priority -> score desc; tie on both -> name asc.
    # With NO priority keys anywhere, shipped order (score desc, name asc) is
    # unchanged -- existing tests must pass untouched.
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/decision/test_decision_engine.py -v -k priority`
Expected: FAIL (order still score-desc)

- [ ] **Step 3: Implement**

```python
def _priority(self, scene: str) -> int:
    entry = self._mappings.get(scene) or {}
    p = entry.get("priority")
    return p if isinstance(p, int) and not isinstance(p, bool) else 0
```

Secondary sort key becomes `lambda s: (-self._priority(s), -scores.get(s, 0.0), s)`. The primary path is unchanged (primary always fires first when it fires).

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/unit/decision/ -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add -- app/decision/decision_engine.py tests/unit/decision/test_decision_engine.py
git commit -m "feat: SS-012 priority ordering for competing scent fires

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- app/decision/decision_engine.py tests/unit/decision/test_decision_engine.py
```

---

### Task 6: Deferral — bounded pending list with a direct re-fire channel

**Files:**
- Modify: `app/decision/decision_engine.py`
- Test: `tests/unit/decision/test_decision_engine.py`

**Interfaces:**
- Consumes: `_presence_scale`/`_effective_intensity` (Task 4), `_priority` (Task 5).
- Produces: engine internals `_pending: list[dict]` (entries `{"scene", "scent"}`, cap `PENDING_MAX = 8`), `_active_scenes: set[str]` replica, `_add_pending(scene, scent)`, `_consume_pending(scene)`, `_reevaluate_pending(data)`. Task 7 pins these end-to-end.

Plan ruling (deviation recorded): the spec stores "scene + scent + resolved values" per pending entry; this plan refines it to store scene + scent at pend time and RE-RESOLVE the mapping at fire time (freshness wins if a mapping changed; the entry's stored scent is what cooldown is checked against first, then the re-resolved scent). Also new invariant: ANY successful fire of a scene consumes that scene's pending entry (no late duplicate after a legitimate fire).

- [ ] **Step 1: Write the failing tests**

```python
def test_suppressed_secondary_pends_and_refires_later():
    # shared-scent mappings (Ocean and Rain -> "Petrichor"): Rain fires at t0;
    # Ocean enters as secondary at t0+5 -> suppressed -> pended;
    # clock advances past cooldown; any later stable event ->
    # Petrichor for Ocean fires via the direct channel: ScentTriggered published,
    # NO SceneChangedEvent for it.

def test_pended_scene_exit_reentry_no_zombie():   # Review Focus 2
    # pended scene exits (entry expires), re-enters within cooldown (suppressed
    # again -> fresh entry), cooldown lifts -> fires EXACTLY ONCE.

def test_pending_clears_on_empty_set():
    # menu clear wipes the pending list (existing clear-path behavior extended).

def test_one_entry_per_scene_replacement():
    # the same scene suppressed twice pends ONE entry (updated in place).

def test_cap_drops_oldest():
    # monkeypatch app.decision.decision_engine.PENDING_MAX = 3; pend 4 scenes;
    # the first is dropped, the last 3 remain.

def test_successful_fire_consumes_entry():
    # a pended scene fires via the primary path -> entry gone -> no late
    # duplicate fire after the cooldown lifts.

def test_reevaluation_order_priority_then_insertion():
    # two eligible entries with different priorities fire priority-desc;
    # equal priorities fire in insertion (FIFO) order.
```

Migration 1 — `test_menu_reentry_within_cooldown_fires_scene_change_not_scent` (line ~406): the moment-of-suppression assertions stay EXACTLY as they are (SceneChanged fires, no scent at the moment); add that the scene is now pended, and (new behavior) that a later event after the cooldown lifts produces the deferred ScentTriggered.

Migration 2 — `test_shared_cooldown_spans_primary_and_secondaries` (line ~374): same treatment — suppression-at-the-moment assertions unchanged; add the pendency + later re-fire assertions.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/unit/decision/test_decision_engine.py -v`
Expected: new tests FAIL (suppressions still drop silently)

- [ ] **Step 3: Implement**

Module constant `PENDING_MAX = 8  # bounded pending list (SS-012 spec: cap ~8, oldest dropped on overflow)`. In `__init__`: `self._pending: list[dict] = []`, `self._active_scenes: set[str] = set()`.

In `on_stable_scene`, after payload validation:
1. Replica update: `self._active_scenes = (self._active_scenes - set(data.get("exited") or [])) | set(entered)`.
2. Expiry: `self._pending = [p for p in self._pending if p["scene"] in self._active_scenes]`.
3. In the existing `primary is None` clear block: add `self._pending.clear()` and `self._active_scenes.clear()` before the early return.
4. Every cooldown-suppressed fire (primary path AND secondary path) calls `_add_pending(scene, scent)` instead of dropping: `_add_pending` updates an existing entry for the same scene in place, else appends; on overflow (len >= PENDING_MAX) drop index 0 first.
5. Every SUCCESSFUL fire (primary, secondary, or re-fire) calls `_consume_pending(scene)`.
6. At the end of a non-clear event: `_reevaluate_pending(data)` — snapshot eligible entries (`scene in self._active_scenes`), sort by `-self._priority(scene)` (stable → insertion order within equal priority), and for each: re-resolve the mapping; if `_cooldown_active(scent, now)` skip (stays pending); else publish `ScentTriggered` with the fresh intensity/presence/duration (Task 4 helpers, scores from THIS event's payload), anchor `_last_scent_emit[scent] = now`, log `Scent re-fired (deferred): ...`, and consume the entry.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/unit/decision/ tests/integration/ -v`
Expected: PASS including both migrations

- [ ] **Step 5: Commit**

```bash
git add -- app/decision/decision_engine.py tests/unit/decision/test_decision_engine.py tests/integration/
git commit -m "feat: SS-012 deferral — bounded pending list with direct re-fire channel

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- app/decision/decision_engine.py tests/unit/decision/test_decision_engine.py tests/integration/
```

---

### Task 7: Integration — drift and deferral through the real bus

**Files:**
- Create: `tests/integration/test_ss012_decision_semantics.py`

**Interfaces:**
- Consumes: everything from Tasks 1–6. Produces: nothing (verification only).

These tests pin the cross-task wiring through a real `EventBus` + real `SceneStabilizer` + real `DecisionEngine` (no devices; assert on bus publishes). Written after the implementation tasks: a failure here means a wiring bug in the owning task (fix there, TDD), a pass is the regression pin.

- [ ] **Step 1: Write the tests**

```python
def test_drift_event_flows_scene_change_and_scent_through_bus():
    # score stream: Forest 0.60 stabilizes; Rain climbs past the δ band;
    # assert the bus sees a StableSceneDetectedEvent with dominance_shift True,
    # then SceneChangedEvent Forest->Rain, then a ScentTriggered for Rain
    # (Petrichor, effective intensity per its score, presence key present).

def test_presence_modulation_end_to_end():
    # weak presence (Rain 0.40) vs strong presence (Rain 0.80) streams ->
    # published intensities differ in the right direction and both carry
    # presence within 0..1.

def test_deferral_refires_through_real_bus():
    # suppressed fire pends; a later bus event after cooldown ->
    # ScentTriggered published with NO accompanying SceneChangedEvent.
```

- [ ] **Step 2: Run tests**

Run: `python -m pytest tests/integration/test_ss012_decision_semantics.py -v`
Expected: PASS — any failure is a wiring bug in Tasks 1–6; fix it there with its own failing test first.

- [ ] **Step 3: Commit**

```bash
git add -- tests/integration/test_ss012_decision_semantics.py
git commit -m "test: SS-012 integration — drift and deferral through the real event bus

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- tests/integration/test_ss012_decision_semantics.py
```

---

### Task 8: Calibration run (local, unattended, never committed)

**Files:**
- Create (LOCAL-ONLY): `C:/Users/poach/scenesense-calibration/harness/ss012_calibrate.py`
- Modify (committed): `config/loader.py`, `config.yaml` — only if calibration moves the tentative defaults.

**Interfaces:**
- Consumes: the shipped pipeline (real `SceneStabilizer` + `DecisionEngine`), recorded score vectors at `C:/Users/poach/scenesense-calibration/scores_warmrej5_b32_warmrej5.json`, labels at `labels_reground.json`.
- Produces: chosen δ / floor / saturation constants (landed or confirmed as tentative) + recorded numbers for the PR body / decision record at merge.

- [ ] **Step 1: Write the harness** (local directory; run it from elsewhere with `python -I <script> <paths-as-arguments>`; it may import the repo via `sys.path` insert like `scripts/ai_smoke.py`)

The harness replays score streams through the real stabilizer+engine (in-process, no display):
1. **Target 1 (within-scene wobble):** for each of the five labels, build a multi-asset sequence by concatenating the recorded score vectors of that label's labeled assets (3+ frames each); replay; assert ZERO drift publications per sequence.
2. **Target 2 (dominance crossing):** crossfade replays — score-vector linear interpolation between two assets' vectors AND (optionally, torch available locally) image crossfades through the real `AIEngine`; assert set-change emissions as today plus bounded drift publications (no drift storm: count them).
3. **Target 3 (intensity ordering):** presence scales across GT assets are monotonic in score; an overlay-heavy asset (e.g. forest.jpg with sink mass) is not unfairly crushed versus same-scene non-overlay assets — report the numbers, judge against the spec's intent.
4. **Target 4 (scores untouched):** recompute the scoring pass and assert sums are byte-identical to `scores_warmrej5_b32_warmrej5.json` (the AI path is untouched by design; the harness proves it).

- [ ] **Step 2: Run unattended; select constants**

Run the harness; choose δ, floor, saturation satisfying targets 1–3 (prefer the tentative values unless measurement says otherwise). δ must keep within-scene wobble inside the band AND let genuine crossfade shifts cross — record both margins.

- [ ] **Step 3: Land the constants**

If they differ from the tentative defaults: update `config/loader.py` + `config.yaml` (drift test green) and re-run `python -m pytest tests/unit/config tests/unit/stabilizer -v`. Record the chosen numbers and the four target outcomes for the PR body (do NOT commit them to any repo file beyond the config defaults themselves).

- [ ] **Step 4: Commit (only if constants changed)**

```bash
git add -- config/loader.py config.yaml
git commit -m "feat: SS-012 calibration landed constants

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- config/loader.py config.yaml
```

---

### Task 9: Knowledge docs

**Files:**
- Modify: `docs/implementation/CONFIGURATION.md`, `docs/implementation/SCENE_STABILIZER.md`, `docs/implementation/DECISION_ENGINE.md`, `docs/implementation/EVENT_PROCESSING.md`, `docs/implementation/SCENT_MAPING.md`

**Interfaces:** Consumes Tasks 1–8 (documents what shipped). Produces: nothing.

- [ ] **Step 1: Update the five docs**

- `CONFIGURATION.md`: the three new keys (ranges, tentative defaults, "calibration-tentative — chosen by the Task 8 run" note), the optional mapping `priority`, and the new payload keys where payloads are described.
- `SCENE_STABILIZER.md`: the drift rule, anchor hysteresis, and the `dominance_shift`/`enter_threshold` payload fields; note the amendment of SS-011's "rank flips publish nothing" rule (owner-sanctioned, δ-bounded).
- `DECISION_ENGINE.md`: intensity modulation formula (with the degenerate guard), priority ordering, and the deferral lifecycle (pend → expiry → direct re-fire channel, no dedup/SceneChanged on re-fire, consumption on any successful fire).
- `EVENT_PROCESSING.md`: the payload contract additions.
- `SCENT_MAPING.md`: the `priority` key row.
- Also fix in passing ONLY if already touched by this plan's doc edits: nothing pre-existing (the `minimum_votes` phantom-key docs-hygiene item stays parked — out of scope).

- [ ] **Step 2: Commit**

```bash
git add -- docs/implementation/
git commit -m "docs: SS-012 knowledge docs — drift emission, intensity modulation, priority and deferral

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- docs/implementation/
```

---

### Task 10: User-present display session (throwaway harness, not committed)

**Files:**
- Create (throwaway, job tmp — NOT committed): crossfade/mixed-scene replay harness

**Interfaces:** Consumes the shipped branch. Produces: observations for the PR body / decision record.

- [ ] **Step 1: Build the throwaway harness** in `C:/Users/poach/.claude/jobs/<job>/tmp/` — replays image crossfades and mixed-scene sequences on screen while the app runs with `simulation: true`, logging bus events and SimulatedTransport commands (SS-011 precedent).
- [ ] **Step 2: Run the session WITH the owner present**: observe a forest→rain crossfade (drift + Goal-4 fire), a menu return within cooldown (SceneChanged, no immediate scent, deferred re-fire), and intensity difference between weak and strong presence. Record observations.
- [ ] **Step 3: Fix anything observed wrong** through its own failing test first (TDD), then re-run the affected scenario.

---

## Closing verification (after Task 10, before the review package)

- [ ] Full suite: `python -m pytest` — known intermittent `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency`: if it fails, report by name, re-run once, never weaken.
- [ ] `ruff check .` and `ruff format --check --exclude docs .` clean (apply `ruff format` if needed, separate commit).
- [ ] Coverage floor 87 respected (CI runs the coverage gate; check the workflow's invocation).
- [ ] `tests/integration/test_performance_budget.py` green.
- [ ] Whole-branch review (fresh reviewer) per the execution skill, then the house scenesense-pm review before merge-ready.