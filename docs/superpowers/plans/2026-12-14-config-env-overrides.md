# Config Environment Overrides Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `SCENESENSE_*` environment variables (optionally sourced from a gitignored repo-root `.env`) override YAML config values at load time, with strict fail-fast coercion — the last open subtask of issue #25 / TASKS.md §2.

**Architecture:** One new step in `ConfigLoader.load()` between the YAML merges and `_validate`: collect `SCENESENSE_`-prefixed vars from `os.environ` (iterated, not probed — Windows/Linux agreement) plus `dotenv_values()` from `.env` (local dict, `interpolate=False`, real env wins), then apply each known leaf by coercing with the DEFAULT_CONFIG value's type. No import-time env reads; `.env` path resolved behind the `_env_file()` seam. `tests/conftest.py` makes the whole suite hermetic against ambient `SCENESENSE_*` vars and a stray developer `.env`.

**Tech Stack:** `config/loader.py` (stdlib `re`, `os`, new `from dotenv import dotenv_values`), pytest, `tests/conftest.py` (new).

**Spec:** docs/superpowers/specs/2026-12-14-config-env-overrides-design.md

## Global Constraints

- Loader public API unchanged (`DEFAULT_CONFIG`, `ConfigError`, `ConfigLoader`, `load()`, `save_overlay()`).
- `python-dotenv==1.2.2` is already pinned in requirements.txt and installed in the venv; the CI install line gets it in the SAME PR (module-level import — CI breaks wholesale otherwise).
- Existing tests stay green, unmodified, except: none may be modified; hermeticity comes from the new `tests/conftest.py`.
- Regexes use `[0-9]` classes with `re.fullmatch` (round-3 note: `re.match` + `$` would accept a trailing `"20\n"`).
- Ruff clean on changed files (`config/loader.py`, `tests/conftest.py`, `tests/unit/config/test_env_overrides.py`); zero new findings vs `git show HEAD:<file> | .venv/Scripts/python -m ruff check --stdin-filename <file> -`.
- Full suite green; known intermittent `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency` — report by name if it fires, never fix.
- Test-mode seam rule (round-3 note 2): the autouse conftest fixture patches `config.loader._env_file` to a nonexistent path, so any test that wants a real `.env` must patch `_env_file` itself to the tmp `.env` — patching only `_REPO_ROOT` does NOT make a tmp `.env` discoverable.

## Interfaces

- `config.loader._env_file() -> Path` — module-level function returning `_REPO_ROOT / ".env"` (resolved at call time; the hermeticity seam).
- `config.loader._ENV_PREFIX = "SCENESENSE_"`.
- `config.loader._env_leaves() -> dict[str, tuple[str, object]]` — env var name → (dotted path, default value) for every non-dict leaf of `DEFAULT_CONFIG`, excluding everything under `decision.scene_mappings`. Names: `SCENESENSE_` + path uppercased with `.` → `_`.
- `config.loader._apply_env_overrides(config: dict, env: dict[str, str | None], logger) -> dict` — pure-ish: returns the (mutated-in-place-acceptable, but built from a deepcopy upstream) config with applied overrides; raises `ConfigError` on uncoercible values.
- `ConfigLoader.load()` order: defaults ← config.yaml ← config.local.yaml ← **env overlay** ← `_validate`.
- `tests/conftest.py`: import-time `SCENESENSE_*` scrub; autouse fixture re-scrubs + patches `_env_file` to nonexistent.

## Review Focus

Failure modes the spec pins; each must have a named test in Task 2:

1. Precedence: env beats `config.local.yaml` beats `config.yaml` beats defaults, all four set at once → `test_precedence_env_wins_over_all_layers`.
2. Strict coercion: `fast`, `１２` (full-width), `1_0`, `0x10`, `" 20"`, `"20 "`, `"20\n"`, `nan`, `inf`, bool `yes` → each a `ConfigError` naming the env var → `test_*_coercion` parametrization.
3. Empty/None means unset for every type (skipped + debug), never `""` → `test_empty_value_means_unset`.
4. Real `os.environ` wins over `.env`; `.env` is `interpolate=False` verbatim; missing `.env` is a no-op; undecodable `.env` → `ConfigError` → `test_dotenv_*`.
5. Unknown `SCENESENSE_*` warns and is ignored; `SCENESENSE` / `SCENESENSEXYZ` are silent → `test_unknown_env_*`.
6. Suite hermeticity: collection-time `ConfigLoader().load()` (`tests/unit/decision/test_decision_engine.py:13`) and every test-time load ignore ambient `SCENESENSE_*` and a stray repo-root `.env` → conftest (Task 1) + ambient-var pin test.
7. Repeated `load()` sees current env (no import-time read) → `test_repeated_load_sees_env_changes`.
8. Broken env / broken `.env` fails `save_overlay` writing nothing → `test_save_overlay_fails_with_broken_env`.

