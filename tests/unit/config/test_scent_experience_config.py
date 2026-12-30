"""SEM-017: scent_experience config section (plan §4) — defaults, validation
with dotted-path ConfigErrors, firmware duration cap (QA-6), and env-override
leaf exclusion for safety.excluded_scenes (list, like sink_labels)."""

import logging
from pathlib import Path

import pytest
import yaml

from config.loader import DEFAULT_CONFIG, ConfigError, ConfigLoader

REPO_ROOT = Path(__file__).resolve().parents[3]

# Plan §4 — the shipped defaults, pinned exactly.
PLAN_DEFAULTS = {
    "enabled": True,
    "scene": {
        "entry_confirmation_seconds": 2.5,
        "exit_confirmation_seconds": 3.0,
        "minimum_confidence": 0.70,
    },
    "entry": {"enabled": True},
    "adaptive_refresh": {
        "enabled": True,
        "interval_seconds": 300,
        "duration_seconds": 1.0,
        "max_consecutive_refreshes": 3,
        "require_scene_stability": True,
    },
    "transition": {
        "strategy": "purge",
        "purge_duration_seconds": 8,
        "minimum_transition_interval_seconds": 10,
        "cancel_pending_transition_on_target_change": True,
    },
    "safety": {
        "disable_on_unknown_scene": True,
        "disable_on_pause": True,
        "disable_on_loading": True,
        "disable_on_device_error": True,
        "enforce_global_exposure_limits": True,
        "session_exposure_budget_seconds": 120.0,
        "action_timeout_seconds": 15.0,
        "excluded_scenes": [],
    },
}


def _write(tmp_path, data):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def _load(tmp_path, section_over):
    """Overlay one scent_experience subtree; return the loaded section."""
    overlay = {"scent_experience": section_over}
    return ConfigLoader(config_path=_write(tmp_path, overlay)).load()[
        "scent_experience"
    ]


def test_defaults_match_the_plan():
    # The section exists in DEFAULT_CONFIG with the exact §4 values.
    assert DEFAULT_CONFIG["scent_experience"] == PLAN_DEFAULTS


def test_shipped_config_yaml_carries_the_section():
    # The drift guard (test_loader.py::test_shipped_config_matches_defaults)
    # covers whole-file equality; this pins the section by name too.
    shipped = yaml.safe_load((REPO_ROOT / "config.yaml").read_text(encoding="utf-8"))
    assert shipped["scent_experience"] == PLAN_DEFAULTS


def test_valid_defaults_load_untouched(tmp_path):
    config = ConfigLoader(config_path=tmp_path / "nope.yaml").load()
    assert config["scent_experience"] == PLAN_DEFAULTS


def test_valid_overlay_merges_partially(tmp_path):
    section = _load(tmp_path, {"scene": {"entry_confirmation_seconds": 5.0}})
    assert section["scene"]["entry_confirmation_seconds"] == 5.0
    assert section["scene"]["exit_confirmation_seconds"] == 3.0  # default survives
    assert section["adaptive_refresh"]["interval_seconds"] == 300


def test_valid_boundary_values_accepted(tmp_path):
    # Confirmation seconds may be 0 (>= 0); confidence endpoints 0 and 1;
    # max_consecutive_refreshes 0; durations exactly at the firmware cap 10.
    section = _load(
        tmp_path,
        {
            "scene": {
                "entry_confirmation_seconds": 0,
                "exit_confirmation_seconds": 0,
                "minimum_confidence": 1.0,
            },
            "adaptive_refresh": {
                "max_consecutive_refreshes": 0,
                "duration_seconds": 10,
            },
            "safety": {"excluded_scenes": ["Menu", "Loading"]},
        },
    )
    assert section["scene"]["entry_confirmation_seconds"] == 0
    assert section["adaptive_refresh"]["duration_seconds"] == 10
    assert section["safety"]["excluded_scenes"] == ["Menu", "Loading"]


