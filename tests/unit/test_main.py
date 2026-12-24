"""CLI argv parsing for app.main (scan batch 2 #9)."""

from app.main import _parse_log_level


def test_level_flag_returns_value():
    assert _parse_log_level(["-l", "DEBUG"]) == "DEBUG"
    assert _parse_log_level(["--level", "warning"]) == "warning"


def test_missing_or_flag_shaped_value_warns_and_defers(capsys):
    # index()-based parsing made "-l --dashboard" take the flag as the level
    # value (silently defaulting to INFO downstream); a flag-shaped value is
    # not a level, and the flag must survive for the dashboard check.
    assert _parse_log_level(["-l", "--dashboard"]) is None
    assert "requires" in capsys.readouterr().err
    assert _parse_log_level(["-l"]) is None
    assert "requires" in capsys.readouterr().err


def test_unknown_level_warns_and_defers(capsys):
    # initialize_logger would silently default an unknown level to INFO.
    assert _parse_log_level(["--level", "banana"]) is None
    assert "banana" in capsys.readouterr().err


def test_last_valid_flag_wins():
    assert _parse_log_level(["--level", "INFO", "-l", "ERROR"]) == "ERROR"


def test_no_flag_is_none(capsys):
    assert _parse_log_level(["--dashboard"]) is None
    assert capsys.readouterr().err == ""