---

### Task 1: Hermetic test foundation (`tests/conftest.py`)

**Files:** Create `tests/conftest.py`.

**Interfaces:** Produces the autouse fixture `_hermetic_config_env` used implicitly by every test; no production code.

- [ ] **Step 1: Write the conftest**

```python
"""Test hermeticity for config env overrides (issue #25).

An ambient SCENESENSE_* var or a developer's repo-root .env must never change
what the suite sees: one module loads config at collection time
(tests/unit/decision/test_decision_engine.py:13), which no autouse fixture
can reach — hence the import-time scrub as well.
"""

import os

import pytest

_PREFIX = "SCENESENSE_"


def _scrub() -> None:
    for key in [k for k in os.environ if k.startswith(_PREFIX)]:
        del os.environ[key]


_scrub()  # collection-time ConfigLoader().load() happens before fixtures run


@pytest.fixture(autouse=True)
def _hermetic_config_env(monkeypatch, tmp_path):
    import config.loader

    _scrub()
    monkeypatch.setattr(config.loader, "_env_file", lambda: tmp_path / ".env")
```

- [ ] **Step 2: Verify the suite still collects and passes**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider -q`
Expected: same as baseline (270 passed + known intermittent may fire — report by name, verify in isolation, never fix).

- [ ] **Step 3: Lint**

Run: `.venv/Scripts/python -m ruff check tests/conftest.py`
Expected: clean.

---

### Task 2: Env-override tests (RED)

**Files:** Create `tests/unit/config/test_env_overrides.py`.

**Interfaces:** Consumes Task 1's conftest; imports `config.loader` (`DEFAULT_CONFIG`, `ConfigError`, `ConfigLoader`, `_env_file` patched via monkeypatch). Tests set vars with `monkeypatch.setenv("SCENESENSE_…", …)` and construct `ConfigLoader(config_path=tmp_path / "nope.yaml")` (or a written config.yaml) — `_REPO_ROOT` untouched except where a test needs `.env` discovery, which patches `_env_file` to the tmp path (seam rule, Global Constraints).

**Test matrix** (names are binding; parametrization free within a family):

- `test_env_overrides_top_level_scalar` — `SCENESENSE_CAPTURE_FPS=20` → 20; untouched neighbours survive.
- `test_env_overrides_nested_sections` — `SCENESENSE_PROTOCOL_TIMEOUT_MS=1500`, `SCENESENSE_STABILIZER_BUFFER_SIZE=5`, `SCENESENSE_LOGGING_CONFIG_LEVEL=DEBUG`, `SCENESENSE_DECISION_COOLDOWN_SECONDS=30` all applied.
- `test_env_bool_vocabulary` — `true/TRUE/True/1` → True, `false/FALSE/0` → False for `SCENESENSE_SIMULATION`; `yes/on` → ConfigError.
- `test_env_int_keys_are_int_only` — `SCENESENSE_PROTOCOL_TIMEOUT_MS=0.5` → ConfigError (spec: env follows the default's type; fractions are YAML-only). Same family: `SCENESENSE_DECISION_COOLDOWN_SECONDS=1.5`.
- `test_env_str_values_verbatim` — `SCENESENSE_SERIAL_PORT=COM9`, `SCENESENSE_AI_MODEL=clip` applied as-is.
- `test_env_coercion_rejects_bad_values` (parametrized): `SCENESENSE_CAPTURE_FPS` ∈ {`fast`, `２０` (full-width), `1_0`, `0x10`, ` 20`, `20 `, `20\n`, `2.5`, `` is NOT here — empty tested separately} → ConfigError naming `SCENESENSE_CAPTURE_FPS`; `SCENESENSE_STABILIZER_SCENE_ENTER_THRESHOLD` ∈ {`nan`, `inf`, `-inf`, `abc`} → ConfigError.
- `test_env_empty_means_unset` — `SCENESENSE_CAPTURE_FPS=""` and `SCENESENSE_SIMULATION=""` → default values survive (skip, not coerce); bare `.env` key (`SCENESENSE_CAPTURE_FPS` with no `=`) → dotenv `None` → default survives.
- `test_env_range_violations_surface_via_validate` — `SCENESENSE_CAPTURE_FPS=61`, `SCENESENSE_CAPTURE_FPS=0`, `SCENESENSE_MONITOR_INDEX=-1`, `SCENESENSE_CAPTURE_FPS=99999999999999999999` → ConfigError naming the config path.
- `test_env_cross_layer_rule` — local overlay `scene_exit_threshold: 0.20` + `SCENESENSE_STABILIZER_SCENE_ENTER_THRESHOLD=0.15` → ConfigError (`enter <= exit`).
- `test_precedence_env_wins_over_all_layers` — defaults 10, config.yaml 15, local 20, env 30 → 30; and unset-env variant → 20.
- `test_unknown_env_warns_and_ignored` — `SCENESENSE_CAPTURE_FOO=1` → warning logged, config unchanged; `SCENESENSE_DECISION_SCENE_MAPPINGS_FOREST_SCENT=Pine` → warning (non-goal), mapping unchanged; `SCENESENSE=1` and `SCENESENSEXYZ=1` → no warning (caplog has no SCENESENSE records for them), no crash.
- `test_dotenv_values_applied` — `.env` (patched `_env_file`) with `SCENESENSE_CAPTURE_FPS=20` → 20.
- `test_dotenv_real_env_wins` — `.env` says 20, `monkeypatch.setenv` says 30 → 30.
- `test_dotenv_no_interpolation` — `.env` line `SCENESENSE_SERIAL_PORT=${HOME}` → value is the literal `${HOME}` (interpolate=False).
- `test_dotenv_syntax_variants` — `export SCENESENSE_CAPTURE_FPS=20`, quoted `"25"`, `# comment`, CRLF endings, UTF-8 BOM → all parse (one parametrized test over small `.env` bodies).
- `test_dotenv_missing_is_noop` — no `.env` file → pure defaults/overlays.
- `test_dotenv_non_scenesense_keys_noop` — `.env` with only `PATH_LIKE=1` → no effect, no warning.
- `test_dotenv_unreadable_raises` — `.env` written as invalid UTF-8 bytes (e.g. `b"SCENESENSE_CAPTURE_FPS=caf\xe9\n"`) → ConfigError naming the path. (If dotenv 1.2.2 turns out lenient here, ledger the observed behaviour and pin what actually happens — the test agent verifies empirically.)
- `test_repeated_load_sees_env_changes` — load → 10; `monkeypatch.setenv` 20; load → 20.
- `test_save_overlay_fails_with_broken_env` — `SCENESENSE_CAPTURE_FPS=fast` → `save_overlay({"capture_fps": 25})` raises ConfigError and writes no local file.
- `test_monitor_index_env_int` — `SCENESENSE_MONITOR_INDEX=1` → 1.

