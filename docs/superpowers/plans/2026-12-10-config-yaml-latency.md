# Config YAML + Latency Quick-Win Implementation Plan (SS-008)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make configuration real (optional `config.yaml` overlaid on code defaults, fail-fast validation), enforce `minimum_votes` in the stabilizer, and raise the default `capture_fps` to 10 with an arithmetic proof of the <500 ms vote-phase budget.

**Architecture:** `ConfigLoader` becomes a two-layer system: module-level `DEFAULT_CONFIG` overlaid by an optional repo-root `config.yaml` (recursive merge, CWD-independent), then validated fail-fast (`ConfigError`). `SceneStabilizer.process()` gains a vote-count gate before publishing. `DecisionEngine._resolve_scent` closes the explicit-`None` semantics. A shipped `config.yaml` is drift-guarded by a sync test against `DEFAULT_CONFIG`.

**Tech Stack:** Python 3.12, PyYAML 6.0.3 (already pinned — no new dependencies), stdlib `logging`/`pathlib`/`copy`, pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-10-config-yaml-latency-design.md` (approved 2026-12-10; decisions D1-D9, requirements FR1-FR10)

## Global Constraints

- PyYAML 6.0.3 is the only config-parsing dependency; it is already in `requirements.txt`. No new packages, no locks, no new threads.
- `capture_fps` default is **10** everywhere it appears as a default: loader `DEFAULT_CONFIG`, the `app/bootstrap.py:295` fallback (`config.get("capture_fps", 5)` → `10`), and the `CLAUDE.md:109` example.
- Validation: invalid value → `ConfigError(ValueError)` raised at load; message contains the dotted key path and the reason. Unknown keys → `logger.warning`, never fatal. Fixed check order: `capture_fps`, `serial_port`, `ai_model`, `logging_config`, `stabilizer`, `decision`; the first violation raises.
- A YAML bool must never satisfy an int/number field (`isinstance(True, int)` is True — reject bools explicitly).
- The `minimum_votes` gate sits after dominant-scene selection and before the confidence gate; below-minimum → debug log + return None.
- No sleep-based timing tests anywhere; the latency proof is arithmetic only (known flake family: `TestPerformance::test_process_latency`).
- Never weaken an existing test. **Audit result (2026-12-10): zero existing tests need expectation updates** — `tests/unit/test_config.py` never asserted `capture_fps`; no stabilizer test asserts a sub-minimum emission; bootstrap/pipeline integration tests feed 5× Forest (votes 5 ≥ 3). This deviates from the spec's Files list (which expected `test_config.py` updates) — documented, not a gap.
- CI gates green at every commit: `python -m compileall -q app tests`, `python -m ruff check --select E9,F63,F7,F82 app tests`, `python -m pytest -q` (baseline: 141 passed on main @ 14b5a6d).
- Commit messages end with: `Co-Authored-By: Claude Code <noreply@anthropic.com>`

## Review Focus

The five input classes most likely to bite a user, each pinned by a test in the owning task:

1. **User-edited `config.yaml` that is malformed, non-mapping, or empty** → clear `ConfigError` (or defaults for an empty file), never a raw traceback or silent `None`. → Task 1: `test_non_mapping_top_level_raises`, `test_malformed_yaml_raises`, `test_empty_file_returns_defaults`.
2. **YAML bool in an int field** (`capture_fps: true`) → `ConfigError`, not acceptance. → Task 2: bool cases in the parametrized table.
3. **App launched from an arbitrary working directory** → identical config; resolution is repo-root-relative, never CWD-relative. → Task 1: `test_load_is_cwd_independent`.
4. **Noisy AI window where the dominant scene has fewer than `minimum_votes` votes** → no emission; and a clean A→B switch at 10 fps still emits on the 3rd new-scene frame. → Task 4: `TestMinimumVotesEnforcement`, `TestLatencyBudget`.
5. **Mapping entry with explicit `None` or legitimate `0.0` intensity/duration** → `None` falls back to the entry-level default; `0.0` is preserved (an `or default` implementation would swallow it). → Task 5: `TestNoneSemantics`.

Drift guard (FR3, not an input class): the shipped `config.yaml` must parse to exactly `DEFAULT_CONFIG` → Task 3 sync test.

---

### Task 1: ConfigLoader file mechanics + `capture_fps` default 10

**Files:**
- Modify: `config/loader.py` (full rework — currently a single 40-line hardcoded dict)
- Modify: `app/bootstrap.py:295` (fallback `5` → `10`, D5 caller alignment)
- Create: `tests/unit/config/__init__.py` (empty; mirrors `tests/unit/stabilizer/__init__.py` precedent)
- Create: `tests/unit/config/test_loader.py`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces: `ConfigError(ValueError)`; module-level `DEFAULT_CONFIG` dict (the current defaults, `capture_fps: 10`); `_REPO_ROOT` (`Path`, = `Path(__file__).resolve().parent.parent`); `_deep_merge(base: dict, overlay: dict) -> dict`; `ConfigLoader(config_path=None, logger=None)` with `.load() -> dict`. Task 2 consumes `ConfigError`, `DEFAULT_CONFIG`, and the `load()` flow; Task 3 consumes `DEFAULT_CONFIG`.

- [ ] **Step 1: Write the failing tests** — `tests/unit/config/test_loader.py`:

```python
"""Config loader tests (SS-008): defaults <- optional config.yaml overlay."""

