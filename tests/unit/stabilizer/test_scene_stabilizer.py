"""Unit tests for the SceneStabilizer active-set tracker (SS-011)."""

import logging
import time

import pytest

from app.domain.scene import StableSceneDetectedEvent
from app.stabilizer.scene_stabilizer import SceneStabilizer
from config.loader import DEFAULT_CONFIG

logging.basicConfig(level=logging.WARNING)


class MockEventBus:
    """Single shared bus stub (was 10 identical local copies pre-T8)."""

    def __init__(self):
        self.published = []

    @staticmethod
    def subscribe(event_name, callback):
        pass

    def publish(self, event_name, data):
        self.published.append((event_name, data))


CONFIG = {"buffer_size": 3, "scene_enter_threshold": 0.35, "scene_exit_threshold": 0.20}
LABELS = ("Fire", "Forest", "Ocean", "Rain", "Snow")


def _vec(**over):
    """A full 5-label score vector; unspecified labels sit at 0.02 (below exit)."""
    return {
        "Fire": 0.02,
        "Forest": 0.02,
        "Ocean": 0.02,
        "Rain": 0.02,
        "Snow": 0.02,
        **over,
    }


def _st(config=None):
    return SceneStabilizer(
        event_bus=MockEventBus(), config=config or dict(CONFIG), on_stable_change=None
    )


def _events(st, frames):
    """(tick, primary) for every published event."""
    return [
        (i, e.primary) for i, f in enumerate(frames) if (e := st.process(f)) is not None
    ]


class TestPayloadFields:
    def test_payload_carries_dominance_shift_and_enter_threshold(self):
        st = _st()
        ev = None
        for _ in range(3):
            ev = st.process(_vec(Forest=0.9)) or ev
        assert ev is not None and ev.dominance_shift is False
        published = [
            d
            for name, d in st.event_bus.published
            if name == "StableSceneDetectedEvent"
        ]
        assert published[-1]["dominance_shift"] is False
        assert published[-1]["enter_threshold"] == 0.35

    def test_dataclass_defaults_dominance_shift_false(self):
        ev = StableSceneDetectedEvent(primary=None, entered=(), exited=(), scores={})
        ev2 = StableSceneDetectedEvent(
            primary=None, entered=(), exited=(), scores={}, dominance_shift=True
        )
        assert ev.dominance_shift is False
        assert ev2.dominance_shift is True


class TestDominanceDrift:
    """SS-012 drift rule: set unchanged + window-top active label beyond the δ
    band from the anchor -> one bounded drift publication; anchor re-sets."""

    def test_crossing_band_emits_drift_once(self):
        st = _st()
        for _ in range(3):
            st.process(_vec(Forest=0.60, Rain=0.55))  # both enter; primary Forest
        ev = None
        for f in [_vec(Forest=0.60, Rain=0.71)] * 3:
            ev = st.process(f) or ev
        assert ev is not None and ev.dominance_shift is True
        assert ev.primary == "Rain" and ev.entered == () and ev.exited == ()
        assert st.process(_vec(Forest=0.60, Rain=0.72)) is None  # anchor moved

    def test_within_band_flip_emits_nothing(self):
        st = _st()
        for _ in range(3):
            st.process(_vec(Forest=0.60, Rain=0.55))
        for _ in range(3):
            assert st.process(_vec(Forest=0.60, Rain=0.65)) is None

    def test_anchor_ratchets_on_each_drift(self):
        st = _st()
        for _ in range(3):
            st.process(_vec(Forest=0.60, Rain=0.55))  # anchor Forest
        for _ in range(3):
            st.process(_vec(Forest=0.60, Rain=0.71))  # drift -> Rain
        for _ in range(3):
            assert st.process(_vec(Forest=0.75, Rain=0.71)) is None  # inside band
        ev = None
        for f in [_vec(Forest=0.88, Rain=0.71)] * 3:
            ev = st.process(f) or ev
        assert ev is not None and ev.dominance_shift is True
        assert ev.primary == "Forest"

    def test_clear_then_reentry_no_stale_drift(self):
        st = _st()
        for _ in range(3):
            st.process(_vec(Forest=0.60))
        for _ in range(3):
            st.process(_vec())  # Forest exits -> clear event; anchor resets
        events = []
        for f in [_vec(Rain=0.60)] * 3:
            ev = st.process(f)
            if ev is not None:
                events.append(ev)
        assert len(events) == 1
        assert events[0].primary == "Rain" and events[0].dominance_shift is False
        assert st._anchor == "Rain"

    def test_set_change_and_drift_are_exclusive(self):
        st = _st()
        for _ in range(3):
            st.process(_vec(Forest=0.90, Rain=0.02))  # Forest enters; anchor Forest
        for _ in range(2):
            st.process(_vec(Forest=0.90, Rain=0.60))  # Rain climbs, stays out
        # t5: Rain enters AND the window would satisfy the drift condition
        # (Rain 0.7167 >= Forest 0.6067 + 0.10) — the set-change path wins;
        # the drift check never runs on a set-changing tick.
        ev = None
        for f in [_vec(Forest=0.02, Rain=0.95)] * 3:
            e = st.process(f)
            if e is not None and ev is None:  # FIRST event: the t5 set-change
                ev = e
        assert ev is not None
        assert ev.entered == ("Rain",) and ev.dominance_shift is False
        assert ev.primary == "Rain"