# (overlay subtree, dotted key the ConfigError must name)
BAD_CASES = [
    ({"enabled": "yes"}, "scent_experience.enabled"),
    ({"enabled": 1}, "scent_experience.enabled"),  # bool must not pass as int
    ({"scene": "forest"}, "scent_experience.scene"),  # section must be a mapping
    (
        {"scene": {"entry_confirmation_seconds": -0.1}},
        "scent_experience.scene.entry_confirmation_seconds",
    ),
    (
        {"scene": {"entry_confirmation_seconds": "2.5"}},
        "scent_experience.scene.entry_confirmation_seconds",
    ),
    (
        {"scene": {"exit_confirmation_seconds": -1}},
        "scent_experience.scene.exit_confirmation_seconds",
    ),
    (
        {"scene": {"minimum_confidence": 1.5}},
        "scent_experience.scene.minimum_confidence",
    ),
    (
        {"scene": {"minimum_confidence": -0.1}},
        "scent_experience.scene.minimum_confidence",
    ),
    (
        {"scene": {"minimum_confidence": True}},
        "scent_experience.scene.minimum_confidence",
    ),  # bool must not pass as number
    ({"entry": {"enabled": "true"}}, "scent_experience.entry.enabled"),
    (
        {"adaptive_refresh": {"interval_seconds": 0}},
        "scent_experience.adaptive_refresh.interval_seconds",
    ),
    (
        {"adaptive_refresh": {"duration_seconds": 0}},
        "scent_experience.adaptive_refresh.duration_seconds",
    ),
    # QA-6: over the firmware cap (10) would be NACKed invalid_duration on
    # the wire and fault-loop the SEM — validation rejects it naming the key.
    (
        {"adaptive_refresh": {"duration_seconds": 10.5}},
        "scent_experience.adaptive_refresh.duration_seconds",
    ),
    (
        {"adaptive_refresh": {"max_consecutive_refreshes": -1}},
        "scent_experience.adaptive_refresh.max_consecutive_refreshes",
    ),
    (
        {"adaptive_refresh": {"max_consecutive_refreshes": True}},
        "scent_experience.adaptive_refresh.max_consecutive_refreshes",
    ),  # bool must not pass as int
    (
        {"adaptive_refresh": {"max_consecutive_refreshes": 1.5}},
        "scent_experience.adaptive_refresh.max_consecutive_refreshes",
    ),
    (
        {"adaptive_refresh": {"require_scene_stability": "always"}},
        "scent_experience.adaptive_refresh.require_scene_stability",
    ),
    (
        {"transition": {"strategy": "blend"}},
        "scent_experience.transition.strategy",
    ),  # only Phase A value is "purge"
    (
        {"transition": {"purge_duration_seconds": 0}},
        "scent_experience.transition.purge_duration_seconds",
    ),
    (
        {"transition": {"minimum_transition_interval_seconds": -1}},
        "scent_experience.transition.minimum_transition_interval_seconds",
    ),
    (
        {"transition": {"cancel_pending_transition_on_target_change": 1}},
        "scent_experience.transition.cancel_pending_transition_on_target_change",
    ),
    (
        {"safety": {"disable_on_unknown_scene": "yes"}},
        "scent_experience.safety.disable_on_unknown_scene",
    ),
    (
        {"safety": {"disable_on_device_error": 0}},
        "scent_experience.safety.disable_on_device_error",
    ),
    (
        {"safety": {"session_exposure_budget_seconds": 0}},
        "scent_experience.safety.session_exposure_budget_seconds",
    ),
    (
        {"safety": {"session_exposure_budget_seconds": -5}},
        "scent_experience.safety.session_exposure_budget_seconds",
    ),
    (
        {"safety": {"action_timeout_seconds": 0}},
        "scent_experience.safety.action_timeout_seconds",
    ),
    (
        {"safety": {"excluded_scenes": "Menu"}},
        "scent_experience.safety.excluded_scenes",
    ),  # must be a list
    (
        {"safety": {"excluded_scenes": ["Menu", ""]}},
        "scent_experience.safety.excluded_scenes",
    ),  # empty string entry
    (
        {"safety": {"excluded_scenes": ["Menu", 5]}},
        "scent_experience.safety.excluded_scenes",
    ),  # non-string entry
]


@pytest.mark.parametrize("subtree,expected_path", BAD_CASES)
def test_sem017_invalid_values_rejected_with_dotted_path(
    tmp_path, subtree, expected_path
):
    loader = ConfigLoader(config_path=_write(tmp_path, {"scent_experience": subtree}))
    with pytest.raises(ConfigError) as excinfo:
        loader.load()
    message = str(excinfo.value)
    # The dotted key path is named; a leaf-only message would be ambiguous.
    assert expected_path.split(".")[-1] in message
    assert "scent_experience" in message


def test_excluded_scenes_env_override_is_excluded(monkeypatch, tmp_path, caplog):
    # Like decision.scene_mappings and sink_labels, the list-valued leaf is
    # NOT env-overridable: SCENESENSE_SCENT_EXPERIENCE_SAFETY_EXCLUDED_SCENES
    # is an unknown var (warn + ignore), never a coercion error.
    monkeypatch.setenv(
        "SCENESENSE_SCENT_EXPERIENCE_SAFETY_EXCLUDED_SCENES", "Menu,Loading"
    )
    with caplog.at_level(logging.WARNING, logger="config.loader"):
        config = ConfigLoader(config_path=tmp_path / "nope.yaml").load()
    assert config["scent_experience"]["safety"]["excluded_scenes"] == []
    assert any(
        "SCENESENSE_SCENT_EXPERIENCE_SAFETY_EXCLUDED_SCENES" in r.getMessage()
        for r in caplog.records
    )


def test_scalar_env_overrides_apply(monkeypatch, tmp_path):
    monkeypatch.setenv("SCENESENSE_SCENT_EXPERIENCE_ENABLED", "false")
    monkeypatch.setenv(
        "SCENESENSE_SCENT_EXPERIENCE_ADAPTIVE_REFRESH_MAX_CONSECUTIVE_REFRESHES", "5"
    )
    monkeypatch.setenv(
        "SCENESENSE_SCENT_EXPERIENCE_SAFETY_ACTION_TIMEOUT_SECONDS", "20"
    )
    config = ConfigLoader(config_path=tmp_path / "nope.yaml").load()
    sem = config["scent_experience"]
    assert sem["enabled"] is False
    assert sem["adaptive_refresh"]["max_consecutive_refreshes"] == 5
    assert sem["safety"]["action_timeout_seconds"] == 20.0


def test_env_override_violations_surface_via_validate(monkeypatch, tmp_path):
    # An env value that coerces but breaks validation raises naming the var.
    monkeypatch.setenv("SCENESENSE_SCENT_EXPERIENCE_SCENE_MINIMUM_CONFIDENCE", "1.5")
    with pytest.raises(ConfigError, match="minimum_confidence"):
        ConfigLoader(config_path=tmp_path / "nope.yaml").load()


def test_save_overlay_validates_the_section(tmp_path):
    loader = ConfigLoader(config_path=tmp_path / "config.yaml")
    with pytest.raises(ConfigError, match="strategy"):
        loader.save_overlay({"scent_experience": {"transition": {"strategy": "fade"}}})
    assert not loader.local_path.exists()
