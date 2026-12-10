# Boot Repair & Pipeline Wiring Implementation Plan (SS-005)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `python -m app.main` boot cleanly and keep the capture → AI → stabilizer pipeline running until Ctrl+C, with real logging, a real event bus, and graceful shutdown.

**Architecture:** Fix the existing modules in place (Logger API, EventBus, ScreenCapture, SceneStabilizer, Bootstrap) rather than rewrite them. One daemon pipeline thread inside Bootstrap drives capture → AI at `capture_fps`; the stabilizer publishes `StableSceneDetectedEvent` on the string-keyed bus itself (D5). Dataclasses in `events.py` exist so imports resolve; bus strings stay unchanged (D2).

**Tech Stack:** Python 3.12.10, pytest 9.2.0, mss 10.2.0, numpy 2.2.6, ruff 0.17.5 (new pin), Windows 11 / Git Bash.

**Spec:** `docs/superpowers/specs/2026-12-10-boot-repair-and-pipeline-wiring-design.md` (SS-005, approved 2026-12-10)

**Branch:** `feat/boot-repair-pipeline-wiring` (already checked out; spec committed as 2cba38b)

## Global Constraints

- Python 3.12.10, Windows 11, Git Bash. `python -m pytest` runs from the repo root (CWD must be repo root for imports).
- NFR5: all 63 existing tests remain passing after every task (baseline re-confirmed 2026-12-10: 63 passed in 0.42s). Every task's commit step runs the full suite first.
- D2: bus strings stay exactly `"SceneDetectedEvent"`, `"StableSceneDetectedEvent"`, `"ScentTriggered"`.
- D7: `process(scene, confidence=1.0)` — the default keeps every existing single-arg call working.
- D6/NFR4: single daemon pipeline thread at `capture_fps` (5 → 0.2 s interval); deliberate deviation from the CLAUDE.md multi-thread sketch.
- Q1/NFR2: stabilizer failure must not abort boot — degraded banner + ERROR log with context.
- Q2: mss is mocked in every test; real-display behavior is covered by the manual smoke checklist at the end of this plan.
- Q3: this work is SS-005; `docs/implementation/SCENE_STABILIZER.md` renumbers SS-004 → SS-006 (Task 14).
- NFR1: boot completes in < 2 s (verified in manual smoke, not automated).
- Commit messages end with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.
- ruff==0.17.5 pin; FR8 gate = `python -m ruff check app tests` runs without ModuleNotFoundError. Zero findings is NOT the gate (baseline debt: ~96 findings repo-wide).
- Out of scope: real CLIP, decision engine, ESP32/serial I/O, UI, multi-thread redesign, INTEGRATION_PLAN.md, report.html.

## Review Focus

1. A subscriber raises during `publish()` → remaining subscribers still fire (FR2) → pinned by Task 2 `test_subscriber_exception_does_not_block_others`.
2. A low-confidence prediction never stabilizes regardless of vote count (C5/FR5) → Task 8 `test_below_threshold_never_stabilizes`.
3. Ctrl+C during run → loop stops, thread joins, exit code 0, no traceback (FR1/NFR4) → Task 10 `test_main_keyboard_interrupt_stops_cleanly`.
4. Stabilizer init fails at boot → boot completes degraded with banner note + ERROR log (Q1/NFR2) → Task 7 `test_degraded_boot_when_stabilizer_fails`.
5. Transient capture failure mid-loop → ERROR logged, loop continues (FR1/NFR2) → Task 10 `test_pipeline_survives_transient_capture_failure`.

## File Structure

| File | Action | Task |
|------|--------|------|
| `app/events/events.py` | Modify: +3 dataclasses | 1 |
| `tests/unit/test_events.py` | Create | 1 |
| `app/events/event_bus.py` | Modify: `_metrics` init, `import logging`, snapshot + float fixes | 2 |
| `tests/unit/test_event_bus.py` | Create | 2 |
| `app/logger/logger.py` | Modify: public API, handlers, JsonFormatter exc_info, audit | 3, 4, 13 |
| `tests/unit/test_logger_api.py` | Create (T3/T4), append (T13) | 3, 4, 13 |
| `app/capture/capture.py` | Modify: monitor geometry, instance logger | 5 |
| `tests/unit/test_capture.py` | Create | 5 |
| `app/stabilizer/scene_stabilizer.py` | Modify: logger param, confidence, publish | 6, 8 |
| `tests/unit/stabilizer/test_stabilizer_logging.py` | Create | 6 |
| `tests/unit/stabilizer/test_scene_stabilizer.py` | Modify: hoist 10 mocks, +2 classes | 8 |
| `app/bootstrap.py` | Modify: boot repair, wiring, pipeline, audit | 7, 9, 10, 13 |
| `tests/unit/test_bootstrap_boot.py` | Create (T7), append (T9, T10) | 7, 9, 10 |
| `app/main.py` | Modify: run_forever + KeyboardInterrupt | 10 |
| `tests/unit/test_pipeline_integration.py` | Create | 11 |
| `requirements.txt` | Modify: colorama + ruff pins | 12 |
| `docs/implementation/SCENE_STABILIZER.md` | Modify: SS-004 → SS-006 | 14 |
| `docs/development/TASKS.md` | Modify: 5 status markers | 14 |

Phases: **Phase 1** = Tasks 1-7 → gate: full suite green incl. `test_bootstrap_boot.py` (no boot blockers remain). **Phase 2** = Tasks 8-10 → gate: manual smoke items 1-5. **Phase 3** = Tasks 11-14 → gate: full suite + ruff gate.

---

### Task 1: Scene dataclasses (FR7/T1)

**Files:**
- Modify: `app/events/events.py` (currently 8 lines: `FrameCaptured` dataclass; add after it)
- Test: `tests/unit/test_events.py` (create)

**Interfaces:**
- Consumes: nothing (first task).
- Produces: `SceneDetected(scene: str, confidence: float)`, `SceneChanged(previous_scene: str | None, current_scene: str)`, `ScentTriggered(scene: str)` — all `@dataclass(slots=True)` in `app.events.events`. `app/ai/ai_engine.py:70` imports `SceneDetected`; `app/bootstrap.py:116` imports `ScentTriggered` (both currently fail with ImportError).

- [ ] **Step 1: Write the failing test**

```python
"""Unit tests for event dataclasses (SS-005 T1/FR7)."""

from app.events.events import (
    FrameCaptured,
    ScentTriggered,
    SceneChanged,
    SceneDetected,
)


def test_scene_detected_fields():
    event = SceneDetected(scene="Forest", confidence=0.85)
    assert event.scene == "Forest"
    assert event.confidence == 0.85


def test_scene_changed_fields():
    event = SceneChanged(previous_scene=None, current_scene="Ocean")
    assert event.previous_scene is None
    assert event.current_scene == "Ocean"


def test_scent_triggered_fields():
    assert ScentTriggered(scene="Forest").scene == "Forest"


def test_bus_string_mapping_documented():
    # D2: the bus strings are the contract; dataclasses exist so imports resolve.
    # "ScentTriggered" is subscribed by name in bootstrap.py:118.
    assert ScentTriggered.__name__ == "ScentTriggered"
    # SceneDetected is published under bus string "SceneDetectedEvent"
    # (ai_engine.py:77); the dataclass name differs by design.
    assert SceneDetected.__name__ == "SceneDetected"


def test_frame_captured_still_importable():
    assert FrameCaptured is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_events.py -v`
Expected: FAIL — `ImportError: cannot import name 'SceneDetected'`

- [ ] **Step 3: Add the three dataclasses to `app/events/events.py`**

Same `@dataclass(slots=True)` style as `FrameCaptured`. Docstrings map each class to its bus string (D2 documentation requirement):

```python
@dataclass(slots=True)
class SceneDetected:
    """Raw AI prediction. Published on the bus as "SceneDetectedEvent" (D2)."""

    scene: str
    confidence: float


@dataclass(slots=True)
class SceneChanged:
    """Reserved for the decision engine (Phase 2); not yet published."""

    previous_scene: str | None
    current_scene: str


@dataclass(slots=True)
class ScentTriggered:
    """Subscribed on the bus by name: "ScentTriggered" (bootstrap.py:118)."""

    scene: str
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/test_events.py -v && python -m pytest -q`
Expected: 5 passed; full suite green (68 passed).

- [ ] **Step 5: Commit**

