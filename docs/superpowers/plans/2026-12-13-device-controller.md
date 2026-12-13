# Device Controller Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the 16-line `SerialController` stub with a real app-side serial device layer per PROTOCOL.md v1.0 — handshake, activate commands, ACK/NACK, retries, heartbeat, and a simulation mode verifiable without hardware.

**Architecture:** A pure protocol module (message builders/parsers) sits under a transport boundary (pyserial real, canned simulated, scripted fake in tests); `SerialController` subscribes to `ScentTriggered`, converts events to protocol messages, and owns exactly one background port thread that never blocks the AI thread.

**Tech Stack:** Python 3.12; stdlib (`queue`, `threading`, `json`, `time`) + `pyserial` (already in requirements); no new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-13-device-controller-design.md` (approved 2026-12-13)

**Branch:** `feat/device-controller` (design doc committed `72bb67c`). Do not work on main.

## Global Constraints

- Python 3.12; stdlib + pyserial only for this feature; no new dependencies.
- **CI tests must never open a real serial port** — fake/simulated transports only.
- **Wire framing (pinned here — PROTOCOL.md does not specify framing):** newline-delimited JSON; every message is one compact JSON object followed by `\n`. Firmware (#20) must match.
- Timestamps in messages: ISO-8601 UTC with `Z` suffix.
- Config drift guard (SS-008 D2): `config.yaml` and `DEFAULT_CONFIG` change in the same commit; `test_shipped_config_matches_defaults` stays green.
- Every task ends with the full suite green: `.venv/Scripts/python -m pytest -p no:cacheprovider` and lint: `.venv/Scripts/python -m ruff check app tests` (repo baseline 88 pre-existing errors — zero NEW; changed files at or below their HEAD count).
- Known parked flake: `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency` (<1 ms assertion, intermittent under load). If it fails in a loaded run, verify in isolation and report by name — do not silently fix.
- **Timing-test discipline** (the parked flake's lesson): tests assert on COUNTS (attempts, sends, drops), not wall-clock elapsed times; injected timeouts use ≥10× generous margins over the loop's poll interval.
- House patterns: `Logger` via `app.logger`, `EventBus` string-name subscribe/publish, `ConfigLoader` validation style (`ConfigError`), bounded `queue.Queue` + locks for shared state, single owner thread per resource.

## Review Focus

The five input classes the spec implies but no single test pins alone; each is pinned by the named test in the owning task:

1. **Unmapped scent name** (scene_mappings config can map any scent string): warning logged, nothing sent, queue untouched. Pinned by T4 `test_unmapped_scent_warns_and_enqueues_nothing`.
2. **Scent-event burst beyond queue capacity**: oldest pending command dropped with a warning; the subscriber never blocks. Pinned by T4 `test_overflow_drops_oldest_with_warning`.
3. **Device that never ACKs** (timeout per command): same-id retries → reconnect → one resend → error report; the queue keeps accepting new commands. Pinned by T5 `test_timeout_retries_then_reconnects_then_resends`.
4. **Device not ready at handshake** (`hello_response` status `"booting"`): no activate ever leaves; handshake retried lazily on a later command. Pinned by T5 `test_booting_device_gates_commands`.
5. **Garbage line on the wire**: invalid JSON is logged/reported as `invalid_json` and the connection survives. Pinned by T3 `test_simulated_transport_nacks_invalid_json` (protocol side: T2 `test_parse_message_rejects_garbage`).

---

## Task 1: Config — protocol section + simulation flag

**Files:**
- Modify: `config/loader.py` (DEFAULT_CONFIG + `_validate`)
- Modify: `config.yaml`
- Test: `tests/unit/config/test_loader.py`

**Interfaces:**
- Consumes: nothing (foundation).
- Produces: config keys read by later tasks — top-level `simulation` (bool, default `False`) and section `protocol` = `{"timeout_ms": 1000, "retries": 3, "heartbeat_seconds": 5}`; `serial_port` unchanged (top-level, string|null).

- [ ] **Step 1: Write the failing tests**

In `tests/unit/config/test_loader.py`, follow the file's existing validation-test style:

```python
def test_protocol_defaults_present():
    cfg = ConfigLoader().load()
    assert cfg["simulation"] is False
    assert cfg["protocol"] == {"timeout_ms": 1000, "retries": 3, "heartbeat_seconds": 5}

