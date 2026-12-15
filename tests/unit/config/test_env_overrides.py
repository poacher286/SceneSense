"""SCENESENSE_* environment overrides (issue #25): env > config.local.yaml >
config.yaml > DEFAULT_CONFIG, with strict fail-fast coercion.

Seam rule: every .env test writes its file into tmp_path and points the
loader's ``_env_file`` seam at it (the conftest autouse fixture already
neutralizes .env discovery, so a real developer .env is never read).
"""

import logging

import pytest
import yaml

import config.loader
from config.loader import DEFAULT_CONFIG, ConfigError, ConfigLoader


def _loader(tmp_path):
    """Loader over an empty tmp_path: config.yaml/config.local.yaml simply may
    not exist there, and the conftest seam keeps the real .env out of reach."""
    return ConfigLoader(config_path=tmp_path / "config.yaml")


def _write_yaml(tmp_path, data, local=False):
    name = "config.local.yaml" if local else "config.yaml"
    path = tmp_path / name
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def _write_env(monkeypatch, tmp_path, body):
    """Write a repo-root .env (bytes) and point the _env_file seam at it."""
    path = tmp_path / ".env"
    path.write_bytes(body)
    # raising=False: the seam is Task 3's; until then .env is simply unread.
    monkeypatch.setattr(config.loader, "_env_file", lambda: path, raising=False)
    return path


# --- naming / mapping ------------------------------------------------------


def test_env_overrides_top_level_scalar(monkeypatch, tmp_path):
    monkeypatch.setenv("SCENESENSE_CAPTURE_FPS", "20")
    config = _loader(tmp_path).load()
    assert config["capture_fps"] == 20
    assert config["capture_max_side"] == DEFAULT_CONFIG["capture_max_side"]
    assert config["simulation"] is DEFAULT_CONFIG["simulation"]


def test_env_overrides_nested_sections(monkeypatch, tmp_path):
    monkeypatch.setenv("SCENESENSE_PROTOCOL_TIMEOUT_MS", "1500")
    monkeypatch.setenv("SCENESENSE_STABILIZER_BUFFER_SIZE", "5")
    monkeypatch.setenv("SCENESENSE_LOGGING_CONFIG_LEVEL", "DEBUG")
    monkeypatch.setenv("SCENESENSE_DECISION_COOLDOWN_SECONDS", "30")
    config = _loader(tmp_path).load()
    assert config["protocol"]["timeout_ms"] == 1500
    assert config["stabilizer"]["buffer_size"] == 5
    assert config["logging_config"]["level"] == "DEBUG"
    assert config["decision"]["cooldown_seconds"] == 30


def test_monitor_index_env_int(monkeypatch, tmp_path):
    monkeypatch.setenv("SCENESENSE_MONITOR_INDEX", "1")
    assert _loader(tmp_path).load()["monitor_index"] == 1


def test_env_str_values_verbatim(monkeypatch, tmp_path):
    # Values differ from the defaults on purpose: a default-valued assertion
    # would pass even with no env handling at all.
    monkeypatch.setenv("SCENESENSE_SERIAL_PORT", "COM9")
    monkeypatch.setenv("SCENESENSE_AI_MODEL", "siglip-base")
    config = _loader(tmp_path).load()
    assert config["serial_port"] == "COM9"
    assert config["ai_model"] == "siglip-base"


# --- coercion ---------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("true", True),
        ("TRUE", True),
        ("True", True),
        ("1", True),
        ("false", False),
        ("FALSE", False),
        ("0", False),
        ("yes", None),  # PyYAML tokens are deliberately not the env vocabulary
        ("on", None),
        ("2", None),
    ],
)
def test_env_bool_vocabulary(monkeypatch, tmp_path, raw, expected):
    # Start from True in the overlay so "false" cases prove the env actually applied.
    _write_yaml(tmp_path, {"simulation": True}, local=True)
    monkeypatch.setenv("SCENESENSE_SIMULATION", raw)
    loader = _loader(tmp_path)
    if expected is None:
        with pytest.raises(ConfigError, match="SCENESENSE_SIMULATION"):
            loader.load()
    else:
        assert loader.load()["simulation"] is expected


@pytest.mark.parametrize(
    "name,raw",
    [
        ("SCENESENSE_PROTOCOL_TIMEOUT_MS", "0.5"),
        ("SCENESENSE_DECISION_COOLDOWN_SECONDS", "1.5"),
    ],
)
def test_env_int_keys_are_int_only(monkeypatch, tmp_path, name, raw):
    # Env coercion follows the DEFAULT's type: fractions stay a YAML-only surface.
    monkeypatch.setenv(name, raw)
    with pytest.raises(ConfigError, match=name):
        _loader(tmp_path).load()


