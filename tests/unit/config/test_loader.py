"""Config loader tests (SS-008): defaults <- optional config.yaml overlay."""

import logging
from pathlib import Path

import pytest
import yaml

from config.loader import DEFAULT_CONFIG, ConfigError, ConfigLoader

REPO_ROOT = Path(__file__).resolve().parents[3]


def _write(tmp_path, data=None, raw=None):
    path = tmp_path / "config.yaml"
    path.write_text(raw if raw is not None else yaml.safe_dump(data), encoding="utf-8")
    return path


def test_missing_file_returns_defaults(tmp_path):
    loader = ConfigLoader(config_path=tmp_path / "nope.yaml")
    assert loader.load() == DEFAULT_CONFIG


def test_empty_file_returns_defaults(tmp_path):
    assert ConfigLoader(config_path=_write(tmp_path, raw="")).load() == DEFAULT_CONFIG


def test_overlay_merges_partially(tmp_path):
    loader = ConfigLoader(
        config_path=_write(
            tmp_path,
            data={
                "capture_fps": 20,
                "stabilizer": {"scene_enter_threshold": 0.40},
            },
        )
    )
    config = loader.load()
    assert config["capture_fps"] == 20
    assert config["stabilizer"]["scene_enter_threshold"] == 0.40
    assert config["stabilizer"]["buffer_size"] == 3  # untouched default survives
    assert (
        config["stabilizer"]["scene_exit_threshold"] == 0.20
    )  # untouched default survives


def test_unknown_top_level_key_warns_and_is_ignored(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger="config.loader"):
        config = ConfigLoader(config_path=_write(tmp_path, data={"nope": 1})).load()
    assert any("nope" in r.getMessage() for r in caplog.records)
    assert "nope" not in config


def test_fps_default_is_10(tmp_path):
    assert DEFAULT_CONFIG["capture_fps"] == 10
    assert ConfigLoader(config_path=tmp_path / "nope.yaml").load()["capture_fps"] == 10


def test_serial_port_default_is_none():
    # Owner ruling 2026-12-24: null default = device control disabled until a
    # port is configured; the old "/dev/tty.usbserial" placeholder was dead on Windows.
    assert DEFAULT_CONFIG["serial_port"] is None


def test_load_is_cwd_independent(monkeypatch, tmp_path):
    # Trap: a cwd-based default would read this file; the real default path is repo-root-based.
    elsewhere = tmp_path / "cwd"
    elsewhere.mkdir()
    _write(elsewhere, data={"capture_fps": 60})
    monkeypatch.chdir(elsewhere)
    monkeypatch.setattr(
        "config.loader._REPO_ROOT", tmp_path
    )  # no config.yaml / config.local.yaml here
    assert ConfigLoader().load() == DEFAULT_CONFIG


def test_non_mapping_top_level_raises(tmp_path):
    with pytest.raises(ConfigError, match="mapping"):
        ConfigLoader(config_path=_write(tmp_path, raw="- a\n- b\n")).load()


def test_malformed_yaml_raises(tmp_path):
    with pytest.raises(ConfigError):
        ConfigLoader(config_path=_write(tmp_path, raw="capture_fps: [\n")).load()


