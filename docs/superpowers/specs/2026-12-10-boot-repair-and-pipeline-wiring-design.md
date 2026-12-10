# Spec: Boot Repair & Runtime Pipeline Wiring

**Date:** 2026-12-10  
**Author:** SceneSense Development Team — Generated with Claude Code  
**Spec ID:** SS-005 (proposed — see Hygiene Task H1: SS-004 is double-claimed by the logging and stabilizer docs)  
**Related:** SS-004 (Logging & Diagnostics), SS-002 (Screen Capture), Stabilizer merge (commits 897bbdc, efee616, 60ab945)

---

## Project Overview

Repair the integration layer so SceneSense actually boots and runs: fix the confirmed launch-blocking and silently-failing defects found during the 2026-12-10 verification pass, then wire the existing components (capture → AI → stabilizer) into a runtime pipeline that the Phase 1 demo will eventually extend with the decision engine and device output.

**Why this exists:** the 63-test suite is green, but `python -m app.main` crashes immediately, and even with crashes fixed no code path connects capture to AI to stabilizer at runtime. The tests validate components in isolation (mock buses, hand-built log records) and never execute `Bootstrap.start()`, the real `EventBus`, or `ScreenCapture`. This spec is the repair + wiring work; it is deliberately scoped to make *existing* components work together.

---

## Background: Verified Defect Inventory

All defects below were reproduced by running the app and probing each boot stage on 2026-12-10 (Windows 11, Python 3.12.10). Line numbers refer to that date's `main`.

### A. Launch blockers (crash in execution order)

| # | Location | Defect | Evidence |
|---|----------|--------|----------|
| A1 | `app/main.py:14` → `app/bootstrap.py:12` | `Bootstrap(log_level=log_level)` — `__init__` accepts no such kwarg | `TypeError` on `python -m app.main` |
| A2 | `app/bootstrap.py:30,109` | `start()` calls `load_configuration()` before `initialize_logger()`, but `load_configuration()` logs via `self.logger` while it is `None` | `AttributeError` |
| A3 | `app/bootstrap.py:103,123,190` | Printf-style calls `logger.info("...%s", value)`; `Logger.info` only accepts `(message, **kwargs)` | `TypeError` (confirmed by probe) |
| A4 | `app/bootstrap.py:116` | `from app.events.events import ScentTriggered` — `events.py` defines only `FrameCaptured`; `SceneDetected`, `SceneChanged`, `ScentTriggered` exist nowhere. Import sits *outside* the surrounding try/except | `ImportError` (confirmed by probe); same missing names break `bootstrap.py:129` and `ai_engine.py:70` |
| A5 | `app/events/event_bus.py:63,120` | `self._metrics` never initialized in `__init__`; `subscribe()` and `publish()` both use it | Every subscribe/publish raises `AttributeError`. Callbacks are appended *before* the crash, leaving half-registered subscribers |
| A6 | `app/events/event_bus.py:130` | `logging.DEBUG` referenced; `logging` never imported in the module | `NameError` on every publish that reaches the debug branch |
| A7 | `app/capture/capture.py:32-35` | `print_monitor_info()` reads `self.monitor`, never assigned in `__init__` (only `monitor_manager`) | `AttributeError` (confirmed by probe); kills `run_capture_diagnostics()` |
| A8 | `app/capture/capture.py:51,64` | `capture_once()` uses bare `logger.debug/info` — no module-level `logger` exists (only `self.logger` and unused `_logger_instance`) | `NameError`; capture can never succeed even after A7 |

### B. Silent failures (no crash, feature dead)

