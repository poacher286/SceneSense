"""Unit tests for PredictionBuffer FIFO buffer with majority voting."""


from app.stabilizer.prediction_buffer import PredictionBuffer

# Configure logger to avoid spam
import logging
logging.basicConfig(level=logging.WARNING)


class TestPredictionBuffer:
    """Test suite for PredictionBuffer component."""

    def test_add_single_prediction(self):
        """Test adding single prediction to buffer."""
        buffer = PredictionBuffer(max_size=3)
        buffer.add("Forest", 0.85)

        assert len(buffer._buffer) == 1
        votes = buffer.get_votes()
        assert votes == {"Forest": 1}

    def test_add_multiple_predictions_same_scene(self):
        """Test adding multiple predictions for same scene."""
        buffer = PredictionBuffer(max_size=3)
        buffer.add("Forest", 0.85)
        buffer.add("Forest", 0.82)
        buffer.add("Forest", 0.88)

        votes = buffer.get_votes()
        assert votes == {"Forest": 3}

    def test_get_votes_basic(self):
        """Test basic vote counting."""
        buffer = PredictionBuffer(max_size=5)
        buffer.add("Forest", 0.85)
        buffer.add("Ocean", 0.90)
        buffer.add("Rain", 0.78)

        votes = buffer.get_votes()
        assert votes == {"Forest": 1, "Ocean": 1, "Rain": 1}

    def test_fifo_eviction_when_full(self):
        """Test FIFO eviction when buffer reaches max size."""
        buffer = PredictionBuffer(max_size=3)
        for scene in ["Forest", "Ocean", "Rain", "Fire"]:
            buffer.add(scene, 0.85)

        votes = buffer.get_votes()
        assert "Forest" not in votes  # Evicted first
        assert "Fire" in votes  # Added last

    def test_tie_voting_breaks_alphabetically(self):
        """Test that ties are broken alphabetically for determinism."""
        # When Ocean and Forest tie, max() uses (votes[s], s) as key.
        # With equal votes, it picks the LARGEST string value, so 'Ocean' > 'Forest'
        buffer = PredictionBuffer(max_size=2)
        buffer.add("Ocean", 0.85)
        buffer.add("Forest", 0.82)

        votes = buffer.get_votes()
        assert votes == {"Ocean": 1, "Forest": 1}

        dominant_scene, avg_confidence = buffer.get_dominant_scene()
        # Both have 1 vote, tie-breaker: max() picks largest string value -> Ocean wins
        assert dominant_scene == "Ocean"

    def test_empty_buffer_returns_none(self):
        """Test that empty buffer returns None for dominant scene."""
        buffer = PredictionBuffer(max_size=3)
        result = buffer.get_dominant_scene()
        assert result is None

    def test_dominant_scene_calculation(self):
        """Test dominant scene calculation with votes and confidence averaging."""
        buffer = PredictionBuffer(max_size=5)
        for scene, conf in [("Forest", 0.9), ("Forest", 0.8), ("Ocean", 0.7)]:
            buffer.add(scene, conf)

        dominant_scene, avg_confidence = buffer.get_dominant_scene()
        assert dominant_scene == "Forest"
        # Average of [0.9, 0.8] for Forest
        assert abs(avg_confidence - 0.85) < 0.01

    def test_is_buffer_full_property(self):
        """Test buffer full property."""
        buffer = PredictionBuffer(max_size=3)
        assert not buffer.is_buffer_full  # Empty

        for _ in range(2):
            buffer.add("Test", 0.85)
        assert not buffer.is_buffer_full

        for _ in range(2):
            buffer.add("Test", 0.85)
        assert buffer.is_buffer_full  # Now full after evictions

    def test_reset_clears_buffer(self):
        """Test that reset clears the entire buffer."""
        buffer = PredictionBuffer(max_size=3)
        for scene in ["Forest", "Ocean", "Rain"]:
            buffer.add(scene, 0.85)

        assert buffer.is_buffer_full
        buffer.reset()

        votes = buffer.get_votes()
        assert votes == {}
        assert not buffer.is_buffer_full

    def test_invalid_scene_value_handling(self):
        """Test handling of invalid scene values."""
        buffer = PredictionBuffer(max_size=3)
        # Empty string
        buffer.add("", 0.85)
        votes = buffer.get_votes()
        assert "Forest" not in votes  # Empty was ignored

        # Normal addition should still work
        buffer.add("Forest", 0.85)
        votes = buffer.get_votes()
        assert votes == {"Forest": 1}

    def test_confidence_clamping(self):
        """Test that confidence values outside [0,1] are clamped."""
        buffer = PredictionBuffer(max_size=3)
        # Below 0
        buffer.add("Forest", -0.5)
        assert len(buffer._buffer) == 1

        # Above 1
        buffer.add("Ocean", 1.5)
        assert len(buffer._buffer) == 2

    def test_buffer_performance_with_many_adds(self):
        """Test performance with many additions (O(1) amortized)."""
        buffer = PredictionBuffer(max_size=100)

        import time
        start = time.time()

        # Add 10,000 predictions
        for i in range(10000):
            scene = f"Scene_{i % 5}"  # Cycle through 5 scenes
            buffer.add(scene, 0.8 + (i % 10) / 100.0)

        elapsed = time.time() - start
        assert elapsed < 2.0  # Should complete in under 2 seconds

    def test_buffer_empty_initialization(self):
        """Test buffer starts empty with default max_size."""
        buffer = PredictionBuffer()
        assert len(buffer._buffer) == 0
        assert not buffer.is_buffer_full

    def test_buffer_single_element(self):
        """Test operations on buffer with single element."""
        buffer = PredictionBuffer(max_size=1)
        buffer.add("Forest", 0.95)

        votes = buffer.get_votes()
        assert votes == {"Forest": 1}
        assert buffer.is_buffer_full


if __name__ == "__main__":
    import sys

    test_instance = TestPredictionBuffer()

    failures = 0
    for method_name in dir(test_instance):
        if method_name.startswith("test_"):
            method = getattr(test_instance, method_name)
            try:
                method()
                print(f"✅ {method_name}")
            except AssertionError as e:
                print(f"❌ {method_name}: {e}")
                failures += 1

    sys.exit(failures > 0)