import logging
from pathlib import Path

import pytest
import yaml

from config.loader import ConfigLoader, ConfigError, DEFAULT_CONFIG

REPO_ROOT = Path(__file__).resolve().parents[3]


def _write(tmp_path, data=None, raw=None):
    path = tmp_path / "config.yaml"
    path.write_text(raw if raw is not None else yaml.safe_dump(data), encoding="utf-8")
    return path


def test_missing_file_returns_defaults(tmp_path):
    loader = ConfigLoader(config_path=tmp_path / "nope.yaml")
    assert loader.load() == DEFAULT_CONFIG


def test_empty_file_returns_defaults(tmp_path):
    assert ConfigLoader(config_path=_write(tmp_path, raw="")).load() == DEFAULT_CONFIG


def test_overlay_merges_partially(tmp_path):
    loader = ConfigLoader(config_path=_write(tmp_path, data={
        "capture_fps": 20,
        "stabilizer": {"minimum_votes": 4},
    }))
    config = loader.load()
    assert config["capture_fps"] == 20
    assert config["stabilizer"]["minimum_votes"] == 4
    assert config["stabilizer"]["buffer_size"] == 5          # untouched default survives
    assert config["stabilizer"]["confidence_threshold"] == 0.80


def test_unknown_top_level_key_warns_and_is_ignored(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger="config.loader"):
        config = ConfigLoader(config_path=_write(tmp_path, data={"nope": 1})).load()
    assert any("nope" in r.getMessage() for r in caplog.records)
    assert "nope" not in config


def test_fps_default_is_10(tmp_path):
    assert DEFAULT_CONFIG["capture_fps"] == 10
    assert ConfigLoader(config_path=tmp_path / "nope.yaml").load()["capture_fps"] == 10