BAD_CASES = [
    ({"capture_fps": 0}, "capture_fps"),
    ({"capture_fps": 61}, "capture_fps"),
    ({"capture_fps": "fast"}, "capture_fps"),
    ({"capture_fps": True}, "capture_fps"),  # bool must not pass as int
    ({"serial_port": 5}, "serial_port"),
    ({"serial_port": ""}, "serial_port"),  # empty string is not a valid port
    ({"serial_port": "   "}, "serial_port"),  # whitespace-only likewise
    ({"ai_model": ""}, "ai_model"),
    ({"logging_config": "loud"}, "logging_config"),  # section must be a mapping
    ({"logging_config": {"level": "VERBOSE"}}, "level"),
    ({"stabilizer": {"buffer_size": 1}}, "buffer_size"),
    ({"stabilizer": {"scene_enter_threshold": 1.5}}, "scene_enter_threshold"),
    ({"stabilizer": {"scene_exit_threshold": -0.1}}, "scene_exit_threshold"),
    # 0.0 passes 0..1 but makes exit impossible (strict `<`): a label that
    # vanishes from the feed scores 0.0 forever and never exits.
    ({"stabilizer": {"scene_exit_threshold": 0.0}}, "scene_exit_threshold"),
    (
        {"stabilizer": {"scene_enter_threshold": 0.2}},
        "scene_enter_threshold",
    ),  # 0.2 <= default exit 0.20
    ({"decision": {"cooldown_seconds": -1}}, "cooldown_seconds"),
    ({"decision": {"default_intensity": 1.2}}, "default_intensity"),
    ({"decision": {"default_duration": 0}}, "default_duration"),
    ({"decision": {"scene_mappings": "Forest"}}, "scene_mappings"),
    ({"decision": {"scene_mappings": {"Forest": "Pine"}}}, "Forest"),
    ({"decision": {"scene_mappings": {"Forest": {"scent": ""}}}}, "scent"),
    (
        {
            "decision": {
                "scene_mappings": {"Forest": {"scent": "Pine", "intensity": 2.0}}
            }
        },
        "intensity",
    ),
    (
        {"decision": {"scene_mappings": {"Forest": {"scent": "Pine", "duration": 0}}}},
        "duration",
    ),
    (
        {
            "decision": {
                "scene_mappings": {"Forest": {"scent": "Pine", "priority": "high"}}
            }
        },
        "priority",
    ),
    (
        {
            "decision": {
                "scene_mappings": {"Forest": {"scent": "Pine", "priority": True}}
            }
        },
        "priority",
    ),  # bool must not pass as int
    ({"stabilizer": {"dominance_margin": 1.5}}, "dominance_margin"),
    ({"stabilizer": {"dominance_margin": "wide"}}, "dominance_margin"),
    ({"decision": {"intensity_floor": -0.1}}, "intensity_floor"),
    ({"decision": {"intensity_floor": True}}, "intensity_floor"),  # bool must not pass
    ({"decision": {"intensity_saturation": 2.0}}, "intensity_saturation"),
    (
        {"decision": {"intensity_saturation": 0.3}},
        "intensity_saturation",
    ),  # <= default enter threshold 0.35 (SS-012 spec: "above the enter threshold")
    (
        {"stabilizer": {"scene_enter_threshold": 0.8}},
        "intensity_saturation",
    ),  # enter moved above the default saturation 0.75
    ({"simulation": "yes"}, "simulation"),
    ({"protocol": "loud"}, "protocol"),  # section must be a mapping
    ({"protocol": {"timeout_ms": 0}}, "timeout_ms"),
    ({"protocol": {"timeout_ms": "fast"}}, "timeout_ms"),
    ({"protocol": {"retries": -1}}, "retries"),
    ({"protocol": {"retries": True}}, "retries"),  # bool must not pass as int
    ({"protocol": {"heartbeat_seconds": 0}}, "heartbeat_seconds"),
    # Scan T2-2: file_output was the only boot-consumed key _validate never
    # checked; a bare/null value crashed startup with a raw TypeError.
    ({"logging_config": {"level": "INFO", "file_output": None}}, "file_output"),
    ({"logging_config": {"level": "INFO", "file_output": 123}}, "file_output"),
]


@pytest.mark.parametrize("overlay,expected_key", BAD_CASES)
def test_invalid_values_raise_config_error(tmp_path, overlay, expected_key):
    loader = ConfigLoader(config_path=_write(tmp_path, data=overlay))
    with pytest.raises(ConfigError, match=expected_key):
        loader.load()


def test_ss012_defaults_present():
    assert DEFAULT_CONFIG["stabilizer"]["dominance_margin"] == 0.10
    assert DEFAULT_CONFIG["decision"]["intensity_floor"] == 0.6
    assert DEFAULT_CONFIG["decision"]["intensity_saturation"] == 0.75


def test_first_violation_wins_in_fixed_order(tmp_path):
    loader = ConfigLoader(
        config_path=_write(tmp_path, data={"capture_fps": 0, "ai_model": ""})
    )
    with pytest.raises(ConfigError, match="capture_fps"):
        loader.load()


def test_valid_overlay_passes(tmp_path):
    loader = ConfigLoader(
        config_path=_write(
            tmp_path,
            data={
                "capture_fps": 20,
                "decision": {
                    "scene_mappings": {"Forest": {"scent": "Pine", "intensity": 0.0}}
                },
            },
        )
    )
    config = loader.load()
    assert config["capture_fps"] == 20
    assert config["decision"]["scene_mappings"]["Forest"]["intensity"] == 0.0


def test_protocol_defaults_present(tmp_path):
    config = ConfigLoader(config_path=tmp_path / "nope.yaml").load()
    assert config["simulation"] is False
    assert config["protocol"] == {
        "timeout_ms": 1000,
        "retries": 3,
        "heartbeat_seconds": 5,
    }


def test_shipped_config_matches_defaults():
    # D2/FR3: the repo ships config.yaml; it must stay exactly in sync with
    # DEFAULT_CONFIG (one source of truth, guarded against drift).
    path = REPO_ROOT / "config.yaml"
    assert path.exists(), "repo must ship config.yaml (SS-008 D2)"
    assert yaml.safe_load(path.read_text(encoding="utf-8")) == DEFAULT_CONFIG