| # | Location | Defect |
|---|----------|--------|
| B1 | `app/logger/logger.py:56-61` vs `209-210` | `_RotatingFileHandler` is called with `encoding="utf-8"` but its `__init__` accepts only `(filename, maxBytes, backupCount)` and does not forward kwargs → `TypeError`, swallowed by catch-all `except Exception` → JSON file logging (SS-004 FR2) never initializes, console-only forever |
| B2 | `app/logger/logger.py:62` | `file_handler.setLevel(getattr(logging, self.level.upper()))` — `self.level` is an int; `.upper()` raises `AttributeError` (also silently kills the file handler) |
| B3 | `app/logger/logger.py:68` | `except OSError` branch references undefined `log_dir` → `NameError` on that path |
| B4 | `app/logger/logger.py:93-96` | `_log()` absorbs `method=`/`extra=` kwargs and never attaches them to the `LogRecord` → formatter's method/duration rendering (SS-004 FR3) never fires from real calls; only hand-built test records exercise it |
| B5 | `app/bootstrap.py:193-198` | Passes `logger=` to `SceneStabilizer`, whose signature (`scene_stabilizer.py:26-31`) has no such param → `TypeError`, swallowed by `initialize_stabilizer` → `stabilizer = None`. The just-merged stabilizer cannot be constructed by the real app |
| B6 | `app/bootstrap.py:129-146` | Crash-reporter init imports the same missing events (A4); on failure `self.crash_reporter` stays `None`, and the capture-failure path (`bootstrap.py:236`) would then `AttributeError` on `None`. Also builds `event_types` list that is never used (dead code) |

### C. Wiring gaps (pipeline does not exist at runtime)

| # | Location | Defect |
|---|----------|--------|
| C1 | `app/bootstrap.py:168-182` | `_handle_scene_detected` only *logs* raw AI predictions; never calls `SceneStabilizer.process()`. The stabilizer never subscribes to anything |
| C2 | `app/bootstrap.py:185-198` | `on_stable_change` wrapper calls `self.stabilizer.on_stable_change(event)` — but that attribute *is* the wrapper (set in `scene_stabilizer.py:52`). Latent infinite recursion the moment the stabilizer invokes its callback |
| C3 | `app/stabilizer/scene_stabilizer.py:62-115` | `process()` returns a `StableSceneDetectedEvent` but never publishes it to the bus nor invokes `on_stable_change`; nothing in `app/` calls `process()` at all (tests only) |
| C4 | `app/bootstrap.py:24-46` | `start()` initializes modules, prints "ready", and returns → process exits. No capture loop, no threads; the CLAUDE.md threading model exists only on paper |
| C5 | `app/stabilizer/scene_stabilizer.py:77` | `process(scene)` discards real AI confidence (`buffer.add(scene, 1.0)` placeholder) → `confidence_threshold` config (0.80) is dead; every full buffer passes |
| C6 | No runtime wiring | Nothing calls `AIEngine.on_frame_captured()`; capture and AI are never connected |

### D. Test blind spots (why green tests missed all of the above)

- Zero tests exercise the real `EventBus` — all stabilizer tests use a local `MockEventBus`.
- Logger tests hand-build `LogRecord`s with `method` attributes; they test formatters, not the wiring that would attach those attributes.
- `test_bootstrap_initializes_logger` only asserts `bootstrap.logger is None`; `start()` and `main()` are never executed.
- No test imports `ScreenCapture`.

### E. Tooling

- `python -m ruff check` (documented in CLAUDE.md) fails: ruff is not in `requirements.txt` and not installed for the project's Python 3.12.

---

## Requirements

### Functional Requirements

#### FR1: Application boots and stays running
**Given:** a machine with a display and the project dependencies installed  
**When:** the user runs `python -m app.main` (with or without `-l/--level`)  
**Then:** `Bootstrap.start()` completes every initialization step without exception, prints the ready banner, and the process **keeps running** the pipeline loop until interrupted (Ctrl+C exits cleanly with code 0).

#### FR2: Event bus works with the real class
**Given:** an `EventBus` instance created by `Bootstrap`  
**When:** modules call `subscribe(name, cb)` and `publish(name, data)`  
**Then:** callbacks fire in subscription order, exceptions in one callback do not block others (current error-collecting behavior retained), per-event metrics (`publish_count`, timings, subscriber counts) accumulate, and `get_metrics_snapshot()` / `get_metrics()` return real data. Publishing with no subscribers keeps the current warning + error-string behavior.

