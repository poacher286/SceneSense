# Capture Hardening (SS-010) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make capture hit the configured `capture_fps` on a 4K display by splitting capture and AI onto separate threads joined by a drop-oldest frame slot, with resize-at-capture, a rate-correct deadline, and periodic aggregate metrics.

**Architecture:** A capture thread (grab + resize, rate-correct deadline) publishes into a one-slot `LatestFrameSlot`; an AI thread consumes the newest frame and calls `AIEngine.on_frame_captured`. A lock-protected `CaptureMetrics` accumulates stage timings/drops/ticks and is summarized to one INFO line every 5 s. Per-frame capture/inference log lines move from INFO to DEBUG.

**Tech Stack:** Python 3.12, stdlib `threading`, existing numpy / opencv-python / mss / PyYAML. No new dependencies.

**Spec:** docs/superpowers/specs/2026-12-12-capture-hardening-design.md

## Global Constraints

- No new third-party dependencies: stdlib + existing numpy, opencv-python, mss, PyYAML only.
- CI subset (pytest, numpy, opencv-python, mss, colorama, PyYAML) stays green; lint gate `ruff check --select E9,F63,F7,F82 app tests`.
- Every ScreenCapture test mocks mss (`app.capture.capture.mss`, `app.capture.monitor.mss`); never a real display.
- `ScreenCapture` keeps its `logger=` keyword; existing tests are updated in the same task when behavior intentionally changes.
- Per-frame capture/inference log lines are demoted to DEBUG, not removed.
- Worker threads are daemon threads; shutdown runs through the existing `Bootstrap._stop_event` and `stop()` joins both.
- Existing test doubles to reuse: `_FakeMss`/`_FakeShot` (tests/unit/test_capture.py, test_bootstrap_boot.py), `_Recorder` (test_capture.py).

## Review Focus

1. Iteration work overruns the interval: missed deadlines are skipped, never replayed as a catch-up burst — pinned by T3 `test_overrun_skips_missed_deadlines`.
2. AI consumer slower than capture: stale frames are dropped and counted, the newest frame always wins — pinned by T2 `test_put_twice_drops_oldest` and T3 `test_slow_consumer_drops_frames`.
3. `stop()` while a thread is mid-work: both threads join inside the timeout and no stray AI feed escapes — pinned by T3 updates to `test_stop_during_inflight_capture_skips_ai_feed`.
4. `capture_max_side` non-int or outside 256–3840: `ConfigError` naming the dotted path — pinned by T1 `test_capture_max_side_validated`.
5. Source smaller than `capture_max_side`: no upscale — pinned by T1 `test_capture_once_no_upscale`.

---

### Task 1: Resize pipeline + `capture_max_side` config

**Files:**
- Modify: `app/capture/capture.py`
- Modify: `config/loader.py`
- Test: `tests/unit/test_capture.py`
- Test: `tests/unit/test_config.py`

**Interfaces:**
- Consumes: nothing (first task).
- Produces: `ScreenCapture(logger=None, capture_max_side=1280)`; `capture_once(save_debug_image=False) -> Frame` returns a Frame whose `image`, `width`, `height` reflect the resize when `max(image.shape[0], image.shape[1]) > capture_max_side` (cv2.INTER_AREA, aspect preserved); config key `capture_max_side` (int, 256–3840, default 1280).

- [ ] **Step 1: Write the failing tests**

In `tests/unit/test_capture.py`:

```python
def test_capture_once_downscales_to_capture_max_side():
    capture = ScreenCapture(capture_max_side=1280)
    frame = capture.capture_once()
    assert frame.image.shape == (720, 1280, 4)
    assert (frame.width, frame.height) == (1280, 720)

def test_capture_once_no_upscale():
    capture = ScreenCapture(capture_max_side=2000)
    frame = capture.capture_once()
    assert frame.image.shape == (1080, 1920, 4)
```

Update `test_capture_once_returns_frame`: default ctor now resizes 1920×1080 to 1280 max side — expect `frame.image.shape == (720, 1280, 4)` and `(frame.width, frame.height) == (1280, 720)`.

In `tests/unit/test_config.py`:

```python
def test_capture_max_side_validated(tmp_path, monkeypatch):
    import config.loader
    (tmp_path / "config.yaml").write_text("capture_max_side: 100\n", encoding="utf-8")
    monkeypatch.setattr(config.loader, "_REPO_ROOT", tmp_path)
    with pytest.raises(config.loader.ConfigError) as excinfo:
        config.loader.ConfigLoader().load()
    assert "capture_max_side" in str(excinfo.value)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/test_capture.py tests/unit/test_config.py -q`
