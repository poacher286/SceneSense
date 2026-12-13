# Config UI (Minimal) Design — issue #28

> **Status:** Draft pending approval (brainstormed 2026-12-13)
> **Issue:** #28 · TASKS.md §11 · Approach A chosen in conversation (settings editor, apply on restart)

## Intent and why

SceneSense's POC settings live in one hand-edited `config.yaml`. Issue #28 asks for a minimal desktop window exposing four settings — serial port, monitor, FPS, simulation mode — so the user can flip simulation before the ESP32 arrives, pick a COM port once hardware shows up, and tune capture without editing YAML. Chosen approach: **A — settings editor applied on restart**, not the live hot-apply dashboard (B).

## Goals

- One window exposing exactly the four #28 settings, validated the same way as the loader.
- Settings persist across restarts; the running app is untouched until the next launch.
- All settings logic testable in CI **without Qt/PySide6 installed**.
- The drift guard (`test_shipped_config_matches_defaults`) stays green.

## Non-goals

- Live scene/device status display, hot reloading, or applying settings to a running app.
- Exposing other keys (`ai_model`, `logging_config`, `stabilizer`, `decision`) — YAML remains the full-fidelity interface.
- CONFIGURATION.md's multi-file configuration vision.
- Event-bus thread safety (#27): this design has zero bus involvement.

## Anti-goals

- No new runtime dependency (PySide6 6.11.1 is already in `requirements.txt`; it stays out of the CI install subset).
- No UI-written changes to `config.yaml`.
- No changes to `app/main.py` or `Bootstrap`'s lifecycle (start/stop/run_forever). The one allowed Bootstrap touch: `initialize_capture()` threading `monitor_index` into `ScreenCapture` — without it the feature is inert (builder check #2).

## Constraints

- Python 3.12; stdlib + PySide6 + pyserial + mss only (all existing).
- The CI test job installs a curated subset (pytest, numpy, cv2, mss, colorama, PyYAML, pyserial) and must stay PySide6-free: widget tests use `pytest.importorskip("PySide6")`.
- Drift guard SS-008 D2: `config.yaml` and `DEFAULT_CONFIG` change in the same commit.
- House patterns: `ConfigError` with one actionable dotted-path message; module `Logger`s; the loader's layering and `_strip_unknown_keys` semantics; `_is_int` excludes bool.

## Approaches

**A — settings editor, apply on restart (chosen).** Two placements:

- **A1. Standalone tool: `python -m app.ui` (chosen).** Opens a PySide6 window that edits settings; never touches a running app. Zero changes to `main.py`/`Bootstrap`/`run_forever`. UX promise: "Saved — restart SceneSense to apply."
- A2. Window inside the running app (rejected). `main.py` blocks on `Bootstrap.run_forever()`; folding Qt into that loop — or building an in-process restart — is hot-reload territory: B's scope under another name.

**B — live dashboard, hot-apply (rejected in conversation).** Device-side hot-apply is feasible today (the controller's `stop()`/`start()` are idempotent), but FPS/monitor changes need capture-thread restart hooks and live status pulls in #27 bus thread safety. Roughly 2–3× the scope; revisit after #27 lands.

**Write-back: `config.local.yaml` overlay (chosen) vs editing `config.yaml` (rejected).** Direct edits would break the drift guard on any machine that saves once, and a YAML round-trip loses comments. The overlay file is gitignored, machine-local, and reuses the loader's existing merge machinery.

## Design

### 1. Config layering (`config/loader.py`)

Load order: `DEFAULT_CONFIG` ← `config.yaml` ← `config.local.yaml`. Each file layer passes through `_strip_unknown_keys`; `_validate` runs on the merged result unchanged. New pieces:

- `ConfigLoader.local_path` — `config.local.yaml` beside `config_path` (repo root).
- `load()` merges the local overlay when it exists; unreadable/invalid YAML raises `ConfigError` naming the path, same as the `config.yaml` layer.
- `save_overlay(updates: dict)` — merges `updates` over the current load, runs `_validate` on the result (a bad value fails with a house-style message and never reaches disk), then **replaces** `config.local.yaml` with exactly `updates`. The UI is the sole writer of this file; whole-file replacement keeps the semantics simple.

`.gitignore`: add the repo-root `config.local.yaml`. (The existing `config/local.yaml` entry is stale — it names a path that does not exist.)

### 2. New config key: `monitor_index`

- `DEFAULT_CONFIG["monitor_index"] = None` — `int | null`; `null` keeps today's behavior (mss `monitors[1]`, first physical monitor).
- **Index basis (builder check #1):** `monitor_index` is a **0-based index into physical monitors** — mss `monitors[1:]` — so `0` = first physical = the primary, and the virtual all-monitors entry at mss index 0 is never selectable. The UI combo maps positionally: "Auto (primary)" → `null`, physical monitor *k* → *k*. A saved index out of range for the current machine displays as "Auto (primary)" in the combo; the capture-side error remains the authoritative guard.
- Same-commit updates: `config.yaml`, `_validate` (null or int ≥ 0; bool trap per house `_is_int`), drift guard, and CONFIGURATION.md's Current State section, which documents the layering (builder check #3).
- Wiring: `app/capture/capture.py:19` (`self.monitor = self.monitor_manager.get_primary_monitor()`) selects through `MonitorManager`: `null` → `get_primary_monitor()`; an int → `list_monitors()[index + 1]`. Out-of-range index (machine-dependent list length) raises `ConfigError` naming the key, the index, and the monitor count — capture construction already surfaces `ConfigError`/`ValueError` as a one-message exit (SS-008 NFR in `main.py`). `Bootstrap.initialize_capture()` threads the value to `ScreenCapture` the way it already threads `capture_max_side` — the one allowed Bootstrap touch (see Anti-goals).

### 3. UI (`app/ui/`)

- `app/ui/__main__.py` — `python -m app.ui`: `QApplication` + window + event loop.
- `app/ui/settings_window.py` — `SettingsWindow(QWidget)`:
  - **Serial port**: editable `QComboBox` populated from `serial.tools.list_ports.comports()`; current value from the loaded config.
  - **Monitor**: `QComboBox` — "Auto (primary)" (`null`) plus one entry per physical monitor (mss `monitors[1:]`, same source capture uses; positional mapping per §2).
  - **FPS**: spin box for `capture_fps`.
  - **Simulation**: check box.
  - **Save** → `save_overlay({serial_port, monitor_index, capture_fps, simulation})` → status line "Saved — restart SceneSense to apply."; a `ConfigError` renders its message in the status line.
- **Thin-widget rule**: enumeration, merging, validation, and selection logic live in `config/` and `app/capture/monitor.py` (pure Python, CI-testable); the Qt modules hold layout and wiring only.

### 4. Testing

- **CI (no PySide6):** overlay merge order; `save_overlay` round-trip and validation failure; unknown-key stripping on the local layer; `monitor_index` validation; `MonitorManager` index selection (fake mss); drift guard unchanged.
- **Local only (`importorskip`):** widget smoke test under `QT_QPA_PLATFORM=offscreen` — window builds from a config fixture, Save writes the expected overlay file.

## Left to the builder

- Widget layout, exact labels, monitor label format, FPS spin-box range/step.
- `__main__.py` boilerplate details (keep default styling).
- Whether the port combo shows device names only, or device + description.

## Out of scope, noted

- TASKS.md §11 status flip and closing #28 happen in the docs pass when this design's implementation merges.