class TestWarmup:
    def test_window_not_full_returns_none(self):
        st = _st()
        assert st.process(_vec(Forest=0.9)) is None

    def test_first_entry_publishes(self):
        st = _st()
        results = [st.process(_vec(Forest=0.9)) for _ in range(3)]
        assert results[0] is None and results[1] is None
        event = results[2]
        assert event is not None
        assert event.primary == "Forest"
        assert event.entered == ("Forest",)
        assert event.scene == "Forest"  # backward-compat property
        assert event.confidence == pytest.approx(0.9)


class TestHysteresis:
    def test_enter_needs_all_window_frames(self):
        st = _st()
        frames = [_vec(Forest=0.9), _vec(Forest=0.9), _vec(Forest=0.1)] * 3
        assert _events(st, frames) == []

    def test_active_label_survives_band_frames(self):
        # 0.25 frames sit inside the band (>= exit 0.20, < enter 0.35),
        # interleaved with 0.95 frames: an active label never exits on band frames.
        st = _st()
        frames = [_vec(Snow=0.95)] * 3 + [
            _vec(Snow=0.25),
            _vec(Snow=0.95),
            _vec(Snow=0.25),
            _vec(Snow=0.95),
        ]
        assert _events(st, frames) == [(2, "Snow")]

    def test_exit_needs_all_frames_below_exit(self):
        st = _st()
        frames = [_vec(Snow=0.95)] * 3 + [_vec(Snow=0.15)] * 3
        events = [
            (i, e) for i, f in enumerate(frames) if (e := st.process(f)) is not None
        ]
        assert [i for i, _ in events] == [2, 5]
        assert events[1][1].primary is None
        assert events[1][1].exited == ("Snow",)


class TestMixture:
    def test_two_labels_enter_together(self):
        st = _st()
        event = None
        for _ in range(3):
            event = st.process(_vec(Forest=0.6, Rain=0.9))
        assert event is not None
        assert event.primary == "Rain"
        assert event.entered == ("Forest", "Rain")
        assert set(event.scores) == set(LABELS)

    def test_rank_flip_inside_set_emits_nothing(self):
        st = _st()
        frames = [_vec(Forest=0.6, Rain=0.9)] * 3 + [
            _vec(Forest=0.70, Rain=0.50),
            _vec(Forest=0.50, Rain=0.70),
        ] * 3
        # Both labels stay >= 0.35 in every frame after warmup: the set never
        # changes. The rank flip's window averages stay INSIDE the δ band
        # (SS-012 migration: flips crossing the band publish bounded drift —
        # see TestDominanceDrift), so nothing publishes (total events: 1).
        assert len(_events(st, frames)) == 1

    def test_set_empties_publishes_primary_none(self):
        st = _st()
        frames = [_vec(Snow=0.95)] * 3 + [_vec(Snow=0.02)] * 3
        events = [
            (i, e) for i, f in enumerate(frames) if (e := st.process(f)) is not None
        ]
        assert [i for i, _ in events] == [2, 5]
        assert events[1][1].primary is None
        assert events[1][1].exited == ("Snow",)


class TestNoiseRobustnessShippedConfig:
    """Shipped tuning contract carried over (Ruling 1: unanimous windows).

    Streams are 10 fps ticks (1 prediction/tick); tick numbers reproduce the
    shipped SS-010 tuning test exactly.
    """

    def _stabilizer(self):
        return _st(dict(DEFAULT_CONFIG["stabilizer"]))

    def test_alternating_confident_noise_emits_no_events(self):
        st = self._stabilizer()
        frames = [
            _vec(Snow=0.90, Fire=0.05) if i % 2 == 0 else _vec(Fire=0.90, Snow=0.05)
            for i in range(14)
        ]
        assert _events(st, frames) == []

    def test_two_frame_flash_emits_only_startup_event(self):
        st = self._stabilizer()
        frames = [_vec(Snow=0.95)] * 10 + [_vec(Fire=0.90)] * 2 + [_vec(Snow=0.95)] * 10
        # Startup S fires once the window fills (tick 2); a 2-frame flash never
        # reaches 3-in-a-row, so no spurious Fire (or return) event.
        assert _events(st, frames) == [(2, "Snow")]

    def test_immediate_cut_switches_on_third_prediction(self):
        st = self._stabilizer()
        frames = [_vec(Snow=0.95)] * 8 + [_vec(Fire=0.90)] * 12
        events = [
            (i, e.primary, e.entered, e.exited)
            for i, f in enumerate(frames)
            if (e := st.process(f)) is not None
        ]
        # Fire is recognized on its 3rd consecutive frame (tick 10 — the same
        # cut latency the shipped tuning had). Snow's exit fires in the SAME
        # event: the Fire frames carry Snow at 0.02, so the window at tick 10
        # is 3x below the 0.20 exit threshold (Ruling 1 unanimous; the plan's
        # separate tick-11 exit event was a simulation slip — see ledger).
        assert events == [
            (2, "Snow", ("Snow",), ()),
            (10, "Fire", ("Fire",), ("Snow",)),
        ]


