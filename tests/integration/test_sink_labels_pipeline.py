"""#79 (D-010) warm-rejection pipeline: fake-bundle AIEngine -> real
SceneStabilizer -> real DecisionEngine on a real EventBus, injected clock.

Synthetic fixtures only — CI never imports torch and cannot read the
calibration library. Pins the FR4 contract (sink labels never reach the
stabilizer or decision layers) and the Goal-4 firing semantics guard
(SS-011): diluted scores must not change firing behavior, and a sink-
cleared scene re-fires instead of being duplicate-suppressed (QA edge 6).
"""

import logging
from types import SimpleNamespace

import numpy as np

from app.ai.ai_engine import AIEngine
from app.capture.frame import Frame
from app.decision.decision_engine import DecisionEngine
from app.events.event_bus import EventBus
from app.stabilizer.scene_stabilizer import SceneStabilizer
from config.loader import ConfigLoader

LABELS = sorted(ConfigLoader().load()["decision"]["scene_mappings"])  # 7 labels (D-012)
SINKS = ["a flat illustration or user interface"]
_IDX = {label: i for i, label in enumerate(LABELS)}


class _StubLogger:
    # House no-op stub (test_decision_integration.py pattern); EventBus.publish
    # reads logger.level unconditionally.
    level = logging.INFO

    def debug(self, message, *args, **extra):
        pass

    def info(self, message, *args, **extra):
        pass

    def warning(self, message, *args, **extra):
        pass

    def error(self, message, *args, **extra):
        pass


class _ScriptedModel:
    """HF-shaped: one pre-scripted logits row per call. Raises when the
    script is exhausted — predict_scene's catch-all would otherwise swallow
    it into a silent None; the call-count assertion below keeps an over-run
    visible instead."""

    def __init__(self, rows):
        self.rows = list(rows)
        self.calls = 0

    def __call__(self, **kwargs):
        self.calls += 1
        if not self.rows:
            raise AssertionError("model called more times than scripted")
        return SimpleNamespace(
            logits_per_image=np.asarray([self.rows.pop(0)], dtype=float)
        )


class _Pipeline:
    """The shipped wiring, minus threads: AI publishes SceneDetectedEvent;
    the stabilizer consumes it (bootstrap._handle_scene_detected shape);
    StableSceneDetectedEvent drives the real DecisionEngine on an injected
    monotonic clock."""

    def __init__(self, monkeypatch, rows, sink_labels):
        self.bus = EventBus(_StubLogger())
        self.clock = [0.0]
        self.detected = []
        self.stable = []
        self.changes = []
        self.scents = []
        cfg = ConfigLoader().load()
        self.bus.subscribe("SceneDetectedEvent", self.detected.append)
        self.bus.subscribe("StableSceneDetectedEvent", self.stable.append)
        self.bus.subscribe("SceneChangedEvent", self.changes.append)
        self.bus.subscribe("ScentTriggered", self.scents.append)
        stabilizer = SceneStabilizer(self.bus, config=cfg["stabilizer"])
        self.bus.subscribe(
            "SceneDetectedEvent",
            lambda data: stabilizer.process(data.get("scores")),
        )
        self.decision = DecisionEngine(
            self.bus, config=cfg["decision"], now_fn=lambda: self.clock[0]
        )
        self.bus.subscribe("StableSceneDetectedEvent", self.decision.on_stable_scene)
        self.ai = AIEngine(
            self.bus,
            config={
                "ai_model": "clip",
                "scene_labels": LABELS,
                "sink_labels": sink_labels,
            },
        )
        self.model = _ScriptedModel(rows)
        # Processor stub: the house _FakeProcessor shape — records nothing,
        # returns {} so the engine's device-move loop is a no-op.
        monkeypatch.setattr(
            self.ai, "_load_clip_model", lambda: (self.model, lambda **k: {}, "cpu")
        )

    def feed(self) -> None:
        """One frame; the scripted model supplies the logits row."""
        img = np.zeros((4, 4, 4), dtype=np.uint8)
        self.ai.on_frame_captured(
            Frame(image=img, width=4, height=4, timestamp=self.clock[0])
        )


def _row(sink_logit: float | None, **scenes) -> list:
    """One logits row: None -> no sink slot (pre-#79 prompt set); a float
    adds the sink slot at that logit (6.0 = sink dominant: every scene score
    lands far below exit; 0.0 = sink present but quiet)."""
    row = [0.0] * (len(LABELS) + (1 if sink_logit is not None else 0))
    for label, value in scenes.items():
        row[_IDX[label]] = value
    if sink_logit is not None:
        row[-1] = sink_logit
    return row


# Forest 6.0 / Ocean 5.9 clears enter (0.35) on BOTH sides of dilution —
# Ocean is the entered secondary (score-descending), Forest the primary.
_FOREST_OCEAN = {"Forest": 6.0, "Ocean": 5.9}


