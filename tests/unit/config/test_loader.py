"""Config loader tests (SS-008): defaults <- optional config.yaml overlay."""

import logging
from pathlib import Path

import pytest
import yaml

from config.loader import ConfigLoader, ConfigError, DEFAULT_CONFIG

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
    loader = ConfigLoader(config_path=_write(tmp_path, data={
        "capture_fps": 20,
        "stabilizer": {"minimum_votes": 4},
    }))
    config = loader.load()
    assert config["capture_fps"] == 20
    assert config["stabilizer"]["minimum_votes"] == 4
    assert config["stabilizer"]["buffer_size"] == 5          # untouched default survives
    assert config["stabilizer"]["confidence_threshold"] == 0.80


def test_unknown_top_level_key_warns_and_is_ignored(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger="config.loader"):
        config = ConfigLoader(config_path=_write(tmp_path, data={"nope": 1})).load()
    assert any("nope" in r.getMessage() for r in caplog.records)
    assert "nope" not in config


def test_fps_default_is_10(tmp_path):
    assert DEFAULT_CONFIG["capture_fps"] == 10
    assert ConfigLoader(config_path=tmp_path / "nope.yaml").load()["capture_fps"] == 10


def test_load_is_cwd_independent(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert ConfigLoader().load() == DEFAULT_CONFIG


def test_non_mapping_top_level_raises(tmp_path):
    with pytest.raises(ConfigError, match="mapping"):
        ConfigLoader(config_path=_write(tmp_path, raw="- a\n- b\n")).load()


def test_malformed_yaml_raises(tmp_path):
    with pytest.raises(ConfigError):
        ConfigLoader(config_path=_write(tmp_path, raw="capture_fps: [\n")).load()