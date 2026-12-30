"""Boot-path tests for Bootstrap (SS-005 T7: FR1, NFR2, Q1 degraded boot)."""

import logging
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.bootstrap import Bootstrap
from app.logger.logger import Logger
from tests.helpers import _FakeMss, _FakeShot, _quiet_console_handlers


@pytest.fixture
def boot(monkeypatch):
    """Boot factory; every booted app is stopped at teardown (Task 10) so
    daemon threads never outlive the monkeypatch patches."""
    booted = []

    def _boot(log_level=None, stabilizer_factory=None, decision_engine_factory=None):
        # Q2: mss is always mocked, never a real display.
        monkeypatch.setattr("app.capture.capture.MSS", _FakeMss)
        monkeypatch.setattr("app.capture.monitor.MSS", _FakeMss)
        if stabilizer_factory is not None:
            monkeypatch.setattr(
                "app.stabilizer.scene_stabilizer.SceneStabilizer", stabilizer_factory
            )
        if decision_engine_factory is not None:
            monkeypatch.setattr(
                "app.decision.decision_engine.DecisionEngine", decision_engine_factory
            )
        # Deviation from the brief's fixture (rest identical): Logger caches
        # one stdlib logger + console handler per name forever (scenesense,
        # app.ai.ai_engine, ...), each built against the sys.stdout snapshot
        # taken at its creation. pytest's capture swaps sys.stdout per test and
        # closes the old stream, so a pipeline thread logging through the dead
        # stream makes the logging module dump tracebacks on stderr. Park
        # console handlers on a null sink for the session.
        _quiet_console_handlers()
        # Silence the pipeline thread's AI feed BEFORE start() (T11 pattern,
        # test_pipeline_integration.py): the thread resolves on_frame_captured
        # at call time, so stray SceneDetectedEvents cannot reach the bus and
        # assertions on bus contents are exact, not timing-dependent.
        monkeypatch.setattr(
            "app.ai.ai_engine.AIEngine.on_frame_captured", lambda self, frame: None
        )
        app = Bootstrap(log_level=log_level)
        app.start()
        _quiet_console_handlers()
        booted.append(app)
        return app

    yield _boot
    for app in booted:
        app.stop()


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
    assert app.decision is not None


def test_ai_receives_config_vocabulary(boot):
    # D6: bootstrap derives the label vocabulary from decision.scene_mappings.
    from config.loader import ConfigLoader

    loaded = ConfigLoader().load()
    app = boot()
    expected = sorted(loaded["decision"]["scene_mappings"].keys())
    assert app.ai.scene_labels == expected
    # FR6 (#79/D-010): sink_labels pass through to the AIEngine config dict —
    # the shipped default is non-empty, so a dropped key would fail here.
    assert app.ai.sink_labels == loaded["sink_labels"]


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
        r.levelno >= logging.ERROR
        and "Failed to initialize stabilizer" in r.getMessage()
        for r in caplog.records
    )


def test_scene_detected_event_feeds_stabilizer(boot):
    app = boot()
    calls = []
    original = app.stabilizer.process

    def spy(scores):
        calls.append(scores)
        return original(scores)

    app.stabilizer.process = spy
    app.event_bus.publish(
        "SceneDetectedEvent",
        {"scene": "Forest", "confidence": 0.9, "scores": {"Forest": 0.9}},
    )
    assert {"Forest": 0.9} in calls


def test_stable_scene_logged_on_bus(boot, caplog):
    stable = []
    app = boot()
    app.event_bus.subscribe(
        "StableSceneDetectedEvent", lambda data: stable.append(data)
    )
    with caplog.at_level(logging.INFO):
        for _ in range(5):
            app.event_bus.publish(
                "SceneDetectedEvent",
                {"scene": "Forest", "confidence": 0.9, "scores": {"Forest": 0.9}},
            )
    assert len(stable) == 1
    assert stable[0]["scene"] == "Forest"
    assert any("Stable scene: Forest" in r.getMessage() for r in caplog.records)