def test_non_utf8_file_raises_config_error(tmp_path):
    # Final-review Important #2: a non-UTF-8 config.yaml (e.g. saved as
    # cp1252) must fail with ConfigError "unreadable", not a raw
    # UnicodeDecodeError traceback.
    path = tmp_path / "config.yaml"
    path.write_bytes(b"capture_fps: 10\n# caf\xe9 comment\n")
    with pytest.raises(ConfigError, match="unreadable"):
        ConfigLoader(config_path=path).load()


def _write_local(tmp_path, data=None, raw=None):
    path = tmp_path / "config.local.yaml"
    path.write_text(raw if raw is not None else yaml.safe_dump(data), encoding="utf-8")
    return path


def test_monitor_index_default_present(tmp_path):
    config = ConfigLoader(config_path=tmp_path / "nope.yaml").load()
    assert config["monitor_index"] is None


def test_local_overlay_merges_over_shipped(tmp_path):
    shipped = _write(tmp_path, data={"capture_fps": 15})
    _write_local(tmp_path, data={"capture_fps": 20, "simulation": True})
    config = ConfigLoader(config_path=shipped).load()
    assert config["capture_fps"] == 20  # local wins over shipped
    assert config["simulation"] is True
    assert config["capture_max_side"] == 1280  # untouched default survives


def test_local_overlay_unknown_keys_ignored(tmp_path):
    _write_local(tmp_path, data={"not_a_key": 1, "capture_fps": 30})
    config = ConfigLoader(config_path=tmp_path / "nope.yaml").load()
    assert config["capture_fps"] == 30
    assert "not_a_key" not in config


def test_save_overlay_round_trip_and_replace(tmp_path):
    loader = ConfigLoader(config_path=tmp_path / "config.yaml")
    loader.save_overlay({"capture_fps": 20, "monitor_index": 0})
    assert loader.load()["capture_fps"] == 20
    assert loader.load()["monitor_index"] == 0
    assert yaml.safe_load(loader.local_path.read_text(encoding="utf-8")) == {
        "capture_fps": 20,
        "monitor_index": 0,
    }
    loader.save_overlay({"capture_fps": 25})  # whole-file replace, not append
    assert yaml.safe_load(loader.local_path.read_text(encoding="utf-8")) == {
        "capture_fps": 25
    }
    assert loader.load()["monitor_index"] is None


def test_save_overlay_invalid_value_raises_and_writes_nothing(tmp_path):
    loader = ConfigLoader(config_path=tmp_path / "config.yaml")
    with pytest.raises(ConfigError, match="monitor_index"):
        loader.save_overlay({"monitor_index": -1})
    with pytest.raises(ConfigError):
        loader.save_overlay({"simulation": "yes"})
    assert not loader.local_path.exists()


def test_save_overlay_saves_despite_corrupt_local(tmp_path):
    # Scan batch 1 (2026-12-24) #1: save_overlay validated the merge over
    # self.load() — which merges the very local file the method replaces
    # wholesale. A corrupt local file (hand-editing it is a documented
    # workflow) therefore re-raised on every Save: the UI could never write
    # its own fix.
    _write_local(tmp_path, data={"capture_fps": 200})  # invalid: > 60
    loader = ConfigLoader(config_path=tmp_path / "config.yaml")
    loader.save_overlay({"capture_fps": 15})
    assert yaml.safe_load(loader.local_path.read_text(encoding="utf-8")) == {
        "capture_fps": 15
    }
    assert loader.load()["capture_fps"] == 15


def test_save_overlay_replace_failure_keeps_previous_overlay(tmp_path, monkeypatch):
    # Scan batch 1 (2026-12-24) #4: write_text truncates before writing —
    # a failed write loses the previous overlay, and a half-written YAML
    # then fails every boot. The write goes through temp + os.replace; a
    # failed replace must leave the previous file intact and no stray temp.
    _write_local(tmp_path, data={"capture_fps": 12})
    loader = ConfigLoader(config_path=tmp_path / "config.yaml")

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr("os.replace", boom)
    with pytest.raises(OSError):
        loader.save_overlay({"capture_fps": 15})
    assert yaml.safe_load(loader.local_path.read_text(encoding="utf-8")) == {
        "capture_fps": 12
    }
    assert not (tmp_path / "config.local.yaml.tmp").exists()


def test_monitor_index_validation(tmp_path):
    _write_local(tmp_path, data={"monitor_index": 0})
    assert ConfigLoader(config_path=tmp_path / "nope.yaml").load()["monitor_index"] == 0
    for bad in (-1, 2.5, True, "0"):
        _write_local(tmp_path, data={"monitor_index": bad})
        with pytest.raises(ConfigError, match="monitor_index"):
            ConfigLoader(config_path=tmp_path / "nope.yaml").load()


def test_corrupt_local_overlay_raises_config_error(tmp_path):
    _write_local(tmp_path, raw="monitor_index: [unclosed")
    with pytest.raises(ConfigError, match="config.local.yaml"):
        ConfigLoader(config_path=tmp_path / "config.yaml").load()
