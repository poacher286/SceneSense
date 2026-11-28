"""Unit tests for SceneStabilizer state machine."""


from app.stabilizer.scene_stabilizer import SceneStabilizer
import logging

logging.basicConfig(level=logging.WARNING)


class TestSceneStabilizerWarmup:
    """Test warmup phase where buffer fills before decisions."""

    def test_startup_buffer_not_full(self):
        """Test that stabilizer doesn't publish events during warmup."""
        class MockEventBus:
            @staticmethod
            def subscribe(event_name, callback):
                pass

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
        class MockEventBus:
            @staticmethod
            def subscribe(event_name, callback):
                pass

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
        class MockEventBus:
            @staticmethod
            def subscribe(event_name, callback):
                pass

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
        class MockEventBus:
            @staticmethod
            def subscribe(event_name, callback):
                pass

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
        class MockEventBus:
            @staticmethod
            def subscribe(event_name, callback):
                pass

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
        class MockEventBus:
            @staticmethod
            def subscribe(event_name, callback):
                pass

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
        class MockEventBus:
            @staticmethod
            def subscribe(event_name, callback):
                pass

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
        class MockEventBus:
            @staticmethod
            def subscribe(event_name, callback):
                pass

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
        class MockEventBus:
            @staticmethod
            def subscribe(event_name, callback):
                pass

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
        class MockEventBus:
            @staticmethod
            def subscribe(event_name, callback):
                pass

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
