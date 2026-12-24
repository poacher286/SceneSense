"""Standalone settings window (issue #28). Thin widget by the house rule: every
behavior lives in config.loader / app.capture.monitor; this module only lays
out and wires."""

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)
from serial.tools import list_ports

from app.capture.monitor import MonitorManager
from config.loader import ConfigError, ConfigLoader


class SettingsWindow(QWidget):
    def __init__(
        self, loader=None, port_provider=None, monitor_provider=None, parent=None
    ):
        super().__init__(parent)
        self.loader = loader if loader is not None else ConfigLoader()
        self.port_provider = (
            port_provider if port_provider is not None else self._default_ports
        )
        self.monitor_provider = (
            monitor_provider if monitor_provider is not None else self._default_monitors
        )

        self.setWindowTitle("SceneSense Settings")
        config_error = None
        try:
            config = self.loader.load()
        except ConfigError as e:
            config = {}
            config_error = str(e)

        # Serial port: editable so a port that is absent right now can be typed.
        # A provider that raises (headless/RDP: pyserial does) degrades to an
        # empty combo with a status note — the window never raises.
        provider_notes = []
        self.port_combo = QComboBox(self)
        self.port_combo.setEditable(True)
        try:
            ports = self.port_provider()
        except Exception as exc:  # noqa: BLE001 — window never raises; see above
            ports = []
            provider_notes.append(
                f"Serial port list unavailable ({exc}); type a port manually."
            )
        for port in ports:
            self.port_combo.addItem(port)
        port = config.get("serial_port")
        if port:
            self.port_combo.setCurrentText(port)

        # Monitor: item 0 = Auto (primary); physical k sits at combo index k+1.
        self.monitor_combo = QComboBox(self)
        self.monitor_combo.addItem("Auto (primary)")
        monitors_enumerated = False
        try:
            monitors = self.monitor_provider()
            monitors_enumerated = True
        except Exception as exc:  # noqa: BLE001 — window never raises; see above
            monitors = []
            provider_notes.append(f"Monitor list unavailable ({exc}).")
        for k, m in enumerate(monitors):
            self.monitor_combo.addItem(f"Monitor {k + 1} ({m['width']}x{m['height']})")
        saved_index = config.get("monitor_index")
        # A stale saved index (machine changed) stays on Auto — the capture-side
        # ConfigError is the authoritative guard, the window never raises. But
        # Save rewrites the stale value to null, so warn before that happens.
        stale_note = None
        if isinstance(saved_index, int) and 0 <= saved_index < len(monitors):
            self.monitor_combo.setCurrentIndex(saved_index + 1)
        elif isinstance(saved_index, int):
            stale_note = (
                f"Saved monitor_index {saved_index} is out of range on this "
                f"machine ({len(monitors)} physical monitors); Save will reset "
                f"it to Auto."
            )

        self.fps_spin = QSpinBox(self)
        self.fps_spin.setRange(1, 60)
        self.fps_spin.setValue(config.get("capture_fps", 10))

        self.sim_check = QCheckBox("Simulation mode (no hardware)", self)
        self.sim_check.setChecked(bool(config.get("simulation", False)))

        self.save_button = QPushButton("Save", self)
        self.save_button.clicked.connect(self.save)

        self.status_label = QLabel("", self)
        if config_error:
            self.status_label.setText(f"Configuration error: {config_error}")
        else:
            # The notes are orthogonal: show both. But a stale-index note is
            # only truthful when monitors were enumerated — with the provider
            # dead, "out of range" would be a lie, so it yields.
            notes = list(provider_notes)
            if stale_note and monitors_enumerated:
                notes.append(stale_note)
            if notes:
                self.status_label.setText(" ".join(notes))

        layout = QVBoxLayout(self)
        for label_text, widget in (
            ("Serial port:", self.port_combo),
            ("Capture monitor:", self.monitor_combo),
            ("Capture FPS:", self.fps_spin),
        ):
            row = QHBoxLayout()
            row.addWidget(QLabel(label_text, self))
            row.addWidget(widget)
            layout.addLayout(row)
        layout.addWidget(self.sim_check)
        layout.addWidget(self.save_button)
        layout.addWidget(self.status_label)

    @staticmethod
    def _default_ports():
        return [c.device for c in list_ports.comports()]

    @staticmethod
    def _default_monitors():
        # [1:] drops mss's virtual all-monitors entry: physical monitors only.
        return MonitorManager().list_monitors()[1:]

    def save(self):
        index = self.monitor_combo.currentIndex() - 1
        port_text = self.port_combo.currentText().strip()
        # Owner ruling D-015: the 4-field subset is deliberate; save_overlay
        # replaces config.local.yaml with exactly these keys by design.
        updates = {
            "serial_port": port_text if port_text else None,
            "monitor_index": index if index >= 0 else None,
            "capture_fps": self.fps_spin.value(),
            "simulation": self.sim_check.isChecked(),
        }
        try:
            self.loader.save_overlay(updates)
        except (ConfigError, OSError) as exc:
            # OSError: disk full / permissions; bare Exception would trip BLE001.
            self.status_label.setText(str(exc))
        else:
            self.status_label.setText("Saved — restart SceneSense to apply.")