def _trajectory(monkeypatch, sink: bool):
    """Forest+Ocean enter -> sink-dominant stretch clears the set ->
    (clock +20 s, past the 15 s cooldown) Forest re-enters. `sink` selects
    the prompt set; the SCENE logits are identical either way."""
    slot = 0.0 if sink else None  # None -> pre-#79 prompt set (no sink slot)
    rows = (
        [_row(slot, **_FOREST_OCEAN)] * 3  # sink quiet on enter
        # Dim stretch: Forest/Ocean land below exit (0.20) in BOTH prompt
        # sets. Explicit negatives keep the dim deterministic at any
        # vocabulary size (a uniform quiet row floors at 1/len(prompts)).
        + [_row(slot, Forest=-2.0, Ocean=-2.0)] * 3
        + [_row(slot, Forest=6.0)] * 3  # re-entry
    )
    sink_labels = SINKS if sink else []
    p = _Pipeline(monkeypatch, rows, sink_labels)
    for _ in range(3):
        p.feed()
    for _ in range(3):
        p.feed()
    p.clock[0] += 20.0  # past the per-scent cooldown
    for _ in range(3):
        p.feed()
    assert p.model.calls == 9
    return p


def test_sink_dominant_frames_fire_nothing(monkeypatch):
    # FR4: sink-dominant score vectors never produce a scene change or a
    # scent — while the AI itself keeps publishing (the pipeline is alive,
    # the assertion is not vacuous).
    p = _Pipeline(monkeypatch, [_row(6.0)] * 5, SINKS)
    for _ in range(5):
        p.feed()
    assert len(p.detected) == 5  # SceneDetectedEvent flows; nothing fires
    assert p.stable == []
    assert p.changes == []
    assert p.scents == []


def test_sink_labels_never_reach_stabilizer_or_decision(monkeypatch):
    # FR4: no sink key in any published scores vector along the whole chain.
    p = _Pipeline(monkeypatch, [_row(0.0, **_FOREST_OCEAN)] * 3, SINKS)
    for _ in range(3):
        p.feed()
    assert p.stable, "control: the true-scene frames must produce a stable event"
    for payload in p.detected + p.stable:
        assert SINKS[0] not in payload["scores"]
    assert set(p.decision._mappings) == set(LABELS)  # no sink mapping


def test_true_scene_firing_identical_with_and_without_sinks(monkeypatch):
    # Goal-4 semantics guard (SS-011): the same trajectory through the same
    # real stabilizer + decision engine fires the SAME events with and
    # without sinks — diluted scores must not change firing behavior.
    # Each _trajectory run owns a fresh EventBus; scene logits are identical.
    with_sinks = _trajectory(monkeypatch, sink=True)
    without = _trajectory(monkeypatch, sink=False)

    def fmt(p):
        return (
            [(c["previous_scene"], c["current_scene"]) for c in p.changes],
            [(s["scene"], s["scent"]) for s in p.scents],
        )

    # Control: the trajectory actually fires (a both-empty comparison would
    # pass vacuously).
    changes, scents = fmt(with_sinks)
    assert changes == [(None, "Forest"), (None, "Forest")]
    assert scents == [("Forest", "Pine"), ("Ocean", "SeaBreeze"), ("Forest", "Pine")]
    assert fmt(without) == fmt(with_sinks)


def test_alt_tab_back_refires_after_sink_clear(monkeypatch):
    # QA edge case 6 / spec scenario 3: the sink-dominant stretch clears the
    # active set (empty-set clear, no SceneChanged), so returning to Forest
    # past the cooldown re-fires Pine instead of duplicate-suppressing.
    p = _Pipeline(
        monkeypatch,
        [_row(0.0, Forest=6.0)] * 3 + [_row(6.0)] * 3 + [_row(0.0, Forest=6.0)] * 3,
        SINKS,
    )
    for _ in range(3):
        p.feed()
    for _ in range(3):
        p.feed()  # all window frames < exit -> Forest exits -> set cleared
    assert p.stable[-1]["primary"] is None  # empty-set clear published
    assert [s["scent"] for s in p.scents] == ["Pine"]  # clear fires nothing
    p.clock[0] += 20.0  # past the 15 s per-scent cooldown
    for _ in range(3):
        p.feed()
    assert [c["previous_scene"] for c in p.changes] == [None, None]
    assert [s["scent"] for s in p.scents] == ["Pine", "Pine"]  # re-fired


def test_refire_within_cooldown_after_clear_stays_suppressed(monkeypatch):
    # The clear does not reset the per-scent cooldown anchor (SS-011 Goal 4
    # bound): Forest re-enters inside the cooldown -> SceneChanged fires,
    # Pine does NOT. Proves the re-fire above is the clock, not the clear.
    p = _Pipeline(
        monkeypatch,
        [_row(0.0, Forest=6.0)] * 3 + [_row(6.0)] * 3 + [_row(0.0, Forest=6.0)] * 3,
        SINKS,
    )
    for _ in range(3):
        p.feed()
    for _ in range(3):
        p.feed()
    # Clock NOT advanced: still inside the 15 s cooldown.
    for _ in range(3):
        p.feed()
    assert [c["previous_scene"] for c in p.changes] == [None, None]
    assert [s["scent"] for s in p.scents] == ["Pine"]  # suppressed by cooldown