def test_load_is_cwd_independent(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert ConfigLoader().load() == DEFAULT_CONFIG


def test_non_mapping_top_level_raises(tmp_path):
    with pytest.raises(ConfigError, match="mapping"):
        ConfigLoader(config_path=_write(tmp_path, raw="- a\n- b\n")).load()


def test_malformed_yaml_raises(tmp_path):
    with pytest.raises(ConfigError):
        ConfigLoader(config_path=_write(tmp_path, raw="capture_fps: [\n")).load()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/config/test_loader.py -v`
Expected: FAIL / collection error (`ConfigError` does not exist yet; loader ignores `config_path`).

- [ ] **Step 3: Rework `config/loader.py`**

Structure (exact values; bodies for `_deep_merge`/`_warn_unknown_keys` are the implementer's):

```python
"""Config loading: code defaults <- optional repo-root config.yaml overlay (SS-008)."""

import copy
import logging
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parent.parent
_CONFIG_FILENAME = "config.yaml"

DEFAULT_CONFIG = {
    # ...the current loader.py dict, verbatim, EXCEPT "capture_fps": 10...
}


class ConfigError(ValueError):
    """Raised when config.yaml is unreadable or holds an invalid value (SS-008 D4)."""


def _deep_merge(base: dict, overlay: dict) -> dict:
    """Recursive merge; overlay wins per key. Dicts merge key-by-key; scalars and
    lists replace wholesale. Returns a new dict; never mutates base."""


class ConfigLoader:
    def __init__(self, config_path=None, logger=None):
        self.config_path = (
            Path(config_path) if config_path is not None
            else _REPO_ROOT / _CONFIG_FILENAME
        )
        self.logger = logger if logger is not None else logging.getLogger("config.loader")

    def load(self) -> dict:
        config = copy.deepcopy(DEFAULT_CONFIG)
        if self.config_path.exists():
            data = self._read_yaml(self.config_path)
            data = self._strip_unknown_keys(data)
            config = _deep_merge(config, data)
        # Task 2 adds the _validate(config) call here, before the return.
        return config

    def _read_yaml(self, path: Path) -> dict:
        # yaml.safe_load(path.read_text(encoding="utf-8")); wrap yaml.YAMLError in
        # ConfigError(f"{path}: invalid YAML ({e})"); None (empty file) -> {};
        # non-dict -> ConfigError(f"{path}: expected a mapping at the top level, got {type(data).__name__}")

    def _strip_unknown_keys(self, overlay: dict) -> dict:
        # Warns AND removes (FR2: unknown keys are "warned and ignored" — they must
        # not ride into the returned config): self.logger.warning(
        # "Unknown config key '%s' ignored", dotted_path) for keys not in
        # DEFAULT_CONFIG at top level, and not in DEFAULT_CONFIG[section] inside
        # logging_config / stabilizer / decision. Three guards: (a) a section value
        # that is not a dict is left untouched — Task 2's validation owns that
        # ConfigError, this method must not crash on it; (b) scene names inside
        # scene_mappings are an open vocabulary (AI labels) — never warned, never
        # stripped; (c) entry keys inside mappings are not warned here.
        # Returns the cleaned overlay (new dicts; the parsed YAML may be mutated).
```

Also `app/bootstrap.py:295`: `interval = 1.0 / max(1, self.config.get("capture_fps", 10))` — the fallback must not contradict the new default (dead code after the loader guarantees the key; alignment prevents drift).

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/config/test_loader.py -v` → PASS, then `python -m pytest -q` → full suite green (141 baseline + 8 new; `test_config.py` and the decision tests are unaffected — the `decision` section values are unchanged).

- [ ] **Step 5: Gates + commit**

`python -m compileall -q app tests && python -m ruff check --select E9,F63,F7,F82 app tests && python -m pytest -q`

```bash
git add config/loader.py app/bootstrap.py tests/unit/config/
git commit -m "feat(config): YAML overlay + repo-root resolution, capture_fps default 10 (SS-008 T1)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: Fail-fast validation

**Files:**
- Modify: `config/loader.py` (add `_validate` + helpers; call at end of `load()`)
- Modify: `tests/unit/config/test_loader.py` (add `TestValidation`)

**Interfaces:**
- Consumes: `ConfigError`, `DEFAULT_CONFIG`, `ConfigLoader.load()` flow from Task 1.
- Produces: `_validate(config: dict) -> None` (module-level; raises on the first violation in fixed order); `_is_int(v)`, `_is_number(v)` helpers. Error message format: `f"{dotted_path}: {reason} (got {value!r})"` where dotted paths are e.g. `capture_fps`, `decision.scene_mappings.Forest.intensity`.

- [ ] **Step 1: Write the failing tests** — append to `tests/unit/config/test_loader.py`:

```python
BAD_CASES = [
    ({"capture_fps": 0}, "capture_fps"),
    ({"capture_fps": 61}, "capture_fps"),
    ({"capture_fps": "fast"}, "capture_fps"),
    ({"capture_fps": True}, "capture_fps"),            # bool must not pass as int
    ({"serial_port": 5}, "serial_port"),
    ({"ai_model": ""}, "ai_model"),
    ({"logging_config": "loud"}, "logging_config"),   # section must be a mapping
    ({"logging_config": {"level": "VERBOSE"}}, "level"),
    ({"logging_config": {"max_file_size_mb": 0}}, "max_file_size_mb"),
    ({"logging_config": {"keep_last_files": 0}}, "keep_last_files"),
    ({"stabilizer": {"buffer_size": 1}}, "buffer_size"),
    ({"stabilizer": {"minimum_votes": 0}}, "minimum_votes"),
    ({"stabilizer": {"buffer_size": 3, "minimum_votes": 4}}, "minimum_votes"),
    ({"stabilizer": {"confidence_threshold": 1.5}}, "confidence_threshold"),
    ({"stabilizer": {"enable_vote_weighting": "yes"}}, "enable_vote_weighting"),
    ({"decision": {"cooldown_seconds": -1}}, "cooldown_seconds"),
    ({"decision": {"default_intensity": 1.2}}, "default_intensity"),
    ({"decision": {"default_duration": 0}}, "default_duration"),
    ({"decision": {"scene_mappings": "Forest"}}, "scene_mappings"),
    ({"decision": {"scene_mappings": {"Forest": "Pine"}}}, "Forest"),
    ({"decision": {"scene_mappings": {"Forest": {"scent": ""}}}}, "scent"),
    ({"decision": {"scene_mappings": {"Forest": {"scent": "Pine", "intensity": 2.0}}}}, "intensity"),
    ({"decision": {"scene_mappings": {"Forest": {"scent": "Pine", "duration": 0}}}}, "duration"),
]


@pytest.mark.parametrize("overlay,expected_key", BAD_CASES)
def test_invalid_values_raise_config_error(tmp_path, overlay, expected_key):
    loader = ConfigLoader(config_path=_write(tmp_path, data=overlay))
    with pytest.raises(ConfigError, match=expected_key):
        loader.load()


def test_first_violation_wins_in_fixed_order(tmp_path):
    loader = ConfigLoader(config_path=_write(tmp_path, data={"capture_fps": 0, "ai_model": ""}))
    with pytest.raises(ConfigError, match="capture_fps"):
        loader.load()


def test_valid_overlay_passes(tmp_path):
    loader = ConfigLoader(config_path=_write(tmp_path, data={
        "capture_fps": 20,
        "decision": {"scene_mappings": {"Forest": {"scent": "Pine", "intensity": 0.0}}},
    }))
    config = loader.load()
    assert config["capture_fps"] == 20
    assert config["decision"]["scene_mappings"]["Forest"]["intensity"] == 0.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/config/test_loader.py -v`
Expected: all `BAD_CASES` params FAIL (no validation yet — bad values load fine); `test_first_violation_wins_in_fixed_order` FAILs; `test_valid_overlay_passes` may already PASS (guard).

- [ ] **Step 3: Implement `_validate` + helpers in `config/loader.py`**

Helpers: `_is_int(v) = isinstance(v, int) and not isinstance(v, bool)`; `_is_number(v) = isinstance(v, (int, float)) and not isinstance(v, bool)`. `_validate(config)` checks in the fixed order and raises `ConfigError` on the first violation. Rules (spec D4, exact):

| Key | Rule |
|---|---|
| `capture_fps` | `_is_int` and `1 <= v <= 60` |
| `serial_port` | `isinstance(v, str)` or `v is None` |
| `ai_model` | non-empty `str` |
| `logging_config` | must be a dict; `level` in `{DEBUG, INFO, WARNING, ERROR, CRITICAL}`; `max_file_size_mb` `_is_number` > 0; `keep_last_files` `_is_int` >= 1 |
| `stabilizer` | must be a dict; `buffer_size` `_is_int` >= 2; `minimum_votes` `_is_int` >= 1 and <= `buffer_size`; `confidence_threshold` `_is_number` in 0..1; `enable_vote_weighting` `bool` |
| `decision` | must be a dict; `cooldown_seconds` `_is_number` >= 0; `ignore_duplicates` `bool`; `default_intensity` `_is_number` in 0..1; `default_duration` `_is_number` > 0; `scene_mappings` a dict; each entry a dict with `scent` non-empty str, `intensity` (`_is_number` in 0..1 or `None`), `duration` (`_is_number` > 0 or `None`) |

Section checks validate the keys present after merge (the merge guarantees all defaults exist, so every rule applies). Call `_validate(config)` as the last statement before `load()` returns. Reason strings are the implementer's; the message must contain the dotted key path and the reason.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/config/test_loader.py -v` → PASS, then `python -m pytest -q` → full suite green.

- [ ] **Step 5: Gates + commit**

Same gate command as Task 1 Step 5.

```bash
git add config/loader.py tests/unit/config/test_loader.py
git commit -m "feat(config): fail-fast validation with key-path errors (SS-008 T2)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: Shipped `config.yaml` + drift-guard sync test

**Files:**
- Create: `config.yaml` (repo root — verified NOT git-ignored: `git check-ignore` exits 1)
- Modify: `tests/unit/config/test_loader.py` (add sync test)

**Interfaces:**
- Consumes: `DEFAULT_CONFIG` from Task 1.
- Produces: the shipped file; `test_shipped_config_matches_defaults` guarding D2 (file == defaults, forever).

- [ ] **Step 1: Write the failing test** — append to `tests/unit/config/test_loader.py`:

```python
def test_shipped_config_matches_defaults():
    # D2/FR3: the repo ships config.yaml; it must stay exactly in sync with
    # DEFAULT_CONFIG (one source of truth, guarded against drift).
    path = REPO_ROOT / "config.yaml"
    assert path.exists(), "repo must ship config.yaml (SS-008 D2)"
    assert yaml.safe_load(path.read_text(encoding="utf-8")) == DEFAULT_CONFIG
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/config/test_loader.py::test_shipped_config_matches_defaults -v`
Expected: FAIL (`config.yaml` does not exist yet).

- [ ] **Step 3: Create `config.yaml`** mirroring `DEFAULT_CONFIG` exactly (comments optional; `safe_load` ignores them — the parsed mapping must equal the dict, `capture_fps: 10` included):

```yaml
# SceneSense configuration — overlaid on the code defaults in config/loader.py
# (DEFAULT_CONFIG). Unknown keys warn; invalid values stop the app at boot.
# This file ships synced with the defaults; a test enforces it (SS-008 D2).

capture_fps: 10                  # Frames per second for screen capture
serial_port: "/dev/tty.usbserial"  # USB port for ESP32
ai_model: "clip"                 # AI model to use (CLIP, etc.)

logging_config:
  level: "INFO"                  # DEBUG | INFO | WARNING | ERROR | CRITICAL
  console_format: true
  file_output: "logs/scenesense/"
  file_name: "app.log"
  max_file_size_mb: 10
  keep_last_files: 5
  performance_profiling: true

stabilizer:
  buffer_size: 5                 # Rolling buffer window (N predictions)
  minimum_votes: 3               # Min votes to consider scene stable (enforced, SS-008 D6)
  confidence_threshold: 0.80     # Avg confidence required for event
  enable_vote_weighting: false

decision:
  cooldown_seconds: 15           # Per-scent re-trigger cooldown
  ignore_duplicates: true        # Skip re-triggers for same scene
  default_intensity: 0.40        # Fallback if a mapping entry omits intensity
  default_duration: 2.5          # Fallback if a mapping entry omits duration
  scene_mappings:
    Forest: {scent: "Pine", intensity: 0.35, duration: 2.0}
    Rain: {scent: "Petrichor", intensity: 0.45, duration: 3.0}
    Ocean: {scent: "SeaBreeze", intensity: 0.30, duration: 2.0}
    Snow: {scent: "ColdMint", intensity: 0.25, duration: 2.0}
    Fire: {scent: "Smoke", intensity: 0.50, duration: 2.0}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/config/test_loader.py -v` → PASS, then `python -m pytest -q` → full suite green (every `ConfigLoader().load()` now reads the shipped file; merged result equals defaults).

- [ ] **Step 5: Gates + commit** — confirm the file is tracked, not ignored: `git check-ignore -v config.yaml` must print nothing.

```bash
git add config.yaml tests/unit/config/test_loader.py
git commit -m "feat(config): ship config.yaml synced with defaults + drift-guard test (SS-008 T3)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: `minimum_votes` enforcement + latency-budget proof

**Files:**
- Modify: `app/stabilizer/scene_stabilizer.py` (gate inside `process()`, between the dominant-scene check at :91-93 and the confidence gate at :95)
- Modify: `tests/unit/stabilizer/test_scene_stabilizer.py` (two new classes; add both to the `__main__` `test_suites` list at :350-362)

**Interfaces:**
- Consumes: `self.config["minimum_votes"]` (already loaded at :46), `vote_counts` from `buffer.get_votes()` (:88).
- Produces: `process()` returns `None` (with a debug log) when the dominant scene holds fewer than `minimum_votes` votes. Nothing else changes: event shape, tie-break, confidence gate, publish order.

- [ ] **Step 1: Write the failing tests** — append to `tests/unit/stabilizer/test_scene_stabilizer.py`:

```python
class TestMinimumVotesEnforcement:
    """D6/FR6: minimum_votes is a gate, not a comment."""

    def test_sub_minimum_plurality_does_not_emit(self):
        # Five distinct scenes: every scene holds 1 vote, so the tie-break
        # (max by (votes, name)) picks "Snow" — 1 vote is below minimum_votes 3
        # and must NOT emit. (The assertion holds for whichever scene wins.)
        bus = MockEventBus()
        config = {"buffer_size": 5, "minimum_votes": 3, "confidence_threshold": 0.80}
        stabilizer = SceneStabilizer(event_bus=bus, config=config)
        for scene in ["Forest", "Ocean", "Rain", "Fire", "Snow"]:
            assert stabilizer.process(scene, 0.9) is None
        assert bus.published == []

    def test_emits_at_exactly_minimum_votes(self):
        # Boundary guard (passes before AND after the fix — pins what
        # enforcement must preserve): dominant scene with exactly
        # minimum_votes votes emits.
        bus = MockEventBus()
        config = {"buffer_size": 3, "minimum_votes": 2, "confidence_threshold": 0.80}
        stabilizer = SceneStabilizer(event_bus=bus, config=config)
        stabilizer.process("Forest", 0.9)
        stabilizer.process("Forest", 0.9)
        result = stabilizer.process("Ocean", 0.9)   # buffer full: Forest 2, Ocean 1
        assert result is not None
        assert result.scene == "Forest"
        assert result.votes == 2


class TestLatencyBudget:
    """D5/FR5: the <500 ms vote-phase budget at 10 fps, proven arithmetically.

    No wall-clock sleeps — see the TestPerformance flake family.
    """

    def test_vote_phase_fits_500ms_budget_at_10fps(self):
        interval = 1.0 / 10                       # 10 fps default (SS-008 D5)
        assert 3 * interval + interval <= 0.5     # 3 votes + one phase-offset frame

        bus = MockEventBus()
        config = {"buffer_size": 5, "minimum_votes": 3, "confidence_threshold": 0.80}
        stabilizer = SceneStabilizer(event_bus=bus, config=config)
        for _ in range(5):
            stabilizer.process("Forest", 0.9)     # frame 5 emits Forest (5 votes >= 3)
        ocean = [stabilizer.process("Ocean", 0.9) for _ in range(3)]
        assert ocean[0] is None                   # buffer F:4,O:1 -> dominant Forest (prev)
        assert ocean[1] is None                   # buffer F:3,O:2 -> dominant Forest (prev)
        emitted = ocean[2]                        # buffer F:2,O:3 -> Ocean, 3 votes >= 3
        assert emitted is not None
        assert emitted.scene == "Ocean"
        assert emitted.votes == 3
        assert len(bus.published) == 2            # Forest once, Ocean once
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/stabilizer/test_scene_stabilizer.py::TestMinimumVotesEnforcement tests/unit/stabilizer/test_scene_stabilizer.py::TestLatencyBudget -v`
Expected: `test_sub_minimum_plurality_does_not_emit` FAILS (current code emits Fire with 1 vote); the two guard tests PASS (characterization pins, by design).

- [ ] **Step 3: Implement the gate** in `process()`, immediately after the `if not dominant_scene:` block and before the confidence check:

```python
        votes_for_dominant = vote_counts.get(dominant_scene, 0)
        if votes_for_dominant < self.config["minimum_votes"]:
            self.logger.debug(
                "Dominant scene %s has %d votes (< minimum_votes %d), continuing to sample",
                dominant_scene, votes_for_dominant, self.config["minimum_votes"],
            )
            return None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/stabilizer/ -v` → PASS, then `python -m pytest -q` → full suite green. (Audit confirmed no existing test depends on sub-minimum emission; the bootstrap/pipeline integration tests feed 5× Forest, votes 5 ≥ 3.)

- [ ] **Step 5: Add both new classes to the `__main__` `test_suites` list** (:350-362), then gates + commit:

```bash
git add app/stabilizer/scene_stabilizer.py tests/unit/stabilizer/test_scene_stabilizer.py
git commit -m "feat(stabilizer): enforce minimum_votes gate + arithmetic latency-budget proof (SS-008 T4)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 5: Decision engine `None` semantics (closes SS-007 parked item)

**Files:**
- Modify: `app/decision/decision_engine.py:86-92` (`_resolve_scent`)
- Modify: `tests/unit/decision/test_decision_engine.py` (append `TestNoneSemantics`; follow the file's existing fixture/helper conventions — `make_engine`, `_stable`)

**Interfaces:**
- Consumes: `make_engine(config=...)` fixture and `_stable(scene)` helper already in the test file; `DecisionEngine.DEFAULT_CONFIG` (`default_intensity` 0.40, `default_duration` 2.5) — `make_engine` passes `config` through the engine's `{**DEFAULT_CONFIG, **config}` merge, so a partial config works.
- Produces: `_resolve_scent` maps present-but-`None` values to entry-level defaults, using `is None` (never `or default`).

- [ ] **Step 1: Write the failing tests** — append to `tests/unit/decision/test_decision_engine.py`:

```python
class TestNoneSemantics:
    """SS-008 D7 (closes the SS-007 parked minor): explicit None falls back."""

    def test_explicit_none_falls_back_to_defaults(self, make_engine):
        env = make_engine(config={"scene_mappings": {
            "Forest": {"scent": "Pine", "intensity": None, "duration": None}}})
        env.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
        assert env.scents[0]["intensity"] == 0.40   # engine DEFAULT_CONFIG
        assert env.scents[0]["duration"] == 2.5

    def test_zero_intensity_is_preserved(self, make_engine):
        # Discrimination: an `or default` implementation would swallow 0.0.
        env = make_engine(config={"scene_mappings": {
            "Forest": {"scent": "Pine", "intensity": 0.0}}})
        env.bus.publish("StableSceneDetectedEvent", _stable("Forest"))
        assert env.scents[0]["intensity"] == 0.0
        assert env.scents[0]["duration"] == 2.5
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/decision/test_decision_engine.py::TestNoneSemantics -v`
Expected: `test_explicit_none_falls_back_to_defaults` FAILS (current code publishes `intensity: None`); `test_zero_intensity_is_preserved` PASSES (guard for the wrong `or` implementation, by design).

- [ ] **Step 3: Implement** — replace the body of `_resolve_scent`:

```python
    def _resolve_scent(self, scene: str) -> dict:
        entry = self._mappings[scene]
        intensity = entry.get("intensity")
        duration = entry.get("duration")
        return {
            "scent": entry["scent"],
            "intensity": self.config["default_intensity"] if intensity is None else intensity,
            "duration": self.config["default_duration"] if duration is None else duration,
        }
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/decision/test_decision_engine.py -v` → PASS, then `python -m pytest -q` → full suite green (the 15 existing engine tests are unaffected: absent keys behave identically, present non-`None` values pass through).

- [ ] **Step 5: Gates + commit**

```bash
git add app/decision/decision_engine.py tests/unit/decision/test_decision_engine.py
git commit -m "fix(decision): explicit None mapping values fall back to defaults (SS-008 T5)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 6: Docs hygiene (D8 + task list + CLAUDE.md alignment)

**Files:**
- Modify: `docs/implementation/CONFIGURATION.md` (current-state section + two example fixes + one validity note)
- Modify: `docs/development/TASKS.md` (:80 progress line, :159 status line, Completed Tasks entry after :603)
- Modify: `CLAUDE.md:109` (`"capture_fps": 5` → `10`)

**Interfaces:** none (docs only; no code consumes these files).

- [ ] **Step 1: CONFIGURATION.md — insert a "Current State (SS-008)" section** immediately after the header block (after the `---` on line 7, before `# Table of Contents`):

```markdown
# Current State (SS-008, 2026-12-10)

What actually ships today:

- **One optional file:** `config.yaml` at the repo root, resolved relative to the
  repository (never the working directory). Missing file → pure code defaults.
- **Loader:** `config/loader.py` — `DEFAULT_CONFIG` (code) ← `config.yaml` overlay
  (recursive merge; unknown keys warn) ← validation. Invalid values raise
  `ConfigError` at boot naming the key path and reason.
- **Synced:** the shipped `config.yaml` mirrors `DEFAULT_CONFIG` exactly; a test
  enforces it.
- **Defaults worth knowing:** `capture_fps: 10` (SS-008 D5 — the <500 ms vote-phase
  budget), `stabilizer.minimum_votes: 3` (enforced by `SceneStabilizer`, SS-008 D6).

**Everything below describes the Phase-1 vision** — multi-file layout, config
manager, hot reloading, cloud sync, environment variables. None of it is
implemented; examples may show aspirational values.
```

- [ ] **Step 2: CONFIGURATION.md — fix the wrong examples.** In the `decision.yaml` example: `default_duration: 2` → `default_duration: 2.5` and `default_intensity: 0.35` → `default_intensity: 0.40` (match shipped defaults). After the `scents.yaml` example block, add one line: `Integer durations are valid: the decision engine accepts any number > 0 (int or float).`

- [ ] **Step 3: TASKS.md.** `:80` `Phase 1 implementation (SS-007 complete)` → `Phase 1 implementation (SS-008 complete)`. `:159` status line → `🟢 — YAML config + loader + validation shipped (SS-008); environment overrides remain open (python-dotenv already available)`. Append after the SS-007 entry in Completed Tasks → Implementation (`:603`):

```markdown
🟢 SS-008 Config YAML + latency quick-win (2026-12-10) — config.yaml overlay + fail-fast validation, enforced minimum_votes, capture_fps default 10 (<500 ms vote-phase budget), SS-007 parked closures
```

- [ ] **Step 4: CLAUDE.md.** In the Configuration Structure example (`:109`): `"capture_fps": 5,` → `"capture_fps": 10,`.

- [ ] **Step 5: Verify claims against code** — grep that every value stated in the new docs sections exists in the code (`capture_fps: 10`, `minimum_votes: 3` gate, `ConfigError`). Then gates + commit:

```bash
git add docs/implementation/CONFIGURATION.md docs/development/TASKS.md CLAUDE.md
git commit -m "docs: SS-008 current-state section, example fixes, task-list hygiene

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

## Known asymmetry (documented, out of scope)

The loader (D4) accepts `intensity` as any number 0..1, but the SS-007 engine's `_entry_problem` requires `isinstance(intensity, float)` — a YAML `intensity: 0` (int) passes the loader, then the engine warns and drops the entry. Engine validation is the SS-007 pinned contract and out of scope here; users writing decimal intensities (the normal case) are unaffected. Flagged for a future decision-engine touch.