"""Serial device controller (issue #19): ScentTriggered -> PROTOCOL.md activate commands.

This task's scope: the synchronous core — scent-to-cartridge mapping, unit
conversions, and the bounded command queue. The port thread (handshake,
retries, heartbeat) lands in the next task.
"""

import queue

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


class SerialController:
    def __init__(self, event_bus, config=None, logger=None, transport=None):
        self._config = config if config is not None else {}
        self._logger = logger or device_logger
        self._queue = queue.Queue(maxsize=QUEUE_MAX)
        self._simulation = bool(self._config.get("simulation", False))
        # Transport materialization happens in start() (side-effect-free ctor).
        self._transport = transport
        event_bus.subscribe("ScentTriggered", self.on_scent_triggered)

    def on_scent_triggered(self, data) -> None:
        """Bus subscriber (runs on the AI thread): convert and enqueue.

        Never blocks and never raises: bad events warn and drop; the bounded
        queue drops its oldest entry under a burst (Review Focus #1/#2).
        """
        if not isinstance(data, dict) or any(key not in data for key in _REQUIRED_KEYS):
            self._logger.warning("ScentTriggered event missing required keys; ignored: %r", data)
            return
        cartridge = SCENT_TO_CARTRIDGE.get(data["scent"])
        if cartridge is None:
            self._logger.warning("No cartridge mapping for scent %r; command dropped", data["scent"])
            return
        try:
            intensity = max(0, min(100, round(float(data["intensity"]) * 100)))
            duration = float(data["duration"])
        except (TypeError, ValueError):
            self._logger.warning("ScentTriggered event has non-numeric intensity/duration; ignored: %r", data)
            return
        self._enqueue((cartridge, intensity, duration))

    def _enqueue(self, command) -> None:
        try:
            self._queue.put_nowait(command)
        except queue.Full:
            try:
                self._queue.get_nowait()  # discard the oldest pending command
            except queue.Empty:  # pragma: no cover — Full implies non-empty
                pass
            self._logger.warning("Command queue full (%d); dropped oldest scent command", QUEUE_MAX)
            self._queue.put_nowait(command)