def test_drift_event_logged_distinctly(boot, caplog):
    # SS-012 review fix: drift rides the same event type as set-change, so the
    # operator-facing bus log must mark it — otherwise "drift is audible" is
    # only observable in code, not in tailing logs.
    app = boot()
    with caplog.at_level(logging.INFO):
        app.event_bus.publish(
            "StableSceneDetectedEvent",
            {
                "primary": "Rain",
                "scene": "Rain",
                "confidence": 0.56,
                "scores": {"Rain": 0.56, "Forest": 0.48},
                "entered": [],
                "exited": [],
                "timestamp": datetime.now(tz=UTC),
                "dominance_shift": True,
                "enter_threshold": 0.35,
            },
        )
    assert any(
        "Rain" in r.getMessage() and "drift" in r.getMessage().lower()
        for r in caplog.records
    )


def test_degraded_boot_ignores_scene_events(boot):
    # Green pin: a degraded boot must not raise when scene events arrive.
    def broken_factory(*args, **kwargs):
        raise RuntimeError("stabilizer exploded")

    app = boot(stabilizer_factory=broken_factory)
    app.event_bus.publish("SceneDetectedEvent", {"scene": "Forest", "confidence": 0.9})


def test_capture_and_ai_threads_alive(boot):
    app = boot()
    assert app._capture_thread.is_alive()
    assert app._ai_thread.is_alive()


def test_pipeline_loop_captures_at_configured_fps(boot, monkeypatch):
    # D6/NFR4: patched BEFORE boot so the loop never sees the real capture_once.
    # Condition-wait instead of a fixed sleep: the >=3 floor must not ride on
    # whatever scheduling margin a given capture_fps leaves (PR #96 flake class).
    from app.capture.capture import ScreenCapture

    calls = []
    real_capture = ScreenCapture.capture_once

    def counting_capture(self, *args, **kwargs):
        calls.append(time.time())
        return real_capture(self, *args, **kwargs)

    monkeypatch.setattr(ScreenCapture, "capture_once", counting_capture)
    app = boot()
    deadline = time.monotonic() + 2.0
    while len(calls) < 3 and time.monotonic() < deadline:
        time.sleep(0.02)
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
    assert app._capture_thread.is_alive()
    assert any("Pipeline iteration failed" in r.getMessage() for r in caplog.records)
    app.stop()