#### FR3: Logger honors both calling conventions and attaches structured fields
**Given:** any module calling `logger.info(msg)`, `logger.info("fmt %s", value)`, or `logger.info(msg, method="x", duration_ms=1.2)`  
**Then:** (a) printf-style positional args are %-formatted into the message (stdlib `logging` semantics); (b) `method`, `duration_ms`, and other extra fields are attached to the `LogRecord` and rendered by `ConsoleFormatter`/`JsonFormatter`; (c) the rotating JSON file handler initializes successfully at `logs/scenesense/app.log` (10 MB / 5 backups), i.e. SS-004 FR2 actually works at runtime; (d) `exc_info=True` passed to `error()`/`exception()` produces a traceback in output.

#### FR4: Capture module functions
**Given:** `ScreenCapture(logger=...)` on a machine with a display  
**When:** `print_monitor_info()` and `capture_once()` are called  
**Then:** primary-monitor geometry is read from `MonitorManager.get_primary_monitor()` (no undefined attribute), frames are captured via `mss`, and log calls use the instance logger with `method=`/`duration_ms` fields intact.

#### FR5: Stabilizer constructs from Bootstrap and honors confidence
**Given:** `Bootstrap.initialize_stabilizer()` with config `{buffer_size, minimum_votes, confidence_threshold}`  
**Then:** `SceneStabilizer` is constructed successfully (logger support per D4), and `process(scene, confidence)` feeds the *real* confidence into the prediction buffer so `confidence_threshold` filters low-confidence scenes (default `confidence=1.0` preserved for backward compatibility; existing tests must stay green).

#### FR6: End-to-end pipeline runs
**Given:** the app booted (FR1)  
**When:** the pipeline loop executes at `capture_fps` (5)  
**Then:** each iteration captures a frame → `AIEngine.on_frame_captured(frame)` publishes `SceneDetectedEvent` → the stabilizer subscribes, calls `process()` with the real scene + confidence → on a stable scene the stabilizer publishes `StableSceneDetectedEvent` on the bus and invokes `on_stable_change`. A Bootstrap-level subscriber logs stable scenes (observability until the decision engine exists). Ctrl+C stops the loop and joins threads.

#### FR7: Missing event dataclasses defined
**Given:** `app/events/events.py`  
**When:** modules import `SceneDetected`, `SceneChanged`, `ScentTriggered` (as `bootstrap.py:116,129` and `ai_engine.py:70` already do)  
**Then:** the imports resolve. Dataclasses follow the CLAUDE.md "Adding a New Event" pattern; bus keys remain the strings already used in code (`SceneDetectedEvent`, `StableSceneDetectedEvent`, …) per D2.

#### FR8: Lint tooling available
**Given:** `python -m pip install -r requirements.txt` on a clean environment  
**When:** the user runs `python -m ruff check app tests` (CLAUDE.md documented command)  
**Then:** ruff is installed and the command runs.

### Non-Functional Requirements

- **NFR1:** Startup to ready banner < 2 s (matches SS-004 integration criterion).
- **NFR2:** No silent failure remains: every `except` in boot path logs at ERROR+ with context; the catch-all in `initialize_stabilizer` must not mask constructor incompatibilities as warnings-only behavior (stabilizer failure ⇒ visible ERROR + `start()` reports degraded state).
- **NFR3:** No infinite recursion in callback wiring (C2) — callback flows are one-directional: stabilizer → bus/subscribers.
- **NFR4:** Pipeline loop respects `capture_fps` and uses daemon threads so Ctrl+C/main-thread exit terminates the process.
- **NFR5:** All 63 existing tests remain passing; new tests (see Success Criteria) cover the previously untested integration seams.

---

## Design Decisions

### D1: Fix the Logger API in shared code, not at call sites
**Option A:** rewrite every printf-style call site in `bootstrap.py` (and anywhere else) to f-strings.  
**Option B:** extend `Logger` methods to accept `*args` (stdlib %-formatting semantics) and route `**extra` onto the `LogRecord` via stdlib `extra=`.