```bash
git add app/events/events.py tests/unit/test_events.py
git commit -m "feat(events): add SceneDetected/SceneChanged/ScentTriggered dataclasses (SS-005 T1)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: EventBus repairs (FR2/T2)

**Files:**
- Modify: `app/events/event_bus.py` — add `import logging` (top, with stdlib imports); add `self._metrics: Dict[str, EventMetrics] = {}` in `__init__` (lines 39-42, A5); replace the `self.get_max_publish_count()` call in `get_metrics_snapshot` (line 158 — the method is defined nowhere in the repo) with local tracking; line 194 `.isoformat()` on a float → return the raw float.
- Test: `tests/unit/test_event_bus.py` (create)

**Interfaces:**
- Consumes: nothing from Task 1 (bus strings are plain strings, D2).
- Produces: working `EventBus(logger=None)` with `subscribe(event_name, callback) -> subscriber_id`, `unsubscribe(event_name, subscriber_id) -> bool`, `publish(event_name, data)` (returns `"Event '<name>' has no subscribers"` when unsubscribed; isolates subscriber exceptions), `get_metrics(event_name=None)`, `get_metrics_snapshot()`, `clear_metrics()`, `metrics` property. Tasks 7/9/11 rely on all of these.

- [ ] **Step 1: Write the failing test**

```python
"""Unit tests for EventBus repairs (SS-005 T2/FR2)."""

import logging

from app.events.event_bus import EventBus


class _StubLogger:
    """Silences Logger side effects; EventBus calls debug/info/warning/error."""

    level = logging.INFO

    def debug(self, *args, **kwargs): pass
    def info(self, *args, **kwargs): pass
    def warning(self, *args, **kwargs): pass
    def error(self, *args, **kwargs): pass


def _bus():
    return EventBus(logger=_StubLogger())


def test_subscribe_works_without_metrics_error():
    # A5: __init__ never created _metrics; line 63 raised AttributeError on first subscribe.
    bus = _bus()
    bus.subscribe("E", lambda d: None)  # must not raise
    assert bus.metrics  # non-empty after subscribe


def test_publish_delivers_to_subscribers_in_order():
    bus = _bus()
    calls = []
    bus.subscribe("E", lambda d: calls.append("first"))
    bus.subscribe("E", lambda d: calls.append("second"))
    bus.publish("E", {"x": 1})
    assert calls == ["first", "second"]


def test_subscriber_exception_does_not_block_others():
    # Review Focus #1: one raising subscriber must not stop the rest.
    bus = _bus()
    calls = []

    def bad(data):
        raise ValueError("blew up")

    bus.subscribe("E", bad)
    bus.subscribe("E", lambda d: calls.append(d))
    bus.publish("E", {"x": 1})
    assert calls == [{"x": 1}]


def test_publish_without_subscribers_returns_error_string():
    bus = _bus()
    result = bus.publish("Nobody", {})
    assert result == "Event 'Nobody' has no subscribers"


def test_publish_at_debug_level_does_not_raise():
    # A6: line 130 referenced logging.DEBUG but event_bus.py never imported logging.
    class _DebugLogger(_StubLogger):
        level = logging.DEBUG

    bus = EventBus(logger=_DebugLogger())
    bus.subscribe("E", lambda d: None)
    bus.publish("E", {})  # must not raise NameError


def test_metrics_accumulate_across_publishes():
    bus = _bus()
    bus.subscribe("E", lambda d: None)
    bus.publish("E", {"n": 1})
    bus.publish("E", {"n": 2})
    metrics = bus.get_metrics("E")
    assert metrics["publish_count"] == 2
    # line 194 called .isoformat() on a perf_counter float -> AttributeError
    assert isinstance(metrics["last_publish_time"], float)


def test_snapshot_reports_totals_and_highest():
    # line 158 called get_max_publish_count(), a method defined nowhere.
    bus = _bus()
    bus.subscribe("A", lambda d: None)
    bus.subscribe("B", lambda d: None)
    bus.publish("A", {})
    bus.publish("A", {})
    bus.publish("B", {})
    snap = bus.get_metrics_snapshot()
    assert snap.total_events_published == 3
    assert snap.highest_publish_count_event == "A"
    assert set(snap.events) == {"A", "B"}


def test_unsubscribe_removes_subscriber():
    bus = _bus()
    calls = []
    first_id = bus.subscribe("E", lambda d: calls.append("first"))
    bus.subscribe("E", lambda d: calls.append("second"))
    assert bus.unsubscribe("E", first_id) is True
    bus.publish("E", {})
    assert calls == ["second"]


def test_clear_metrics_resets():
    bus = _bus()
    bus.subscribe("E", lambda d: None)
    bus.publish("E", {})
    bus.clear_metrics()
    assert bus.metrics == {}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_event_bus.py -v`
Expected: FAIL — 7 of 9 red pre-fix (AttributeError on `_metrics` via subscribe; NameError on `logging.DEBUG`; `.isoformat()`/`get_max_publish_count` AttributeErrors). `test_publish_without_subscribers_returns_error_string` and `test_clear_metrics_resets` pass pre-fix as regression pins.

- [ ] **Step 3: Implement the four fixes in `app/events/event_bus.py`**

1. Add `import logging` to the stdlib imports.
2. In `__init__`, alongside `self._subscribers`: `self._metrics: Dict[str, EventMetrics] = {}`.
3. In `get_metrics_snapshot`, replace the `self.get_max_publish_count()` call with local tracking inside the existing loop — init `highest_publish_count = 0` / `highest_count_event = None` before it, strict `>` comparison, set name and count together; pass both into the snapshot.
4. Line 194: `"last_publish_time": metrics.last_publish_time` (raw float; drop `.isoformat()`).

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/test_event_bus.py -v && python -m pytest -q`
Expected: 9 passed; full suite green.

- [ ] **Step 5: Commit**

```bash
git add app/events/event_bus.py tests/unit/test_event_bus.py
git commit -m "fix(events): repair EventBus metrics init, logging import, snapshot and last_publish_time (SS-005 T2)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: Logger public API + formatter rendering (FR3 a-c, e / T3 part 1)

**Files:**
- Modify: `app/logger/logger.py` — public methods (lines 73-91: `debug/info/warning/error` currently `(self, message: str, **extra)`), `_log` (93-96: body drops everything), JsonFormatter exc_info rendering (193-201: `"".join(exc_info_val[2])` joins a traceback object → TypeError). `exception()` (98-100) and `timeit()` (102-131) are untouched.
- Test: `tests/unit/test_logger_api.py` (create)

**Interfaces:**
- Consumes: nothing.
- Produces: `Logger(name, level)` with `debug/info/warning/error(message: str, *args, **extra)` — printf-style args plus flat kwargs that become LogRecord attributes (`record.method`, `record.duration_ms`); `exc_info=`/`stack_info=` forwarded as named params; reserved-key collisions dropped (D1). `ConsoleFormatter()` (no-arg, line 50) and `JsonFormatter(default_module="scenesense")` (line 175) render those attributes. Tasks 5/7/9/10 call these with `method=`/`duration_ms=` kwargs.

- [ ] **Step 1: Write the failing test**

```python
"""Unit tests for Logger public API (SS-005 T3/FR3)."""

import json
import logging

from app.logger.logger import ConsoleFormatter, JsonFormatter, Logger


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)


def _logger_with_capture(name):
    logger = Logger(name)
    capture = _Capture()
    logger.logger.addHandler(capture)
    return logger, capture


def test_printf_args_are_formatted():
    logger, capture = _logger_with_capture("test.logger.printf")
    logger.info("level %s", "INFO")
    assert capture.records[-1].getMessage() == "level INFO"


def test_flat_kwargs_become_record_attributes():
    logger, capture = _logger_with_capture("test.logger.kwargs")
    logger.info("frame done", duration_ms=1.5, method="capture_once")
    record = capture.records[-1]
    assert record.duration_ms == 1.5
    assert record.method == "capture_once"


def test_exc_info_is_forwarded():
    logger, capture = _logger_with_capture("test.logger.excinfo")
    try:
        raise ValueError("boom")
    except ValueError:
        logger.error("failed", exc_info=True)
    assert capture.records[-1].exc_info is not None


def test_reserved_key_collisions_are_dropped():
    # D1: extras colliding with LogRecord attributes are rejected (dropped),
    # not passed to stdlib (which raises KeyError on message/asctime overwrites).
    logger, capture = _logger_with_capture("test.logger.reserved")
    logger.info("fmt %s", "v", module="shadow", asctime="shadow", message="shadow")
    assert capture.records[-1].getMessage() == "fmt v"