def test_sustained_capture_failure_logs_once(boot, monkeypatch, caplog):
    # Tier 2 (mss spam): a capture that fails every tick (monitor unplugged,
    # backend dead) must log the failure once per episode — not at capture
    # rate. The first failure still logs (pinned above in the transient test).
    from app.capture.capture import ScreenCapture

    real_capture = ScreenCapture.capture_once
    attempts = []

    def failing_capture(self, *args, **kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            return real_capture(self, *args, **kwargs)  # Call 1 = boot diagnostics
        raise OSError("monitor gone")

    monkeypatch.setattr(ScreenCapture, "capture_once", failing_capture)
    with caplog.at_level(logging.ERROR):
        app = boot()
        time.sleep(0.6)
    assert len(attempts) >= 3
    assert app._capture_thread.is_alive()
    failures = [
        r for r in caplog.records if "Pipeline iteration failed" in r.getMessage()
    ]
    assert len(failures) == 1  # first failure logs; repeats stay silent
    app.stop()


def test_capture_failure_latch_resets_on_success(boot, monkeypatch, caplog):
    # The latch is per-episode, not per-run: one transient failure must not
    # silence a later sustained one.
    from app.capture.capture import ScreenCapture

    real_capture = ScreenCapture.capture_once
    attempts = []

    def scripted_capture(self, *args, **kwargs):
        attempts.append(1)
        n = len(attempts)
        if n == 1:
            return real_capture(self, *args, **kwargs)  # Call 1 = boot diagnostics
        if n in (2, 3, 5):
            raise OSError("blip")
        return real_capture(self, *args, **kwargs)

    monkeypatch.setattr(ScreenCapture, "capture_once", scripted_capture)
    with caplog.at_level(logging.ERROR):
        app = boot()
        # Condition-wait for call 6 so call 5's log record has landed; the
        # >= 5 floor below catches a machine too stalled to reach it.
        deadline = time.monotonic() + 2.0
        while len(attempts) < 6 and time.monotonic() < deadline:
            time.sleep(0.02)
    assert len(attempts) >= 5
    failures = [
        r for r in caplog.records if "Pipeline iteration failed" in r.getMessage()
    ]
    # Episode 1 (calls 2-3) logs once; call 4 succeeds and resets the latch;
    # episode 2 (call 5) logs again. Unlatched code logs all three -> 3.
    assert len(failures) == 2
    app.stop()


def test_stop_during_inflight_capture_skips_ai_feed(monkeypatch):
    # I-1: stop() landing while the pipeline is blocked in capture_once must
    # not let the in-flight iteration publish a stray detection. Patches are
    # built here (not via the `boot` fixture) so the recorder survives: the
    # fixture silences AIEngine.on_frame_captured for every boot test.
    import threading

    from app.capture.capture import ScreenCapture

    # Q2: mss is always mocked, never a real display (same patches as boot).
    monkeypatch.setattr("app.capture.capture.MSS", _FakeMss)
    monkeypatch.setattr("app.capture.monitor.MSS", _FakeMss)

    ai_calls = []
    monkeypatch.setattr(
        "app.ai.ai_engine.AIEngine.on_frame_captured",
        lambda self, frame: ai_calls.append(frame),
    )

    boot_call = True
    capture_blocked = threading.Event()
    release = threading.Event()

    def staged_capture(self, *args, **kwargs):
        nonlocal boot_call
        if boot_call:
            # First call is boot diagnostics — serve it immediately.
            boot_call = False
            return _FakeShot()
        capture_blocked.set()
        release.wait(timeout=10.0)
        return _FakeShot()

    monkeypatch.setattr(ScreenCapture, "capture_once", staged_capture)
    _quiet_console_handlers()
    app = Bootstrap()
    app.start()
    _quiet_console_handlers()
    try:
        assert capture_blocked.wait(timeout=5.0), "pipeline never reached capture"
        stop_signalled = threading.Event()

        def stopper():
            # app.stop() would deadlock here (its join waits for a thread we
            # release below), so signal the same way and join afterwards.
            app._stop_event.set()
            stop_signalled.set()
            app._capture_thread.join(timeout=5.0)
            app._ai_thread.join(timeout=5.0)

        t = threading.Thread(target=stopper)
        t.start()
        # The stray window opens once capture returns with stop already set;
        # wait for the stop signal before releasing, so the red build
        # deterministically feeds the AI.
        assert stop_signalled.wait(timeout=5.0), "stop was never signalled"
        release.set()
        t.join(timeout=5.0)
    finally:
        release.set()
        app._capture_thread.join(timeout=5.0)
        app._ai_thread.join(timeout=5.0)
        if app.sem is not None:
            # SEM Phase A: start() spawns a daemon "sem-tick" thread and this
            # test deliberately bypasses app.stop(); stop SEM here so the
            # thread does not outlive the test.
            app.sem.stop()

    assert not app._capture_thread.is_alive()
    assert not app._ai_thread.is_alive()
    assert ai_calls == []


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


def test_main_defers_log_level_to_config_without_cli_flag(monkeypatch):
    # Scan T1-1: main.py hardcoded "INFO", so initialize_logger's config
    # branch (logging_config.level) was unreachable from python -m app.main
    # — a documented knob, silently ignored.
    import app.main

    seen = []

    class _App:
        def __init__(self, log_level=None):
            seen.append(log_level)

        def start(self):
            pass

        def run_forever(self):
            pass

    monkeypatch.setattr("app.main.Bootstrap", _App)
    monkeypatch.setattr(sys, "argv", ["main.py"])
    app.main.main()
    assert seen == [None]  # None = bootstrap falls back to logging_config.level

    monkeypatch.setattr(sys, "argv", ["main.py", "-l", "DEBUG"])
    app.main.main()
    assert seen == [None, "DEBUG"]  # CLI flag still wins


def test_run_forever_waits_in_slices_so_ctrl_c_is_deliverable(boot, monkeypatch):
    # Manual smoke 2026-12-10 (checklist item 3): Ctrl+C in a real terminal did
    # nothing and logs kept printing. On Windows, CPython raises
    # KeyboardInterrupt only at bytecode boundaries; a main thread blocked in an
    # untimed Event.wait() never reaches one, so main.py's except never fires.
    # Repro: untimed wait -> KI never delivered; sliced wait -> KI delivered.
    app = boot()
    waits = []
    real_wait = app._stop_event.wait

    def spy_wait(timeout=None):
        waits.append(timeout)
        return real_wait(timeout)

    monkeypatch.setattr(app._stop_event, "wait", spy_wait)
    finished = threading.Event()

    def runner():
        app.run_forever()
        finished.set()

    t = threading.Thread(target=runner, daemon=True)
    t.start()
    time.sleep(0.5)  # let run_forever slice a few times
    app.stop()  # set the event; runner must return
    t.join(timeout=5)
    assert finished.is_set(), "run_forever did not return after stop()"
    assert waits, "run_forever never observed the stop event"
    assert all(w is not None for w in waits), (
        f"run_forever blocked on untimed wait() {waits.count(None)}x - "
        "Ctrl+C (KeyboardInterrupt) is undeliverable while it blocks"
    )
    assert all(w <= 1.0 for w in waits), f"unbounded wait slice: {waits}"


def test_decision_engine_wired_on_happy_boot(boot):
    app = boot()
    changes = []
    scents = []
    app.event_bus.subscribe("SceneChangedEvent", changes.append)
    app.event_bus.subscribe("ScentTriggered", scents.append)
    app.event_bus.publish(
        "StableSceneDetectedEvent",
        {
            "primary": "Forest",
            "entered": ["Forest"],
            "exited": [],
            "scores": {"Forest": 0.9},
            "scene": "Forest",
            "confidence": 0.9,
            "timestamp": datetime.now(UTC),
        },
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
        {
            "primary": "Forest",
            "entered": ["Forest"],
            "exited": [],
            "scores": {"Forest": 0.9},
            "scene": "Forest",
            "confidence": 0.9,
            "timestamp": datetime.now(UTC),
        },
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
            {
                "primary": "Forest",
                "entered": ["Forest"],
                "exited": [],
                "scores": {"Forest": 0.9},
                "scene": "Forest",
                "confidence": 0.9,
                "timestamp": datetime.now(UTC),
            },
        )
    assert len(changes) == 1
    assert not any("No subscribers" in r.getMessage() for r in caplog.records)


def test_main_exits_cleanly_on_invalid_config(monkeypatch, capsys, tmp_path):
    # Final-review Important #1 / spec SS-008 NFR + Success Criterion 2: an
    # invalid config.yaml must stop boot with a single actionable message
    # naming the key and reason — not a raw traceback.
    import config.loader
    from app.main import main

    (tmp_path / "config.yaml").write_text("capture_fps: 0\n", encoding="utf-8")
    monkeypatch.setattr(config.loader, "_REPO_ROOT", tmp_path)

    with pytest.raises(SystemExit) as excinfo:
        main()
    assert excinfo.value.code == 1
    err = capsys.readouterr().err
    assert "capture_fps" in err
    assert "Traceback" not in err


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


def test_rate_correct_deadline_no_flat_wait(boot, monkeypatch):
    # capture_fps=20 (interval 0.05); work 0.04 -> rate-correct ~10 iters in
    # 0.5 s, the old flat wait(0.1) would give ~5.
    from app.capture.capture import ScreenCapture

    monkeypatch.setattr("app.bootstrap.ConfigLoader", _fake_loader_with(capture_fps=20))
    calls = []
    # Capture the real method BEFORE replacing the class attribute — after
    # setattr, ScreenCapture.capture_once IS slow_capture (self-recursion).
    real_capture = ScreenCapture.capture_once

    def slow_capture(self, *a, **k):
        calls.append(time.time())
        time.sleep(0.04)
        return real_capture(self, *a, **k)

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
    real_capture = ScreenCapture.capture_once  # before the class-attr replace

    def overrun_capture(self, *a, **k):
        calls.append(time.time())
        time.sleep(0.3)
        return real_capture(self, *a, **k)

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


def test_capture_receives_bootstrap_metrics(boot):
    # SS-010 T4 manual check: ScreenCapture.metrics must be the Bootstrap
    # accumulator, or stage timings silently record nothing.
    app = boot()
    assert app.capture.metrics is app._metrics


def test_metrics_line_emitted_on_interval(boot, caplog):
    import logging

    app = boot()
    app._metrics_interval = 0.05
    with caplog.at_level(logging.INFO):
        time.sleep(0.25)
    assert any("Capture metrics:" in r.getMessage() for r in caplog.records)


def test_metrics_line_carries_p50_and_max_for_all_stages(boot, caplog):
    # SS-010 review: the spec and PERFORMANCE.md promise "capture/resize/
    # inference p50+max" on the 5 s line; resize max and inference max
    # were computed but never printed.
    app = boot()
    app.stop()
    # Clear samples the capture thread recorded before stop(), or the p50s
    # below are medians of real captures + these values.
    app._metrics.reset_window()
    app._metrics.record_capture(10.0)
    app._metrics.record_resize(1.0)
    app._metrics.record_inference(50.0)
    app._metrics.record_loop()
    with caplog.at_level(logging.INFO):
        app._log_metrics()
    line = next(
        r.getMessage() for r in caplog.records if "Capture metrics:" in r.getMessage()
    )
    assert "capture p50=10.0ms max=10.0ms" in line
    assert "resize p50=1.0ms max=1.0ms" in line
    assert "inference p50=50.0ms max=50.0ms" in line


def test_metrics_emit_resets_window(boot):
    # SS-010 review: fps/drops/p50 must describe the interval since the last
    # emit ("one INFO line every 5 s"), not the run average since boot.
    app = boot()
    app.stop()
    app._metrics.record_loop()
    app._metrics.record_drop()
    app._log_metrics()
    s = app._metrics.summary()
    assert s["ticks"] == 0 and s["drops"] == 0


def test_first_metrics_window_starts_at_loop(monkeypatch):
    # Scan batch 2 #10: CaptureMetrics is built in Bootstrap.__init__; config
    # load + AI init elapse before the capture loop starts. start() must
    # re-anchor the window — otherwise the first metrics line's fps divides
    # all that startup time into the ticks. Simulate elapsed startup by
    # rewinding _window_start, then check start() resets it.
    monkeypatch.setattr("app.capture.capture.MSS", _FakeMss)
    monkeypatch.setattr("app.capture.monitor.MSS", _FakeMss)
    monkeypatch.setattr(
        "app.ai.ai_engine.AIEngine.on_frame_captured", lambda self, frame: None
    )
    _quiet_console_handlers()
    app = Bootstrap()
    rewound = time.monotonic() - 60.0
    app._metrics._window_start = rewound
    app.start()
    _quiet_console_handlers()
    try:
        # Reset at start(): the window begins at the loop, not 60 s ago.
        assert app._metrics._window_start > rewound + 1.0
    finally:
        app.stop()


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


def test_initialize_crash_reporter_precreates_at_repo_root_seam(tmp_path, monkeypatch):
    # One seam: bootstrap's boot-time pre-create must land where the
    # CrashReporter writes — at the repository root, never the CWD.
    repo_root = Path(__file__).resolve().parents[2]
    monkeypatch.chdir(tmp_path)
    app = Bootstrap(log_level="ERROR")
    app.logger = Logger("app.bootstrap.test_crash_seam")
    app.initialize_crash_reporter()
    assert (repo_root / "logs" / "crash_reports").is_dir()
    assert not (tmp_path / "logs").exists()  # CWD untouched


# -- device-bound config bounds: the firmware duration cap --------------------


class _WarningSpy:
    """Records warning() calls; matches the house Logger's %s formatting."""

    def __init__(self):
        self.warnings = []

    def warning(self, msg, *args):
        self.warnings.append(msg % args if args else msg)


def _app_with_config(config):
    app = Bootstrap()
    spy = _WarningSpy()
    app.logger = spy
    app.config = config
    return app, spy


def test_device_bound_config_warns_on_mapping_duration_over_cap():
    # An over-cap duration passes loader validation (> 0) but the firmware
    # nacks invalid_duration — without a startup warning, boot looks healthy
    # while no scent ever fires.
    app, spy = _app_with_config(
        {
            "decision": {
                "default_duration": 2.5,
                "scene_mappings": {"Rain": {"scent": "Petrichor", "duration": 15}},
            }
        }
    )
    app._warn_device_bound_config()
    assert len(spy.warnings) == 1
    assert "decision.scene_mappings.Rain.duration=15" in spy.warnings[0]
    assert "MAX_DURATION_S=10" in spy.warnings[0]


def test_device_bound_config_warns_on_default_duration_over_cap():
    app, spy = _app_with_config(
        {
            "decision": {
                "default_duration": 12,
                # No per-mapping duration: the fallback is what fires.
                "scene_mappings": {"Forest": {"scent": "Pine"}},
            }
        }
    )
    app._warn_device_bound_config()
    assert len(spy.warnings) == 1
    assert "decision.default_duration=12" in spy.warnings[0]


def test_device_bound_config_at_cap_is_quiet():
    # Firmware rejects durationS > MAX_DURATION_S, so exactly 10 is fine.
    app, spy = _app_with_config(
        {
            "decision": {
                "default_duration": 10,
                "scene_mappings": {"Snow": {"scent": "ColdMint", "duration": 10}},
            }
        }
    )
    app._warn_device_bound_config()
    assert spy.warnings == []


def test_device_bound_config_shipped_defaults_are_quiet():
    from config.loader import ConfigLoader

    app, spy = _app_with_config(ConfigLoader().load())
    app._warn_device_bound_config()
    assert spy.warnings == []


# -- SEM Phase A wiring (plan §2: initialize_sem + sem.start) -------------------


def test_sem_wired_on_happy_boot(boot):
    app = boot()
    assert app.sem is not None
    # SEM owns the ScentTriggered subscription; the controller (re-pointed)
    # owns the ScentAction one — one subscriber each (QA-5 re-point).
    assert app.event_bus.get_metrics("ScentTriggered")["subscribers_count"] == 1
    assert app.event_bus.get_metrics("ScentAction")["subscribers_count"] == 1


def _patch_sem_factory(monkeypatch, broken):
    """Patch the seam initialize_sem resolves ScentExperienceManager from —
    module-level in app.bootstrap or in the sem module itself. Returns True
    when a seam was found (app/ implements initialize_sem)."""
    import importlib

    for target in ("app.bootstrap", "app.sem.scent_experience_manager"):
        try:
            module = importlib.import_module(target)
        except ImportError:
            continue
        if hasattr(module, "ScentExperienceManager"):
            monkeypatch.setattr(module, "ScentExperienceManager", broken)
            return True
    return False


def test_degraded_boot_when_sem_fails(boot, monkeypatch, caplog):
    # SEM failure must degrade, not kill boot; scene and device events
    # arriving without a SEM must never raise (same rationale as the
    # decision-engine degraded tests above).
    def broken_factory(*args, **kwargs):
        raise RuntimeError("sem exploded")

    assert _patch_sem_factory(monkeypatch, broken_factory), (
        "no ScentExperienceManager seam found in app/bootstrap or app/sem — "
        "initialize_sem is not implemented"
    )
    with caplog.at_level(logging.ERROR):
        app = boot()
    scents = []
    app.event_bus.subscribe("ScentTriggered", scents.append)
    app.event_bus.publish(
        "StableSceneDetectedEvent",
        {
            "primary": "Forest",
            "entered": ["Forest"],
            "exited": [],
            "scores": {"Forest": 0.9},
            "scene": "Forest",
            "confidence": 0.9,
            "timestamp": datetime.now(UTC),
        },
    )
    app.event_bus.publish(
        "DeviceActionOutcome",
        {
            "action_id": "sem-1",
            "action": "release",
            "outcome": "failed",
            "error": "timeout",
            "timestamp": datetime.now(UTC),
        },
    )
    app.event_bus.publish(
        "DeviceStateChanged", {"connected": False, "timestamp": datetime.now(UTC)}
    )
    assert len(scents) == 1  # the decision engine still fires underneath


def test_stop_joins_sem_before_device(boot):
    # Plan §2: stop() stops SEM before the device — teardown must be clean
    # and idempotent (no stray sem-tick thread outlives stop()).
    app = boot()
    app.stop()
    app.stop()  # idempotent
    assert not [t for t in threading.enumerate() if t.name == "sem-tick"]


def test_start_warns_on_device_bound_config(boot, monkeypatch, caplog):
    # Wiring: start() must call the check — a method nobody calls is dead code.
    from config.loader import ConfigLoader

    bad = ConfigLoader().load()
    bad["decision"]["default_duration"] = 15
    monkeypatch.setattr(ConfigLoader, "load", lambda self: bad)
    with caplog.at_level(logging.WARNING):
        boot()
    assert any(
        r.levelno >= logging.WARNING and "MAX_DURATION_S" in r.getMessage()
        for r in caplog.records
    )
