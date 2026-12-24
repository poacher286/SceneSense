"""Serial device controller (issue #19): ScentTriggered -> PROTOCOL.md activate commands.

The synchronous core (mapping, conversions, bounded queue) runs on the AI
thread; exactly one daemon port thread owns all wire I/O: lazy connect +
handshake gate, same-id retries, reconnect + fresh-id resend, and an idle
heartbeat. EventBus dispatches subscribers synchronously on the AI thread, so
nothing blocking ever happens inside on_scent_triggered.
"""

import contextlib
import queue
import threading
import time

from app.device.protocol import (
    MessageIds,
    build_activate,
    build_heartbeat,
    build_hello,
    is_hello_ready,
    nack_error_code,
    parse_message,
    to_wire,
)
from app.device.transport import SerialTransport, SimulatedTransport
from app.logger import Logger

# Initialize logger with module path
device_logger = Logger("app.device.serial_controller")

# Vocabulary decision (design doc, approved 2026-12-13): firmware (#20) adopts
# the decision engine's scent names in snake_case. An unmapped scent is a
# warning and a drop — never sent to the device.
SCENT_TO_CARTRIDGE = {
    "Pine": "pine",
    "ColdMint": "cold_mint",
    "Petrichor": "petrichor",
    "SeaBreeze": "sea_breeze",
    "Smoke": "smoke",
}

QUEUE_MAX = 32
_REQUIRED_KEYS = ("scent", "intensity", "duration")

_IDLE_POLL_S = (
    0.05  # loop sleep while disconnected/idle; tests assert counts, not wall-clock
)
_READ_POLL_S = 0.05  # per-read timeout inside a response wait
# The port thread retries _connect every _IDLE_POLL_S while a command is queued,
# so an unreachable device would log connect-failure warnings ~20x/s. First
# failure logs immediately; repeats wait this long (log-cadence hygiene).
_CONNECT_WARN_INTERVAL_S = 10.0

_ACK_NACK = frozenset({"ack", "nack"})
_HELLO_RESPONSE = frozenset({"hello_response"})
_HB_RESPONSE = frozenset({"heartbeat_response"})

# pyserial raises SerialException (an OSError) or ValueError on a dead/closed port.
_IO_ERRORS = (OSError, ValueError)


