# Device Controller (App-Side Serial) Design

**Issue:** #19 — Device Controller: ESP32 serial communication (connection, encoding, retries, ACK)
**Contract:** `docs/hardware/PROTOCOL.md` v1.0 (binding — this design implements it, it does not change it)
**Date:** 2026-12-13 · **Status:** approved in conversation (approach A)

## Intent and why

`app/device/serial_controller.py` is a 16-line stub (logger + crash reporter only); bootstrap even carries a placeholder `ScentTriggered` subscription marked *"Remove when the device controller subscribes for real"* (bootstrap.py:149-159). Phase 1's remaining criteria — "ESP32 receives commands", "Diffuser activates correctly" — are blocked on this. The user has no ESP32 hardware yet, so the design must make the whole path verifiable today: a **simulation transport** plus a **fake transport for tests**. This issue also unblocks #20 (firmware can be loopback-tested against the real controller), #28 (simulation-mode toggle), and #29 (hardware-simulation tests).

## Goals

1. `ScentTriggered` events become protocol-correct `activate` messages on the wire (real port or simulated): scent → cartridge id, intensity float 0.0–1.0 → int 0–100 (%), duration float seconds.
2. Serial I/O never blocks the AI thread: one background **port thread** owns the connection; the bus subscriber only enqueues (the EventBus dispatches subscribers synchronously — established in the SS-011 review).
3. **Handshake gate**: `hello` is sent first; no other command goes out until `hello_response` reports `status == "ready"` (PROTOCOL.md).
4. **Reliability per PROTOCOL.md**: 1 s response timeout → up to 3 retries → reconnect attempt → report error. ACK/NACK correlated by message id.
5. **Heartbeat** every `protocol.heartbeat_seconds` (default 5) while connected.
6. **Simulation mode** (`simulation: true`): a simulated transport answers `hello_response` + `ack` to everything and logs every transaction — the full pipeline verifiable without hardware.
7. **Config**: protocol tuning keys + simulation flag, drift-guarded (SS-008 D2: `config.yaml` and `DEFAULT_CONFIG` change in the same commit).

## Non-goals

- ESP32 firmware itself (#20) — but this design fixes the vocabulary the firmware must adopt (below).
- `status` / `reset` commands and the full device-state machine (BOOTING/INITIALIZING/READY/BUSY/ERROR): deferred. READY is trusted from `hello_response`; state tracking returns with #20/#28 if needed.
- `stop` command: no app-side producer exists yet (no UI); the firmware timer owns diffusion duration.
- Event-bus thread safety (#27) — the controller's queue is its own; no bus changes.
- UI work (#28), wireless transports, reconnect daemon beyond per-command retry semantics.

## Anti-goals

- Never block the AI/capture thread on serial I/O.
- Never change PROTOCOL.md — it is the contract.
- No new dependencies: `pyserial==3.5` is already in requirements.txt.
- CI tests must never open a real serial port (fake/simulated transports only).
- No coupling of device vocabulary to decision-engine internals beyond the explicit mapping table.

## Constraints

- Python 3.12; stdlib + pyserial + existing house deps; house patterns (`Logger`, `EventBus`, bootstrap wiring, threading model, `ConfigLoader` validation style).
- Config drift guard: `test_shipped_config_matches_defaults` stays green.
- Port-thread ownership: the connection lives on exactly one thread; the bounded command queue is the only cross-thread channel (house guidance: `queue.Queue` + locks for shared state).
- Every transaction logged with its message id (PROTOCOL.md Logging section).

## Approaches (considered)

- **A. Threaded controller + injectable transport (chosen — user approved).** Bus subscriber enqueues; one port thread sends, correlates ACKs, retries, heartbeats, reconnects. Transport is injectable (pyserial default, simulated per config, fake in tests).
- **B. Blocking serial work in the subscriber callback** — rejected: stalls the AI thread (synchronous bus dispatch), violates the house threading model.
- **C. asyncio rewrite** — rejected: no asyncio anywhere in the house; threads are the established pattern.

## Design

### Module structure

- `app/device/protocol.py` — pure, testable protocol layer: message builders (`hello`, `activate`), parsers for `hello_response` / `ack` / `nack` / `heartbeat_response`, the stable error-code constants, and the monotonic message-id counter (`cmd-N` per PROTOCOL examples). No I/O.
- `app/device/transport.py` — transport boundary: `SerialTransport` (pyserial, 115200 8N1 per PROTOCOL.md), `SimulatedTransport` (canned `hello_response` ready + `ack` for every command, logs everything), both exposing the same minimal read/write/close interface.
- `app/device/serial_controller.py` — `SerialController`: subscribes to `ScentTriggered`, owns the port thread, command queue, handshake gate, retry/reconnect loop, heartbeat timer, and transaction logging.

### Vocabulary decision (settled here)

Cartridge ids are the decision engine's scent names in snake_case: `pine`, `cold_mint`, `petrichor`, `sea_breeze`, `smoke`. The firmware (#20) adopts this vocabulary — one source of truth, no doc-code drift. (`SCENT_CARTRIDGES.md`'s "Cold Air"/"Wood Smoke" are universal-library examples, not the Phase 1 mapping; a docs pass can reconcile later.) An unmapped scent name → warning log, nothing sent.

### Conversions (controller-owned)

- `intensity`: `round(float * 100)` → int 0–100.
- `duration`: float seconds passed through as a JSON number (PROTOCOL example shows `2`; firmware #20 consumes numbers).
- `timestamp`: ISO-8601 UTC per message.

### Lifecycle & thread model

- Constructor takes `(event_bus, config=None, logger=None, transport=None)` — house signature; `transport` injectable for tests, `None` selects real-or-simulated from config.
- `start()` launches the port thread; `stop()` shuts it down cleanly (bootstrap/main wiring per house convention).
- Port-thread loop: send next queued command when no ACK is pending → read lines with a short timeout → correlate by id → resolve/retry → heartbeat when due → reconnect when the connection drops.
- Command queue is bounded (suggested 32); on overflow drop the oldest pending command with a warning (scent events are perishable; a stale scent is worse than a dropped one).
- Per-command semantics exactly per PROTOCOL.md: timeout → retry (≤ `protocol.retries`) → reconnect → report error. Fire-and-forget to callers: the bus subscriber never waits.

### Config (pinned names)

- `serial_port` stays top-level (existing key, existing validation).
- New top-level `simulation: false` (bool) — matches #28's "Enable simulation mode" wording.
- New `protocol:` section per PROTOCOL.md's own example, minus version (version ships with code as a module constant, not user config): `timeout_ms: 1000`, `retries: 3`, `heartbeat_seconds: 5`.
- Validation in house style: bool check, positive numbers, `enter`-style cross-checks where relevant; drift-guarded.

## Success criteria

1. A `ScentTriggered` event produces a protocol-correct `activate` on the wire (fake or simulated transport), with correct conversions and a logged id.
2. No command precedes a successful handshake (`status == "ready"`).
3. Timeout → retry → reconnect → error-report behavior is unit-testable with a fake transport (no real port).
4. ACK/NACK correlate by id; every transaction logged with its id.
5. Heartbeat fires on the configured interval while connected.
6. `simulation: true` runs the whole path with zero hardware.
7. Full suite + lint green; CI never opens a real serial port.

## Left to the builder (plan phase)

- Exact port-thread loop structure and queue mechanics.
- Fake-transport design for tests (scripted responses, timeout injection).
- Bootstrap wiring details (placeholder subscription removal) following house convention.
- Log message wording.