"""sink_labels config validation (issue #79 / D-010, FR5).

Pin tests for the warm-rejection sink seam: the gate-measured default wording,
overlay replacement, the validation rules (list / non-empty non-whitespace /
no duplicates) and the SCENESENSE_* env exclusion. The DEFAULT_CONFIG <->
config.yaml drift test lives in test_loader.py and stays green unchanged.
"""

import logging

import pytest
import yaml

from config.loader import DEFAULT_CONFIG, ConfigError, ConfigLoader


def _write(tmp_path, data):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_default_sink_wording_pinned_by_d010_gate():
    # QA79-03 wording-drift pin: this exact string is what the D-010
    # measurement gate ran (warm FP 14/16 -> 11/16). Any edit must fail here
    # and force a local gate re-run — it must not silently invalidate D-010.
    assert DEFAULT_CONFIG["sink_labels"] == ["a flat illustration or user interface"]


def test_valid_custom_list_replaces_wholesale(tmp_path):
    # FR1: an overlay list replaces the default (lists replace, not merge).
    loader = ConfigLoader(
        config_path=_write(tmp_path, {"sink_labels": ["a poster", "a menu screen"]})
    )
    assert loader.load()["sink_labels"] == ["a poster", "a menu screen"]


def test_empty_list_disables_the_mechanism(tmp_path):
    # Spec rollback path: [] loads and validates (pre-#79 behavior).
    loader = ConfigLoader(config_path=_write(tmp_path, {"sink_labels": []}))
    assert loader.load()["sink_labels"] == []


@pytest.mark.parametrize(
    "overlay,expected",
    [
        ({"sink_labels": "a poster"}, "must be a list"),
        ({"sink_labels": {"a": "poster"}}, "must be a list"),
        ({"sink_labels": [123]}, "sink_labels\\[0\\]"),
        ({"sink_labels": ["ok", ""]}, "sink_labels\\[1\\]"),
        # QA79-09: whitespace-only is a degenerate no-op prompt (CLIP
        # normalizes whitespace) — a config mistake, not a wording.
        ({"sink_labels": ["   "]}, "sink_labels\\[0\\]"),
        ({"sink_labels": ["a", "a"]}, "duplicate entry 'a'"),
    ],
)
def test_invalid_sink_labels_raise_config_error(tmp_path, overlay, expected):
    loader = ConfigLoader(config_path=_write(tmp_path, overlay))
    with pytest.raises(ConfigError, match=expected):
        loader.load()


def test_sink_labels_env_var_warns_and_is_ignored(monkeypatch, tmp_path, caplog):
    # FR5 env exclusion: SCENESENSE_SINK_LABELS is not env-settable. Without
    # the explicit path skip in _env_leaves it would coerce to the string
    # "x" and fail validation (Dev review F-2 evidence) — the list must
    # survive untouched and the name must hit the unknown-env warning path.
    monkeypatch.setenv("SCENESENSE_SINK_LABELS", "x")
    with caplog.at_level(logging.WARNING, logger="config.loader"):
        config = ConfigLoader(config_path=tmp_path / "nope.yaml").load()
    assert any("SCENESENSE_SINK_LABELS" in r.getMessage() for r in caplog.records)
    assert config["sink_labels"] == DEFAULT_CONFIG["sink_labels"]