class SerialController:
    def __init__(self, event_bus, config=None, logger=None, transport=None):
        self._config = config if config is not None else {}
        self._logger = logger or device_logger
        self._queue = queue.Queue(maxsize=QUEUE_MAX)
        self._simulation = bool(self._config.get("simulation", False))
        self._injected_transport = transport
        self._transport = None  # materialized on first need (port thread)
        self._ids = MessageIds()
        self._stop_event = threading.Event()
        self._thread = None
        self._running = False
        self._connected = False
        self._disabled = False
        self._start_warned = False
        self._drop_warned = False
        self._connect_warn_next = (
            0.0  # monotonic deadline for the next connect-failure warning
        )
        protocol = self._config.get("protocol") or {}
        self._timeout_s = protocol.get("timeout_ms", 1000) / 1000.0
        self._retries = protocol.get("retries", 3)
        self._heartbeat_s = protocol.get("heartbeat_seconds", 5)
        event_bus.subscribe("ScentTriggered", self.on_scent_triggered)

    # -- synchronous core (AI thread): never blocks, never raises -----------

    def on_scent_triggered(self, data) -> None:
        """Bus subscriber (runs on the AI thread): convert and enqueue."""
        if self._disabled:
            if not self._drop_warned:
                self._drop_warned = True
                self._logger.warning(
                    "scent command dropped: device disabled (simulation off)"
                )
            return
        if not isinstance(data, dict) or any(key not in data for key in _REQUIRED_KEYS):
            self._logger.warning(
                "ScentTriggered event missing required keys; ignored: %r", data
            )
            return
        if not isinstance(data["scent"], str):
            self._logger.warning(
                "ScentTriggered event has non-string scent; ignored: %r",
                data["scent"],
            )
            return
        cartridge = SCENT_TO_CARTRIDGE.get(data["scent"])
        if cartridge is None:
            self._logger.warning(
                "No cartridge mapping for scent %r; command dropped", data["scent"]
            )
            return
        try:
            intensity = max(0, min(100, round(float(data["intensity"]) * 100)))
            duration = float(data["duration"])
        except (TypeError, ValueError):
            self._logger.warning(
                "ScentTriggered event has non-numeric intensity/duration; ignored: %r",
                data,
            )
            return
        self._enqueue((cartridge, intensity, duration))

    def _enqueue(self, command) -> None:
        try:
            self._queue.put_nowait(command)
        except queue.Full:
            with contextlib.suppress(
                queue.Empty
            ):  # pragma: no cover — Full implies non-empty
                self._queue.get_nowait()  # discard the oldest pending command
            self._logger.warning(
                "Command queue full (%d); dropped oldest scent command", QUEUE_MAX
            )
            self._queue.put_nowait(command)

    # -- lifecycle ------------------------------------------------------------

    def start(self) -> None:
        """Idempotent. Disabled-device rule: simulation off and no serial_port
        -> one warning, no thread; scent commands then warn once and drop."""
        if self._running:
            return
        if not self._simulation and not self._config.get("serial_port"):
            self._disabled = True
            if not self._start_warned:
                self._start_warned = True
                self._logger.warning(
                    "device disabled: no serial_port configured; controller idle (simulation is off)"
                )
            return
        self._stop_event = threading.Event()
        self._ids = MessageIds()
        self._thread = threading.Thread(
            target=self._run, name="device-serial", daemon=True
        )
        self._running = True
        self._thread.start()

    def stop(self) -> None:
        """Idempotent. Stops the port thread (join <= 2 s) and closes the transport."""
        self._stop_event.set()
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        if self._transport is not None:
            with contextlib.suppress(_IO_ERRORS):
                self._transport.close()
            self._transport = None
        # Release the injected seam too: stop() is a full teardown, and a
        # restarted controller must re-materialize from config instead of
        # dead-ending on the closed injection.
        self._injected_transport = None
        self._connected = False

    # -- port thread -----------------------------------------------------------

    def _factory(self):
        if self._injected_transport is not None:
            return self._injected_transport
        if self._simulation:
            return SimulatedTransport()
        return SerialTransport(self._config.get("serial_port"))

    def _run(self) -> None:
        last_heartbeat = time.monotonic()
        while not self._stop_event.is_set():
            try:
                if not self._connected:
                    # Lazy: connect + handshake on first need (a queued command).
                    if self._queue.empty() or not self._connect():
                        self._stop_event.wait(_IDLE_POLL_S)
                    else:
                        last_heartbeat = time.monotonic()
                    continue
                if not self._queue.empty():
                    command = self._queue.get_nowait()
                    self._send_command(command)
                    last_heartbeat = time.monotonic()
                    continue
                # Idle: heartbeat when due; else park briefly (wakes on a new command or stop).
                due_in = last_heartbeat + self._heartbeat_s - time.monotonic()
                if due_in <= 0:
                    self._send_heartbeat()
                    last_heartbeat = time.monotonic()
                else:
                    self._stop_event.wait(min(due_in, _IDLE_POLL_S))
            except Exception as exc:  # noqa: BLE001 — last-resort net: an escaped exception would kill the port thread and silently disable the device
                self._logger.warning(
                    "device loop error: %s; marking device disconnected", exc
                )
                self._disconnect()

    def _warn_connect_failure(self, message, *args) -> None:
        """Throttled connect-failure warning: logs now, or not again until
        _CONNECT_WARN_INTERVAL_S has passed. Reset on a successful connect so a
        new failure episode warns immediately."""
        now = time.monotonic()
        if now < self._connect_warn_next:
            return
        self._connect_warn_next = now + _CONNECT_WARN_INTERVAL_S
        self._logger.warning(message, *args)

    def _connect(self) -> bool:
        if self._transport is None:
            try:
                self._transport = self._factory()
            except _IO_ERRORS as exc:
                self._warn_connect_failure("cannot open device transport: %s", exc)
                return False
        if not self._transport.is_open:
            self._warn_connect_failure("device transport is closed; cannot connect")
            return False
        if self._handshake():
            self._connected = True
            self._connect_warn_next = 0.0
            return True
        return False

    def _disconnect(self) -> None:
        self._connected = False
        if self._transport is not None:
            with contextlib.suppress(_IO_ERRORS):
                self._transport.close()
            self._transport = None

    def _reconnect(self) -> None:
        self._disconnect()
        self._connected = self._connect()

    def _handshake(self) -> bool:
        attempts = 1 + self._retries
        for attempt in range(attempts):
            # Tier 2 teardown: stop() joins the port thread with a 2 s budget;
            # honoring the stop event between attempts keeps the cycle inside it.
            if self._stop_event.is_set():
                return False
            msg = build_hello(self._ids.next())
            # debug, not info: an outage re-runs this per poll cycle — INFO
            # keeps milestones, warnings stay throttled (log-cadence hygiene).
            self._logger.debug(
                "hello %s sent (handshake attempt %d/%d)",
                msg["id"],
                attempt + 1,
                attempts,
            )
            if not self._write(msg):
                return False
            # hello_response matched by TYPE only: a late "ready" means the
            # device finished booting, and one serial line cannot carry
            # another device's response.
            resp = self._wait_for(_HELLO_RESPONSE, self._timeout_s)
            if resp is not None and is_hello_ready(resp):
                self._logger.info("device handshake complete: %s", resp.get("payload"))
                return True
            self._warn_connect_failure(
                "handshake attempt %d/%d failed (device not ready)",
                attempt + 1,
                attempts,
            )
        return False

    def _send_command(self, command) -> bool:
        cartridge, intensity, duration = command
        msg_id = self._ids.next()
        attempts = 1 + self._retries
        dead_link = False
        for attempt in range(attempts):
            # Tier 2 teardown: same stop-event budget as _handshake — a stop
            # landing mid-cycle must not pay for another attempt (or the
            # reconnect+resend below, which _handshake's guard now bounds).
            if self._stop_event.is_set():
                return False
            msg = build_activate(
                msg_id, cartridge, intensity, duration
            )  # SAME id on retries
            self._logger.debug(  # per-attempt detail: debug, as in _handshake
                "activate %s sent (cartridge %s, attempt %d/%d)",
                msg_id,
                cartridge,
                attempt + 1,
                attempts,
            )
            if not self._write(msg):
                # Write-side link failure (_write already disconnected):
                # same reconnect+resend recovery as the read-side dead link
                # below — _write's contract is that callers fall through to
                # their reconnect paths. Dropping here would be sticky: the
                # engine latched the scene before sending.
                dead_link = True
                break
            resp = self._wait_for(_ACK_NACK, self._timeout_s, msg_id)
            if resp is None:
                if self._transport is None:
                    # Link died mid-wait (_wait_for disconnected): burn no
                    # more attempts on it — fall through to reconnect+resend.
                    dead_link = True
                    break
                continue  # timeout: retry with the same id
            if resp.get("type") == "ack":
                self._logger.info("activate %s acknowledged", msg_id)
                return True
            self._logger.warning(
                "device NACKed activate %s: %s", msg_id, nack_error_code(resp)
            )
            return False  # NACK is definitive: never retried
        if dead_link:
            # Covers both link-loss causes (write failed above; read died
            # mid-wait); each names its own cause in the warning before.
            self._logger.warning("activate %s: device link lost; reconnecting", msg_id)
        else:
            self._logger.warning(
                "activate %s timed out after %d attempts; reconnecting",
                msg_id,
                attempts,
            )
        self._reconnect()
        if not self._connected:
            self._logger.warning(
                "giving up on activate %s (cartridge %s): reconnect failed",
                msg_id,
                cartridge,
            )
            return False
        resend_id = self._ids.next()
        msg = build_activate(resend_id, cartridge, intensity, duration)  # FRESH id
        self._logger.info("activate %s resent after reconnect", resend_id)
        if not self._write(msg):
            self._logger.warning(
                "giving up on activate %s (cartridge %s)", msg_id, cartridge
            )
            return False
        resp = self._wait_for(_ACK_NACK, self._timeout_s, resend_id)
        if resp is not None and resp.get("type") == "ack":
            self._logger.info("resent activate %s acknowledged", resend_id)
            return True
        if resp is not None:
            self._logger.warning(
                "device NACKed resent activate %s: %s", resend_id, nack_error_code(resp)
            )
            return False
        self._logger.warning(
            "giving up on activate %s (cartridge %s) after resend", msg_id, cartridge
        )
        return False

    def _send_heartbeat(self) -> None:
        msg = build_heartbeat(self._ids.next())
        self._logger.debug("heartbeat %s sent", msg["id"])
        if not self._write(msg):
            return
        resp = self._wait_for(_HB_RESPONSE, self._timeout_s, msg["id"])
        if resp is None:
            self._logger.warning(
                "heartbeat %s timed out; marking device disconnected", msg["id"]
            )
            self._disconnect()
        else:
            self._logger.debug("heartbeat %s acknowledged", msg["id"])

    def _write(self, msg) -> bool:
        if self._transport is None:
            # Disconnected mid-cycle (e.g. _wait_for's read-error path):
            # callers fall through to their reconnect paths instead of
            # dereferencing None — AttributeError would escape _IO_ERRORS.
            return False
        try:
            self._transport.write_line(to_wire(msg))
            return True
        except _IO_ERRORS as exc:
            self._logger.warning("send failed for %s: %s", msg.get("id"), exc)
            self._disconnect()
            return False

    def _wait_for(self, wanted_types, timeout_s, msg_id=None):
        """Wait up to timeout_s for a message whose type is in wanted_types.

        When msg_id is given, the message must echo that id. Unparsable and
        mismatched lines are logged and skipped — the connection survives
        (Review Focus #5). Returns the parsed message, or None on timeout.
        """
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline and not self._stop_event.is_set():
            if self._transport is None:
                return None
            try:
                line = self._transport.read_line(_READ_POLL_S)
            except _IO_ERRORS as exc:
                self._logger.warning("device read failed: %s", exc)
                self._disconnect()
                return None
            if line is None:
                continue
            msg = parse_message(line)
            if msg is None:
                self._logger.debug("ignoring unparsable device line; connection kept")
                continue
            if msg.get("type") not in wanted_types:
                continue
            if msg_id is not None and msg.get("id") != msg_id:
                self._logger.debug(
                    "ignoring unsolicited %r while waiting for %s",
                    msg.get("type"),
                    msg_id,
                )
                continue
            return msg
        return None
