"""Transport tests (issue #19): simulated canned device + injected-factory serial."""

import json
import socket
import threading

from app.device.protocol import (
    build_activate,
    build_heartbeat,
    build_hello,
    build_status,
    is_hello_ready,
    nack_error_code,
    parse_message,
    to_wire,
)
from app.device.transport import SerialTransport, SimulatedTransport


def test_simulated_hello_returns_ready():
    t = SimulatedTransport()
    t.write_line(to_wire(build_hello("cmd-1")))
    resp = parse_message(t.read_line(0.2))
    assert is_hello_ready(resp) and resp["id"] == "cmd-1"


def test_simulated_activate_returns_ack_same_id():
    t = SimulatedTransport()
    t.write_line(to_wire(build_activate("cmd-2", "pine", 35, 2.0)))
    resp = parse_message(t.read_line(0.2))
    assert resp == {"id": "cmd-2", "type": "ack"}


def test_simulated_heartbeat_returns_heartbeat_response():
    t = SimulatedTransport()
    t.write_line(to_wire(build_heartbeat("cmd-3")))
    resp = parse_message(t.read_line(0.2))
    assert resp == {"id": "cmd-3", "type": "heartbeat_response"}


def test_simulated_status_returns_status_response():
    # SEM Phase A plan §2: SimulatedTransport status -> status_response with
    # the pinned payload (sim cannot model busy timing; Wokwi covers that).
    t = SimulatedTransport()
    t.write_line(to_wire(build_status("cmd-4")))
    resp = parse_message(t.read_line(0.2))
    assert resp == {
        "id": "cmd-4",
        "type": "status_response",
        "payload": {"state": "ready", "uptime": 0, "firmware": "1.0.0"},
    }


def test_simulated_transport_nacks_invalid_json():  # Review Focus #5
    t = SimulatedTransport()
    t.write_line("garbage{")
    resp = parse_message(t.read_line(0.2))
    assert resp["type"] == "nack" and nack_error_code(resp) == "invalid_json"


def test_simulated_read_line_timeout_returns_none():
    t = SimulatedTransport()
    assert t.read_line(0.05) is None


def test_serial_transport_default_factory_opens_url_port():
    # e2e bridge (app -> Wokwi via RFC2217/socket forwarding) passes URL-form
    # serial_port strings. pyserial only dispatches URLs through serial_for_url
    # (serial.Serial treats them as file paths), so the DEFAULT factory must be
    # URL-capable; plain COM paths must keep working through the same entry.
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def serve():
        try:
            conn, _ = srv.accept()
        except OSError:
            return
        with conn:
            buf = b""
            while b"\n" not in buf:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                buf += chunk
            msg = json.loads(buf)
            conn.sendall(
                to_wire(
                    {
                        "id": msg["id"],
                        "type": "hello_response",
                        "payload": {
                            "device": "ESP32",
                            "firmware": "1.0.0",
                            "status": "ready",
                        },
                    }
                ).encode()
            )

    serve_thread = threading.Thread(target=serve, daemon=True)
    serve_thread.start()
    transport = None
    try:
        transport = SerialTransport(f"socket://127.0.0.1:{port}")
        transport.write_line(to_wire(build_hello("cmd-1")))
        resp = parse_message(transport.read_line(1.0))
        assert is_hello_ready(resp) and resp["id"] == "cmd-1"
    finally:
        if transport is not None:
            transport.close()
        srv.close()
        serve_thread.join(timeout=2)


def test_serial_transport_uses_injected_factory_and_sets_timeout():
    class FakeSerial:
        def __init__(self, port, baudrate, timeout):
            self.port, self.baudrate, self.timeout = port, baudrate, timeout
            self.queue = [b'{"id":"cmd-1","type":"ack"}\n']

        def readline(self):
            return self.queue.pop(0) if self.queue else b""

        def close(self):
            pass

        @property
        def is_open(self):
            return True

    created = {}

    def factory(port, baudrate=None, timeout=None):
        created["args"] = (port, baudrate, timeout)
        return FakeSerial(port, baudrate, timeout or 0)

    t = SerialTransport("COM3", serial_factory=factory)
    assert created["args"] == ("COM3", 115200, 0)
    assert t.read_line(0.3).endswith("}\n")
    assert t.is_open
    t.close()
    assert not t.is_open


def test_serial_transport_buffers_partial_lines():
    # pyserial readline(timeout) returns a FRAGMENT when the timeout expires
    # mid-transmission (real ESP32 acks can arrive split across reads). Only
    # complete \n-terminated lines may surface; fragments stay buffered.
    class SplitSerial:
        def __init__(self, port, baudrate, timeout):
            self.timeout = timeout
            self.queue = [b'{"id":"cmd-1",', b'"type":"ack"}\n']

        def readline(self):
            return self.queue.pop(0) if self.queue else b""

        def close(self):
            pass

    t = SerialTransport("COM3", serial_factory=SplitSerial)
    assert t.read_line(0.05) is None  # fragment buffered, nothing complete yet
    assert t.read_line(0.05) == '{"id":"cmd-1","type":"ack"}\n'
    assert t.read_line(0.05) is None  # exhausted


def test_serial_transport_drops_overlong_newline_less_buffer():
    # Scan batch 2 #8: readline() returns on TIMEOUT too, not just at the
    # delimiter — newline-less noise from a stuck port would ratchet _buf
    # forever. Protocol lines are short JSON; an overlong newline-less
    # partial line is garbage — drop it so memory stays bounded.
    class NoiseSerial:
        def __init__(self, port, baudrate, timeout):
            self.timeout = timeout
            self.queue = [b"x" * 600] * 4 + [b"y\n"]

        def readline(self):
            return self.queue.pop(0) if self.queue else b""

        def close(self):
            pass

    t = SerialTransport("COM3", serial_factory=NoiseSerial)
    for _ in range(4):
        assert t.read_line(0.05) is None  # noise fragments never form a line
    assert t.read_line(0.05) == "y\n"  # buffer was dropped; next line is clean