- [ ] **Step 2: Run RED**

Run: `.venv/Scripts/python -m pytest tests/unit/config/test_env_overrides.py -p no:cacheprovider -q`
Expected: the family fails for the right reason (no env handling exists yet — most fail on the assertion, some may ERROR on `_env_file` not existing; both are legitimate RED evidence; ledger which passed pre-fix, e.g. no-op families).

---

### Task 3: Implement env overrides in `config/loader.py` (GREEN)

**Files:** Modify `config/loader.py`.

**Interfaces:** Consumes Task 2's tests. Produces the interfaces block above.

- [ ] **Step 1: Implement**

- Imports: add `import os`, `import re`, and `from dotenv import dotenv_values`.
- Constants: `_ENV_PREFIX = "SCENESENSE_"`, `_INT_RE = re.compile(r"[+-]?[0-9]+")`, `_FLOAT_RE = re.compile(r"[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?")`, `_BOOL_TRUE = {"true", "1"}`, `_BOOL_FALSE = {"false", "0"}`.
- Seam: `def _env_file() -> Path: return _REPO_ROOT / ".env"` (call-time resolution — never a module constant).
- Leaf map:

```python
def _env_leaves():
    """Env var name -> (dotted path, default) for every scalar leaf of
    DEFAULT_CONFIG, excluding decision.scene_mappings (open scene vocabulary —
    env names cannot be derived safely; mappings stay a YAML/UI concern)."""
    leaves = {}

    def walk(prefix, data):
        for key, value in data.items():
            path = prefix + key
            if path == "decision.scene_mappings":
                continue
            if isinstance(value, dict):
                walk(path + ".", value)
            else:
                leaves[_ENV_PREFIX + path.upper().replace(".", "_")] = (path, value)

    walk("", DEFAULT_CONFIG)
    return leaves
```

- Applier (raises `ConfigError` naming the env var; skips empty/None with a debug log; debug-logs each applied override):

