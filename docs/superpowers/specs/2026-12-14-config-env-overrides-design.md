# Config Environment Overrides — Design (issue #25, remaining subtask)

Date: 2026-12-14
Status: approved by PM 2026-12-14 (no user Q&A per PM autonomy rules)

## Intent and why

TASKS.md §2 (Phase 1 Foundation, P0) shipped YAML config, loader, validation and
defaults in SS-008 (PR #17), but the last subtask — **environment overrides** — is
still open (issue #25). Today the only ways to change a setting are editing
`config.yaml` (tracked) or the settings UI / `config.local.yaml` (machine-local).
There is no way to override a setting for a single run — the standard 12-factor
escape hatch (env beats files) is missing, and `docs/implementation/CONFIGURATION.md`
promises it ("Environment variables override YAML values") while its own "Current
State" section says it is not implemented.

## Goals

- `SCENESENSE_*` environment variables override YAML values at load time, so a
  single run can be re-tuned without touching any file (e.g. `SCENESENSE_CAPTURE_FPS=20`).
- Precedence: **env > config.local.yaml > config.yaml > DEFAULT_CONFIG**.
- Invalid env values fail fast with `ConfigError` naming the env var, the dotted
  config path, and the reason — same policy as invalid YAML (SS-008 D4).
- Unknown `SCENESENSE_*` vars are warned and ignored — same policy as unknown YAML
  keys (`_strip_unknown_keys`).
- `python-dotenv` (already pinned in `requirements.txt`, installed in the venv)
  contributes `.env` support via `dotenv_values()`: a gitignored `.env` at the
  repo root can carry `SCENESENSE_*` keys, read into a local dict (the process
  environment is never mutated) and applied only where no real env var exists
  (`.gitignore` already ignores `.env` / `.env.*`).

## Non-goals

- Hot reloading / watching env changes (config is read once at boot, as today).
- Env overrides inside `decision.scene_mappings` (open vocabulary of scene names —
  env var names cannot be derived safely; mappings stay a YAML/UI concern).
- Alias names for keys (e.g. `SCENESENSE_LOG_LEVEL` for `logging_config.level`) —
  the aspirational names in CONFIGURATION.md's vision section are not implemented.
- Setting values through the settings UI (UI writes the local overlay only, unchanged).
- Any new dependency, loader API change, or change to `save_overlay` semantics.

## Anti-goals

- Letting a malformed env var crash with a bare `ValueError`/traceback from `int()`
  — every coercion path must raise `ConfigError`.
- Mutating precedence for `config.local.yaml` (local overlay keeps winning over
  `config.yaml`; env wins over everything, as suggested by the dispatcher and by
  CONFIGURATION.md's own priority diagram).
- Reading env vars — or resolving the `.env` path — at import time (both stay
  behind call-time seams inside `load()` so tests and repeated loads see current
  state; round 2 R1).

## Constraints

- `config/loader.py` keeps its public API (`DEFAULT_CONFIG`, `ConfigError`,
  `ConfigLoader(config_path, logger)`, `load()`, `save_overlay()`).
- Existing tests in `tests/unit/config/test_loader.py` and `tests/unit/test_config.py`
  stay green; the whole suite must be hermetic against ambient `SCENESENSE_*` env
  vars and a stray developer `.env` (precedent: commit 2f2f419 hermeticized the
  cwd-independence test) — mechanism: `tests/conftest.py` import-time env scrub +
  autouse re-scrub + `.env` neutralization via `_env_file` (see Design decisions).
- CI installs a curated dependency subset; `python-dotenv==1.2.2` must be added to
  the CI install line (the workflow comment says to keep it in sync when adding a
  module-level dependency).
- Suite green after the change; zero new ruff findings on changed files. Known
  intermittent: `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency`.

## Approaches

- **A — mechanical dotted-path mapping over `os.environ`, dotenv for `.env` files (chosen).**
  After the YAML merges and before `_validate`, walk the scalar leaves of
  `DEFAULT_CONFIG`, build the expected env name `SCENESENSE_<PATH-UPPERED, dots→_>`,
  and apply it when present. Type coercion driven by the *default's* type
  (bool/int/float/str). ~40 lines in one module, zero configuration of its own —
  every scalar leaf is overridable automatically, new keys are covered for free.
  Trade-off: verbose names for nested keys (`SCENESENSE_LOGGING_CONFIG_LEVEL`).
- **B — hand-written alias table (`SCENESENSE_LOG_LEVEL` → `logging_config.level`, etc.).**
  Prettier names, but an extra mapping to maintain and a second naming scheme to
  document; a key added later is silently not overridable until someone remembers
  the table. Rejected: cost without a consumer who asked for it.
- **C — skip dotenv entirely; read only real process env.** Smallest diff, and the
  issue's core ask is satisfied. But `.gitignore` already reserves `.env`/`.env.*`,
  the dependency is already pinned, and `.env` support is the difference between
  "export in the shell" and "drop a file next to the repo". Cost is one CI line +
  one `dotenv_values` call. Chosen over C in favour of the file-based path (the
  test round later refined the call to `dotenv_values`, see Design decisions).

## Design decisions (mine)

- **Naming:** `SCENESENSE_` + config path uppercased, `.` → `_`. Top-level scalars:
  `SCENESENSE_CAPTURE_FPS`, `SCENESENSE_CAPTURE_MAX_SIDE`, `SCENESENSE_MONITOR_INDEX`,
  `SCENESENSE_SERIAL_PORT`, `SCENESENSE_SIMULATION`, `SCENESENSE_AI_MODEL`. Nested:
  `SCENESENSE_PROTOCOL_TIMEOUT_MS`, `SCENESENSE_STABILIZER_BUFFER_SIZE`,
  `SCENESENSE_LOGGING_CONFIG_LEVEL`, `SCENESENSE_DECISION_COOLDOWN_SECONDS`, etc.
- **Overridable keys:** every scalar (non-dict) leaf of `DEFAULT_CONFIG` except
  inside `decision.scene_mappings`. Derived mechanically — no allowlist.
- **Precedence:** env applied last (over the merged YAML result) and before
  `_validate`, so a bad env value still trips fail-fast validation.
- **Coercion (by default-value type):**
  - bool → `true/1` vs `false/0` (case-insensitive); anything else → `ConfigError`.
    Ruling (test round Q7): the env vocabulary is exactly this set; it deliberately
    does not mirror PyYAML's `yes`/`on` tokens — YAML's own surface is already
    narrower than PyYAML (`{"simulation": "yes"}` is a pinned BAD_CASE), so no
    divergence worth matching.
  - int → `re.match(r"^[+-]?[0-9]+$", value)` then `int()`; `ConfigError`
    otherwise. Ruling (edge cases): Python's `int()` would silently accept `1_0`,
    full-width digits, hex — rejected; the env surface is strict ASCII decimal
    only. **The regex must use `[0-9]`, not `\d`** (Ruling, round 2 CQ3: Python's
    `\d` matches Unicode digits — `int("１２") == 12` would slip through) — a
    pin test rejects full-width digits.
  - float → `re.match(r"^[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?$", value)`
    (ASCII classes for the same reason) then `float()`, plus a finite check —
    `nan`/`inf` are `ConfigError` at coercion, not left to fail range validation
    with a confusing message.
  - str → verbatim (covers `serial_port`, `ai_model`).
  - **Empty means unset — every type** (Ruling, test round Q5 + round 2 CQ2): an
    env value of `""`, whitespace-free but empty, for ANY leaf (bool/int/float/str)
    is skipped with a debug log, never coerced. A bare `SCENESENSE_X` line in
    `.env` parses to `None` in dotenv and is treated identically to `""`.
    Rationale: `SCENESENSE_SERIAL_PORT=` is a typo magnet, the `serial_port`
    validator happily accepts `""`, and dotenv's own convention reads bare keys
    as unset. Validation still owns YAML-supplied emptiness (e.g. `ai_model: ""` fails).
  - **No whitespace stripping** (Ruling, round 2): `" 20"` / `"20 "` hit the
    strict regexes → `ConfigError` naming the env var. Fail-fast; "we strip" is
    never invented later. (Pinned by a test.)
  - Type-gap ruling (test round Q1): four keys (`protocol.timeout_ms`,
    `protocol.heartbeat_seconds`, `logging_config.max_file_size_mb`,
    `decision.cooldown_seconds`) default to `int` but their validators accept any
    number. Env coercion follows the **default's** type, so env sets these as int
    only; fractional values remain a YAML-only surface. Accepted: the env surface
    is predictable ("same type as the default") and strictly narrower; documented
    in CONFIGURATION.md rather than adding a hand-maintained float exception set.
  - `monitor_index` (the only `None`-defaulted leaf): always coerced as int, strict
    decimal. No `null` sentinel — to return to Auto, unset the variable (env is
    per-invocation, so that is natural). `serial_port` coerces as str, so env can
    never reset the port to null; unset the variable for the YAML/default value.
- **Range violations via env** (e.g. `SCENESENSE_CAPTURE_FPS=61`, or an env value
  that only breaks a cross-layer rule like `enter <= exit`): surfaced by the
  existing `_validate`, which names the dotted config path and the offending
  value — the message does not name the env var. Accepted (Ruling): the value in
  the message is the env-supplied one, which is enough to find the variable; a
  reverse map from config path back to env name would duplicate `_validate`.
- **Unknown `SCENESENSE_*`** (prefix matches, name not derived from a leaf):
  `logger.warning` + ignore, mirroring `_strip_unknown_keys`. Other env vars are
  never touched.
- **dotenv (Ruling, test round Q3):** read `.env` with `dotenv_values()` — **not**
  `load_dotenv()` — into a local dict, keep only `SCENESENSE_`-prefixed keys, and
  merge under the real process environment (a key present in `os.environ` wins;
  `.env` never touches `os.environ` or any other process state). `dotenv_values`
  is read with `encoding="utf-8-sig"` (BOM-tolerant) and **`interpolate=False`**
  (Ruling, round 2 CQ1: values are verbatim — `$`-containing values must not be
  mangled against the live environment, and a typo'd `${SCENESENSE_FOO}` must not
  silently expand to `""` and trip the empty-means-unset rule). dotenv itself
  handles `export` prefixes, quoting, comments, and CRLF; duplicate keys are
  last-wins (dotenv behaviour, not documented). `.env` names must be uppercase —
  the prefix filter is case-sensitive (documented, no code).
  Ruling (test round Q4): a missing `.env` is a no-op; an **unreadable or
  undecodable `.env` raises `ConfigError`** naming the path — same policy as
  `_read_yaml` (SS-008 D4), because silently ignoring a file the user wrote is
  worse than failing fast. (Consequence, documented: a broken `.env` also fails
  `save_overlay`, which calls `load()`.)
  Ruling (round 2 R1): the `.env` path is resolved **inside `load()`** behind a
  module-level seam `_env_file()` returning `_REPO_ROOT / ".env"` — never a
  module-level constant, or `monkeypatch.setattr(config.loader, "_REPO_ROOT", …)`
  would not affect `.env` discovery.
  Ruling (test round Q6, corrected round 2 CQ5): a new `tests/conftest.py` is in
  scope. Exactly one test module loads config at collection time
  (`tests/unit/decision/test_decision_engine.py:13`), and no autouse fixture can
  reach collection — so conftest scrubs `SCENESENSE_*` from `os.environ` at
  conftest import (defensive for ambient vars) and an autouse fixture (a)
  re-scrubs before each test and (b) **neutralizes `.env` discovery only** by
  monkeypatching `config.loader._env_file` to a nonexistent path — it must NOT
  swap `_REPO_ROOT` globally, or collection-time `DECISION_CONFIG` (computed from
  the real repo files) would disagree with per-test loads. New tests monkeypatch
  `config.loader._REPO_ROOT` to `tmp_path` (precedent:
  `test_load_is_cwd_independent`) and/or `_env_file` to a tmp `.env`, so no test
  ever reads a developer's real `.env`.
- **Env-name matching:** iterate `os.environ.items()` and match the `SCENESENSE_`
  prefix rather than probing fixed names — Windows `os.environ` lookup is
  case-insensitive but Linux CI is not, and iteration matching makes dev and CI
  agree. `SCENESENSE` (no trailing underscore) and `SCENESENSEXYZ` are ignored
  silently; `SCENESENSE_*` that matches no leaf (including
  `SCENESENSE_DECISION_SCENE_MAPPINGS_FOREST_SCENT`) gets the unknown-key warning.
- **Logging:** one `logger.debug` per applied override (name + coerced value);
  unknown `SCENESENSE_*` gets the warning above; skipped-because-empty gets a
  debug line. No info-level noise per boot.
- **`save_overlay`** keeps calling `self.load()`; a broken env var therefore makes
  the UI save fail with `ConfigError` naming the env var. Accepted: fail-fast,
  consistent with boot behaviour.
- **UI interplay (Ruling, test round Q8):** the settings window shows the effective
  config (`load()`, env included) and a Save therefore bakes env-shown values into
  `config.local.yaml`. Accepted and documented: the UI is a deliberate
  "make this permanent" action, and making it show YAML-only values would be a
  UI redesign outside issue #25's scope.
- **Docs are a deliverable:** `docs/implementation/CONFIGURATION.md` — move the
  Environment Variables section out of the aspirational block (replace the
  `SCENESENSE_DEBUG`/`SCENESENSE_LOG_LEVEL`/`SCENESENSE_AI_DEVICE` examples with
  the real mechanical naming, precedence, coercion rules, and the
  int-only/narrower-than-YAML notes) and update the "Current State" paragraph;
  `docs/development/TASKS.md` §2 status line flips to complete (test-count lines
  stay for the post-merge sync, per repo convention).

## Left to the builder

- Exact function split inside `loader.py` (the plan specifies a single private
  `_apply_env_overrides(config, env)` + name-derivation helper) and test
  parametrization; hermetic fixture strategy for the two existing test modules.
- Whether to also state the shipped behaviour in CONFIGURATION.md's
  "Environment Variables" section (yes — move it out of the "not implemented"
  paragraph and correct the aspirational examples).