@pytest.mark.parametrize(
    "name,raw",
    [
        ("SCENESENSE_CAPTURE_FPS", "fast"),
        ("SCENESENSE_CAPTURE_FPS", "２０"),  # full-width digits
        ("SCENESENSE_CAPTURE_FPS", "１２"),
        ("SCENESENSE_CAPTURE_FPS", "1_0"),  # int() would accept, env surface must not
        ("SCENESENSE_CAPTURE_FPS", "0x10"),
        ("SCENESENSE_CAPTURE_FPS", " 20"),  # no whitespace stripping
        ("SCENESENSE_CAPTURE_FPS", "20 "),
        ("SCENESENSE_CAPTURE_FPS", "20\n"),
        ("SCENESENSE_CAPTURE_FPS", "2.5"),
        ("SCENESENSE_STABILIZER_SCENE_ENTER_THRESHOLD", "nan"),
        ("SCENESENSE_STABILIZER_SCENE_ENTER_THRESHOLD", "inf"),
        ("SCENESENSE_STABILIZER_SCENE_ENTER_THRESHOLD", "-inf"),
        ("SCENESENSE_STABILIZER_SCENE_ENTER_THRESHOLD", "abc"),
    ],
)
def test_env_coercion_rejects_bad_values(monkeypatch, tmp_path, name, raw):
    monkeypatch.setenv(name, raw)
    with pytest.raises(ConfigError, match=name):
        _loader(tmp_path).load()


def test_env_empty_means_unset(monkeypatch, tmp_path):
    for name in (
        "SCENESENSE_CAPTURE_FPS",
        "SCENESENSE_SIMULATION",
        "SCENESENSE_SERIAL_PORT",
    ):
        monkeypatch.setenv(name, "")
    assert _loader(tmp_path).load() == DEFAULT_CONFIG  # skipped, never coerced

    # A bare .env key parses to None -> the same unset treatment.
    for name in (
        "SCENESENSE_CAPTURE_FPS",
        "SCENESENSE_SIMULATION",
        "SCENESENSE_SERIAL_PORT",
    ):
        monkeypatch.delenv(name)
    _write_env(monkeypatch, tmp_path, b"SCENESENSE_CAPTURE_FPS\n")
    assert _loader(tmp_path).load() == DEFAULT_CONFIG


# --- validation still owns the result --------------------------------------


@pytest.mark.parametrize(
    "name,raw,path",
    [
        ("SCENESENSE_CAPTURE_FPS", "61", "capture_fps"),
        ("SCENESENSE_CAPTURE_FPS", "0", "capture_fps"),
        ("SCENESENSE_CAPTURE_FPS", "99999999999999999999", "capture_fps"),
        ("SCENESENSE_MONITOR_INDEX", "-1", "monitor_index"),
    ],
)
def test_env_range_violations_surface_via_validate(
    monkeypatch, tmp_path, name, raw, path
):
    monkeypatch.setenv(name, raw)
    with pytest.raises(ConfigError, match=path):
        _loader(tmp_path).load()


def test_env_cross_layer_rule(monkeypatch, tmp_path):
    _write_yaml(tmp_path, {"stabilizer": {"scene_exit_threshold": 0.20}}, local=True)
    monkeypatch.setenv("SCENESENSE_STABILIZER_SCENE_ENTER_THRESHOLD", "0.15")
    with pytest.raises(ConfigError, match="stabilizer.scene_enter_threshold"):
        _loader(tmp_path).load()


# --- precedence and lifetime ------------------------------------------------


def test_precedence_env_wins_over_all_layers(monkeypatch, tmp_path):
    _write_yaml(tmp_path, {"capture_fps": 15})
    _write_yaml(tmp_path, {"capture_fps": 20}, local=True)
    loader = _loader(tmp_path)
    assert loader.load()["capture_fps"] == 20  # local beats config.yaml
    monkeypatch.setenv("SCENESENSE_CAPTURE_FPS", "30")
    assert loader.load()["capture_fps"] == 30


def test_repeated_load_sees_env_changes(monkeypatch, tmp_path):
    loader = _loader(tmp_path)
    assert loader.load()["capture_fps"] == 10
    monkeypatch.setenv("SCENESENSE_CAPTURE_FPS", "20")
    assert loader.load()["capture_fps"] == 20  # read at call time, not import time


# --- unknown names ----------------------------------------------------------


