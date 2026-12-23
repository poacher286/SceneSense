"""capture_backend config key (issue #74 spec FR2/FR3): default, allowed set,
Windows-only platform guard (pinned predicate QA CQ-4), env override and the
env-path guard tests (QA CQ-5 — load() re-validates after the env overlay).

Platform monkeypatching replaces the ``platform`` module reference inside
config.loader with a fake — the global platform module is never touched, so
the tests are hermetic on both Windows (dev) and Linux (CI).
"""

import pytest
import yaml

import config.loader
from config.loader import DEFAULT_CONFIG, ConfigError, ConfigLoader


class _FakePlatform:
    def __init__(self, name):
        self._name = name

    def system(self):
        return self._name


def _monkeypatch_platform(monkeypatch, name):
    monkeypatch.setattr(config.loader, "platform", _FakePlatform(name))


def _loader(tmp_path):
    """Loader over an empty tmp_path: no config.yaml/config.local.yaml, and
    the conftest autouse fixture keeps any real .env out of reach."""
    return ConfigLoader(config_path=tmp_path / "config.yaml")


def _write_yaml(tmp_path, data):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


# --- default and allowed set --------------------------------------------------


def test_default_backend_is_mss(tmp_path):
    assert DEFAULT_CONFIG["capture_backend"] == "mss"
    assert _loader(tmp_path).load()["capture_backend"] == "mss"


@pytest.mark.parametrize("backend", ["mss", "dxcam"])
def test_valid_backends_accepted(monkeypatch, tmp_path, backend):
    _monkeypatch_platform(monkeypatch, "Windows")  # dxcam is Windows-only
    _write_yaml(tmp_path, {"capture_backend": backend})
    assert _loader(tmp_path).load()["capture_backend"] == backend


@pytest.mark.parametrize("bad", ["webcam", "dxgi", "MSS", "", 5, True])
def test_invalid_backend_raises_config_error(tmp_path, bad):
    _write_yaml(tmp_path, {"capture_backend": bad})
    with pytest.raises(ConfigError) as excinfo:
        _loader(tmp_path).load()
    message = str(excinfo.value)
    assert "capture_backend" in message
    assert repr(bad) in message  # the got value is named
    assert "dxcam" in message and "mss" in message  # the allowed values are named


# --- platform guard (FR3, predicate pinned QA CQ-4) ---------------------------


def test_dxcam_on_non_windows_raises(monkeypatch, tmp_path):
    _monkeypatch_platform(monkeypatch, "Linux")
    _write_yaml(tmp_path, {"capture_backend": "dxcam"})
    with pytest.raises(ConfigError) as excinfo:
        _loader(tmp_path).load()
    message = str(excinfo.value)
    assert "capture_backend" in message
    assert "Windows" in message  # the reason is named
    assert "Linux" in message


def test_mss_on_non_windows_is_fine(monkeypatch, tmp_path):
    # The guard must never fire for "mss" (QA CQ-4 negative case).
    _monkeypatch_platform(monkeypatch, "Linux")
    assert _loader(tmp_path).load()["capture_backend"] == "mss"
    _write_yaml(tmp_path, {"capture_backend": "mss"})
    assert _loader(tmp_path).load()["capture_backend"] == "mss"


# --- env override (FR2 mechanical leaf rule) ----------------------------------


def test_env_override_dxcam(monkeypatch, tmp_path):
    _monkeypatch_platform(monkeypatch, "Windows")
    monkeypatch.setenv("SCENESENSE_CAPTURE_BACKEND", "dxcam")
    assert _loader(tmp_path).load()["capture_backend"] == "dxcam"


def test_env_invalid_backend_raises(monkeypatch, tmp_path):
    # Env-path guard (QA CQ-5): a string default coerces verbatim, so the
    # post-env re-validation owns the rejection.
    monkeypatch.setenv("SCENESENSE_CAPTURE_BACKEND", "webcam")
    with pytest.raises(ConfigError) as excinfo:
        _loader(tmp_path).load()
    assert "capture_backend" in str(excinfo.value)


def test_env_dxcam_on_non_windows_raises(monkeypatch, tmp_path):
    # QA CQ-5: an env-set dxcam on non-Windows is caught by the post-env
    # re-validation, not just the YAML-merge pass.
    _monkeypatch_platform(monkeypatch, "Linux")
    monkeypatch.setenv("SCENESENSE_CAPTURE_BACKEND", "dxcam")
    with pytest.raises(ConfigError) as excinfo:
        _loader(tmp_path).load()
    message = str(excinfo.value)
    assert "capture_backend" in message
    assert "Windows" in message