Expected: FAIL — TypeError on `capture_max_side` kwarg / shape `(1080, 1920, 4)`; config test fails because the key is unknown-stripped, not validated.

- [ ] **Step 3: Implement resize in `capture_once`**

In `app/capture/capture.py`: add `capture_max_side=1280` to `__init__` (store on `self`). After `image = np.array(screenshot)`, when `max(image.shape[0], image.shape[1]) > self.capture_max_side`: scale `= capture_max_side / max(shape)`, new size `= (round(w*scale), round(h*scale))`, `image = cv2.resize(image, new_size, interpolation=cv2.INTER_AREA)`; build the Frame with `width, height = image.shape[1], image.shape[0]`.

- [ ] **Step 4: Add the config key and validation**

In `config/loader.py`: `"capture_max_side": 1280` at the top level of `DEFAULT_CONFIG` (next to `capture_fps`). In `_validate`, after the `capture_fps` check:

```python
side = config["capture_max_side"]
if not _is_int(side) or not 256 <= side <= 3840:
    raise ConfigError(f"capture_max_side: must be an integer 256-3840 (got {side!r})")
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest tests/unit/test_capture.py tests/unit/test_config.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add app/capture/capture.py config/loader.py tests/unit/test_capture.py tests/unit/test_config.py
git commit -m "feat(capture): resize at capture to capture_max_side (SS-010 T1)"
```

---

### Task 2: Latest-frame slot (frame queue, drop-oldest)

**Files:**
- Create: `app/capture/frame_queue.py`
- Test: `tests/unit/test_frame_queue.py`

**Interfaces:**
- Consumes: `Frame` from `app/capture/frame.py` (type only).
- Produces: `LatestFrameSlot` with `put(frame: Frame) -> bool` (True when a previously unconsumed frame was replaced, i.e. dropped), `get(timeout: float) -> Frame | None` (None on timeout; consumes the frame), and attribute `drop_count: int`.

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/test_frame_queue.py
import numpy as np
from app.capture.frame import Frame
from app.capture.frame_queue import LatestFrameSlot

def _frame(tag):
    return Frame(image=np.zeros((2, 2, 4), np.uint8), width=2, height=2, timestamp=tag)

def test_put_twice_drops_oldest():
    slot = LatestFrameSlot()
    assert slot.put(_frame(1.0)) is False
    assert slot.put(_frame(2.0)) is True
    assert slot.drop_count == 1
    assert slot.get(timeout=0.1).timestamp == 2.0

def test_get_timeout_returns_none():
    slot = LatestFrameSlot()
    assert slot.get(timeout=0.1) is None

def test_drop_count_counts_replacements():
    slot = LatestFrameSlot()
    for i in range(5):
        slot.put(_frame(float(i)))
    assert slot.drop_count == 4
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python -m pytest tests/unit/test_frame_queue.py -q`
Expected: FAIL with ModuleNotFoundError `app.capture.frame_queue`.

- [ ] **Step 3: Implement `LatestFrameSlot`**

`threading.Condition` over one `_frame` slot: `put` replaces the stored frame (incrementing `drop_count` when the old one was unconsumed) and notifies; `get` waits on the condition until a frame arrives or the deadline passes, then clears and returns it. No polling loop inside `get`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python -m pytest tests/unit/test_frame_queue.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/capture/frame_queue.py tests/unit/test_frame_queue.py
git commit -m "feat(capture): drop-oldest latest-frame slot (SS-010 T2)"
```

---

### Task 3: Bootstrap thread split (capture thread + AI thread)

**Files:**
- Modify: `app/bootstrap.py`
- Test: `tests/unit/test_bootstrap_boot.py`

**Interfaces:**
- Consumes: `ScreenCapture` (T1), `LatestFrameSlot` (T2), `AIEngine.on_frame_captured(frame)`.
- Produces: `Bootstrap._capture_thread`, `Bootstrap._ai_thread`, `Bootstrap._frame_slot`; methods `_capture_loop()` and `_ai_loop()`; `stop()` sets `_stop_event` then joins both threads (5 s each). `_pipeline_thread` is removed — every reference is updated in this task.

- [ ] **Step 1: Write the failing tests**

In `tests/unit/test_bootstrap_boot.py`. A config override helper for fps-sensitive tests:

