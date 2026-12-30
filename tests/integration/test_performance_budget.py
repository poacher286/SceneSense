"""Performance budget tests (issue #29): capture FPS pacing, the SS-010
overrun rule, and the SS-008 <500 ms vote-phase budget. Deterministic and
CI-runnable: fake mss (instant grab), stubbed AI feed, simulated device —
no display, serial port, GPU, torch or weights.

Every wall-clock assertion uses the shipped budget with deliberate margin
(NFR3): FR7's window keeps the >=1.6x rule around the expected ~10
iterations (QA-07); FR8's bound sits between the shipped
skip-missed-deadlines count (~5 per 0.5 s) and a deadline-replay burst
(~12, measured by arithmetic emulation); FR9 asserts exactly the SS-008
criterion (0.5 s), never a tightened number (~2x headroom measured).

Config is hermetic (QA-05/NFR1): ConfigLoader.load is patched with a
controlled dict — the untracked config.local.yaml is never read. The
non-hermetic `boot` fixture (tests/unit/test_bootstrap_boot.py) is
deliberately NOT reused. Small helpers are copied per file (house style,
QA-06: tests/ and tests/unit/ lack __init__.py).
"""

import copy
import threading
import time
from typing import ClassVar

import numpy as np

from app.bootstrap import Bootstrap
from app.capture.capture import ScreenCapture
from app.capture.frame import Frame
from app.device.protocol import parse_message
from app.device.transport import SimulatedTransport
from config.loader import DEFAULT_CONFIG
from tests.helpers import _quiet_console_handlers


# Deliberately 4x4 — the shared helpers' _FakeShot is 1920x1080; the perf
# budgets measure small-frame cost.
class _FakeShot:
    width = 4
    height = 4

    def __array__(self, dtype=None, *args, **kwargs):
        return np.zeros((4, 4, 3), dtype=np.uint8)


class _FakeMss:
    monitors: ClassVar[list] = [
        {"left": 0, "top": 0, "width": 3840, "height": 2160},
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
    ]

    def grab(self, monitor):
        return _FakeShot()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _patch_hermetic(monkeypatch):
    """Hermetic config + display seams. Shipped defaults overlaid with
    simulation + fast protocol (the boot-time values the perf tests run
    under). AI silencing is per-test: FR9 needs a recording stub, not a
    no-op."""
    merged = copy.deepcopy(DEFAULT_CONFIG)
    merged.update(
        {
            "simulation": True,
            "capture_fps": 10,
            "protocol": {"timeout_ms": 300, "retries": 1, "heartbeat_seconds": 5},
        }
    )
    monkeypatch.setattr("config.loader.ConfigLoader.load", lambda self: merged)
    monkeypatch.setattr("app.capture.capture.MSS", _FakeMss)
    monkeypatch.setattr("app.capture.monitor.MSS", _FakeMss)


def _instant_frame():
    return Frame(np.zeros((4, 4, 3), dtype=np.uint8), 4, 4, time.time())


def test_capture_loop_paces_at_configured_fps(monkeypatch):
    """FR7: with shipped capture_fps=10 and an instant stub grab, the capture
    loop runs ~10 iterations/second. The [5, 16] window keeps the >=1.6x
    margin rule around the expected ~10 (QA-07): a spinning loop violates
    the upper bound by orders of magnitude, a crawling one the lower."""
    _patch_hermetic(monkeypatch)
    # F-03: silence the AI feed BEFORE start() — CI has no torch (the latched
    # degradation would write logs/crash_reports/), local runs would load
    # real CLIP and distort the window.
    monkeypatch.setattr(
        "app.ai.ai_engine.AIEngine.on_frame_captured", lambda self, frame: None
    )
    stamps = []

    def instant_capture(self, *args, **kwargs):
        stamps.append(time.perf_counter())
        return _instant_frame()

    monkeypatch.setattr(ScreenCapture, "capture_once", instant_capture)
    _quiet_console_handlers()
    app = Bootstrap(log_level="ERROR")
    app.start()
    try:
        # QA-04: boot contributes a nondeterministic 1-2 capture calls
        # (diagnostics + one loop iteration racing in before start()
        # returns); count only timestamps at/after start() returned, never
        # a fixed subtraction.
        t_window_start = time.perf_counter()
        time.sleep(1.0)
    finally:
        app.stop()
    loop_iters = sum(1 for t in stamps if t >= t_window_start)
    assert 5 <= loop_iters <= 16, (
        f"capture loop not pacing at ~10 fps: {loop_iters} iterations in 1 s "
        f"(window [5, 16])"
    )