@pytest.mark.parametrize("bad", [
    {"simulation": "yes"},
    {"protocol": {"timeout_ms": 0}},
    {"protocol": {"retries": -1}},
    {"protocol": {"heartbeat_seconds": 0}},
    {"protocol": {"timeout_ms": "fast"}},
])
def test_protocol_validation_rejects_bad(bad, tmp_path):
    # write the bad overlay the way the file's existing negative tests do,
    # then: with pytest.raises(ConfigError) as ei: ... ; assert the key name appears in str(ei.value)
```

(Mirror the existing overlay-writing helper in that file; the exact mechanism is the file's own convention.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/config/test_loader.py -q`
Expected: FAIL — `KeyError: 'simulation'` / `'protocol'` (keys not yet in defaults).

- [ ] **Step 3: Implement**

`config/loader.py` — add to `DEFAULT_CONFIG` (top level, next to `serial_port`):

```python
"simulation": False,
"protocol": {"timeout_ms": 1000, "retries": 3, "heartbeat_seconds": 5},
```

Add validation in the house style (raise `ConfigError` naming the offending key): `simulation` must be `bool`; `protocol.timeout_ms` number > 0; `protocol.retries` int >= 0; `protocol.heartbeat_seconds` number > 0. Deep-merge overlay behavior stays as-is.

`config.yaml` — add the same keys in the same commit (drift guard):

```yaml
simulation: false  # true = simulated device transport (no hardware)
protocol:
  timeout_ms: 1000
  retries: 3
  heartbeat_seconds: 5
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/config/test_loader.py -q` and the drift guard `-k test_shipped_config_matches_defaults`
Expected: PASS both.

- [ ] **Step 5: Full-suite gate + commit**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider -q` and `.venv/Scripts/python -m ruff check app tests`
Expected: suite green (parked flake by name if it fires); lint zero new.

```bash
git add config/loader.py config.yaml tests/unit/config/test_loader.py
git commit -m "feat(config): device protocol section + simulation flag

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- config/loader.py config.yaml tests/unit/config/test_loader.py
```

---

## Task 2: Protocol layer — pure message builders/parsers

**Files:**
- Create: `app/device/protocol.py`
- Test: `tests/unit/device/test_protocol.py` (create `tests/unit/device/` with `__init__.py` if the tree needs it — mirror sibling test packages)

**Interfaces:**
- Consumes: nothing (pure).
- Produces (exact names/signatures used by T5):
  - `PROTOCOL_VERSION = "1.0"`
  - `ERROR_CODES`: frozenset of the nine PROTOCOL.md codes.
  - `class MessageIds`: `.next() -> str` yielding `"cmd-1"`, `"cmd-2"`, ... (monotonic, thread-safe via `itertools.count`).
  - `build_hello(message_id: str, client: str = "SceneSense") -> dict` — `{id, type:"hello", payload:{client, version:PROTOCOL_VERSION}, timestamp}`.
  - `build_activate(message_id: str, cartridge: str, intensity: int, duration: float) -> dict` — `{id, type:"activate", payload:{cartridge, intensity, duration}, timestamp}`.
  - `build_heartbeat(message_id: str) -> dict` — `{id, type:"heartbeat"}` (minimal, per PROTOCOL example — no payload/timestamp).
  - `to_wire(msg: dict) -> str` — compact JSON + `"\n"`.
  - `parse_message(line: str) -> dict | None` — `None` on invalid JSON or non-dict JSON.
  - `iso_timestamp() -> str` — `datetime.now(timezone.utc)` ISO-8601 with `Z` suffix.
  - `is_hello_ready(msg) -> bool` — `type == "hello_response"` and `payload.status == "ready"`.
  - `ack_matches(msg, message_id) -> bool`, `nack_matches(msg, message_id) -> bool`, `nack_error_code(msg) -> str | None`.

- [ ] **Step 1: Write the failing tests**

```python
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
    assert m == {"id": "cmd-7", "type": "activate",
                 "payload": {"cartridge": "pine", "intensity": 35, "duration": 2.0},
                 "timestamp": m["timestamp"]}