def test_unknown_env_warns_and_ignored(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("SCENESENSE_CAPTURE_FOO", "1")
    monkeypatch.setenv("SCENESENSE_DECISION_SCENE_MAPPINGS_FOREST_SCENT", "Pine")
    monkeypatch.setenv("SCENESENSE", "1")
    monkeypatch.setenv("SCENESENSEXYZ", "1")
    with caplog.at_level(logging.WARNING, logger="config.loader"):
        config = _loader(tmp_path).load()

    warnings = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert any("SCENESENSE_CAPTURE_FOO" in m for m in warnings)
    assert any("SCENESENSE_DECISION_SCENE_MAPPINGS_FOREST_SCENT" in m for m in warnings)
    for message in warnings:  # prefix must be exact
        assert "SCENESENSEXYZ" not in message
        assert "'SCENESENSE'" not in message
    assert config == DEFAULT_CONFIG


# --- .env (dotenv_values) ---------------------------------------------------


def test_dotenv_values_applied(monkeypatch, tmp_path):
    _write_env(monkeypatch, tmp_path, b"SCENESENSE_CAPTURE_FPS=20\n")
    assert _loader(tmp_path).load()["capture_fps"] == 20


def test_dotenv_real_env_wins(monkeypatch, tmp_path):
    _write_env(monkeypatch, tmp_path, b"SCENESENSE_CAPTURE_FPS=20\n")
    monkeypatch.setenv("SCENESENSE_CAPTURE_FPS", "30")
    assert _loader(tmp_path).load()["capture_fps"] == 30


def test_dotenv_no_interpolation(monkeypatch, tmp_path):
    _write_env(monkeypatch, tmp_path, b"SCENESENSE_SERIAL_PORT=${HOME}\n")
    assert _loader(tmp_path).load()["serial_port"] == "${HOME}"


@pytest.mark.parametrize(
    "body,expected",
    [
        (b"export SCENESENSE_CAPTURE_FPS=20\n", {"capture_fps": 20}),
        (b'SCENESENSE_CAPTURE_FPS="25"\n', {"capture_fps": 25}),
        (b"# tuning\nSCENESENSE_CAPTURE_FPS=20\n", {"capture_fps": 20}),
        (
            b"SCENESENSE_CAPTURE_FPS=20\r\nSCENESENSE_SIMULATION=true\r\n",
            {"capture_fps": 20, "simulation": True},
        ),
        (b"\xef\xbb\xbfSCENESENSE_CAPTURE_FPS=20\n", {"capture_fps": 20}),
    ],
)
def test_dotenv_syntax_variants(monkeypatch, tmp_path, body, expected):
    _write_env(monkeypatch, tmp_path, body)
    config = _loader(tmp_path).load()
    for path, value in expected.items():
        assert config[path] == value


def test_dotenv_missing_is_noop(monkeypatch, tmp_path):
    _write_yaml(tmp_path, {"capture_fps": 15})
    assert not (tmp_path / ".env").exists()
    assert _loader(tmp_path).load()["capture_fps"] == 15


def test_dotenv_non_scenesense_keys_noop(monkeypatch, tmp_path, caplog):
    _write_env(monkeypatch, tmp_path, b"PATH_LIKE=1\nOTHER_PORT=2\n")
    with caplog.at_level(logging.WARNING, logger="config.loader"):
        assert _loader(tmp_path).load() == DEFAULT_CONFIG
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_dotenv_unreadable_raises(monkeypatch, tmp_path):
    path = _write_env(monkeypatch, tmp_path, b"SCENESENSE_CAPTURE_FPS=caf\xe9\n")
    with pytest.raises(ConfigError) as excinfo:
        _loader(tmp_path).load()
    assert str(path) in str(excinfo.value)


def test_save_overlay_fails_with_broken_env(monkeypatch, tmp_path):
    monkeypatch.setenv("SCENESENSE_CAPTURE_FPS", "fast")
    loader = _loader(tmp_path)
    with pytest.raises(ConfigError, match="SCENESENSE_CAPTURE_FPS"):
        loader.save_overlay({"capture_fps": 25})
    assert not loader.local_path.exists()  # fail-fast writes nothing


def test_malformed_yaml_section_with_env_raises_config_error(monkeypatch, tmp_path):
    # Review Important #1: an env override on a scalar-where-mapping-expected
    # YAML section must raise ConfigError, never a bare TypeError from the
    # dotted-path walk.
    (tmp_path / "config.yaml").write_text("protocol: 5\n", encoding="utf-8")
    monkeypatch.setenv("SCENESENSE_PROTOCOL_TIMEOUT_MS", "1500")
    with pytest.raises(ConfigError, match="protocol"):
        _loader(tmp_path).load()