```python
def _fake_loader_with(**overrides):
    # Bootstrap calls ConfigLoader().load(), so the patched name must be a
    # class whose instance answers .load() — not a bare dict factory.
    import copy
    from config.loader import DEFAULT_CONFIG
    merged = {**copy.deepcopy(DEFAULT_CONFIG), **overrides}

    class _Loader:
        def load(self):
            return merged

    return _Loader
```

Tests (monkeypatch `app.bootstrap.ConfigLoader` to the helper BEFORE `boot()`):

```python
def test_capture_and_ai_threads_alive(boot):
    app = boot()
    assert app._capture_thread.is_alive() and app._ai_thread.is_alive()

def test_rate_correct_deadline_no_flat_wait(boot, monkeypatch):
    # capture_fps=20 (interval 0.05); work 0.04 -> rate-correct ~10 iters in
    # 0.5 s, the old flat wait(0.1) would give ~5.
    from app.capture.capture import ScreenCapture
    monkeypatch.setattr("app.bootstrap.ConfigLoader", _fake_loader_with(capture_fps=20))
    calls = []
    def slow_capture(self, *a, **k):
        calls.append(time.time()); time.sleep(0.04)
        return ScreenCapture.capture_once(self, *a, **k)
    monkeypatch.setattr(ScreenCapture, "capture_once", slow_capture)
    app = boot()
    time.sleep(0.5)
    app.stop()
    assert len(calls) - 1 >= 8  # minus the boot diagnostics capture

def test_overrun_skips_missed_deadlines(boot, monkeypatch):
    # work 0.3 s at fps 20: rate-correct loop does ~span/0.3 iterations;
    # a catch-up burst would run back-to-back extra iterations.
    from app.capture.capture import ScreenCapture
    monkeypatch.setattr("app.bootstrap.ConfigLoader", _fake_loader_with(capture_fps=20))
    calls = []
    def overrun_capture(self, *a, **k):
        calls.append(time.time()); time.sleep(0.3)
        return ScreenCapture.capture_once(self, *a, **k)
    monkeypatch.setattr(ScreenCapture, "capture_once", overrun_capture)
    app = boot()
    time.sleep(0.75)
    app.stop()
    assert len(calls) - 1 <= 3

def test_slow_consumer_drops_frames(boot, monkeypatch):
    import threading
    lock_guard = threading.Lock()
    ai_calls = []
    def slow_ai(self, frame):
        with lock_guard:
            ai_calls.append(frame)
        time.sleep(0.25)
    app = boot()
    # Patch AFTER boot(): the boot fixture pins on_frame_captured to a no-op
    # inside boot(), but the AI loop resolves the method at call time.
    monkeypatch.setattr("app.ai.ai_engine.AIEngine.on_frame_captured", slow_ai)
    time.sleep(0.6)
    app.stop()
    assert app._frame_slot.drop_count >= 2
    assert len(ai_calls) < 6  # AI is the slow side; capture is not throttled

def test_stop_joins_both_threads(boot):
    app = boot()
    app.stop()
    assert not app._capture_thread.is_alive()
    assert not app._ai_thread.is_alive()

def test_ai_keeps_up_at_configured_fps(boot, monkeypatch):
    # The <500 ms quorum criterion needs the AI consumer to keep pace with
    # capture at the configured fps: 3 votes at 10 fps = 0.3 s.
    app = boot()  # default capture_fps=10
    # Patch AFTER boot(): the boot fixture's no-op pin would otherwise win.
    ai_calls = []
    monkeypatch.setattr(
        "app.ai.ai_engine.AIEngine.on_frame_captured",
        lambda self, frame: ai_calls.append(frame),
    )
    time.sleep(1.0)
    app.stop()
    assert len(ai_calls) >= 8
```

