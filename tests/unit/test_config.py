"""Config loader tests (SS-007 T1/FR6)."""

from config.loader import ConfigLoader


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
    }