def test_build_heartbeat_is_minimal():
    assert build_heartbeat("cmd-9") == {"id": "cmd-9", "type": "heartbeat"}

def test_to_wire_is_newline_delimited_json():
    w = to_wire(build_heartbeat("cmd-9"))
    assert w.endswith("\n") and "\n" not in w[:-1]
    assert parse_message(w) == {"id": "cmd-9", "type": "heartbeat"}

def test_parse_message_rejects_garbage():   # Review Focus #5 (protocol side)
    assert parse_message("not json{") is None
    assert parse_message("[1,2]") is None

def test_response_helpers():
    assert is_hello_ready({"type": "hello_response", "payload": {"status": "ready"}})
    assert not is_hello_ready({"type": "hello_response", "payload": {"status": "booting"}})
    assert ack_matches({"type": "ack", "id": "cmd-1"}, "cmd-1")
    assert not ack_matches({"type": "ack", "id": "cmd-1"}, "cmd-2")
    assert nack_matches({"type": "nack", "id": "cmd-1"}, "cmd-1")
    assert nack_error_code({"type": "nack", "payload": {"error": "busy"}}) == "busy"
    assert nack_error_code({"type": "ack"}) is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/device/test_protocol.py -q`
Expected: FAIL/ERROR — module `app.device.protocol` does not exist.

- [ ] **Step 3: Implement `app/device/protocol.py`**

Pure functions/classes exactly per the Produces block. `iso_timestamp`: `datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")`. `parse_message`: `json.loads` in try/except; return `None` on `JSONDecodeError` or non-dict result. No I/O, no logging in this module.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/device/test_protocol.py -q`
Expected: PASS.

- [ ] **Step 5: Full-suite gate + commit**

```bash
git add app/device/protocol.py tests/unit/device/
git commit -m "feat(device): pure protocol layer — builders, parsers, message ids

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- app/device/protocol.py tests/unit/device/
```

---

## Task 3: Transports — pyserial real + canned simulated

**Files:**
- Create: `app/device/transport.py`
- Test: `tests/unit/device/test_transport.py`

**Interfaces:**
- Consumes: T2 `parse_message`, `build_hello_response`-shaped dicts built inline here (the simulated device is 15 lines; do NOT add builders to protocol.py for responses — the firmware owns those).
- Produces (used by T5): duck-typed transport interface —
  - `write_line(line: str) -> None`
  - `read_line(timeout: float) -> str | None` (None on timeout/close)
  - `close() -> None`
  - `is_open -> bool` (property)
  - `SerialTransport(port: str, baudrate: int = 115200, serial_factory=None)` — opens on construction; `serial_factory` defaults to `serial.Serial` (injected in tests, never a real port in CI).
  - `SimulatedTransport()` — in-memory canned device.

- [ ] **Step 1: Write the failing tests**

```python
def test_simulated_hello_returns_ready():
    t = SimulatedTransport()
    t.write_line(to_wire(build_hello("cmd-1")))
    resp = parse_message(t.read_line(0.2))
    assert is_hello_ready(resp) and resp["id"] == "cmd-1"

def test_simulated_activate_returns_ack_same_id():
    t = SimulatedTransport()
    t.write_line(to_wire(build_activate("cmd-2", "pine", 35, 2.0)))
    resp = parse_message(t.read_line(0.2))
    assert ack_matches(resp, "cmd-2")

def test_simulated_heartbeat_returns_heartbeat_response():
    t = SimulatedTransport()
    t.write_line(to_wire(build_heartbeat("cmd-3")))
    resp = parse_message(t.read_line(0.2))
    assert resp == {"id": "cmd-3", "type": "heartbeat_response"}

def test_simulated_transport_nacks_invalid_json():   # Review Focus #5
    t = SimulatedTransport()
    t.write_line("garbage{")
    resp = parse_message(t.read_line(0.2))
    assert nack_matches(resp, resp["id"]) and nack_error_code(resp) == "invalid_json"

def test_simulated_read_line_timeout_returns_none():
    t = SimulatedTransport()
    assert t.read_line(0.05) is None

def test_serial_transport_uses_injected_factory_and_sets_timeout():
    class FakeSerial:
        def __init__(self, port, baudrate, timeout):
            self.port, self.baudrate, self.timeout = port, baudrate, timeout
            self.queue = [b'{"id":"cmd-1","type":"ack"}\n']
        def readline(self): return self.queue.pop(0) if self.queue else b""
        def close(self): pass
        @property
        def is_open(self): return True
    created = {}
    def factory(port, baudrate=None, timeout=None):
        created["args"] = (port, baudrate, timeout)
        return FakeSerial(port, baudrate, timeout or 0)
    t = SerialTransport("COM3", serial_factory=factory)
    assert created["args"] == ("COM3", 115200, 0)
    assert t.read_line(0.3).endswith("}\n")
    assert t.is_open
    t.close(); assert not t.is_open
```

