"""Settings window tests (issue #28). PySide6 is deliberately absent from the
CI install subset, so this module SKIPS there; offscreen keeps it headless."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

import yaml

from app.ui.settings_window import SettingsWindow
from config.loader import ConfigError, ConfigLoader


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _window(tmp_path, monitors=2, ports=("COM3",), loader=None):
    loader = loader or ConfigLoader(config_path=tmp_path / "config.yaml")
    monitor_list = [{"width": 1920, "height": 1080}] * monitors
    return SettingsWindow(
        loader=loader,
        port_provider=lambda: list(ports),
        monitor_provider=lambda: monitor_list,
    )


def test_window_saves_overlay(qapp, tmp_path):
    w = _window(tmp_path)
    w.fps_spin.setValue(20)
    w.sim_check.setChecked(True)
    w.port_combo.setCurrentText("COM3")
    w.save()
    saved = yaml.safe_load(w.loader.local_path.read_text(encoding="utf-8"))
    assert saved == {
        "capture_fps": 20,
        "monitor_index": None,  # Auto
        "serial_port": "COM3",
        "simulation": True,
    }
    assert "restart" in w.status_label.text().lower()


def test_window_stale_index_shows_auto(qapp, tmp_path):
    # Review Focus #2: saved index out of range for THIS machine -> Auto.
    loader = ConfigLoader(config_path=tmp_path / "config.yaml")
    loader.save_overlay({"monitor_index": 5})  # valid per loader; stale here
    w = _window(tmp_path, monitors=2, loader=loader)
    assert w.monitor_combo.currentIndex() == 0  # "Auto (primary)"


def test_save_error_shows_message(qapp, tmp_path):
    class _FailingLoader(ConfigLoader):
        def save_overlay(self, updates):
            raise ConfigError("monitor_index: boom")

    w = _window(tmp_path, loader=_FailingLoader(config_path=tmp_path / "config.yaml"))
    w.save()
    assert "boom" in w.status_label.text()


def test_monitor_combo_labels_and_mapping(qapp, tmp_path):
    w = _window(tmp_path, monitors=3)
    # Item 0 = Auto; physical k at combo position k+1, label carries geometry.
    assert w.monitor_combo.count() == 4
    assert "1920x1080" in w.monitor_combo.itemText(3)
    w.monitor_combo.setCurrentIndex(3)  # physical 2
    w.save()
    saved = yaml.safe_load(w.loader.local_path.read_text(encoding="utf-8"))
    assert saved["monitor_index"] == 2


def test_window_stale_index_warns_before_save(qapp, tmp_path):
    # Final-review Important #1: Save rewrites a stale saved index to null, so
    # the window must warn BEFORE the user clicks — never silently reset.
    loader = ConfigLoader(config_path=tmp_path / "config.yaml")
    loader.save_overlay({"monitor_index": 5})
    w = _window(tmp_path, monitors=2, loader=loader)
    text = w.status_label.text()
    assert "5" in text and "auto" in text.lower()


def test_save_os_error_shows_message(qapp, tmp_path):
    # Final-review Important #2: a failed write (disk full, permissions) must
    # surface in the status line, not escape the button slot silently.
    class _FailingLoader(ConfigLoader):
        def save_overlay(self, updates):
            raise OSError(28, "No space left on device")

    w = _window(tmp_path, loader=_FailingLoader(config_path=tmp_path / "config.yaml"))
    w.save()
    assert "No space left" in w.status_label.text()


def test_fps_spinbox_max_matches_loader(qapp, tmp_path):
    # Loader validates capture_fps 1-60; spinbox must not allow values the
    # loader will reject on next boot.
    w = _window(tmp_path)
    assert w.fps_spin.maximum() == 60


def test_corrupt_config_shows_window_with_error(qapp, tmp_path):
    # A corrupt config must not prevent the window from opening — the user
    # should see the error and still be able to save valid settings.
    class _CorruptLoader(ConfigLoader):
        def load(self):
            raise ConfigError("capture_fps: must be an integer 1-60 (got 200)")

    w = _window(tmp_path, loader=_CorruptLoader(config_path=tmp_path / "config.yaml"))
    assert "capture_fps" in w.status_label.text()
    # Window should still be functional with defaults.
    assert w.fps_spin.value() == 10


def test_empty_port_saves_as_none(qapp, tmp_path):
    # Empty serial_port text must save as None (not ""), since the loader
    # rejects empty strings and "" silently disables the device.
    w = _window(tmp_path)
    w.port_combo.setCurrentText("")
    w.save()
    saved = yaml.safe_load(w.loader.local_path.read_text(encoding="utf-8"))
    assert saved["serial_port"] is None


def test_provider_failure_still_opens_window(qapp, tmp_path):
    # Scan T2-3: a headless session makes MSS()/pyserial raise — and settings
    # is exactly where one goes when capture/monitor is broken; the window
    # must still open.
    def _raise():
        raise RuntimeError("no display")

    w = SettingsWindow(
        loader=ConfigLoader(config_path=tmp_path / "config.yaml"),
        port_provider=_raise,
        monitor_provider=_raise,
    )
    assert w.port_combo.count() == 0
    assert w.monitor_combo.count() == 1  # "Auto (primary)" only
    assert "unavailable" in w.status_label.text().lower()


def test_provider_note_outranks_stale_monitor_note(qapp, tmp_path):
    # With no monitors enumerated, a saved index can't be judged stale — the
    # provider note must win the status line, not "out of range".
    loader = ConfigLoader(config_path=tmp_path / "config.yaml")
    loader.save_overlay({"monitor_index": 5})

    def _raise():
        raise RuntimeError("no display")

    w = SettingsWindow(
        loader=loader,
        port_provider=lambda: ["COM3"],
        monitor_provider=_raise,
    )
    text = w.status_label.text().lower()
    assert "unavailable" in text
    assert "out of range" not in text


def test_port_failure_still_warns_about_stale_index(qapp, tmp_path):
    # PM minor 2: the notes are orthogonal — a failed port provider says
    # nothing about the monitor index, so the stale warning must still show
    # (Save would otherwise reset it silently).
    loader = ConfigLoader(config_path=tmp_path / "config.yaml")
    loader.save_overlay({"monitor_index": 5})

    def _raise():
        raise RuntimeError("no serial backend")

    w = SettingsWindow(
        loader=loader,
        port_provider=_raise,
        monitor_provider=lambda: [{"width": 1920, "height": 1080}] * 2,
    )
    text = w.status_label.text().lower()
    assert "unavailable" in text  # port note
    assert "out of range" in text  # stale-index note: monitors enumerated fine
