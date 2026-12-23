"""Config loader tests (SS-007 T1/FR6)."""

import pytest

from config.loader import ConfigLoader


def test_capture_max_side_validated(tmp_path, monkeypatch):
    import config.loader

    (tmp_path / "config.yaml").write_text("capture_max_side: 100\n", encoding="utf-8")
    monkeypatch.setattr(config.loader, "_REPO_ROOT", tmp_path)
    with pytest.raises(config.loader.ConfigError) as excinfo:
        config.loader.ConfigLoader().load()
    assert "capture_max_side" in str(excinfo.value)


def test_decision_section_ships_mapping_table():
    decision = ConfigLoader().load()["decision"]
    assert decision["cooldown_seconds"] == 15
    assert decision["ignore_duplicates"] is True
    assert decision["default_intensity"] == 0.40
    assert decision["default_duration"] == 2.5
    assert decision["scene_mappings"] == {
        "Forest": {"scent": "Pine", "intensity": 0.35, "duration": 2.0},
        "Rain": {"scent": "Petrichor", "intensity": 0.45, "duration": 3.0},
        "Ocean": {"scent": "SeaBreeze", "intensity": 0.30, "duration": 2.0},
        "Snow": {"scent": "ColdMint", "intensity": 0.25, "duration": 2.0},
        "Fire": {"scent": "Smoke", "intensity": 0.50, "duration": 2.0},
        # D-012 (owner ruling 2026-12-23): adopted entries pin profiles AND the
        # absent-priority choice — the dict equality below rejects a priority key.
        "Beach": {"scent": "SeaBreeze", "intensity": 0.30, "duration": 2.0},
        "Cave": {"scent": "Petrichor", "intensity": 0.25, "duration": 2.0},
    }
