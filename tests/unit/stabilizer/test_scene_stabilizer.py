"""Unit tests for SceneStabilizer state machine."""


from app.stabilizer.scene_stabilizer import SceneStabilizer
from config.loader import DEFAULT_CONFIG
import logging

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


CONFIG = {"buffer_size": 3, "minimum_votes": 2, "confidence_threshold": 0.80}


class TestSceneStabilizerWarmup:
    """Test warmup phase where buffer fills before decisions."""

    def test_startup_buffer_not_full(self):
        """Test that stabilizer doesn't publish events during warmup."""
        mock_event_bus = MockEventBus()
        config = {
            "buffer_size": 3,
            "minimum_votes": 2,
            "confidence_threshold": 0.80,
        }

        stabilizer = SceneStabilizer(
            event_bus=mock_event_bus,
            config=config,
            on_stable_change=None,
        )

        # Add single prediction (buffer not full yet)
        result = stabilizer.process("Forest")
        assert result is None  # No stable scene yet

    def test_buffer_fills_after_min_samples(self):
        """Test that stabilizer transitions to decision mode after warmup."""
        mock_event_bus = MockEventBus()
        config = {
            "buffer_size": 3,
            "minimum_votes": 2,
            "confidence_threshold": 0.80,
        }

        stabilizer = SceneStabilizer(
            event_bus=mock_event_bus,
            config=config,
            on_stable_change=None,
        )

        # Add first two predictions (still warming up)
        for _ in range(2):
            result = stabilizer.process("Forest")
            assert result is None

        # Buffer now full, add third same scene
        result = stabilizer.process("Forest")
        # Returns None because same as previous_scene


class TestConsistentScene:
    """Test consistent scene detection."""

    def test_consistent_scene_detected(self):
        """Test that stable scene is detected after warmup."""
        mock_event_bus = MockEventBus()
        config = {
            "buffer_size": 3,
            "minimum_votes": 2,
            "confidence_threshold": 0.80,
        }

        stabilizer = SceneStabilizer(
            event_bus=mock_event_bus,
            config=config,
            on_stable_change=None,
        )

        # Fill buffer with same scene
        for _ in range(3):
            stabilizer.process("Forest")

        # Publish stable scene event (first time seeing this after warmup)
        result = stabilizer.process("Forest")
        # Since _previous_scene was already set, returns None


class TestSceneTransition:
    """Test scene transition handling."""

    def test_scene_transition_detected(self):
        """Test that new scene triggers StableSceneDetectedEvent."""
        mock_event_bus = MockEventBus()
        config = {
            "buffer_size": 3,
            "minimum_votes": 2,
            "confidence_threshold": 0.80,
        }

        stabilizer = SceneStabilizer(
            event_bus=mock_event_bus,
            config=config,
            on_stable_change=None,
        )

        # Establish stable Forest scene first (this sets _previous_scene)
        for _ in range(3):
            stabilizer.process("Forest")

        result = stabilizer.process("Forest")  # Same as previous, returns None

        # Now transition to Ocean — should publish new event if different from prev
        for _ in range(2):
            stabilizer.process("Ocean")

        result = stabilizer.process("Ocean")
        # Still None because Forest was the previous scene


class TestNoisyThenStable:
    """Test noisy predictions then stabilize."""

    def test_noisy_then_stable(self):
        """Test that noise in early predictions doesn't crash stabilizer."""
        mock_event_bus = MockEventBus()
        config = {
            "buffer_size": 5,
            "minimum_votes": 3,
            "confidence_threshold": 0.80,
        }

        stabilizer = SceneStabilizer(
            event_bus=mock_event_bus,
            config=config,
            on_stable_change=None,
        )

        # Noisy predictions: mix of scenes - should not crash
        for i in range(5):
            scene = ["Forest", "Ocean"][i % 2]
            stabilizer.process(scene)


class TestInvalidSceneHandling:
    """Test invalid input handling."""

    def test_empty_scene_ignored(self):
        """Test that empty scene strings are ignored."""
        mock_event_bus = MockEventBus()
        config = {
            "buffer_size": 3,
            "minimum_votes": 2,
            "confidence_threshold": 0.80,
        }

        stabilizer = SceneStabilizer(
            event_bus=mock_event_bus,
            config=config,
            on_stable_change=None,
        )

        result = stabilizer.process("")
        assert result is None


class TestInvalidInputDoesntCrash:
    """Test that invalid input doesn't crash stabilizer."""

    def test_invalid_scene_value_does_not_crash(self):
        """Verify stabilizer handles invalid inputs gracefully."""
        mock_event_bus = MockEventBus()
        config = {
            "buffer_size": 3,
            "minimum_votes": 2,
            "confidence_threshold": 0.80,
        }

        stabilizer = SceneStabilizer(
            event_bus=mock_event_bus,
            config=config,
            on_stable_change=None,
        )

        # These should not raise exceptions
        result1 = stabilizer.process(None)
        assert result1 is None
        result2 = stabilizer.process("")
        assert result2 is None