**Decision:** **Option B.** Callers already assume stdlib `logging` semantics (that is what broke them); fixing the shared class fixes the root cause once (CLAUDE.md: bug fixes go in shared code) and keeps future call sites convention-compatible. `exc_info`/`stack_info` must be popped from `**extra` and forwarded as named stdlib params. Extra keys that collide with reserved `LogRecord` attributes must be rejected or renamed — implementation must check against stdlib's reserved set.

### D2: Keep string-keyed event bus; add the missing dataclasses
**Option A:** migrate the bus to dataclass-typed keys.  
**Option B:** keep `publish(str, dict)` as-is; define `SceneDetected`, `SceneChanged`, `ScentTriggered` dataclasses in `events.py` purely so existing imports resolve and event payloads have a documented shape.

**Decision:** **Option B.** The bus is string-keyed throughout (`ai_engine.py:77`, `bootstrap.py:182`); migrating is a refactor with no boot-repair payoff. Dataclass names stay as imported (`SceneDetected`), bus strings stay as used (`"SceneDetectedEvent"`); the mapping is documented in `events.py` docstrings.

### D3: Config loading must not depend on the logger
**Option A:** reorder `start()` to initialize a default logger before `load_configuration()`.  
**Option B:** remove the single log line from `load_configuration()` and log "Configuration loaded" from `start()` after `initialize_logger()`.

**Decision:** **Option B** — one-line change, preserves the intended order (config first so its level is honored). `Bootstrap.__init__` gains the `log_level` param that `main.py` already passes, and `start()` forwards it to `initialize_logger()`.

### D4: Stabilizer gets an optional logger param
**Option A:** drop `logger=` from `bootstrap.py:193`.  
**Option B:** add `logger=None` to `SceneStabilizer.__init__`, defaulting to the current stdlib logger.

**Decision:** **Option B.** With A, stabilizer logs vanish (its stdlib logger tree has no handlers and does not propagate to the `"scenesense"` tree). B keeps existing tests green (param optional) and routes stabilizer logs through the app Logger when Bootstrap provides it.

### D5: Stabilizer publishes its own events; Bootstrap's recursive wrapper is removed
**Option A:** keep `process()` returning an event and let Bootstrap publish it.  
**Option B:** `process()` publishes `StableSceneDetectedEvent` on the injected bus itself and invokes `on_stable_change`; Bootstrap passes a plain logging callback (not a self-referential wrapper) and additionally subscribes to the bus for observability.

**Decision:** **Option B.** The stabilizer already holds `event_bus`; returning the event to a publisher that also wraps the callback back into the stabilizer is what creates the C2 recursion. One-directional flow, no wrapper indirection.

### D6: Single pipeline thread for capture → AI
**Option A:** separate capture and AI threads with a `queue.Queue` frame buffer (CLAUDE.md threading model).  
**Option B:** one daemon thread: `capture_once()` → `ai.on_frame_captured(frame)` → sleep to `capture_fps`.

**Decision:** **Option B for this spec.** At 5 FPS with a placeholder AI, sequential execution is simpler and meets latency targets; the capture→AI handoff is a thread-internal call, not cross-module event communication (AI still publishes via the bus). Revisit with the decision engine / real CLIP inference, where per-stage timing justifies A. Documented as a deliberate deviation from the CLAUDE.md threading sketch.

### D7: Confidence threading keeps a backward-compatible default
`process(scene, confidence=1.0)`: Bootstrap passes the AI's real confidence; existing single-arg test calls keep working; one new test proves a below-threshold confidence is rejected. Avoids a test-breaking signature change while making the threshold live.

### Out of scope (explicitly deferred)
- Real CLIP/model integration — `AIEngine.predict_scene` stays a labeled placeholder (its docstring already defers this; it is a separate Phase 1 task and needs its own spec).
- Decision engine, ESP32/serial communication, dashboard UI — untouched.
- `INTEGRATION_PLAN.md` (Steamworks auth) — not part of any roadmap phase; excluded.
- Multi-thread capture/AI redesign (see D6).

---

## Open Questions (Resolved 2026-12-10)

