"""SS-012 mixture-decision wiring: real SceneStabilizer -> real EventBus ->
real DecisionEngine, injected clock. Score streams feed stabilizer.process()
directly (the shape AIEngine publishes), so no torch is imported. Pins the
cross-task wiring end-to-end: a dominance-drift event carries through to
SceneChanged and a presence-modulated scent, modulation lands on published
intensities, and a deferred re-fire rides the direct scent channel with no
SceneChanged accompanying it.
"""

import logging

import pytest

from app.decision.decision_engine import DecisionEngine
from app.events.event_bus import EventBus
from app.stabilizer.scene_stabilizer import SceneStabilizer
from config.loader import ConfigLoader

CFG = ConfigLoader().load()
LABELS = sorted(CFG["decision"]["scene_mappings"])  # 7 labels (D-012)


class _StubLogger:
    # House no-op stub (test_sink_labels_pipeline.py pattern); EventBus.publish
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


class _Clock:
    """Injected monotonic clock; advanced between feeds."""

    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds: float):
        self.now += seconds


def _vec(**over):
    """Score vector: 0.02 base for every label, overrides applied."""
    v = {label: 0.02 for label in LABELS}
    v.update(over)
    return v


class _Pipeline:
    """The shipped wiring, minus threads and AI: stabilizer -> bus -> engine
    (bootstrap shape), feeds go straight to stabilizer.process()."""

    def __init__(self):
        self.bus = EventBus(_StubLogger())
        self.clock = _Clock()
        self.stable = []
        self.changes = []
        self.scents = []
        self.bus.subscribe("StableSceneDetectedEvent", self.stable.append)
        self.bus.subscribe("SceneChangedEvent", self.changes.append)
        self.bus.subscribe("ScentTriggered", self.scents.append)
        self.stabilizer = SceneStabilizer(self.bus, config=CFG["stabilizer"])
        self.engine = DecisionEngine(
            self.bus, config=CFG["decision"], now_fn=self.clock
        )
        self.bus.subscribe("StableSceneDetectedEvent", self.engine.on_stable_scene)

    def feed(self, n: int, **over) -> None:
        """Feed n identical score frames."""
        for _ in range(n):
            self.stabilizer.process(_vec(**over))


def test_drift_event_flows_scene_change_and_scent_through_bus():
    # Forest stabilizes; Rain enters below it; Rain then climbs past the δ
    # band (0.10) -> dominance-drift event -> SceneChanged Forest->Rain ->
    # Petrichor re-fires (cooldown long past), presence-modulated.
    p = _Pipeline()
    p.feed(3, Forest=0.60)  # t=1000: Forest enters; Pine fires
    p.feed(3, Forest=0.60, Rain=0.40)  # Rain enters below Forest; Petrichor fires
    p.clock.advance(16)  # past the 15 s cooldown
    p.feed(3, Forest=0.55, Rain=0.70)  # Rain crosses the band -> drift
    drifts = [e for e in p.stable if e["dominance_shift"]]
    assert len(drifts) == 1
    assert drifts[0]["primary"] == "Rain"
    assert drifts[0]["entered"] == [] and drifts[0]["exited"] == []
    assert [c["current_scene"] for c in p.changes] == ["Forest", "Rain"]
    assert [s["scene"] for s in p.scents] == ["Forest", "Rain", "Rain"]
    # Rain 0.70: scale (0.70 - 0.35) / 0.40 = 0.875 -> Petrichor 0.45 * 0.95
    assert p.scents[2]["scent"] == "Petrichor"
    assert p.scents[2]["presence"] == pytest.approx(0.875)
    assert p.scents[2]["intensity"] == pytest.approx(0.4275)


def test_presence_modulation_end_to_end():
    # Weak vs strong Rain presence: published intensities differ in the right
    # direction; both carry presence within 0..1.
    def fire_with(rain_score: float):
        p = _Pipeline()
        p.feed(3, Rain=rain_score)
        assert len(p.scents) == 1
        return p.scents[0]

    weak = fire_with(0.40)  # scale 0.125 -> Petrichor 0.45 * 0.65 = 0.2925
    strong = fire_with(0.80)  # scale clamped 1.0 -> Petrichor 0.45
    assert weak["scent"] == strong["scent"] == "Petrichor"
    assert weak["presence"] == pytest.approx(0.125)
    assert strong["presence"] == pytest.approx(1.0)
    assert weak["intensity"] < strong["intensity"]
    assert 0.0 <= weak["intensity"] <= 1.0
    assert 0.0 <= strong["intensity"] <= 1.0


def test_deferral_refires_through_real_bus():
    # Rain fires, dips out, re-enters within cooldown -> suppressed -> pends.
    # A later set-change event after the cooldown lifts re-fires Petrichor
    # through the direct channel: no SceneChanged accompanies it.
    p = _Pipeline()
    p.feed(3, Rain=0.60)  # t=1000: Rain enters; Petrichor fires (anchor)
    p.clock.advance(2)
    p.feed(3, Rain=0.10)  # t=1002: Rain dips below exit -> set clears
    p.clock.advance(1)
    p.feed(3, Rain=0.60)  # t=1003: re-entry; Petrichor cooling (3 < 15) -> pends
    p.clock.advance(2)
    p.feed(3, Rain=0.60, Ocean=0.50)  # t=1005: Ocean enters; SeaBreeze fires
    p.clock.advance(11)  # t=1016: past the 15 s cooldown
    p.feed(3, Rain=0.60, Ocean=0.10)  # Ocean exits -> set-change ticks re-eval
    assert [s["scene"] for s in p.scents] == ["Rain", "Ocean", "Rain"]
    assert p.scents[2]["scent"] == "Petrichor"
    # Rain 0.60 at re-fire: scale 0.625 -> Petrichor 0.45 * 0.85 = 0.3825
    assert p.scents[2]["presence"] == pytest.approx(0.625)
    assert p.scents[2]["intensity"] == pytest.approx(0.3825)
    assert len(p.changes) == 2  # the re-fire rode NO SceneChanged
    assert p.engine._pending == []  # entry consumed