Update the three existing tests that touch the old single thread:
- `test_pipeline_thread_alive_after_start` → replaced by `test_capture_and_ai_threads_alive`.
- `test_stop_during_inflight_capture_skips_ai_feed`: join `app._capture_thread` (and `app._ai_thread`) instead of `_pipeline_thread`; assertions unchanged (`ai_calls == []`, threads dead).
- `test_pipeline_survives_transient_capture_failure`: assert `app._capture_thread.is_alive()`; the capture loop keeps the log message `"Pipeline iteration failed"` so the existing assertion stands.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/test_bootstrap_boot.py -q`
Expected: FAIL — AttributeError `_capture_thread`/`_ai_thread`/`_frame_slot`; rate/drop tests fail on old flat-wait single loop.

- [ ] **Step 3: Implement the split in `app/bootstrap.py`**

Replace `_pipeline_loop` with:

```python
def _capture_loop(self):
    interval = 1.0 / max(1, self.config.get("capture_fps", 10))
    deadline = time.perf_counter() + interval
    while not self._stop_event.is_set():
        try:
            frame = self.capture.capture_once()
            if frame is not None and not self._stop_event.is_set():
                self._frame_slot.put(frame)
        except Exception as e:
            self.logger.error(f"Pipeline iteration failed: {e}", exc_info=True)
        now = time.perf_counter()
        if now < deadline:
            self._stop_event.wait(deadline - now)
        now = time.perf_counter()
        if now >= deadline:
            deadline = now + interval  # overrun: skip missed deadlines, no burst

def _ai_loop(self):
    while not self._stop_event.is_set():
        frame = self._frame_slot.get(timeout=0.25)
        if frame is None:
            continue
        try:
            self.ai.on_frame_captured(frame)
        except Exception as e:
            self.logger.error(f"AI iteration failed: {e}", exc_info=True)
```

`start()`: create `self._frame_slot = LatestFrameSlot()`, spawn `_capture_thread`/`_ai_thread` (daemon=True). `stop()`: set `_stop_event`, join `_capture_thread` then `_ai_thread` with `timeout=5.0`. Import `LatestFrameSlot` from `app.capture.frame_queue`. Keep the existing stray-frame guard (`not self._stop_event.is_set()` before put).

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest tests/unit/test_bootstrap_boot.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/bootstrap.py tests/unit/test_bootstrap_boot.py
git commit -m "feat(bootstrap): split capture/AI threads with drop-oldest slot (SS-010 T3)"
```

---

### Task 4: Aggregate metrics + per-frame log demotion

**Files:**
- Create: `app/capture/metrics.py`
- Test: `tests/unit/test_metrics.py`
- Modify: `app/capture/capture.py`, `app/ai/ai_engine.py`, `app/bootstrap.py`
- Test: `tests/unit/test_capture.py`, `tests/unit/test_bootstrap_boot.py`

**Interfaces:**
- Consumes: T1 `ScreenCapture`, T3 loops (`_capture_loop`, `_ai_loop`).
- Produces: `CaptureMetrics` with `record_capture(ms: float)`, `record_resize(ms: float)`, `record_inference(ms: float)`, `record_drop()`, `record_loop()`, `reset_window()`, and `summary() -> dict` with keys `capture_ms_p50`, `capture_ms_max`, `resize_ms_p50`, `resize_ms_max`, `inference_ms_p50`, `inference_ms_max`, `drops: int`, `ticks: int`, `fps: float` (ticks / window seconds); all methods lock-protected. `ScreenCapture(logger=None, capture_max_side=1280, metrics=None)`; when `metrics` is set, `capture_once` records capture and resize ms. `Bootstrap._metrics: CaptureMetrics`, `Bootstrap._metrics_interval: float = 5.0`, `Bootstrap._log_metrics()` emits one INFO line `"Capture metrics: ..."` from `_capture_loop` when `_metrics_interval` seconds have passed since the last emit.

- [ ] **Step 1: Write the failing tests**

```python
# tests/unit/test_metrics.py
from app.capture.metrics import CaptureMetrics

def test_summary_p50_and_max():
    m = CaptureMetrics()
    for v in (10, 20, 30, 40):
        m.record_capture(float(v))
    s = m.summary()
    assert s["capture_ms_p50"] == 25.0 and s["capture_ms_max"] == 40.0

def test_drops_and_ticks_counted():
    m = CaptureMetrics()
    m.record_drop(); m.record_loop(); m.record_loop()
    s = m.summary()
    assert s["drops"] == 1 and s["ticks"] == 2

def test_reset_window_clears_counts():
    m = CaptureMetrics()
    m.record_capture(5.0); m.reset_window()
    assert m.summary()["capture_ms_p50"] == 0.0
```

In `tests/unit/test_bootstrap_boot.py`:

```python
def test_metrics_line_emitted_on_interval(boot, caplog):
    import logging
    app = boot()
    app._metrics_interval = 0.05
    with caplog.at_level(logging.INFO):
        time.sleep(0.25)
    assert any("Capture metrics:" in r.getMessage() for r in caplog.records)
```