1. **Q1:** Should `Bootstrap.start()` fail hard (raise) if the stabilizer fails to initialize, or run degraded (capture+AI only) with a prominent ERROR?  
   *Resolution:* **Adopted proposal** — run degraded (capture+AI only) with ERROR log + "degraded" note in the ready banner; a boot failure here blocks all other debugging. NFR2 enforcement (ERROR log mandatory) makes the degraded state visible.
2. **Q2:** Boot smoke test environment: mock at the `mss` boundary (works headless/CI) or require a display?  
   *Resolution:* **Adopted proposal** — mock `mss` for CI-runnable tests; keep one manual smoke-test checklist item for real display.
3. **Q3:** SS-004 numbering collision (logging doc vs stabilizer doc). Renumber the stabilizer doc, or drop IDs from implementation docs entirely?  
   *Resolution:* **Adopted proposal** — this spec is SS-005; renumber the stabilizer implementation doc at the next docs touch, tracked as Hygiene Task H1.

---

## Success Criteria

### Unit tests required (new)

- [ ] `test_event_bus.py` — real-class tests: subscribe/publish ordering, subscriber exception isolation, metrics accumulation, unsubscribe, `clear_metrics`, no-subscriber publish warning, `_metrics` present after construction
- [ ] `test_logger_api.py` — printf-style args format correctly; `method`/`duration_ms`/custom extras land on the record and render in console + JSON output; reserved-key collision handling; file handler initializes (encoding accepted, int level accepted); `exc_info=True` emits traceback
- [ ] `test_capture.py` — `print_monitor_info()` and `capture_once()` work against a mocked `mss`; monitor geometry comes from `MonitorManager`
- [ ] `test_bootstrap_boot.py` — `Bootstrap(log_level="INFO").start()` completes with `mss`/serial boundaries mocked; ready banner printed; pipeline thread started; clean shutdown
- [ ] Stabilizer additions — `process()` rejects below-threshold confidence; `process()` publishes `StableSceneDetectedEvent` on a real bus; `on_stable_change` invoked once per stable event (no recursion)
- [ ] `test_pipeline_integration.py` — frame → AI publish → stabilizer → `StableSceneDetectedEvent` observed on the bus (mocked capture boundary, real bus, real stabilizer)

### Acceptance checks

- [ ] `python -m app.main` boots to ready banner and keeps running; Ctrl+C exits cleanly (all 63 existing tests plus new tests pass)
- [ ] `python -m app.main -l DEBUG` shows method/duration fields in console output (SS-004 FR3 visible at runtime)
- [ ] `logs/scenesense/app.log` exists after a run and contains JSON records with `method`/`duration_ms` where applicable (SS-004 FR2 working)
- [ ] Stabilizer initializes (no "Failed to initialize stabilizer" ERROR) and stable scenes appear in logs during a run
- [ ] `python -m ruff check app tests` runs without "No module named ruff"
- [ ] No `except` block in the boot path swallows an exception without an ERROR-level log (NFR2 audit)

---

## Files to Create/Modify

| File | Action | Reason |
|------|--------|--------|
| `app/events/events.py` | Modify | Add `SceneDetected`, `SceneChanged`, `ScentTriggered` dataclasses (A4, FR7) |
| `app/events/event_bus.py` | Modify | Init `_metrics` in `__init__`; `import logging` (A5, A6, FR2) |
| `app/logger/logger.py` | Modify | `*args` + extra→record in `_log`; fix `_RotatingFileHandler` encoding, `level.upper()`, `log_dir` NameError (A3, B1–B4, FR3) |
| `app/bootstrap.py` | Modify | `log_level` param; config-logging order; remove dead `event_types`; stabilizer construction + callback wiring; pipeline thread + graceful shutdown (A1–A3, B5, B6, C1, C2, C4, FR1, FR6) |
| `app/capture/capture.py` | Modify | Assign `self.monitor` from `MonitorManager`; bare `logger` → `self.logger` (A7, A8, FR4) |
| `app/stabilizer/scene_stabilizer.py` | Modify | Optional `logger` param; `process(scene, confidence=1.0)`; publish + callback on stable event (B5, C3, C5, D4, D5, FR5, FR6) |
| `app/main.py` | No change | Works once `Bootstrap` accepts `log_level` |
| `app/ai/ai_engine.py` | No change | `SceneDetected` import resolves via events.py fix |
| `requirements.txt` | Modify | Add pinned `ruff` (FR8) |
| `tests/unit/test_event_bus.py` | New | Real EventBus tests (D-class gap) |
| `tests/unit/test_logger_api.py` | New | Logger calling-convention + file-handler tests |
| `tests/unit/test_capture.py` | New | Capture tests with mocked `mss` |
| `tests/unit/test_bootstrap_boot.py` | New | Boot smoke + shutdown test |
| `tests/unit/test_pipeline_integration.py` | New | End-to-end wiring test |
| `tests/unit/stabilizer/test_scene_stabilizer.py` | Modify | Add confidence + publish/callback tests (existing tests stay green via D7 default) |

