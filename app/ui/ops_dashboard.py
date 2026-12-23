"""Live ops dashboard (observation-only MVP). Thin widget by the house rule:
all state comes from existing bus events and metrics objects; this module only
collects and lays out. Bus callbacks run on worker threads and only touch the
lock-guarded view model; the widgets refresh from a 1 Hz QTimer on the Qt
thread, so no cross-thread widget access ever happens.

Launch: python -m app.main --dashboard (in-process: the bus and CaptureMetrics
live in the pipeline process, so a standalone window would have nothing to show).
"""

import threading
from collections import deque
from datetime import datetime

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget


class OpsViewModel:
    """Lock-guarded snapshot of bus state, readable from any thread.

    Known gap (disclosed, not fixed here): suppression/pending state lives only
    in DecisionEngine debug logs — no bus event carries it, so the dashboard
    cannot show why a scent did NOT fire.
    """

    def __init__(self, scent_history: int = 10):
        self._lock = threading.RLock()
        self._primary: str | None = None
        self._scores: dict = {}
        self._scents: deque = deque(maxlen=scent_history)

    def attach(self, bus) -> None:
        bus.subscribe("StableSceneDetectedEvent", self._on_stable_scene)
        bus.subscribe("ScentTriggered", self._on_scent)

    def _on_stable_scene(self, data: dict) -> None:
        with self._lock:
            self._primary = data.get("primary")
            self._scores = dict(data.get("scores") or {})

    def _on_scent(self, data: dict) -> None:
        ts = data.get("timestamp")
        when = (
            ts.astimezone().strftime("%H:%M:%S") if isinstance(ts, datetime) else "??"
        )
        with self._lock:
            self._scents.appendleft(
                (
                    when,
                    data.get("scent", "?"),
                    data.get("scene", "?"),
                    data.get("intensity", 0.0),
                )
            )

    def stable_scene(self) -> tuple[str | None, dict]:
        with self._lock:
            return self._primary, dict(self._scores)

    def scent_history(self) -> list:
        with self._lock:
            return list(self._scents)


class OpsDashboardWindow(QWidget):
    def __init__(self, view: OpsViewModel, capture_metrics, event_bus, parent=None):
        super().__init__(parent)
        self.view = view
        self.capture_metrics = capture_metrics
        self.event_bus = event_bus
        self.setWindowTitle("SceneSense Ops")
        layout = QVBoxLayout(self)
        self.scene_label = QLabel("(waiting for stable scene)", self)
        self.scent_label = QLabel("(no scent fires yet)", self)
        self.capture_label = QLabel("", self)
        self.bus_label = QLabel("", self)
        for widget in (
            self.scene_label,
            self.scent_label,
            self.capture_label,
            self.bus_label,
        ):
            layout.addWidget(widget)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(1000)
        self.refresh()

    def refresh(self) -> None:
        primary, scores = self.view.stable_scene()
        lines = [f"Stable scene: {primary or '(none)'}"]
        for label, score in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:8]:
            lines.append(f"  {label}: {score:.2f}")
        self.scene_label.setText("\n".join(lines))

        scents = self.view.scent_history()
        self.scent_label.setText(
            "Recent scents:\n"
            + "\n".join(
                f"  {when}  {scent} for {scene} (intensity={intensity:.2f})"
                for when, scent, scene, intensity in scents
            )
            if scents
            else "(no scent fires yet)"
        )

        s = self.capture_metrics.summary()
        # shortcut: window resets every 5 s in bootstrap, so fps/latencies
        # describe the partial window in progress; upgrade to own window if
        # operators need run averages.
        self.capture_label.setText(
            f"Capture: fps={s['fps']:.1f}  capture p50/max={s['capture_ms_p50']:.1f}/"
            f"{s['capture_ms_max']:.1f}ms  resize p50={s['resize_ms_p50']:.1f}ms  "
            f"inference p50={s['inference_ms_p50']:.1f}ms  drops={s['drops']}"
        )

        m = self.event_bus.get_metrics()
        bus_lines = [f"Bus events: {m['total_events_published']} total"]
        for name in sorted(m["all_events"]):
            info = m["all_events"][name]
            bus_lines.append(
                f"  {name}: {info['publish_count']} "
                f"(avg {info['average_publish_time_ms']:.3f}ms)"
            )
        self.bus_label.setText("\n".join(bus_lines))


def run_dashboard(bootstrap) -> None:
    """Open the ops window inside the running pipeline process and block until
    it closes, then stop the pipeline. Called from app.main on --dashboard."""
    app = QApplication.instance() or QApplication([])
    view = OpsViewModel()
    view.attach(bootstrap.event_bus)
    window = OpsDashboardWindow(view, bootstrap._metrics, bootstrap.event_bus)
    window.show()
    app.exec()
    bootstrap.stop()
