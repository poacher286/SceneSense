"""Protocol layer tests (issue #19): pure builders/parsers, no I/O."""

from app.device.protocol import (
    ERROR_CODES,
    MessageIds,
    ack_matches,
    build_activate,
    build_heartbeat,
    build_hello,
    is_hello_ready,
    nack_error_code,
    nack_matches,
    parse_message,
    to_wire,
)


def test_message_ids_are_deterministic():
    ids = MessageIds()
    assert [ids.next() for _ in range(3)] == ["cmd-1", "cmd-2", "cmd-3"]


def test_build_hello_structure():
    m = build_hello("cmd-1")
    assert set(m) == {"id", "type", "payload", "timestamp"}
    assert m["type"] == "hello"
    assert m["payload"] == {"client": "SceneSense", "version": "1.0"}
    assert m["timestamp"].endswith("Z")


def test_build_activate_structure():
    m = build_activate("cmd-7", "pine", 35, 2.0)
    assert m == {
        "id": "cmd-7",
        "type": "activate",
        "payload": {"cartridge": "pine", "intensity": 35, "duration": 2.0},
        "timestamp": m["timestamp"],
    }


def test_build_heartbeat_is_minimal():
    assert build_heartbeat("cmd-9") == {"id": "cmd-9", "type": "heartbeat"}


def test_to_wire_is_newline_delimited_json():
    w = to_wire(build_heartbeat("cmd-9"))
    assert w.endswith("\n") and "\n" not in w[:-1]
    assert parse_message(w) == {"id": "cmd-9", "type": "heartbeat"}


def test_parse_message_rejects_garbage():  # Review Focus #5 (protocol side)
    assert parse_message("not json{") is None
    assert parse_message("[1,2]") is None


def test_response_helpers():
    assert is_hello_ready({"type": "hello_response", "payload": {"status": "ready"}})
    assert not is_hello_ready(
        {"type": "hello_response", "payload": {"status": "booting"}}
    )
    assert ack_matches({"type": "ack", "id": "cmd-1"}, "cmd-1")
    assert not ack_matches({"type": "ack", "id": "cmd-1"}, "cmd-2")
    assert nack_matches({"type": "nack", "id": "cmd-1"}, "cmd-1")
    assert nack_error_code({"type": "nack", "payload": {"error": "busy"}}) == "busy"
    assert nack_error_code({"type": "ack"}) is None


def test_error_codes_are_the_protocol_nine():
    assert ERROR_CODES == frozenset(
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