---

## Task List

### Phase 1 — Boot repair (defects A + B)

- [ ] **T1** `events.py`: define `SceneDetected`, `SceneChanged`, `ScentTriggered` dataclasses; document bus-string mapping (FR7)
- [ ] **T2** `event_bus.py`: `self._metrics = {}` in `__init__`; `import logging` (A5, A6)
- [ ] **T3** `logger.py`: stdlib-compatible `_log` (`*args` formatting, extra→record with reserved-key guard, `exc_info`/`stack_info` forwarding); fix `_RotatingFileHandler` encoding passthrough, int-level handling, `log_dir` NameError (A3, B1–B4)
- [ ] **T4** `bootstrap.py`: add `log_level` to `__init__` + forward in `start()`; move config-loaded log after logger init; delete dead `event_types` import block; keep crash-reporter init intact now that imports resolve (A1, A2, B6, D3)
- [ ] **T5** `capture.py`: set `self.monitor = self.monitor_manager.get_primary_monitor()`; replace bare `logger` with `self.logger` in `capture_once` (A7, A8)
- [ ] **T6** `scene_stabilizer.py`: add optional `logger=None` param (B5, D4)
- [ ] **T7** `requirements.txt`: add pinned ruff; verify `python -m ruff check app tests` runs (FR8)
- [ ] **Gate:** probe script from the verification pass replaced by `test_bootstrap_boot.py` — `start()` completes; no launch blockers remain

### Phase 2 — Pipeline wiring (defects C)

- [ ] **T8** `scene_stabilizer.py`: `process(scene, confidence=1.0)` feeds real confidence; publish `StableSceneDetectedEvent` on the bus + invoke `on_stable_change` (C3, C5, D5)
- [ ] **T9** `bootstrap.py`: subscribe stabilizer to `SceneDetectedEvent` → `process(scene, confidence)`; replace self-referential `on_stable_change` wrapper with plain logging callback + bus subscriber for observability (C1, C2, D5)
- [ ] **T10** `bootstrap.py`: pipeline daemon thread (capture → `ai.on_frame_captured` at `capture_fps`) + `threading.Event` stop flag + graceful shutdown in `main()` (C4, C6, D6, NFR4)
- [ ] **Gate:** manual run shows stable scenes flowing to the log within ~buffer_size×(1/fps) seconds

### Phase 3 — Tests & hygiene (defect D)

- [ ] **T11** New test files per Success Criteria (real EventBus, Logger API, capture mocked, boot smoke, pipeline integration)
- [ ] **T12** Stabilizer test additions: confidence rejection, publish on real bus, callback invoked once
- [ ] **T13** NFR2 audit: every boot-path `except` logs ERROR+ with context
- [ ] **H1** (hygiene, needs Q3 approval) Resolve SS-004 double-claim; refresh stale status markers in `docs/development/TASKS.md`

---

## Approval Status

**Status:** ✅ **Approved 2026-12-10** — user approved the spec and adopted the proposed resolutions for Q1–Q3 ("go with your recommendation").

Next steps (per `SPEC_DRIVEN_WORKFLOW.md` Step 5):
1. Commit this spec to git
2. Invoke `writing-plans` skill → detailed implementation plan
3. User approves the implementation approach
4. Implementation begins with TDD: Phase 1 → gates → Phase 2 → Phase 3