Update `tests/unit/test_capture.py::test_capture_once_logs_via_instance_logger`: the "Frame captured successfully" entry is now in `debug_calls` (with `method`/`duration_ms` extras unchanged), not `info_calls`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/test_metrics.py tests/unit/test_capture.py tests/unit/test_bootstrap_boot.py -q`
Expected: FAIL — ModuleNotFoundError `app.capture.metrics`; demotion test fails while the line is still INFO.

- [ ] **Step 3: Implement `CaptureMetrics` and wire it**

`app/capture/metrics.py`: one `threading.Lock`; per-stage `deque(maxlen=200)` of floats; counters for drops/ticks; window start `time.monotonic()` set in `__init__`/`reset_window`. `summary()` computes p50 (`statistics.median`) / max per stage (0.0 when empty), `fps = ticks / max(elapsed, 1e-9)`.

Wiring: `ScreenCapture.__init__` gains `metrics=None`; in `capture_once` time grab and resize separately and call `metrics.record_capture(ms)` / `metrics.record_resize(ms)` when set (resize ms only recorded when a resize happened). `_capture_loop`: `self._metrics.record_loop()` per iteration; on `put` returning True call `record_drop()`; emit via `_log_metrics()` when `time.monotonic() - last_emit >= self._metrics_interval`. `_ai_loop`: wrap `on_frame_captured` in `perf_counter` and `record_inference(ms)`. `start()` creates `self._metrics = CaptureMetrics()`.

Demotion: `capture_once` INFO → `logger.debug` for "Frame captured successfully"; `AIEngine.on_frame_captured` INFO → `logger.debug` for the "AI prediction:" line.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest tests/unit/test_metrics.py tests/unit/test_capture.py tests/unit/test_bootstrap_boot.py tests/unit/ai -q`
Expected: PASS. If any other test asserts an INFO-level prediction/capture line, update that assertion to DEBUG in the same task.

- [ ] **Step 5: Commit**

```bash
git add app/capture/metrics.py app/capture/capture.py app/ai/ai_engine.py app/bootstrap.py tests/unit/test_metrics.py tests/unit/test_capture.py tests/unit/test_bootstrap_boot.py
git commit -m "feat(capture): aggregate capture metrics + demote per-frame logs (SS-010 T4)"
```

---

### Task 5: Docs and task-list hygiene

**Files:**
- Modify: `docs/implementation/SCREEN_CAPTURE.md`
- Modify: `docs/implementation/PERFORMANCE.md`
- Modify: `docs/development/TASKS.md`

**Interfaces:**
- Consumes: everything above (documents the shipped behavior).
- Produces: nothing downstream.

- [ ] **Step 1: Update the two implementation docs**

SCREEN_CAPTURE.md: current-state section — thread split (capture thread: grab + resize + rate-correct deadline; AI thread: slot consumer), `capture_max_side` key (default 1280, 256–3840), drop-oldest slot semantics, metrics line every 5 s, per-frame lines at DEBUG. PERFORMANCE.md: replace the flat-wait rate formula with the rate-correct one; note measured 4K baseline (grab p50 56 ms, inference p50 87 ms) and the expected ~`capture_fps` loop rate.

- [ ] **Step 2: Update TASKS.md**

§4 status → 🟢 with date and subtask list; §12 test count → the new suite total; add an SS-010 line under Completed Tasks; Release Checklist: leave hardware boxes untouched.

- [ ] **Step 3: Manual latency verification (success criterion: quorum ≤ 500 ms)**

Run the app with DEBUG logging for ~10 s while a static fullscreen image is
displayed (the job-tmp `show_fullscreen.py` pattern from the 2026-12-12 E2E
session), then read `logs/scenesense/app.log`:

Run: compute `t(3rd "AI prediction") - t(1st "AI prediction")` from the DEBUG lines
Expected: ≤ 0.5 s — at `capture_fps=10` a 3-vote quorum costs ~0.3 s; this pins
the spec's end-to-end latency criterion on real hardware, not CI.

- [ ] **Step 4: Run the full gate**

Run: `.venv/Scripts/python -m pytest -q && .venv/Scripts/python -m ruff check --select E9,F63,F7,F82 app tests`
Expected: all tests pass; ruff clean.

- [ ] **Step 5: Commit**

```bash
git add docs/implementation/SCREEN_CAPTURE.md docs/implementation/PERFORMANCE.md docs/development/TASKS.md
git commit -m "docs: capture hardening current state (SS-010 T5)"
```