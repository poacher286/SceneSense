"""Device transports behind one duck-typed interface (issue #19).

write_line(line) / read_line(timeout) -> str | None / close() / is_open.
Real: pyserial at 115200 8N1 (PROTOCOL.md). Simulated: canned in-memory device
so the whole controller is testable without hardware (CI never opens a
hardware port — the transport URL-dispatch test binds a loopback socket).
"""

import threading
import time
from collections import deque

import serial

from app.device.protocol import parse_message, to_wire

_MAX_PARTIAL_LINE = 1024  # protocol lines are short JSON; see read_line


class SerialTransport:
    """Thin pyserial wrapper. serial_factory is injectable for tests; CI never
    passes a real port. Opens on construction."""

    def __init__(self, port: str, baudrate: int = 115200, serial_factory=None):
        # serial_for_url, not serial.Serial: pyserial dispatches URL-form ports
        # (socket://, rfc2217:// — the e2e/Wokwi bridge) only through it; plain
        # COM paths fall through to the native Serial class unchanged.
        self._ser = (serial_factory or serial.serial_for_url)(port, baudrate, timeout=0)
        self._closed = False
        self._buf = ""  # partial line: readline(timeout) can return a fragment

    @property
    def is_open(self) -> bool:
        return not self._closed

    def write_line(self, line: str) -> None:
        self._ser.write(line.encode("utf-8"))

    def read_line(self, timeout: float) -> str | None:
        if self._closed:
            return None
        self._ser.timeout = timeout
        chunk = self._ser.readline()
        if chunk:
            self._buf += chunk.decode("utf-8", errors="replace")
        if "\n" not in self._buf and len(self._buf) > _MAX_PARTIAL_LINE:
            # readline() returns on TIMEOUT too, not just at the delimiter:
            # newline-less noise from a stuck port would ratchet _buf forever.
            # Protocol lines are short JSON — an overlong newline-less partial
            # line is garbage; drop it whole.
            self._buf = ""
        if "\n" in self._buf:
            # return whole lines only, keep the rest.
            end = self._buf.index("\n") + 1
            line, self._buf = self._buf[:end], self._buf[end:]
            return line
        return None

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._ser.close()


class SimulatedTransport:
    """Canned ESP32: hello -> ready response, heartbeat -> heartbeat_response,
    status -> status_response (always ready), anything else with an id -> ack,
    unparsable -> nack invalid_json."""

    def __init__(self):
        self._pending: deque[str] = deque()
        self._lock = threading.Lock()
        self._closed = False

    @property
    def is_open(self) -> bool:
        return not self._closed

    def write_line(self, line: str) -> None:
        msg = parse_message(line)
        if msg is None:
            self._respond(
                {"id": "cmd-0", "type": "nack", "payload": {"error": "invalid_json"}}
            )
            return
        msg_id = msg.get("id")
        if not isinstance(msg_id, str):
            self._respond(
                {"id": "cmd-0", "type": "nack", "payload": {"error": "invalid_payload"}}
            )
            return
        msg_type = msg.get("type")
        if msg_type == "hello":
            self._respond(
                {
                    "id": msg_id,
                    "type": "hello_response",
                    "payload": {
                        "device": "ESP32",
                        "firmware": "1.0.0",
                        "status": "ready",
                    },
                }
            )
        elif msg_type == "heartbeat":
            self._respond({"id": msg_id, "type": "heartbeat_response"})
        elif msg_type == "status":
            # Sim cannot model busy timing (the Wokwi scenario covers real
            # busy behaviour); always report ready.
            self._respond(
                {
                    "id": msg_id,
                    "type": "status_response",
                    "payload": {"state": "ready", "uptime": 0, "firmware": "1.0.0"},
                }
            )
        else:
            self._respond({"id": msg_id, "type": "ack"})

    def _respond(self, msg: dict) -> None:
        with self._lock:
            self._pending.append(to_wire(msg))

    def read_line(self, timeout: float) -> str | None:
        deadline = time.monotonic() + timeout
        while True:
            with self._lock:
                if self._pending:
                    return self._pending.popleft()
            if self._closed or time.monotonic() >= deadline:
                return None
            time.sleep(0.01)

    def close(self) -> None:
        self._closed = True