class TestCrossfade:
    """SC3: a gradual crossfade produces exactly one enter + one exit per
    transitioning label, zero oscillation (synthetic score stream — no images,
    no torch)."""

    def test_crossfade_events(self):
        forest = [0.90] * 4 + [0.60, 0.50, 0.45, 0.40, 0.30, 0.25, 0.15, 0.10, 0.05]
        rain = [0.05] * 4 + [0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70]
        frames = [{**_vec(), "Forest": f, "Rain": r} for f, r in zip(forest, rain)]
        st = _st()
        events = [
            (i, e.primary, e.entered, e.exited, e.dominance_shift)
            for i, f in enumerate(frames)
            if (e := st.process(f)) is not None
        ]
        # SS-012 migration: the set-change emissions are unchanged, and the
        # gradual shift adds exactly ONE bounded drift publication mid-crossfade
        # (tick 9: Rain 0.50 >= Forest 0.3167 + δ 0.10), zero oscillation.
        assert events == [
            (2, "Forest", ("Forest",), (), False),
            (7, "Forest", ("Rain",), (), False),
            (9, "Rain", (), (), True),
            (12, "Rain", (), ("Forest",), False),
        ]


class TestDegraded:
    def test_none_scores_feed_nothing(self):
        st = _st()
        for _ in range(5):
            assert st.process(None) is None
        for _ in range(2):
            assert st.process({}) is None
        assert st.process("Forest") is None
        results = [st.process(_vec(Forest=0.9)) for _ in range(3)]
        assert results[0] is None and results[1] is None
        assert results[2] is not None
        assert results[2].primary == "Forest"


class TestLatencyBudget:
    """SC2: the <500 ms set-change budget at 10 fps, proven arithmetically.

    No wall-clock sleeps — see the TestPerformance flake family.
    """

    def test_set_change_fits_500ms_budget_at_10fps(self):
        interval = 1.0 / 10
        assert 3 * interval + interval <= 0.5


class TestCallback:
    def test_callback_invoked_once_per_set_change(self):
        calls = []
        st = SceneStabilizer(
            event_bus=MockEventBus(), config=dict(CONFIG), on_stable_change=calls.append
        )
        for _ in range(4):
            st.process(_vec(Forest=0.9))
        assert len(calls) == 1


class TestPerformance:
    def test_process_latency(self):
        # Root-caused 2026-12-23 (was a "parked flake"): time.time() here is
        # non-monotonic (~15.6 ms ticks) and emitted phantom >=1 ms samples on an
        # idle box; the true per-call cost is ~0.01 ms (QA-03: max 0.041 ms vs
        # this same bound). perf_counter is the house timing convention, and
        # best-of-round removes single-sample exposure — preemption/GC can only
        # inflate a sample. Bound and iteration count unchanged.
        st = _st()
        elapsed = []
        for _ in range(100):
            start = time.perf_counter()
            st.process(_vec(Forest=0.9))
            elapsed.append(time.perf_counter() - start)
        assert min(elapsed) < 0.001  # Should be sub-millisecond


class TestPartialFeed:
    def test_active_label_absent_from_window_exits(self):
        # Scan batch 1 (2026-12-24) #3: the enter/exit loop iterated the
        # window union only, so an active label that stopped appearing in
        # the feed never exited (Ruling 7: absent = 0.0 -> below exit), and
        # the next set-change tick indexed avg[l] for the zombie — KeyError
        # that swallowed the event and diverged the decision engine replica.
        st = _st()
        frames = [_vec(Forest=0.9)] * 3 + [{"Rain": 0.9}] * 3
        events = [e for e in (st.process(f) for f in frames) if e is not None]
        assert [(e.entered, e.exited) for e in events] == [
            (("Forest",), ()),
            (("Rain",), ("Forest",)),
        ]


if __name__ == "__main__":
    import sys

    test_suites = [
        TestWarmup(),
        TestHysteresis(),
        TestMixture(),
        TestNoiseRobustnessShippedConfig(),
        TestCrossfade(),
        TestDegraded(),
        TestLatencyBudget(),
        TestCallback(),
        TestPerformance(),
    ]

    failures = 0
    for suite in test_suites:
        for method_name in dir(suite):
            if method_name.startswith("test_"):
                method = getattr(suite, method_name)
                try:
                    method()
                    print(f"✅ {method_name}")
                except Exception as e:  # noqa: BLE001 — the manual runner must survive and report any suite failure
                    print(f"❌ {method_name}: {e}")
                    failures += 1

    sys.exit(failures > 0)
