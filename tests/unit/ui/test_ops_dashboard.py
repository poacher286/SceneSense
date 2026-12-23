"""Ops dashboard tests. PySide6 is deliberately absent from the CI install
subset, so this module SKIPS there; offscreen keeps it headless."""

import os
from datetime import UTC, datetime

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from app.capture.metrics import CaptureMetrics
from app.events.event_bus import EventBus
from app.ui.ops_dashboard import OpsDashboardWindow, OpsViewModel


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _stable_payload(primary, scores):
    return {
        "primary": primary,
        "entered": [primary] if primary else [],
        "exited": [],
        "scores": scores,
        "timestamp": datetime.now(UTC),
    }


def _scent_payload(scene, scent, intensity=0.4):
    return {
        "scene": scene,
        "scent": scent,
        "intensity": intensity,
        "duration": 2.5,
        "timestamp": datetime.now(UTC),
    }


def test_view_model_tracks_stable_scene_and_scores():
    vm = OpsViewModel()
    vm._on_stable_scene(_stable_payload("cave", {"cave": 0.7, "forest": 0.1}))
    assert vm.stable_scene() == ("cave", {"cave": 0.7, "forest": 0.1})


def test_view_model_empty_set_clears_primary():
    vm = OpsViewModel()
    vm._on_stable_scene(_stable_payload("cave", {"cave": 0.7}))
    vm._on_stable_scene(_stable_payload(None, {}))
    assert vm.stable_scene()[0] is None


def test_view_model_scent_ring_keeps_latest_first_and_bounded():
    vm = OpsViewModel(scent_history=3)
    for i in range(5):
        vm._on_scent(_scent_payload(f"scene{i}", f"scent{i}"))
    history = vm.scent_history()
    assert [h[1] for h in history] == ["scent4", "scent3", "scent2"]


def test_bus_to_view_model_wiring():
    bus = EventBus()
    vm = OpsViewModel()
    vm.attach(bus)
    bus.publish("StableSceneDetectedEvent", _stable_payload("beach", {"beach": 0.9}))
    bus.publish("ScentTriggered", _scent_payload("beach", "sea_breeze", 0.55))
    assert vm.stable_scene()[0] == "beach"
    assert vm.scent_history()[0][1:3] == ("sea_breeze", "beach")


def test_window_renders_all_panels(qapp):
    bus = EventBus()
    metrics = CaptureMetrics()
    metrics.record_capture(12.0)
    metrics.record_loop()
    metrics.record_loop()
    vm = OpsViewModel()
    vm.attach(bus)
    bus.publish("StableSceneDetectedEvent", _stable_payload("cave", {"cave": 0.66}))
    bus.publish("ScentTriggered", _scent_payload("cave", "damp_earth", 0.5))
    window = OpsDashboardWindow(vm, metrics, bus)
    window.refresh()
    assert "cave" in window.scene_label.text()
    assert "damp_earth" in window.scent_label.text()
    assert "fps=" in window.capture_label.text()
    assert "StableSceneDetectedEvent" in window.bus_label.text()


def test_window_renders_placeholders_when_idle(qapp):
    window = OpsDashboardWindow(OpsViewModel(), CaptureMetrics(), EventBus())
    assert "(none)" in window.scene_label.text()
    assert "no scent" in window.scent_label.text()
