"""Firmware <-> host constant parity (issue #20).

The firmware (``firmware/scenesense_esp32/``) cannot be compiled in CI (no
ESP32 toolchain); this test keeps its protocol constants — cartridge
vocabulary, valve-pin table, error codes, protocol version — pinned to the
host wire layer they must mirror (app/device/, PR #37).
"""

import re
from pathlib import Path

from app.device.protocol import (
    ERROR_CODES,
    FIRMWARE_MAX_DURATION_S,
    PROTOCOL_VERSION,
)
from app.device.serial_controller import SCENT_TO_CARTRIDGE

FIRMWARE_DIR = Path(__file__).resolve().parents[3] / "firmware" / "scenesense_esp32"


def _read(name: str) -> str:
    path = FIRMWARE_DIR / name
    assert path.is_file(), f"missing firmware file: {path}"
    return path.read_text(encoding="utf-8")


def _table(config_text: str, array_name: str) -> str:
    match = re.search(rf"{array_name}\[\]\s*=\s*\{{([^}}]*)\}}", config_text, re.DOTALL)
    assert match, f"{array_name} table not found in config.h"
    return match.group(1)


def test_cartridge_vocabulary_matches_host() -> None:
    names = set(re.findall(r'"([^"]+)"', _table(_read("config.h"), "CARTRIDGE_NAMES")))
    assert names == set(SCENT_TO_CARTRIDGE.values())


def test_valve_pin_table_covers_vocabulary() -> None:
    pins = [
        p.strip()
        for p in _table(_read("config.h"), "CARTRIDGE_VALVE_PINS").split(",")
        if p.strip()
    ]
    assert len(pins) == len(SCENT_TO_CARTRIDGE)
    assert len(set(pins)) == len(pins)  # one distinct valve per cartridge
    # every entry is a valve macro — never the LED or fan pin (M-1)
    assert all(p.startswith("PIN_VALVE_") for p in pins)


def test_error_codes_match_protocol() -> None:
    codes = set(re.findall(r'#define\s+ERR_\w+\s+"([^"]+)"', _read("config.h")))
    assert codes == set(ERROR_CODES)


def test_protocol_version_matches() -> None:
    match = re.search(r'#define\s+PROTOCOL_VERSION\s+"([^"]+)"', _read("config.h"))
    assert match is not None
    assert match.group(1) == PROTOCOL_VERSION


def test_max_duration_matches_host() -> None:
    # protocol.cpp nacks duration > MAX_DURATION_S; the host warns at boot for
    # anything above FIRMWARE_MAX_DURATION_S. Equal today — pin so neither
    # side can drift silently (the nack bound and the warn bound must agree).
    match = re.search(r"#define\s+MAX_DURATION_S\s+(\d+)", _read("config.h"))
    assert match is not None
    assert int(match.group(1)) == FIRMWARE_MAX_DURATION_S