def test_capture_loop_skips_missed_deadlines_without_bursting(monkeypatch):
    """FR8 (SS-010 overrun rule): a slow phase (3 x 0.3 s grabs) accumulates
    ~0.6 s of missed deadlines; the shipped skip-missed-deadlines loop then
    paces the fast phase at the frame interval (~5 iterations per 0.5 s),
    while a deadline-replaying loop would burn the lag as a back-to-back
    burst (~12 iterations per 0.5 s, measured by arithmetic emulation with
    this exact stub). A uniform slow grab cannot discriminate the rule (F-02:
    every pacing variant runs back-to-back when work > interval), so the
    slow phase straddles the interval instead. Bound <= 8 separates both."""
    _patch_hermetic(monkeypatch)
    monkeypatch.setattr(
        "app.ai.ai_engine.AIEngine.on_frame_captured", lambda self, frame: None
    )
    slow_calls = 3
    slow_work_s = 0.3
    stamps = []  # (call index, perf_counter at grab start)

    def staged_capture(self, *args, **kwargs):
        idx = len(stamps)
        stamps.append((idx, time.perf_counter()))
        if idx < slow_calls:
            time.sleep(slow_work_s)
        return _instant_frame()

    monkeypatch.setattr(ScreenCapture, "capture_once", staged_capture)
    _quiet_console_handlers()
    app = Bootstrap(log_level="ERROR")
    app.start()
    try:
        # Slow phase ~0.9 s, then the 0.5 s fast window, plus margin.
        time.sleep(slow_calls * slow_work_s + 0.4 + 0.6)
    finally:
        app.stop()
    fast = [t for idx, t in stamps if idx >= slow_calls]
    # Guard against a vacuous pass: the fast phase must actually have run.
    assert len(fast) >= 2, f"fast phase never ran: {stamps}"
    t_first_fast = fast[0]
    window = [t for t in fast if t_first_fast <= t <= t_first_fast + 0.5]
    assert len(window) <= 8, (
        f"capture loop replayed missed deadlines as a burst: {len(window)} "
        f"fast-phase iterations in 0.5 s (bound 8; shipped ~5, replay ~12)"
    )


def test_end_to_end_vote_phase_within_500ms(monkeypatch):
    """FR9 (SS-008 vote-phase budget), re-pointed for SEM Phase A (QA-5
    class — the plan's re-point list missed this file): from the first
    new-scene prediction (t0), the vote phase + stabilizer + decision + bus
    handoff to the SEM's ScentTriggered subscription stays under 0.5 s.

    SEM Phase A inserts an intentional entry confirmation (2.5 s + tick
    cadence) between ScentTriggered and the first wire activate, so FR9's
    pre-SEM endpoint (activate on the wire) is structurally superseded —
    PM to rule on the PERFORMANCE.md/SS-008 doc contract. The wire activate
    is still asserted, bounded by that confirmation window instead.

    The stub AI stays silent until the flag flips; t0 is recorded on the
    FIRST publish only — the PERFORMANCE.md 'first to third detection'
    model. Boot is hermetic (shipped defaults + simulation), device is the
    recording SimulatedTransport class patch."""
    _patch_hermetic(monkeypatch)
    activates = []  # (msg, t1)
    t1_box = []  # first ScentTriggered publish (the FR9 chain endpoint)

    class RecordingSim(SimulatedTransport):
        def write_line(self, line):
            msg = parse_message(line)
            if msg is not None and msg.get("type") == "activate":
                activates.append((msg, time.perf_counter()))
            super().write_line(line)

    monkeypatch.setattr("app.device.serial_controller.SimulatedTransport", RecordingSim)
    flag = threading.Event()
    t0_box = []

    def stub_ai(self, frame):
        if flag.is_set():
            if not t0_box:
                t0_box.append(time.perf_counter())
            self.event_bus.publish(
                "SceneDetectedEvent",
                {"scene": "Forest", "confidence": 0.9, "scores": {"Forest": 0.9}},
            )

    monkeypatch.setattr("app.ai.ai_engine.AIEngine.on_frame_captured", stub_ai)

    def instant_capture(self, *a, **k):
        return _instant_frame()

    monkeypatch.setattr(ScreenCapture, "capture_once", instant_capture)
    _quiet_console_handlers()
    app = Bootstrap(log_level="ERROR")
    app.start()
    app.event_bus.subscribe(
        "ScentTriggered",
        lambda data: t1_box.append(time.perf_counter()),
    )
    _quiet_console_handlers()
    try:
        flag.set()
        # FR9 chain: t0 -> ScentTriggered (decision output) under 0.5 s.
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not t1_box:
            time.sleep(0.01)
        assert t1_box, "no ScentTriggered within 2 s"
        dt = t1_box[0] - t0_box[0]
        assert dt < 0.5, f"SS-008 vote-phase budget blown: {dt:.3f} s"
        # The first wire activate still arrives — after the SEM entry
        # confirmation (2.5 s) + tick cadence (~1 s) + margin.
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline and not activates:
            time.sleep(0.01)
        assert activates, "no activate on the wire within the SEM window"
        msg, _t1 = activates[0]
        assert msg["payload"]["cartridge"] == "pine", msg  # shipped mapping
        assert len(activates) == 1, activates
    finally:
        app.stop()


def test_shipped_config_fits_500ms_vote_budget_arithmetically():
    """FR10: zero wall clock — the shipped config's vote-phase cost
    (buffer_size + 1) / capture_fps must stay within the 0.5 s SS-008
    budget. Lowering fps or quorum below the budget reddens this test
    instead of silently breaking SS-008. Supplements (does not replace)
    the arithmetic TestLatencyBudget in the stabilizer tests.

    Pinning DEFAULT_CONFIG (not the runtime merge) is deliberate: the
    shipped config-sync test
    (tests/unit/config/test_loader.py::test_shipped_config_matches_defaults)
    enforces config.yaml == DEFAULT_CONFIG, so a config.yaml-only drift
    cannot slip past this test either (QA-08)."""
    vote_phase_s = (DEFAULT_CONFIG["stabilizer"]["buffer_size"] + 1) / DEFAULT_CONFIG[
        "capture_fps"
    ]
    assert vote_phase_s <= 0.5, (
        f"shipped config vote phase {vote_phase_s:.2f} s exceeds the 0.5 s "
        f"SS-008 budget (buffer_size="
        f"{DEFAULT_CONFIG['stabilizer']['buffer_size']}, "
        f"capture_fps={DEFAULT_CONFIG['capture_fps']})"
    )