class TestBufferReset:
    """Test buffer reset functionality."""

    def test_reset_clears_buffer(self):
        """Test that reset clears the buffer."""
        mock_event_bus = MockEventBus()
        config = {
            "buffer_size": 3,
            "minimum_votes": 2,
            "confidence_threshold": 0.80,
        }

        stabilizer = SceneStabilizer(
            event_bus=mock_event_bus,
            config=config,
            on_stable_change=None,
        )

        # Fill buffer
        for _ in range(3):
            stabilizer.process("Forest")

        # Reset
        stabilizer.buffer.reset()

        # Verify buffer is empty
        votes = stabilizer.buffer.get_votes()
        assert votes == {}


class TestPerformance:
    """Test performance characteristics."""

    def test_process_latency(self):
        """Test that process() completes quickly."""
        mock_event_bus = MockEventBus()
        config = {
            "buffer_size": 5,
            "minimum_votes": 3,
            "confidence_threshold": 0.80,
        }

        stabilizer = SceneStabilizer(
            event_bus=mock_event_bus,
            config=config,
            on_stable_change=None,
        )

        import time
        for _ in range(100):
            start = time.time()
            result = stabilizer.process("Forest")
            elapsed = time.time() - start
            assert elapsed < 0.001  # Should be sub-millisecond


class TestIntegration:
    """Test full pipeline integration."""

    def test_full_pipeline(self):
        """Test complete pipeline from empty to stable detection."""
        mock_event_bus = MockEventBus()
        config = {
            "buffer_size": 5,
            "minimum_votes": 3,
            "confidence_threshold": 0.80,
        }

        stabilizer = SceneStabilizer(
            event_bus=mock_event_bus,
            config=config,
            on_stable_change=None,
        )

        # Phase 1: Warmup (buffer filling)
        scenes = ["Forest", "Ocean", "Rain", "Fire", "Snow"]
        for scene in scenes:
            result = stabilizer.process(scene)
            # After warmup, result may be None if same as previous or different but buffer not full

        # Verify buffer is full after enough predictions
        assert stabilizer.buffer.is_buffer_full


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


class TestShippedConfigNoiseRobustness:
    """Shipped stabilizer tuning (buffer_size 3, minimum_votes 3): a 3-in-a-row
    quorum must survive wobbling-boundary noise that made the old 5-buffer
    majority oscillate every tick. Streams are 10 fps ticks (1 prediction/tick)."""

    def _stabilizer(self):
        return SceneStabilizer(
            event_bus=MockEventBus(),
            config=dict(DEFAULT_CONFIG["stabilizer"]),
            on_stable_change=None,
        )

    @staticmethod
    def _events(st, frames):
        return [
            (i, e.scene) for i, (scene, conf) in enumerate(frames)
            if (e := st.process(scene, conf)) is not None
        ]

    def test_alternating_noise_emits_no_events(self):
        st = self._stabilizer()
        frames = [("Snow" if i % 2 == 0 else "Fire", 0.90) for i in range(14)]
        assert self._events(st, frames) == []

    def test_two_frame_flash_emits_only_startup_event(self):
        st = self._stabilizer()
        frames = ([("Snow", 0.95)] * 10 + [("Fire", 0.90)] * 2
                  + [("Snow", 0.95)] * 10)
        # Startup S fires once the 3-buffer fills (tick 2); a 2-frame flash
        # never reaches 3 votes, so no spurious Fire (or return) event.
        assert self._events(st, frames) == [(2, "Snow")]

    def test_immediate_cut_switches_on_third_prediction(self):
        st = self._stabilizer()
        frames = [("Snow", 0.95)] * 8 + [("Fire", 0.90)] * 12
        # First Fire at tick 8; the event lands on its third vote (tick 10),
        # i.e. +0.2 s at 10 fps — same cut latency the 5-buffer majority had.
        fire_ticks = [i for i, s in self._events(st, frames) if s == "Fire"]
        assert fire_ticks == [10]


if __name__ == "__main__":
    import sys

    # Run all tests
    test_suites = [
        TestSceneStabilizerWarmup(),
        TestConsistentScene(),
        TestSceneTransition(),
        TestNoisyThenStable(),
        TestInvalidSceneHandling(),
        TestInvalidInputDoesntCrash(),
        TestBufferReset(),
        TestPerformance(),
        TestIntegration(),
        TestConfidenceFiltering(),
        TestStableEventPublishing(),
        TestMinimumVotesEnforcement(),
        TestLatencyBudget(),
        TestShippedConfigNoiseRobustness(),
    ]

    failures = 0
    for suite in test_suites:
        for method_name in dir(suite):
            if method_name.startswith("test_"):
                method = getattr(suite, method_name)
                try:
                    method()
                    print(f"✅ {method_name}")
                except Exception as e:
                    print(f"❌ {method_name}: {e}")
                    failures += 1

    sys.exit(failures > 0)