```python
def _apply_env_overrides(config, env, logger):
    leaves = _env_leaves()
    for name, raw in sorted(env.items()):
        if name not in leaves:
            logger.warning("Unknown environment variable '%s' ignored", name)
            continue
        if raw is None or raw == "":
            logger.debug("Env '%s' is empty — treated as unset", name)
            continue
        path, default = leaves[name]
        if isinstance(default, bool):
            lowered = raw.lower()
            if lowered in _BOOL_TRUE:
                value = True
            elif lowered in _BOOL_FALSE:
                value = False
            else:
                raise ConfigError(
                    f"{name}: must be true/false/1/0 for '{path}' (got {raw!r})"
                )
        elif isinstance(default, int):
            if not _INT_RE.fullmatch(raw):
                raise ConfigError(
                    f"{name}: must be an integer for '{path}' (got {raw!r})"
                )
            value = int(raw)
        elif isinstance(default, float):
            if not _FLOAT_RE.fullmatch(raw):
                raise ConfigError(
                    f"{name}: must be a number for '{path}' (got {raw!r})"
                )
            value = float(raw)
            if not math.isfinite(value):
                raise ConfigError(
                    f"{name}: must be finite for '{path}' (got {raw!r})"
                )
        else:
            value = raw
        parts = path.split(".")
        target = config
        for part in parts[:-1]:
            target = target[part]
        target[parts[-1]] = value
        logger.debug("Environment override %s -> %r", name, value)
    return config
```

(`math` import for `isfinite`.)

- Loader method + wiring in `load()`:

```python
    def _collect_env(self) -> dict:
        env = {k: v for k, v in os.environ.items() if k.startswith(_ENV_PREFIX)}
        path = _env_file()
        if path.exists():
            try:
                values = dotenv_values(
                    path, interpolate=False, encoding="utf-8-sig"
                )
            except (OSError, UnicodeDecodeError) as e:
                raise ConfigError(f"{path}: unreadable ({e})") from e
            for key, value in (values or {}).items():
                if key.startswith(_ENV_PREFIX) and key not in env:
                    env[key] = value
        return env
```

In `load()`, between the YAML loop and `_validate(config)`: `_apply_env_overrides(config, self._collect_env(), self.logger)`.

- [ ] **Step 2: Run GREEN**

Run: `.venv/Scripts/python -m pytest tests/unit/config/test_env_overrides.py -p no:cacheprovider -q`
Expected: all pass.

- [ ] **Step 3: Full suite**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider`
Expected: green (baseline 271 total; known intermittent reported by name if it fires).

- [ ] **Step 4: Lint changed files**

Run: `.venv/Scripts/python -m ruff check config/loader.py tests/conftest.py tests/unit/config/test_env_overrides.py`
Expected: clean.

---

### Task 4: CI dependency line

**Files:** Modify `.github/workflows/ci.yml`.

- [ ] **Step 1:** In the `test` job's "Install test dependencies" line, add `python-dotenv==1.2.2` (the comment above says to keep it in sync when adding a module-level dependency — this is that change). Must land in the same PR as Task 3 (module-level import breaks collection otherwise).
- [ ] **Step 2:** YAML sanity: `git diff` review; no local CI run available.

### Task 5: Docs

**Files:** Modify `docs/implementation/CONFIGURATION.md`, `docs/development/TASKS.md`.

- [ ] **Step 1: CONFIGURATION.md.** Rewrite the "Environment Variables" section (currently the aspirational `SCENESENSE_DEBUG`/`SCENESENSE_LOG_LEVEL`/`SCENESENSE_AI_DEVICE` examples) to the shipped behaviour: mechanical `SCENESENSE_<PATH>` naming (`SCENESENSE_CAPTURE_FPS`, `SCENESENSE_PROTOCOL_TIMEOUT_MS`, `SCENESENSE_LOGGING_CONFIG_LEVEL`), precedence env > config.local.yaml > config.yaml > defaults, `.env` support (`dotenv_values`, `interpolate=False`, uppercase names, real env wins), coercion rules (strict ASCII; bool true/1/false/0; int keys int-only via env; empty means unset; unknown warns+ignored; scene_mappings not overridable). Update the "Current State" bullet list and remove "environment variables" from the "not implemented" sentence.
- [ ] **Step 2: TASKS.md.** §2 status line: env overrides shipped (PR reference left to the PR description; test-count lines stay for post-merge sync per repo convention).

### Task 6: Commit, review, PR

- [ ] **Step 1:** Commit per task groups (tests+conftest, loader, ci, docs) with `Co-Authored-By: Claude Code <noreply@anthropic.com>` trailer.
- [ ] **Step 2:** One fresh whole-branch reviewer (most capable model) — Critical/Important findings enter ONE TDD-verified fix pass; Minors to the ledger.
- [ ] **Step 3:** Push + PR "Closes #25" with the 🤖 trailer. Never merge.

## Verification and handoff

- Full suite green; ruff clean on changed files; issue #25's remaining checkbox referenced in the PR description (user merges; main is protected).
- Then superpowers:finishing-a-development-branch → push + PR per the standing rule (never merge locally).