def test_legacy_extra_dict_lands_on_record():
    # Locked D1 interpretation: a caller-supplied extra= dict becomes record.extra
    # (event_bus.py:133-140 relies on this shape and stays unchanged).
    logger, capture = _logger_with_capture("test.logger.legacy")
    logger.info("msg", extra={"k": "v"})
    assert capture.records[-1].extra == {"k": "v"}


def test_formatters_render_method_and_duration():
    logger, capture = _logger_with_capture("test.logger.render")
    logger.info("frame done", duration_ms=12.5, method="capture_once")
    record = capture.records[-1]
    assert "capture_once" in ConsoleFormatter().format(record)
    payload = json.loads(JsonFormatter("test.render").format(record))
    assert payload["method"] == "capture_once"
    assert payload["duration_ms"] == 12.5


def test_json_formatter_renders_exc_info():
    # FR3(d): JsonFormatter did "".join(traceback_object) -> TypeError on every
    # exc_info record (e.g. bootstrap.py:206 degraded-stabilizer error).
    logger, capture = _logger_with_capture("test.logger.jsonexc")
    try:
        raise ValueError("boom")
    except ValueError:
        logger.error("failed", exc_info=True)
    record = capture.records[-1]
    payload = json.loads(JsonFormatter("test.jsonexc").format(record))
    assert "ValueError: boom" in payload["stack_trace"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_logger_api.py -v`
Expected: FAIL — all 7 red pre-fix (TypeError on printf call; dropped kwargs/exc_info → AttributeErrors and KeyErrors).

- [ ] **Step 3: Implement the API fix in `app/logger/logger.py`**

Add a module-level constant after the imports (the full set of LogRecord attributes stdlib owns):

```python
_RESERVED_RECORD_KEYS = frozenset({
    "args", "asctime", "created", "exc_info", "exc_text", "filename", "funcName",
    "levelname", "levelno", "lineno", "message", "module", "msecs", "msg", "name",
    "pathname", "process", "processName", "relativeCreated", "stack_info",
    "thread", "threadName",
})
```

Change the four public methods (lines 73-91) to accept printf args — e.g.:

```python
def debug(self, message: str, *args, **extra):
    self._log(logging.DEBUG, message, *args, **extra)
```

(same shape for `info`/`warning`/`error`; `exception()` stays a stdlib passthrough). Rewrite `_log`:

```python
def _log(self, level_num: int, message: str, *args, **extra):
    exc_info = extra.pop("exc_info", False)
    stack_info = extra.pop("stack_info", False)
    # D1: keys colliding with LogRecord attributes are rejected (dropped) rather
    # than renamed; stdlib would raise KeyError on message/asctime overwrites.
    record_extra = {k: v for k, v in extra.items() if k not in _RESERVED_RECORD_KEYS}
    self.logger.log(
        level_num, message, *args,
        exc_info=exc_info, stack_info=stack_info, extra=record_extra or None,
    )
```

Fix the JsonFormatter exc_info branch (lines 193-201): add `import traceback` at the top and replace the join expression with `log_data["stack_trace"] = "".join(traceback.format_exception(*exc_info_val))`, keeping the surrounding `if exc_info_val:` guard and the `exception_type` line as-is.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/test_logger_api.py -v && python -m pytest -q`
Expected: 7 passed; full suite green (existing `test_logger.py` stays green: single-arg calls, timeit f-strings + `method=` kwarg, and the no-raise legacy-extra test at line 403 all still hold).

- [ ] **Step 5: Commit**

```bash
git add app/logger/logger.py tests/unit/test_logger_api.py
git commit -m "fix(logger): forward printf args, flat extras and exc_info through public API (SS-005 T3)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: Logger file handler (FR3 c-d / T3 part 2)

**Files:**
- Modify: `app/logger/logger.py` — add `import os`; `_setup_handlers` file branch (lines 55-71): B2 line 62 `getattr(logging, self.level.upper())` on an int level; B3 line 68 references undefined `log_dir`; missing directory creation before handler construction; `_RotatingFileHandler.__init__` (206-210): no `**kwargs` (encoding → TypeError) and positional `super().__init__(filename, maxBytes, backupCount)` maps args to the wrong parameters.
- Test: `tests/unit/test_logger_api.py` (append `TestFileHandlerSetup`; add `import os` and `_RotatingFileHandler` to the file's imports)

**Interfaces:**
- Consumes: Task 3's `_log` API.
- Produces: `Logger(name, level)` installs a rotating JSON file handler at `logs/scenesense/app.log` under CWD (10 MB × 5 backups, utf-8, append mode); console-only fallback never raises. Task 7's happy-path-no-ERROR test depends on this not blowing up.

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/test_logger_api.py` (imports become: `import json`, `import logging`, `import os`, and `from app.logger.logger import ConsoleFormatter, JsonFormatter, Logger, _RotatingFileHandler`):

```python
class TestFileHandlerSetup:
    def test_file_handler_installed_with_correct_params(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        logger = Logger("test.handler.params")
        file_handlers = [
            h for h in logger.logger.handlers
            if isinstance(h, _RotatingFileHandler)
        ]
        assert len(file_handlers) == 1
        handler = file_handlers[0]
        assert handler.baseFilename.endswith(os.path.join("logs", "scenesense", "app.log"))
        assert handler.encoding == "utf-8"
        assert handler.mode == "a"
        assert handler.maxBytes == 10 * 1024 * 1024
        assert handler.backupCount == 5

    def test_int_level_accepted(self, tmp_path, monkeypatch):
        # B2: line 62 did getattr(logging, self.level.upper()) on an int level.
        monkeypatch.chdir(tmp_path)
        logger = Logger("test.handler.intlevel", level=logging.DEBUG)
        file_handlers = [
            h for h in logger.logger.handlers if isinstance(h, _RotatingFileHandler)
        ]
        assert file_handlers[0].level == logging.DEBUG

    def test_message_reaches_file(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        logger = Logger("test.handler.reaches")
        logger.info("probe-message-42")
        for h in logger.logger.handlers:
            h.flush()
        log_file = tmp_path / "logs" / "scenesense" / "app.log"
        assert "probe-message-42" in log_file.read_text(encoding="utf-8")

    def test_handler_failure_does_not_raise(self, tmp_path, monkeypatch):
        # B3: the OSError fallback referenced undefined log_dir -> NameError.
        monkeypatch.chdir(tmp_path)

        def broken(*args, **kwargs):
            raise OSError("disk unavailable")

        monkeypatch.setattr("app.logger.logger._RotatingFileHandler", broken)
        logger = Logger("test.handler.broken")  # must not raise
        assert len(logger.logger.handlers) == 1  # console only
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_logger_api.py::TestFileHandlerSetup -v`
Expected: FAIL — all 4 red pre-fix (encoding TypeError swallowed → no file handler; int-level AttributeError → IndexError; no log file → FileNotFoundError; `log_dir` NameError propagates out of the OSError branch).

- [ ] **Step 3: Implement the handler fixes in `app/logger/logger.py`**

Add `import os` to the stdlib imports. Replace the file branch of `_setup_handlers` (lines 55-71) with:

```python
        try:
            log_file = "logs/scenesense/app.log"
            os.makedirs(os.path.dirname(log_file), exist_ok=True)
            file_handler = _RotatingFileHandler(
                log_file, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
            )
            file_handler.setLevel(self.level)  # B2: self.level is already an int
            file_handler.setFormatter(JsonFormatter(self.name))
            self.logger.addHandler(file_handler)
        except OSError as e:
            self.logger.warning(f"Cannot create log directory {log_file}: {e}")
        except Exception as e:
            self.logger.debug(f"Unexpected error in _setup_handlers: {e}")
```

(Task 13 bumps the warning/debug levels to error; keep the wording otherwise.) Fix the subclass:

```python
class _RotatingFileHandler(RotatingFileHandler):
    def __init__(self, filename: str, maxBytes=10 * 1024 * 1024, backupCount=5, **kwargs):
        super().__init__(filename, mode="a", maxBytes=maxBytes, backupCount=backupCount, **kwargs)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/test_logger_api.py -v && python -m pytest -q`
Expected: 11 passed (7 + 4); full suite green (existing `TestRotatingFileHandler` construction tests at test_logger.py:299-316 stay green — the positional signature is unchanged).

- [ ] **Step 5: Commit**

```bash
git add app/logger/logger.py tests/unit/test_logger_api.py
git commit -m "fix(logger): create log dir before file handler; fix rotation kwargs and level handling (SS-005 T4)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 5: ScreenCapture geometry + instance logger (FR4/T5)

**Files:**
- Modify: `app/capture/capture.py` — delete dead `_logger_instance = None` (line 15; grep first); `__init__` (19-27): A7 never sets `self.monitor`; line 51 and lines 64-72: A8 calls bare `logger` (undefined → NameError), and the info call nests a dict under `extra=` (should be flat kwargs post-Task 3). Leave the redundant `Logger` import inside `__init__`'s else-branch (line 26) — out of inventory.
- Test: `tests/unit/test_capture.py` (create)

**Interfaces:**
- Consumes: Task 3 Logger API (flat kwargs render via Console/JsonFormatter).
- Produces: `ScreenCapture(logger=None)` with working `print_monitor_info()` and `capture_once(save_debug_image=False) -> Frame`. Task 7's boot fixture patches `app.capture.capture.mss` and `app.capture.monitor.mss`; Task 10's loop calls `capture_once()`.

- [ ] **Step 1: Write the failing test**

```python
"""Unit tests for ScreenCapture (SS-005 T5/FR4)."""

import numpy as np
import pytest

from app.capture.capture import ScreenCapture
from app.capture.frame import Frame


class _Recorder:
    def __init__(self):
        self.debug_calls = []
        self.info_calls = []

    def debug(self, message, *args, **extra):
        self.debug_calls.append((message, extra))

    def info(self, message, *args, **extra):
        self.info_calls.append((message, extra))


class _FakeShot:
    """Mimics mss ScreenShot: numpy-convertible with .width/.height."""

    width = 1920
    height = 1080

    def __array__(self, dtype=None, *args, **kwargs):
        return np.zeros((1080, 1920, 4), dtype=np.uint8)


class _FakeMss:
    monitors = [
        {"left": 0, "top": 0, "width": 3840, "height": 2160},  # [0] = all monitors
        {"left": 0, "top": 0, "width": 1920, "height": 1080},  # [1] = primary
    ]

    def grab(self, monitor):
        return _FakeShot()


@pytest.fixture(autouse=True)
def _patch_mss(monkeypatch):
    monkeypatch.setattr("app.capture.capture.mss", _FakeMss)
    monkeypatch.setattr("app.capture.monitor.mss", _FakeMss)


def test_print_monitor_info_uses_primary_geometry(capsys):
    capture = ScreenCapture()
    capture.print_monitor_info()
    out = capsys.readouterr().out
    assert "1920" in out and "1080" in out


def test_capture_once_returns_frame():
    capture = ScreenCapture()
    frame = capture.capture_once()
    assert isinstance(frame, Frame)
    assert frame.width == 1920 and frame.height == 1080
    assert frame.image.shape == (1080, 1920, 4)


def test_capture_once_logs_via_instance_logger():
    # A8: lines 51/64-72 called bare `logger`, which was never defined -> NameError.
    recorder = _Recorder()
    capture = ScreenCapture(logger=recorder)
    capture.capture_once()
    assert any("Starting capture" in msg for msg, _ in recorder.debug_calls)
    entry = next(e for e in recorder.info_calls if e[0] == "Frame captured successfully")
    assert entry[1]["method"] == "capture_once"
    assert isinstance(entry[1]["duration_ms"], float)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_capture.py -v`
Expected: FAIL — `AttributeError: 'ScreenCapture' object has no attribute 'monitor'` and `NameError: name 'logger' is not defined`.

- [ ] **Step 3: Implement the capture fixes**

1. Grep `_logger_instance` repo-wide; if only the definition at capture.py:15, delete the line.
2. In `__init__`, after `self.monitor_manager = MonitorManager()`: `self.monitor = self.monitor_manager.get_primary_monitor()`.
3. Line 51: `self.logger.debug("Starting capture operation", method="capture_once")`.
4. Lines 64-72: replace the bare-`logger.info(..., extra={...})` call with flat kwargs:

```python
            self.logger.info(
                "Frame captured successfully",
                duration_ms=round(elapsed, 2),
                width=image.shape[1],
                height=image.shape[0],
                method="capture_once",
            )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/test_capture.py -v && python -m pytest -q`
Expected: 3 passed; full suite green.

- [ ] **Step 5: Commit**

```bash
git add app/capture/capture.py tests/unit/test_capture.py
git commit -m "fix(capture): set primary monitor and log through instance logger (SS-005 T5)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 6: Stabilizer logger injection (FR5/B5/D4)

**Files:**
- Modify: `app/stabilizer/scene_stabilizer.py` — `__init__` (26-31: no `logger` param → B5 TypeError when Bootstrap passes `logger=`); call sites 54-60/73/88/93-96/107 use module-level `logger` (line 11); delete line 11 after grep confirms no importers.
- Test: `tests/unit/stabilizer/test_stabilizer_logging.py` (create)

**Interfaces:**
- Consumes: nothing new (call sites already use printf-style calls; Task 3's Logger API accepts them).
- Produces: `SceneStabilizer(event_bus, config, on_stable_change=None, logger=None)` — injected logger receives init/warning/debug/info calls; `stabilizer.logger` attribute exists. Task 7 boots with `logger=self.logger`; Task 9 wires the same.

- [ ] **Step 1: Write the failing test**

```python
"""Unit tests for SceneStabilizer logger injection (SS-005 T6/D4)."""

from app.stabilizer.scene_stabilizer import SceneStabilizer


class _Recorder:
    def __init__(self):
        self.debug_calls = []
        self.info_calls = []
        self.warning_calls = []

    def debug(self, message, *args, **extra):
        self.debug_calls.append((message, args))

    def info(self, message, *args, **extra):
        self.info_calls.append((message, args))

    def warning(self, message, *args, **extra):
        self.warning_calls.append((message, args))


class _StubBus:
    @staticmethod
    def subscribe(event_name, callback):
        pass


CONFIG = {"buffer_size": 3, "minimum_votes": 2, "confidence_threshold": 0.80}


def test_injected_logger_receives_init_message():
    recorder = _Recorder()
    SceneStabilizer(event_bus=_StubBus(), config=CONFIG, logger=recorder)
    assert any("initialized" in msg for msg, _ in recorder.info_calls)


def test_injected_logger_receives_warning():
    recorder = _Recorder()
    stabilizer = SceneStabilizer(event_bus=_StubBus(), config=CONFIG, logger=recorder)
    stabilizer.process("")
    assert any("Skipping invalid scene" in msg for msg, _ in recorder.warning_calls)


def test_construction_without_logger_works():
    stabilizer = SceneStabilizer(event_bus=_StubBus(), config=CONFIG)
    assert stabilizer.logger is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/stabilizer/test_stabilizer_logging.py -v`
Expected: FAIL — tests 1-2 `TypeError: __init__() got an unexpected keyword argument 'logger'`; test 3 `AttributeError: 'SceneStabilizer' object has no attribute 'logger'`.

- [ ] **Step 3: Implement logger injection in `app/stabilizer/scene_stabilizer.py`**

1. Grep for `from app.stabilizer.scene_stabilizer import logger` repo-wide; if none, delete module-level `logger = ...` (line 11).
2. Add `logger=None` as the last `__init__` parameter and assign right after `self.event_bus = event_bus`:

```python
        self.logger = (
            logger if logger is not None
            else logging.getLogger("app.stabilizer.scene_stabilizer")
        )
```

3. Replace every `logger.` call site (init info 54-60, warning 73, debug 88, debug 93-96, info 107) with `self.logger.`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/stabilizer/test_stabilizer_logging.py -v && python -m pytest -q`
Expected: 3 passed; full suite green (existing stabilizer tests construct without `logger` → module-logger default).

- [ ] **Step 5: Commit**

```bash
git add app/stabilizer/scene_stabilizer.py tests/unit/stabilizer/test_stabilizer_logging.py
git commit -m "feat(stabilizer): accept injected logger, defaulting to module logger (SS-005 T6)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 7: Bootstrap boot repair (FR1/A1/A2/B6/Q1 — D3 degraded boot)

**Files:**
- Modify: `app/bootstrap.py` — `__init__` (13-22: no `log_level` param → main.py's `Bootstrap(log_level=...)` TypeErrors at boot); `start()` line 32 `initialize_logger()` without forwarding; `load_configuration()` line 109 `self.logger.info(...)` while `self.logger` is still None (A2 — crashes boot, D3 fix); `initialize_crash_reporter()` lines 129-130 dead event imports + unused `event_types` (B6); banner line 46.
- Test: `tests/unit/test_bootstrap_boot.py` (create)

**Interfaces:**
- Consumes: Task 2 (EventBus subscribe/publish), Tasks 3-4 (Logger level handling + file handler that doesn't explode), Task 5 (capture diagnostics work), Task 6 (`SceneStabilizer(..., logger=...)` constructs — B5 fixed).
- Produces: `Bootstrap(log_level: str | None = None)`; `start()` completes on healthy boot AND on stabilizer failure (degraded, Q1); `app.logger.level` reflects the constructor arg. Tasks 9/10 extend this class.

- [ ] **Step 1: Write the failing test**

```python
"""Boot-path tests for Bootstrap (SS-005 T7: FR1, NFR2, Q1 degraded boot)."""

import logging

import numpy as np
import pytest

from app.bootstrap import Bootstrap


class _FakeShot:
    width = 1920
    height = 1080

    def __array__(self, dtype=None, *args, **kwargs):
        return np.zeros((1080, 1920, 4), dtype=np.uint8)


class _FakeMss:
    monitors = [
        {"left": 0, "top": 0, "width": 3840, "height": 2160},
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
    ]

    def grab(self, monitor):
        return _FakeShot()


@pytest.fixture
def boot(monkeypatch):
    """Boot factory. NO teardown: Bootstrap.stop() does not exist until Task 10,
    which converts this fixture to yield+finalizer calling stop() on every
    booted app (daemon threads must not outlive monkeypatch patches)."""

    def _boot(log_level=None, stabilizer_factory=None):
        if stabilizer_factory is not None:
            monkeypatch.setattr(
                "app.stabilizer.scene_stabilizer.SceneStabilizer", stabilizer_factory
            )
        app = Bootstrap(log_level=log_level)
        app.start()
        return app

    return _boot


def test_happy_path_boots_with_ready_banner(boot, capsys):
    boot()
    out = capsys.readouterr().out
    assert "SceneSense is ready." in out
    assert "DEGRADED" not in out


def test_happy_path_initializes_all_modules(boot):
    app = boot()
    assert app.config is not None
    assert app.logger is not None
    assert app.event_bus is not None
    assert app.crash_reporter is not None
    assert app.ai is not None
    assert app.stabilizer is not None
    assert app.capture is not None
    assert app.device is not None


def test_happy_path_logs_no_errors(boot, caplog):
    with caplog.at_level(logging.INFO):
        boot()
    assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []


def test_log_level_forwarded_from_constructor(boot):
    app = boot(log_level="DEBUG")
    assert app.logger.level == logging.DEBUG


def test_degraded_boot_when_stabilizer_fails(boot, capsys, caplog):
    # Review Focus #4 / Q1: stabilizer failure must degrade, not kill boot.
    def broken_factory(*args, **kwargs):
        raise RuntimeError("stabilizer exploded")

    with caplog.at_level(logging.INFO):
        app = boot(stabilizer_factory=broken_factory)
    out = capsys.readouterr().out
    assert "DEGRADED" in out
    assert app.stabilizer is None
    assert any(
        r.levelno >= logging.ERROR and "Failed to initialize stabilizer" in r.getMessage()
        for r in caplog.records
    )
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_bootstrap_boot.py -v`
Expected: FAIL — all 5 red pre-fix: `TypeError: Bootstrap.__init__() got an unexpected keyword argument 'log_level'` (test 4), and A2's `AttributeError: 'NoneType' object has no attribute 'info'` crashing `start()` in the rest.

- [ ] **Step 3: Implement boot repair in `app/bootstrap.py`**

1. `__init__(self, log_level: str | None = None)` — store `self.log_level = log_level` alongside the existing None attributes.
2. `start()` line 32 → `self.initialize_logger(self.log_level)`; immediately after, add `self.logger.info("Configuration loaded")` (D3).
3. Delete line 109 (`self.logger.info("Configuration loaded")`) from `load_configuration()`.
4. In `initialize_crash_reporter()`, delete the dead event imports (lines 129-130: `FrameCaptured`, `SceneDetected`, `SceneChanged`) and the unused `event_types` assignment (B6).
5. Replace the banner (line 46) with:

```python
        if self.stabilizer is None:
            print("\nSceneSense is ready (DEGRADED: stabilizer unavailable).\n")
        else:
            print("\nSceneSense is ready.\n")
```

Leave the dead `except PermissionError` branch (100-101) and the `exc_info=True` error at 205-207 as-is (Task 3 fixed the formatter; Task 13 bumps levels elsewhere).

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/test_bootstrap_boot.py -v && python -m pytest -q`
Expected: 5 passed; full suite green (`test_integration.py:105` constructs `Bootstrap()` with no args → `log_level=None` default keeps it green; no existing test calls `.start()`).

- [ ] **Step 5: Commit**

```bash
git add app/bootstrap.py tests/unit/test_bootstrap_boot.py
git commit -m "fix(bootstrap): accept log_level, fix config-load logging order, degraded-boot banner (SS-005 T7)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

**PHASE 1 GATE (after Task 7):** `python -m pytest -q` — full suite green including `test_bootstrap_boot.py`. The boot test replaces any ad-hoc launch probe (spec T4 note). Do not start Phase 2 until this gate passes.

---

### Task 8: Stabilizer confidence + StableSceneDetectedEvent publishing (FR5/C3/C5/D5/D7)

**Files:**
- Modify: `app/stabilizer/scene_stabilizer.py` — `process(self, scene: str)` (line 62: no confidence param → D7); line 77 `self.buffer.add(scene, 1.0)` placeholder + stale comments (76, 91); stable block (100-113: never publishes, never calls `on_stable_change` → C3). Add `from datetime import datetime, timezone`.
- Test: `tests/unit/stabilizer/test_scene_stabilizer.py` — hoist 10 identical local `MockEventBus` classes (lines 15-18, 39-42, 72-75, 104-107, 141-144, 170-173, 197-200, 230-233, 262-265, 293-296) into ONE module-level class with a `published` list; add module-level `CONFIG`; add `TestConfidenceFiltering` + `TestStableEventPublishing`; add both to the `__main__` runner list (326-334).

**Interfaces:**
- Consumes: Task 6 (`self.logger`), Task 2-shaped bus (`publish(event_name, data)`).
- Produces: `process(scene: str, confidence: float = 1.0) -> Optional[StableSceneDetectedEvent]`; on a new stable scene publishes `("StableSceneDetectedEvent", {"scene", "confidence", "votes", "timestamp"})` and invokes `on_stable_change(event)` exactly once. Task 9's `_log_stable_scene` subscriber consumes that payload shape.

- [ ] **Step 1: Write the failing test**

In `tests/unit/stabilizer/test_scene_stabilizer.py`: delete each local `class MockEventBus:` block (the 10 four-line copies) and add one module-level class after the imports:

```python
class MockEventBus:
    """Single shared bus stub (was 10 identical local copies pre-T8)."""

    def __init__(self):
        self.published = []

    @staticmethod
    def subscribe(event_name, callback):
        pass

    def publish(self, event_name, data):
        self.published.append((event_name, data))


CONFIG = {"buffer_size": 3, "minimum_votes": 2, "confidence_threshold": 0.80}
```

(Existing `mock_event_bus = MockEventBus()` instantiation lines stay untouched.) Append the new suites:

```python
class TestConfidenceFiltering:
    """D7/FR5: real confidence feeds the buffer; the default keeps old behavior."""

    def test_below_threshold_never_stabilizes(self):
        # Review Focus #2: low confidence must never produce a stable event.
        bus = MockEventBus()
        stabilizer = SceneStabilizer(event_bus=bus, config=CONFIG)
        for _ in range(3):
            assert stabilizer.process("Forest", 0.5) is None
        assert bus.published == []

    def test_above_threshold_stabilizes(self):
        bus = MockEventBus()
        stabilizer = SceneStabilizer(event_bus=bus, config=CONFIG)
        result = None
        for _ in range(3):
            result = stabilizer.process("Forest", 0.85)
        assert result is not None
        assert result.scene == "Forest"

    def test_default_confidence_keeps_existing_behavior(self):
        # D7: single-arg process() defaults to confidence 1.0.
        bus = MockEventBus()
        stabilizer = SceneStabilizer(event_bus=bus, config=CONFIG)
        for _ in range(3):
            stabilizer.process("Forest")
        assert len(bus.published) == 1
        assert bus.published[0][0] == "StableSceneDetectedEvent"


class TestStableEventPublishing:
    """C3/D5/NFR3: the stabilizer publishes on the bus and fires the callback once."""

    def test_publishes_stable_event_on_bus(self):
        bus = MockEventBus()
        stabilizer = SceneStabilizer(event_bus=bus, config=CONFIG)
        for _ in range(3):
            stabilizer.process("Forest", 0.9)
        assert len(bus.published) == 1
        event_name, payload = bus.published[0]
        assert event_name == "StableSceneDetectedEvent"
        assert payload["scene"] == "Forest"
        assert payload["votes"] == 3
        assert abs(payload["confidence"] - 0.9) < 1e-9
        assert "timestamp" in payload

    def test_callback_invoked_once_per_stable_event(self):
        # NFR3: one stable scene -> exactly one callback (no recursion/loops).
        bus = MockEventBus()
        calls = []
        stabilizer = SceneStabilizer(
            event_bus=bus, config=CONFIG, on_stable_change=calls.append
        )
        for _ in range(4):
            stabilizer.process("Forest", 0.9)
        assert len(calls) == 1
```

Add `TestConfidenceFiltering()` and `TestStableEventPublishing()` to the `__main__` runner list.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/stabilizer/test_scene_stabilizer.py -v`
Expected: FAIL — 5 new tests red (`TypeError` on the positional confidence arg in the two threshold tests; `bus.published == []` in the other three); the 9 hoisted suites stay green (mock still satisfies `subscribe`).

- [ ] **Step 3: Implement confidence + publishing in `app/stabilizer/scene_stabilizer.py`**

1. Signature → `def process(self, scene: str, confidence: float = 1.0) -> Optional[StableSceneDetectedEvent]:`; add `from datetime import datetime, timezone` to imports.
2. Replace lines 76-77 (stale comment + placeholder) with `self.buffer.add(scene, confidence)`; delete the stale comment at line 91.
3. In the stable block, after the state update (110-111) and before `return event`:

```python
            payload = {
                "scene": dominant_scene,
                "confidence": avg_confidence,
                "votes": vote_counts.get(dominant_scene, 0),
                "timestamp": datetime.now(timezone.utc),
            }
            self.event_bus.publish("StableSceneDetectedEvent", payload)
            self.on_stable_change(event)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/stabilizer/test_scene_stabilizer.py -v && python -m pytest -q`
Expected: all suites green (14 new tests total; existing ones unchanged — default confidence 1.0 reproduces the old placeholder behavior; TestPerformance stays <1ms since the mock publish is a list append).

- [ ] **Step 5: Commit**

```bash
git add app/stabilizer/scene_stabilizer.py tests/unit/stabilizer/test_scene_stabilizer.py
git commit -m "feat(stabilizer): real confidence filtering and StableSceneDetectedEvent publishing (SS-005 T8)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 9: Bootstrap scene wiring (FR6/C1/C2/D5)

**Files:**
- Modify: `app/bootstrap.py` — replace `initialize_stabilizer()` (154-207): C1 log-only closure with inline `Logger("app.ai.ai_engine")` (168-180) and C2 self-referential `on_stable_change` wrapper (185-191, calls `self.stabilizer.on_stable_change` which IS the wrapper — latent recursion until Task 8 added the call) both go away; construction passes `logger=self.logger` (Task 6) and NO `on_stable_change`.
- Test: `tests/unit/test_bootstrap_boot.py` (append 3 tests)

**Interfaces:**
- Consumes: Task 7 (`start()` boots), Task 8 (stabilizer publishes `StableSceneDetectedEvent` payload `{"scene", "confidence", "votes", "timestamp"}`; `process(scene, confidence)`).
- Produces: `Bootstrap._handle_scene_detected(data: dict) -> None` and `Bootstrap._log_stable_scene(data: dict) -> None`; bus subscriptions `"SceneDetectedEvent"` → `_handle_scene_detected` (unconditional) and `"StableSceneDetectedEvent"` → `_log_stable_scene` (on success only). Task 10's pipeline loop feeds the first via AIEngine.

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/test_bootstrap_boot.py`:

```python
def test_scene_detected_event_feeds_stabilizer(boot):
    app = boot()
    calls = []
    original = app.stabilizer.process

    def spy(scene, confidence):
        calls.append((scene, confidence))
        return original(scene, confidence)

    app.stabilizer.process = spy
    app.event_bus.publish("SceneDetectedEvent", {"scene": "Forest", "confidence": 0.9})
    assert ("Forest", 0.9) in calls


def test_stable_scene_logged_on_bus(boot, caplog):
    stable = []
    app = boot()
    app.event_bus.subscribe("StableSceneDetectedEvent", lambda data: stable.append(data))
    with caplog.at_level(logging.INFO):
        for _ in range(5):
            app.event_bus.publish(
                "SceneDetectedEvent", {"scene": "Forest", "confidence": 0.9}
            )
    assert len(stable) == 1
    assert stable[0]["scene"] == "Forest"
    assert any("Stable scene: Forest" in r.getMessage() for r in caplog.records)


def test_degraded_boot_ignores_scene_events(boot):
    # Green pin: a degraded boot must not raise when scene events arrive.
    def broken_factory(*args, **kwargs):
        raise RuntimeError("stabilizer exploded")

    app = boot(stabilizer_factory=broken_factory)
    app.event_bus.publish("SceneDetectedEvent", {"scene": "Forest", "confidence": 0.9})
```

Note: `test_stable_scene_logged_on_bus` uses the real config (`buffer_size: 5`, `confidence_threshold: 0.80` from `config/loader.py`) — 5 Forest@0.9 detections fill the buffer exactly once; no pipeline thread exists yet (Task 10), so it is deterministic.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_bootstrap_boot.py -v`
Expected: FAIL — tests 1-2 red (C1 closure only logs; nothing reaches `process`; no `StableSceneDetectedEvent` published); test 3 green pre-fix as the degraded pin.

- [ ] **Step 3: Rewrite `initialize_stabilizer()` in `app/bootstrap.py`**

Replace the closure/wrapper construction (keep the try/except structure, the config extraction, the ImportError warning — Task 13 bumps it — and the `exc_info=True` error whose message text Task 7's degraded test pins):

```python
            # Subscribe unconditionally so degraded boots (stabilizer=None)
            # ignore scene events instead of spamming "no subscribers" warnings.
            self.event_bus.subscribe("SceneDetectedEvent", self._handle_scene_detected)

            self.stabilizer = SceneStabilizer(
                event_bus=self.event_bus,
                logger=self.logger,
                config=stabilizer_config,
            )

            # D5: the bus subscriber IS the logging callback; passing
            # on_stable_change too would double-log every stable scene.
            self.event_bus.subscribe("StableSceneDetectedEvent", self._log_stable_scene)
```

Add the two methods (C2's self-referential wrapper is deleted with the rewrite):

```python
    def _handle_scene_detected(self, data: dict) -> None:
        """Feed raw AI detections into the stabilizer (no-op when degraded)."""
        scene = data.get("scene")
        confidence = data.get("confidence", 1.0)
        if scene and self.stabilizer is not None:
            self.stabilizer.process(scene, confidence)

    def _log_stable_scene(self, data: dict) -> None:
        self.logger.info(
            f"Stable scene: {data.get('scene')} "
            f"(confidence={data.get('confidence', 0.0):.2f})"
        )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/test_bootstrap_boot.py -v && python -m pytest -q`
Expected: 8 passed; full suite green.

- [ ] **Step 5: Commit**

```bash
git add app/bootstrap.py tests/unit/test_bootstrap_boot.py
git commit -m "feat(bootstrap): wire SceneDetectedEvent to stabilizer; log stable scenes (SS-005 T9)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 10: Pipeline thread + graceful shutdown (FR1/FR6/C4/C6/D6/NFR4)

**Files:**
- Modify: `app/bootstrap.py` — add `import threading`; `__init__` gains `self._stop_event = None` / `self._pipeline_thread = None`; `start()` launches the daemon thread after `initialize_device()` (C4: nothing runs the loop today); new `_pipeline_loop` / `run_forever` / `stop` methods.
- Modify: `app/main.py:14-15` — after `app.start()`, `try: app.run_forever() except KeyboardInterrupt: app.stop()` (FR1: Ctrl+C → exit 0).
- Test: `tests/unit/test_bootstrap_boot.py` — convert the `boot` fixture to yield+finalizer (MANDATORY: daemon threads must not outlive monkeypatch patches); append 5 tests; add `import sys`, `import time` to the file's imports.

**Interfaces:**
- Consumes: Tasks 5/9 (`capture.capture_once()`, `ai.on_frame_captured(frame)`, stabilizer wiring), Task 7 (`start()`).
- Produces: `Bootstrap.run_forever() -> None` (blocks until stopped; RuntimeError if `start()` wasn't called) and `Bootstrap.stop() -> None` (idempotent; sets the event, joins ≤5s). The daemon `"pipeline"` thread runs capture→AI sequentially at `capture_fps` (D6 — deliberate deviation from the CLAUDE.md multi-thread sketch).

- [ ] **Step 1: Write the failing test**

Convert the fixture in `tests/unit/test_bootstrap_boot.py`:

```python
@pytest.fixture
def boot(monkeypatch):
    """Boot factory; every booted app is stopped at teardown (Task 10) so
    daemon threads never outlive the monkeypatch patches."""
    booted = []

    def _boot(log_level=None, stabilizer_factory=None):
        if stabilizer_factory is not None:
            monkeypatch.setattr(
                "app.stabilizer.scene_stabilizer.SceneStabilizer", stabilizer_factory
            )
        app = Bootstrap(log_level=log_level)
        app.start()
        booted.append(app)
        return app

    yield _boot
    for app in booted:
        app.stop()
```

Append the tests:

```python
def test_pipeline_thread_alive_after_start(boot):
    app = boot()
    assert app._pipeline_thread is not None
    assert app._pipeline_thread.is_alive()


def test_pipeline_loop_captures_at_configured_fps(boot, monkeypatch):
    # D6/NFR4: capture_fps=5 -> ~0.2s interval; patched BEFORE boot so the
    # loop never sees the real capture_once.
    from app.capture.capture import ScreenCapture

    calls = []
    real_capture = ScreenCapture.capture_once

    def counting_capture(self, *args, **kwargs):
        calls.append(time.time())
        return real_capture(self, *args, **kwargs)

    monkeypatch.setattr(ScreenCapture, "capture_once", counting_capture)
    app = boot()
    time.sleep(0.5)
    app.stop()
    # `calls` includes the boot diagnostics capture (1); the loop must add >=2.
    assert len(calls) >= 3


def test_pipeline_survives_transient_capture_failure(boot, monkeypatch, caplog):
    # Review Focus #5: a transient capture error is logged and the loop continues.
    from app.capture.capture import ScreenCapture

    attempts = []
    real_capture = ScreenCapture.capture_once

    def flaky_capture(self, *args, **kwargs):
        attempts.append(1)
        if len(attempts) == 2:
            # Call 1 is boot diagnostics — raising there would crash start();
            # loop iteration 1 is call 2 -> raise once, then recover.
            raise OSError("display slept")
        return real_capture(self, *args, **kwargs)

    monkeypatch.setattr(ScreenCapture, "capture_once", flaky_capture)
    with caplog.at_level(logging.ERROR):
        app = boot()
        time.sleep(0.6)
    assert len(attempts) >= 3
    assert app._pipeline_thread.is_alive()
    assert any("Pipeline iteration failed" in r.getMessage() for r in caplog.records)
    app.stop()


def test_run_forever_returns_after_stop(boot):
    import threading

    app = boot()
    t = threading.Thread(target=app.run_forever)
    t.start()
    app.stop()
    t.join(timeout=2.0)
    assert not t.is_alive()


def test_main_keyboard_interrupt_stops_cleanly(monkeypatch):
    # Review Focus #3: Ctrl+C -> stop() -> main() returns (exit 0), no traceback.
    import app.main

    class FakeApp:
        def __init__(self, log_level=None):
            self.stopped = False

        def start(self):
            pass

        def run_forever(self):
            raise KeyboardInterrupt

        def stop(self):
            self.stopped = True

    created = []

    def fake_bootstrap(*args, **kwargs):
        instance = FakeApp(*args, **kwargs)
        created.append(instance)
        return instance

    monkeypatch.setattr("app.main.Bootstrap", fake_bootstrap)
    monkeypatch.setattr(sys, "argv", ["main.py"])
    app.main.main()  # must not raise
    assert created[0].stopped is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_bootstrap_boot.py -v`
Expected: FAIL — all 5 new tests red (`AttributeError` on `_pipeline_thread`/`run_forever`; loop never captures; `main()` never calls stop → `stopped is False`). The 8 existing tests stay green.

- [ ] **Step 3: Implement pipeline + shutdown**

In `app/bootstrap.py`: add `import threading`; in `__init__` add `self._stop_event = None` and `self._pipeline_thread = None`; in `start()` after `initialize_device()` and before the banner:

```python
        self._stop_event = threading.Event()
        self._pipeline_thread = threading.Thread(
            target=self._pipeline_loop, name="pipeline", daemon=True
        )
        self._pipeline_thread.start()
```

Add the methods:

```python
    def _pipeline_loop(self) -> None:
        """Capture -> AI sequentially at capture_fps (D6: one daemon thread)."""
        interval = 1.0 / max(1, self.config.get("capture_fps", 5))
        while not self._stop_event.is_set():
            try:
                frame = self.capture.capture_once()
                if frame is not None:
                    self.ai.on_frame_captured(frame)
            except Exception as e:
                self.logger.error(f"Pipeline iteration failed: {e}", exc_info=True)
            self._stop_event.wait(interval)

    def run_forever(self) -> None:
        if self._stop_event is None:
            raise RuntimeError("start() has not been called")
        self._stop_event.wait()

    def stop(self) -> None:
        """Signal the pipeline thread to stop and wait for it (idempotent)."""
        if self._stop_event is not None:
            self._stop_event.set()
        if self._pipeline_thread is not None:
            self._pipeline_thread.join(timeout=5.0)
```

In `app/main.py`, replace lines 14-15 (`app = Bootstrap(...)` / `app.start()`) tail with:

```python
    app.start()
    try:
        app.run_forever()
    except KeyboardInterrupt:
        app.stop()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/test_bootstrap_boot.py -v && python -m pytest -q`
Expected: 13 passed; full suite green. Timing-sensitive tests (fps/flaky) use generous windows (0.5-0.6s vs 0.2s cadence) — if they flake on a loaded machine, raise the sleeps, never the assertions.

- [ ] **Step 5: Commit**

```bash
git add app/bootstrap.py app/main.py tests/unit/test_bootstrap_boot.py
git commit -m "feat(bootstrap): pipeline thread + graceful shutdown in main (SS-005 T10)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

**PHASE 2 GATE (after Task 10):** run the Manual Smoke Checklist (end of this plan), items 1-5, on a real display. Only proceed to Phase 3 once the app boots, keeps capturing, and exits 0 on Ctrl+C.

---

### Task 11: Pipeline integration test (acceptance net)

**Files:**
- Test: `tests/unit/test_pipeline_integration.py` (create)

**Interfaces:**
- Consumes: everything — real `EventBus`, `AIEngine`, booted `Bootstrap` (Tasks 7-10).
- Produces: no new production code; pins the full chain `on_frame_captured → SceneDetectedEvent → stabilizer → StableSceneDetectedEvent`.

- [ ] **Step 1: Write the test**

```python
"""End-to-end pipeline integration (SS-005 T11)."""

import time
from datetime import datetime, timezone

import numpy as np
import pytest

from app.ai.ai_engine import AIEngine
from app.bootstrap import Bootstrap
from app.capture.frame import Frame
from app.events.event_bus import EventBus


class _StubLogger:
    def debug(self, message, *args, **extra):
        pass

    def info(self, message, *args, **extra):
        pass

    def warning(self, message, *args, **extra):
        pass

    def error(self, message, *args, **extra):
        pass


class _FakeShot:
    width = 1920
    height = 1080

    def __array__(self, dtype=None, *args, **kwargs):
        return np.zeros((1080, 1920, 4), dtype=np.uint8)


class _FakeMss:
    monitors = [
        {"left": 0, "top": 0, "width": 3840, "height": 2160},
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
    ]

    def grab(self, monitor):
        return _FakeShot()


@pytest.fixture
def booted_app(monkeypatch):
    monkeypatch.setattr("app.capture.capture.mss", _FakeMss)
    monkeypatch.setattr("app.capture.monitor.mss", _FakeMss)
    app = Bootstrap()
    app.start()
    yield app
    app.stop()


def test_ai_publishes_scene_detected_on_real_bus():
    bus = EventBus(_StubLogger())
    received = []
    bus.subscribe("SceneDetectedEvent", lambda data: received.append(data))
    ai = AIEngine(bus)
    frame = Frame(
        image=np.zeros((4, 4, 4), dtype=np.uint8), width=4, height=4, timestamp=time.time()
    )
    ai.on_frame_captured(frame)
    assert len(received) == 1
    assert received[0]["scene"] in {"Forest", "Ocean", "Rain", "Fire", "Snow"}
    assert isinstance(received[0]["confidence"], float)


def test_booted_app_stabilizes_scene_events(booted_app):
    # Determinism: neutralize the pipeline thread's AI feed and stop the loop
    # immediately. <=1 stray detection cannot fill a buffer_size=5 buffer, and
    # any stray is FIFO-evicted by the 5 Forest pushes below.
    booted_app.ai.on_frame_captured = lambda frame: None
    booted_app.stop()

    stable = []
    booted_app.event_bus.subscribe(
        "StableSceneDetectedEvent", lambda data: stable.append(data)
    )
    for _ in range(5):
        booted_app.event_bus.publish(
            "SceneDetectedEvent",
            {"scene": "Forest", "confidence": 0.9, "timestamp": datetime.now(timezone.utc)},
        )
    assert len(stable) == 1
    assert stable[0]["scene"] == "Forest"
    assert stable[0]["votes"] == 5
    assert abs(stable[0]["confidence"] - 0.9) < 1e-9
```

- [ ] **Step 2: Run test**

Run: `python -m pytest tests/unit/test_pipeline_integration.py -v`
Expected: PASS immediately — this is the acceptance net for Tasks 7-10, whose red states were already established task-by-task. If red here, a prior task is incomplete: debug that task before proceeding.

- [ ] **Step 3: Commit**

```bash
git add tests/unit/test_pipeline_integration.py
git commit -m "test(pipeline): end-to-end AI→stabilizer→bus integration (SS-005 T11)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 12: Dependencies + ruff gate (FR8/T7)

**Files:**
- Modify: `requirements.txt` — add `colorama==0.4.6` (imported by logger.py, currently unpinned; insert after `click==8.4.2`, line 4) and `ruff==0.17.5` (insert after `rich==15.0.0`, line 34).

**Interfaces:**
- Consumes: nothing.
- Produces: `python -m ruff check app tests` runnable in the project env (FR8). No code changes.

- [ ] **Step 1: Pin the dependencies and install ruff**

Edit `requirements.txt` as above, then run `python -m pip install ruff==0.17.5`.

- [ ] **Step 2: Run the gates**

Run:
```bash
python -m ruff check app tests
python -m ruff check --select F821 app/capture/capture.py app/logger/logger.py app/events/event_bus.py
python -m pytest -q
```
Expected: the first command RUNS without `ModuleNotFoundError` (FR8 = the tool works, not zero findings — the repo has a ~96-finding baseline; do not fix unrelated findings here). The F821 (undefined-name) check on the three repaired files returns ZERO — that is the regression pin for the A8/B3/B4 NameError class. Full suite green.

- [ ] **Step 3: Commit**

```bash
git add requirements.txt
git commit -m "build(deps): pin colorama and ruff; add ruff gate (SS-005 T12)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 13: Boot-path error-level audit (NFR2/T13)

**Files:**
- Modify: `app/bootstrap.py` — 4 sites downgraded below ERROR: log-directory failure (96-99, `debug`), event-bus init (120-121, `warning`), crash-reporter dir (140-141, `warning`), stabilizer ImportError (202-204, `warning`).
- Modify: `app/logger/logger.py` — 2 sites: handler OSError (line 68, `warning` → `error`, message wording from Task 4: `f"Cannot create log directory {log_file}: {e}"`) and unexpected handler error (line 71, `debug` → `error`).
- Test: `tests/unit/test_logger_api.py` (append 1 test)

Already ERROR (verified, no action): bootstrap 145-146 / 205-207 / 237-238, Task 10's pipeline loop, crash_reporter 116 / 118-119 / 128-129. `crash_reporter.py:58` warning is a non-boot path — leave. The dead `except PermissionError` branch (bootstrap 100-101) is left with a note, not deleted (out of inventory).

Every changed site keeps its exception context (`exc_info=True` or `{e}` in the message).

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/test_logger_api.py`:

```python
    def test_file_handler_failure_logs_error(self, tmp_path, monkeypatch, caplog):
        # NFR2: boot-path handler failure must surface at ERROR, not warning.
        monkeypatch.chdir(tmp_path)

        def broken(*args, **kwargs):
            raise OSError("disk unavailable")

        monkeypatch.setattr("app.logger.logger._RotatingFileHandler", broken)
        with caplog.at_level(logging.ERROR):
            Logger("test.handler.errorlevel")
        assert any(
            r.levelno >= logging.ERROR and "Cannot create log" in r.getMessage()
            for r in caplog.records
        )
```

(Inside `TestFileHandlerSetup`; the class already imports what it needs.)

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_logger_api.py::TestFileHandlerSetup::test_file_handler_failure_logs_error -v`
Expected: FAIL — current code logs at warning; no ERROR record.

- [ ] **Step 3: Bump the six sites**

Change `debug`/`warning` → `error` at the six listed sites, keeping each message and exception context. Then grep every `except` in `app/bootstrap.py`, `app/logger/logger.py`, `app/capture/capture.py`, `app/events/event_bus.py` and confirm each boot-path handler logs at ERROR with context.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/test_logger_api.py -v && python -m pytest -q`
Expected: green; full suite green (Task 7's degraded-boot test asserts the stabilizer error is ERROR — still true).

- [ ] **Step 5: Commit**

```bash
git add app/bootstrap.py app/logger/logger.py tests/unit/test_logger_api.py
git commit -m "fix(errors): raise log level on boot-path failures to ERROR (SS-005 T13)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 14: Docs renumber + status refresh (H1/Q3)

**Files:**
- Modify: `docs/development/TASKS.md` — five status markers (NOT `docs/implementation/`): line 179 (#3 Logging 🔴→🟢), 198 (#4 Screen Capture 🔴→🟡), 252 (#6 Scene Stabilizer 🔴→🟢), 298 (#8 Event Bus 🔴→🟡), 375 (#12 Testing 🔴→🟡), each with a one-line rationale (Logging: console + rotating JSON file + timing verified by SS-005 T3/T4 tests; Capture: works post-T5, resize/queue not built; Stabilizer: merged, tested, wired via T6/T8; Event Bus: pub/sub + metrics fixed via T2, thread-safety subtask not addressed; Testing: suite green incl. new SS-005 suites, coverage/CI not built). Do NOT touch Current Project Status (line 67), Milestones (105-109), or the Release Checklist (547-555) — those wait for the manual smoke to pass.
- Modify: `docs/implementation/SCENE_STABILIZER.md:4` — `**Spec ID:** SS-004` → `SS-006` plus a one-line renumber note (SS-004 was double-claimed; renumbered per SS-005 Q3).

- [ ] **Step 1: Edit both docs** as above.

- [ ] **Step 2: Verify** — `grep -n "SS-00" docs/implementation/SCENE_STABILIZER.md` shows SS-006; the five TASKS.md markers show the new statuses with rationales.

- [ ] **Step 3: Commit**

```bash
git add docs/development/TASKS.md docs/implementation/SCENE_STABILIZER.md
git commit -m "docs: renumber stabilizer spec SS-006; refresh TASKS.md statuses (SS-005 H1)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

**PHASE 3 GATE (after Task 14):** `python -m pytest -q` green + both Task 12 ruff commands pass. Then re-run the Manual Smoke Checklist end-to-end; only then update TASKS.md milestones/release checklist (separate commit, on user request).

---

## Manual Smoke Checklist (Q2 — real display, no mocks)

Run from the repo root after Phase 2 (items 1-5) and again after Phase 3:

1. `python -m app.main` → prints "SceneSense is ready." within 2 seconds (NFR1).
2. "Frame captured successfully" log lines accumulate (~5/s) proving the loop is alive, and a "Stable scene:" line appears within ~60 seconds. Note: the placeholder AI picks random scenes, so stabilization is slow (~6% per window) — the spec's optimistic `buffer_size × (1/fps)` figure assumes deterministic input.
3. Ctrl+C → process exits; `echo $?` prints `0`; no traceback on stderr.
4. `logs/scenesense/app.log` contains JSON lines including `method` and `duration_ms` fields.
5. `python -m app.main -l DEBUG` shows DEBUG-level lines with the same fields.

Maps to the spec's acceptance checks (SS-005 success criteria, lines 195-199).