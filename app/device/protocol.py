"""PROTOCOL.md v1.0 wire layer: pure message builders and parsers (issue #19).

No I/O, no logging. Framing is newline-delimited compact JSON — pinned in the
implementation plan (PROTOCOL.md does not specify framing); firmware (#20) must match.
"""

import itertools
import json
from datetime import UTC, datetime

PROTOCOL_VERSION = "1.0"

# Stable error codes per PROTOCOL.md; firmware must not invent new ones.
ERROR_CODES = frozenset(
    {
        "invalid_json",
        "invalid_command",
        "invalid_payload",
        "invalid_cartridge",
        "invalid_duration",
        "invalid_intensity",
        "busy",
        "timeout",
        "internal_error",
    }
)

# Firmware activation cap (firmware/scenesense_esp32/config.h MAX_DURATION_S;
# handleActivate nacks invalid_duration above it). Mirrored host-side so
# startup can warn before any scent fires.
FIRMWARE_MAX_DURATION_S = 10


class MessageIds:
    """Monotonic message ids ("cmd-1", "cmd-2", ...). Thread-safe: CPython's
    itertools.count next() is atomic."""

    def __init__(self):
        self._counter = itertools.count(1)

    def next(self) -> str:
        return f"cmd-{next(self._counter)}"


def iso_timestamp() -> str:
    """ISO-8601 UTC with Z suffix, second precision."""
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def build_hello(message_id: str, client: str = "SceneSense") -> dict:
    return {
        "id": message_id,
        "type": "hello",
        "payload": {"client": client, "version": PROTOCOL_VERSION},
        "timestamp": iso_timestamp(),
    }


def build_activate(
    message_id: str, cartridge: str, intensity: int, duration: float
) -> dict:
    return {
        "id": message_id,
        "type": "activate",
        "payload": {
            "cartridge": cartridge,
            "intensity": intensity,
            "duration": duration,
        },
        "timestamp": iso_timestamp(),
    }


def build_heartbeat(message_id: str) -> dict:
    # Minimal shape per the PROTOCOL.md heartbeat example: no payload/timestamp.
    return {"id": message_id, "type": "heartbeat"}


def build_stop(message_id: str) -> dict:
    # PROTOCOL.md Stop: id + type only — no payload, no timestamp.
    return {"id": message_id, "type": "stop"}


def build_status(message_id: str) -> dict:
    # PROTOCOL.md Status request: id + type only; the device answers with a
    # status_response {state, uptime, firmware} payload.
    return {"id": message_id, "type": "status"}


def to_wire(msg: dict) -> str:
    return json.dumps(msg, separators=(",", ":")) + "\n"


def parse_message(line: str) -> dict | None:
    """None on invalid JSON or non-dict JSON (Review Focus #5: garbage never crashes)."""
    try:
        msg = json.loads(line)
    except json.JSONDecodeError:
        return None
    return msg if isinstance(msg, dict) else None


def is_hello_ready(msg) -> bool:
    return (
        isinstance(msg, dict)
        and msg.get("type") == "hello_response"
        and isinstance(msg.get("payload"), dict)
        and msg["payload"].get("status") == "ready"
    )


def nack_error_code(msg) -> str | None:
    if not isinstance(msg, dict) or msg.get("type") != "nack":
        return None
    payload = msg.get("payload")
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    return error if isinstance(error, str) else None