(Adapt the FakeSerial call-signature to whatever `SerialTransport`'s constructor actually passes — keep `serial_factory` injectable; the assertion on `(port, baudrate, timeout)` documents 115200 8N1 per PROTOCOL.md.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/device/test_transport.py -q`
Expected: ERROR — `app.device.transport` does not exist.

- [ ] **Step 3: Implement `app/device/transport.py`**

- `SerialTransport.__init__`: `self._ser = (serial_factory or serial.Serial)(port, baudrate, timeout=0)`; `is_open` reflects `self._ser` presence/closed state.
- `SerialTransport.read_line(timeout)`: set `self._ser.timeout = timeout`, `line = self._ser.readline()`; return decoded `str` (utf-8, `errors="replace"`) or `None` if empty.
- `SerialTransport.write_line(line)`: encode utf-8, `self._ser.write(...)`; `close()` closes and flips state.
- `SimulatedTransport`: `collections.deque` of pending responses + a `threading.Lock` + small sleep-poll in `read_line` until deadline (0.01 s polls). `write_line` parses via `parse_message`: `None` → queue `{"id": <parsed-or-synthetic>, "type": "nack", "payload": {"error": "invalid_json"}}` (use `"cmd-0"` as the synthetic id when the line is unparseable); `type == "hello"` → queue `{"id": m["id"], "type": "hello_response", "payload": {"device": "ESP32", "firmware": "1.0.0", "status": "ready"}}`; `"heartbeat"` → `{"id": m["id"], "type": "heartbeat_response"}`; anything else with a parsable id → `{"id": m["id"], "type": "ack"}`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/device/test_transport.py -q`
Expected: PASS.

- [ ] **Step 5: Full-suite gate + commit**

```bash
git add app/device/transport.py tests/unit/device/test_transport.py
git commit -m "feat(device): serial + simulated transports behind one interface

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- app/device/transport.py tests/unit/device/test_transport.py
```

---

## Task 4: Controller core — mapping, conversion, bounded queue

**Files:**
- Modify: `app/device/serial_controller.py`
- Test: `tests/unit/device/test_serial_controller.py`

**Interfaces:**
- Consumes: T2 (`MessageIds` not yet — the port thread in T5 stamps ids at send time), T1 config keys (`protocol`, `simulation`, `serial_port`).
- Produces (used by T5/T6):
  - `SCENT_TO_CARTRIDGE = {"Pine": "pine", "ColdMint": "cold_mint", "Petrichor": "petrichor", "SeaBreeze": "sea_breeze", "Smoke": "smoke"}` (module constant — the vocabulary decision settled in the design).
  - `SerialController(event_bus, config=None, logger=None, transport=None)` — subscribes `"ScentTriggered"` to `on_scent_triggered` in `__init__`; `transport=None` selects `SimulatedTransport` when `config["simulation"]` is truthy, else `None` (thread construction deferred to T5).
  - `on_scent_triggered(data: dict) -> None` — converts and enqueues `(cartridge, intensity, duration)` tuples; never blocks, never raises.
  - `QUEUE_MAX = 32` (module constant).

- [ ] **Step 1: Write the failing tests**

Define the fixture in the test file (mirror `tests/unit/decision/test_decision_engine.py` house style: real `EventBus`, recording stub logger, publish via the bus):

```python
def _cfg(**over):
    base = {"serial_port": None, "simulation": True,
            "protocol": {"timeout_ms": 1000, "retries": 3, "heartbeat_seconds": 5}}
    base.update(over); return base

def test_known_scent_converts_and_enqueues(make_bus_engine):
    # bus.publish("ScentTriggered", {"scene":"Forest","scent":"Pine","intensity":0.35,"duration":2.0,"timestamp":...})
    # assert engine._queue.qsize() == 1
    # assert engine._queue.get_nowait() == ("pine", 35, 2.0)
    ...

def test_unmapped_scent_warns_and_enqueues_nothing():   # Review Focus #1
    # publish scent "Sparkle"; assert queue empty and any("Sparkle" in w for w in spy.warnings)

def test_overflow_drops_oldest_with_warning():   # Review Focus #2
    # publish 32 distinct mapped scents, then one more;
    # assert qsize == 32, oldest dropped (first get_nowait is the SECOND scent published), warning mentions dropped/overflow

def test_intensity_rounds_and_clamps():
    # intensity 0.354 -> 35; 1.0 -> 100; (0.0 -> 0)
```

(Reuse the house test fixture style from `tests/unit/decision/test_decision_engine.py`: real `EventBus`, recording stub logger, publish on the bus.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/device/test_serial_controller.py -q`
Expected: FAIL — current stub has no `on_scent_triggered`, no `_queue`, wrong constructor signature.

- [ ] **Step 3: Implement the core**

Replace the stub class: `__init__(event_bus, config=None, logger=None, transport=None)` per house signature; keep the crash-reporter line only if still wanted (design: the stub's logger/crash-reporter behavior is superseded — drop the crash-reporter wiring, note it in the commit message body). Store `self._config`, `self._queue = queue.Queue(maxsize=QUEUE_MAX)`, `self._logger`; subscribe: `event_bus.subscribe("ScentTriggered", self.on_scent_triggered)`. `on_scent_triggered(data)`: validate `isinstance(data, dict)` and required keys (else warning, return); map `data["scent"]` via `SCENT_TO_CARTRIDGE` (unmapped → warning naming the scent, return); `intensity = max(0, min(100, round(float(data["intensity"]) * 100)))`; `duration = float(data["duration"])`; enqueue — on `queue.Full`: `get_nowait()` (discard oldest), warning "dropped oldest scent command", then `put_nowait`. No I/O, no thread work in this task.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/device/test_serial_controller.py -q`
Expected: PASS.

- [ ] **Step 5: Full-suite gate + commit**

```bash
git add app/device/serial_controller.py tests/unit/device/test_serial_controller.py
git commit -m "feat(device): controller core — scent mapping, conversions, bounded queue

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- app/device/serial_controller.py tests/unit/device/test_serial_controller.py
```

---

## Task 5: Port thread — handshake gate, retries, heartbeat, lifecycle

**Files:**
- Modify: `app/device/serial_controller.py`
- Test: `tests/unit/device/test_serial_controller.py` (extend)

**Interfaces:**
- Consumes: T2 builders/parsers/`MessageIds`/`iso_timestamp`, T3 transports, T4 queue, T1 config (`protocol.timeout_ms`, `protocol.retries`, `protocol.heartbeat_seconds`).
- Produces (used by T6): `start() -> None` (idempotent; launches daemon thread), `stop() -> None` (idempotent; sets stop event, joins ≤2 s, closes transport), and the disabled-device rule: when `simulation` is falsy and `serial_port` is null/empty, `start()` logs one warning ("device disabled: no serial_port configured") and launches no thread; `on_scent_triggered` then warns once and drops (no enqueue).

**Pinned semantics (tests assert counts, not wall-clock):**
- Lazy connect: the thread opens the transport + handshake on first need, not in `start()`.
- Handshake: `build_hello` → expect `is_hello_ready` within `timeout_ms` per attempt, up to `retries` retries (same-id not applicable — hello gets a fresh id per attempt); not-ready response or timeout counts as a failed attempt; all attempts fail → disconnected, warning logged; retried lazily on the next queued command.
- Command send: build `activate` with a fresh `MessageIds` id; wait for `ack_matches` (success) / `nack_matches` (failure — log `nack_error_code`, do NOT retry NACKs, they are definitive); on timeout retry with the SAME id, up to `retries` retries (initial + retries sends total); then one reconnect attempt (close, reopen, re-handshake); if reconnect succeeds resend ONCE (fresh id); if that fails → warning "giving up on <id>" and drop.
- Heartbeat: while connected and no command pending, send `build_heartbeat` when `heartbeat_seconds` elapsed since the last one; expect `heartbeat_response` (same timeout); failure → mark disconnected (lazy reconnect next loop). Heartbeat traffic logs at DEBUG (commands/responses at INFO) to avoid 17k lines/day.
- Logging: every sent/received message logged with its id (PROTOCOL.md Logging).
- Transport/read exceptions → mark disconnected; loop continues (device may be replugged).

- [ ] **Step 1: Write the failing tests**

Test-file helpers (define here): scriptable `FakeTransport(script)` where each entry is what `read_line` returns for the next exchange (e.g. `[ready_hello(), ack("cmd-1")]`), `None` entries simulate timeouts; records `written` lines. Helper constructors `ready_hello(msg_id)`, `ack(msg_id)`, `nack(msg_id, code)`, `hb_response(msg_id)` via protocol builders/dicts, plus a `make_controller_with_fake` factory (real EventBus + controller with the fake injected). Config for tests: `protocol = {"timeout_ms": 100, "retries": 1, "heartbeat_seconds": 0.2}` — generous margins over the loop's 0.05 s poll; assertions on counts (`len(fake.written)`, reconnect calls), never elapsed time.

```python
def test_happy_path_handshake_then_activate(make_controller_with_fake):
    # start(); publish ScentTriggered Pine; wait until fake saw activate (poll loop with deadline, e.g. 2 s)
    # assert written[0] is hello, written[1] cartridge "pine", intensity 35, duration 2.0
    # assert a "Scent triggered"/"ack" INFO log line exists mentioning cmd id

def test_timeout_retries_then_reconnects_then_resends():   # Review Focus #3
    # script: ready hello, then NO acks ever; retries=1
    # assert: hello once; activate sent 1 + 1 retry = 2 times (same id); one reconnect (transport reopened + hello again); one resend with fresh id; final "giving up" warning; queue still accepts a later command

def test_nack_is_definitive_no_retry():
    # script: ready hello, nack(cmd, "busy")
    # assert activate sent exactly once; warning logged with error code "busy"; no reconnect

def test_booting_device_gates_commands():   # Review Focus #4
    # script: hello_response status "booting" (repeats); then a later start with ready hello
    # assert: no activate written while booting; after device becomes ready (fake swaps script), activate flows

def test_heartbeat_fires_while_idle():
    # connect, no commands; heartbeat_seconds small (0.2); poll 1.5 s
    # assert >= 2 heartbeats written (count-based, generous margin)

def test_stop_is_idempotent_and_joins():
    # start(); stop(); stop(); assert thread not alive, transport closed
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/device/test_serial_controller.py -q`
Expected: FAIL — `start`/`stop` missing or no thread behavior.

- [ ] **Step 3: Implement the port thread**

Structure (the algorithm is pinned here; naming/structure within it is the implementer's):
- `start()`: guard double-start; if disabled-device rule applies, warn once and return; else create transport if `self._transport is None` (simulation → `SimulatedTransport()`, else `SerialTransport(self._config["serial_port"])` — construction failure is caught: warning, stay disconnected) and launch `threading.Thread(target=self._run, daemon=True)`.
- `_run()`: `while not self._stop_event.is_set():` — (1) if not connected: try connect+handshake when the queue is non-empty (lazy), else sleep ~0.1 s; (2) if connected: if no command in flight and queue non-empty → dequeue, send (retry/reconnect/resend per pinned semantics); (3) read one line with ~0.05 s timeout, correlate by id against the pending command or heartbeat (log INFO; NACK → log + drop, no retry); (4) heartbeat timer check (idle only); (5) transport exceptions → disconnect.
- `stop()`: set event, join(timeout=2), close transport; idempotent.
- Disabled-device rule per Produces block (one warning; `on_scent_triggered` drops with a one-time warning flag).

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/device/test_serial_controller.py -q`
Expected: PASS (run twice — timing tests must be stable).

- [ ] **Step 5: Full-suite gate + commit**

```bash
git add app/device/serial_controller.py tests/unit/device/test_serial_controller.py
git commit -m "feat(device): port thread — handshake gate, retries, reconnect, heartbeat

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- app/device/serial_controller.py tests/unit/device/test_serial_controller.py
```

---

## Task 6: Bootstrap wiring + end-to-end integration test

**Files:**
- Modify: `app/bootstrap.py` (initialize_device ~line 293; placeholder subscription ~lines 149-159)
- Modify: `app/main.py` ONLY IF a shutdown path exists that must call `device.stop()` (read it first; follow house convention)
- Test: `tests/integration/test_device_pipeline.py` (create; mirror existing integration-test conventions)

**Interfaces:**
- Consumes: T5 `SerialController(event_bus, config, logger, transport)` + `start()`/`stop()`; T1 config keys.
- Produces: running app with `simulation: true` completes `ScentTriggered → activate on wire → ack logged` with zero hardware.

- [ ] **Step 1: Write the failing integration test**

```python
def test_scent_event_reaches_simulated_device_end_to_end():
    # Build the real pieces the way bootstrap does (real EventBus, real config dict with
    # simulation=True, controller with default transport), controller.start()
    # bus.publish("ScentTriggered", {"scene": "Rain", "scent": "Petrichor",
    #                                 "intensity": 0.45, "duration": 3.0, "timestamp": ...})
    # poll (deadline 2 s, count-based assertions) until the SimulatedTransport received an
    # activate with cartridge "petrichor", intensity 45, duration 3.0
    # assert an INFO log line shows the ack correlation; controller.stop()
```

Expose what the test needs from the transport WITHOUT test-only production code: the controller keeps `self._transport`; the test reads received lines via a recording wrapper the TEST defines (a small subclass/decorator in the test file around `SimulatedTransport`), or asserts via the controller's log spy — prefer the test-side recording wrapper (no production seam).

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/integration/test_device_pipeline.py -q`
Expected: FAIL — bootstrap still constructs the stub (no `start()`), or placeholder subscription conflicts.

- [ ] **Step 3: Wire bootstrap**

- `initialize_device()`: construct `SerialController(self.event_bus, config=self.config, logger=self.logger)` (read how sibling modules receive config in this file and match); call `self.device.start()`.
- Delete the placeholder `ScentTriggered` subscription block and its "Remove when the device controller subscribes for real" comment (~lines 149-159) — the controller subscribes itself now.
- Shutdown: if `main.py`/bootstrap has a stop/finally path, call `self.device.stop()` there; if none exists, do not invent one — ledger note instead.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/integration/test_device_pipeline.py -q`, then the full suite.
Expected: PASS.

- [ ] **Step 5: Real-run sanity check (user machine, optional but cheap)**

Run `python -m app.main` with `simulation: true` in `config.yaml`, publish nothing / let capture run, confirm boot logs show the device controller started in simulation mode and no exceptions. Stop the app (by its own task/process id).

- [ ] **Step 6: Full-suite gate + commit**

```bash
git add app/bootstrap.py app/main.py tests/integration/test_device_pipeline.py
git commit -m "feat(device): wire controller into bootstrap; integration test

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- app/bootstrap.py app/main.py tests/integration/test_device_pipeline.py
```

---

## Post-plan notes (not steps)

- Firmware (#20) must adopt: newline-delimited JSON framing, the cartridge vocabulary (`pine`, `cold_mint`, `petrichor`, `sea_breeze`, `smoke`), `hello`/`heartbeat` response shapes, and the retry/timeout semantics this plan pins. Update the #20 issue body when this branch merges.
- `SCENT_CARTRIDGES.md`'s "Cold Air"/"Wood Smoke" naming is superseded by the design's vocabulary decision — a docs pass can reconcile.
- TASKS.md §9 (Device Controller) status flips to 🟢 when this merges; §12's stale test count can be refreshed in the same docs pass (parked user-call item).