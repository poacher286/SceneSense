# SceneSense End-to-End Hardware Simulation Runbook

Runs the **full SceneSense pipeline** — screen → capture → CLIP recognition →
scene stabilizer → decision engine → serial wire → **real ESP32 firmware**
running in [Wokwi](https://wokwi.com/) → fan/valve LED outputs — against the
Wokwi-simulated device over RFC2217 serial forwarding.

## What this is / what this proves

This is the flow-understanding tool: every stage of the app driving the
unmodified firmware (`firmware/scenesense_esp32/`) end to end, with no
hardware on the desk.

**Evidence level: logic only.** Every claim here is about pin states, serial
responses, and app log lines in simulation. Issue #20 (ESP32 firmware +
hardware validation) **stays open** — the firmware has never run on a physical
board. This runbook makes **no electrical-safety or real-actuator claims**:
see the non-goals in [`simulation/wokwi/README.md`](../wokwi/README.md). A lit
simulated LED is not evidence that a real valve driver is electrically safe.

How the bridge works:

- The Wokwi VS Code extension can expose an **RFC2217 serial server** on
  `localhost:4000` (a local-only `wokwi.toml` line — step 3b below).
- The app's `serial_port` config accepts URL-form ports: `SerialTransport`
  opens them through pyserial's `serial_for_url` dispatcher (`socket://`,
  `rfc2217://`, …); plain `COM3`-style ports keep working unchanged.
- Nothing else changes — the app never learns it is talking to a simulator.

## One-time setup

Already present on the dev machine: `arduino-cli` + esp32 core 2.0.17 +
ArduinoJson 6.21.5, and the firmware build artifacts under
`simulation/wokwi/build/` (see Prerequisites in
[`simulation/wokwi/README.md`](../wokwi/README.md)).

Install what is missing (Windows/PowerShell):

```powershell
winget install Microsoft.VisualStudioCode
code --install-extension wokwi.wokwi-vscode
```

Then activate the extension: `F1` → **Wokwi: Request a new License** (free
account). Never paste the license value or any Wokwi token into a file,
commit, or chat message.

## Per run

### a. (Optional) Rebuild the firmware

Only if `firmware/` changed since the last build. From the **repository
root**:

```
arduino-cli compile --fqbn esp32:esp32:esp32 --output-dir simulation/wokwi/build firmware/scenesense_esp32
```

### b. Local-only `wokwi.toml` edit

Add `rfc2217ServerPort = 4000` to the `[wokwi]` section of
`simulation/wokwi/wokwi.toml`:

```toml
[wokwi]
version = 1
firmware = 'build/scenesense_esp32.ino.bin'
elf = 'build/scenesense_esp32.ino.elf'
rfc2217ServerPort = 4000
```

**Never commit that line** — it is a local convenience (the existing rule in
`simulation/wokwi/README.md`). Restart the simulator after editing.

### c. Start the simulator

1. Open `simulation/wokwi/` as the VS Code workspace folder (it must contain
   `wokwi.toml` + `diagram.json` at its root).
2. `F1` → **Wokwi: Start Simulator**.
3. Expect `[scenesense] firmware 1.0.0 ready` in the serial monitor.
4. **Keep the Wokwi tab visible** — a hidden tab pauses the simulation, which
   freezes the serial link and looks like an app bug.

### d. Start the app pointed at the bridge

PowerShell, from the repo root:

```powershell
$env:SCENESENSE_SERIAL_PORT = "rfc2217://localhost:4000"
$env:SCENESENSE_SIMULATION = "false"
python -m app.main
```

`SCENESENSE_SIMULATION = "false"` is **required**, not cosmetic: when
`simulation: true` is set (this machine's `config.local.yaml` has it — written
by the settings UI), `SerialController._factory` routes to the in-process
boilerplate `SimulatedTransport` *before* `serial_port` is ever consulted,
and the app would silently ignore the bridge. Env overrides win over
`config.local.yaml` (the documented load order).

No-env alternative: set `serial_port: "rfc2217://localhost:4000"` and
`simulation: false` in `config.local.yaml` (edit it directly, or via the
settings UI: `python -m app.ui`).

### e. Expectation: the device connects lazily

**There is no handshake at boot.** The device thread connects and handshakes
on the *first queued scent command* — the app log stays quiet on the device
side until the first scene fires and stabilizes. That silence is by design
(`SerialController._run` lazy-connect), not a broken bridge.

### f. Demo sequence

Display each image **fullscreen** (browser: `F11`) on the monitor the app
captures (`monitor_index` config; default = primary), and hold it a few
seconds until the app log shows `Stable scene: ...`.

Ground-truth images (local-only calibration library,
`C:\Users\poach\scenesense-calibration\ac_renders\` — **any fullscreen image
works; the library is a convenience**, see Troubleshooting):

| Image | Ground truth | Expected scent → cartridge |
|---|---|---|
| `bf_1.jpg` | Fire | Smoke → `smoke` |
| `bf_2.jpg` | Ocean | SeaBreeze → `sea_breeze` |
| `syn_2.jpg` | Rain | Petrichor → `petrichor` |
| `val_0.jpg` | Snow | ColdMint → `cold_mint` |
| optional `bf_0.jpg` | Forest+Ocean | Pine+SeaBreeze — SS-012 mixture demo. Both scents fire in priority order, but the firmware runs **one valve at a time** (replace semantics: each `activate` stops the previous cartridge — dedupe/replace note in [`simulation/wokwi/README.md`](../wokwi/README.md)), so expect pine to flash briefly, then sea_breeze to take over — not two LEDs at once |

### g. Observation guide — three views

1. **App log.** Set `logging_config.level: "DEBUG"` in `config.local.yaml`
   (the default is `"INFO"`) to see the full stage sequence:
   - `Capture metrics: fps=...` (INFO, periodic)
   - `AI prediction: scene=..., confidence=...` (DEBUG, per frame)
   - `Stable scene: <scene> (confidence=..., entered=..., exited=...)` (INFO)
   - `Scene changed: ...` and `Scent triggered: <scent> for <scene>
     (intensity=..., duration=...s)` (INFO)
   - `Event 'ScentTriggered' published ...` (DEBUG)
   - `hello ... sent` → `device handshake complete` (first trigger only —
     the lazy connect of step 3e)
   - `activate <id> sent (cartridge ...)` (DEBUG) →
     `activate <id> acknowledged` (INFO)
2. **Wokwi serial monitor.** The same protocol JSON on the wire: `activate`
   line in → `ack` out; when idle, heartbeats (`heartbeat` →
   `heartbeat_response`) about every 5 s (`protocol.heartbeat_seconds: 5`).
   (Unverified under an attached RFC2217 client: if the monitor stays quiet
   while the app is connected, the app log is the authority — the extension
   does not document its monitor behavior with a client attached.)
3. **Sim window.** The channel LED for the fired cartridge (and the fan LED)
   lights for the activation duration. Canonical pin table
   (`firmware/scenesense_esp32/config.h`):

| Scene | Scent | Cartridge | GPIO |
|---|---|---|---|
| Forest | Pine | `pine` | 18 |
| Ocean | SeaBreeze | `sea_breeze` | 19 |
| Rain | Petrichor | `petrichor` | 21 |
| Fire | Smoke | `smoke` | 22 |
| Snow | ColdMint | `cold_mint` | 5 |
| — | fan | — | 23 |
| — | status LED | — | 2 |

**Observability note:** mapped durations are 2.0–3.0 s, so the LEDs flash
briefly — easy to miss. To watch longer, extend a mapping in
`config.local.yaml` (e.g. `decision.scene_mappings.Fire.duration: 8`). The
firmware NACKs durations above 10 s as `invalid_duration` (cap `MAX_DURATION_S`
in `config.h`, mirrored host-side as `FIRMWARE_MAX_DURATION_S` in
`app/device/protocol.py`); the controller's own clamp is belt-and-braces.

**Settings-UI caveat:** a Save in `python -m app.ui` rewrites
`config.local.yaml` wholesale with the UI's own four fields (`serial_port`,
`monitor_index`, `capture_fps`, `simulation` — deliberate, owner ruling
D-015). Hand-edited keys — the `DEBUG` level above, an extended duration —
do **not** survive a UI Save: re-add them afterwards, or edit the file
directly and skip the UI.

## First-run checklist

- [ ] Serial monitor shows the boot banner `[scenesense] firmware 1.0.0 ready`.
- [ ] The **first** scene trigger logs `device handshake complete` (lazy
      connect — the first trigger pays the connect cost).
- [ ] Every `activate` gets an `ack`: app log `activate <id> acknowledged`
      (the authority if the Wokwi monitor stays quiet under the connection —
      see observation-guide view 2).
- [ ] Sim window: the expected channel LED (and fan) lights during
      activation.
- [ ] Idle: heartbeats ~every 5 s (DEBUG level shows `heartbeat ... sent` /
      `acknowledged`).
- [ ] Cooldown: the same scent will not re-fire inside the decision cooldown
      (`decision.cooldown_seconds: 15`, per scent — DEBUG shows `Scent
      suppressed by cooldown`); switch scenes to fire again.

## Troubleshooting

| Symptom | Cause / fix |
|---------|-------------|
| No handshake; `handshake attempt ... failed (device not ready)` repeats | Firmware still booting, or **the Wokwi tab is hidden — a hidden tab pauses the sim**. Keep the tab visible; the controller retries (`protocol.retries: 3` — same id for `activate`, a fresh id per handshake attempt; warnings repeat at most every 10 s). |
| `cannot open device transport: Could not open port rfc2217://localhost:4000: [WinError 10061]` / connection refused | `rfc2217ServerPort = 4000` missing from `wokwi.toml`, or the simulator was not restarted after the edit. |
| Port 4000 already in use | Pick another port in `wokwi.toml` and use the same port in `SCENESENSE_SERIAL_PORT`. |
| `device disabled: no serial_port configured; controller idle` | The env var never landed: typo in the `SCENESENSE_` prefix, or set in a different shell. Env overrides beat `config.local.yaml`. |
| App runs but the sim never sees anything | `simulation: true` is winning — set `SCENESENSE_SIMULATION = "false"` (step 3d) or `simulation: false` in `config.local.yaml`. |
| First run is slow before any scene fires | CLIP weights (`openai/clip-vit-base-patch32`) download/cache on first use — one-time. |
| An image never fires | Not fullscreen, on a non-selected monitor (`monitor_index`), or a recognition miss. **Misses are flow data, not bridge failure**: the Forest gap (D-002) and the accepted shipped trade mean some ground-truth images do not fire — any fullscreen image works, the demo library is a convenience. |
| LED flashed and was gone | Normal — mapped durations are 2–3 s; see the extend-duration tip in step 3g. |

## Appendix — verify the app-side seam without Wokwi

The runbook's app-side claims (env override → config → lazy connect →
handshake → activate mapping) were proven by a throwaway spike: a stdlib fake
TCP device on `socket://` driven by a synthetic `ScentTriggered`, no Wokwi,
no hardware. The script below is the final spike text. It needs this
branch's `SerialTransport` URL-dispatch fix; save it anywhere and run it
**from the repo root**:

```powershell
.venv/Scripts/python.exe <path-to-spike.py>
```

```python
"""Throwaway spike: prove the app-side serial seam over socket:// (fake ESP32).

NEVER committed — lives in $CLAUDE_JOB_DIR/tmp/e2e_spike/. Proves:
  1. SCENESENSE_SERIAL_PORT env override lands in config as the socket:// URL
  2. SerialController lazily connects + handshakes over pyserial's socket handler
  3. A synthetic ScentTriggered (Pine, 0.8, 5.0) becomes a wire activate with
     cartridge="pine", intensity=80, duration=5.0
     (ScentTriggered carries decision-engine SCENT names, not scene names:
     the decision engine maps scene Forest -> scent Pine before the bus.)

Run from the repo root:  .venv/Scripts/python.exe <this file>
Expected: PASS, plus the received-command log below.
"""

import json
import logging
import os
import socket
import sys
import threading
import time
import traceback

# ---------------------------------------------------------------- fake device

received: list[dict] = []
_recv_lock = threading.Lock()


def serve_conn(conn: socket.socket) -> None:
    """Newline-delimited JSON device: copies SimulatedTransport response shapes."""
    buf = b""
    while True:
        chunk = conn.recv(4096)
        if not chunk:
            break
        buf += chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            if not line.strip():
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                resp = {
                    "id": "cmd-0",
                    "type": "nack",
                    "payload": {"error": "invalid_json"},
                }
            else:
                with _recv_lock:
                    received.append(msg)
                if not isinstance(msg.get("id"), str):
                    resp = {
                        "id": "cmd-0",
                        "type": "nack",
                        "payload": {"error": "invalid_payload"},
                    }
                elif msg.get("type") == "hello":
                    resp = {
                        "id": msg["id"],
                        "type": "hello_response",
                        "payload": {
                            "device": "ESP32",
                            "firmware": "1.0.0",
                            "status": "ready",
                        },
                    }
                elif msg.get("type") == "heartbeat":
                    resp = {"id": msg["id"], "type": "heartbeat_response"}
                else:
                    resp = {"id": msg["id"], "type": "ack"}
            conn.sendall((json.dumps(resp, separators=(",", ":")) + "\n").encode())
    conn.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )

    # 1. Fake ESP32 on an ephemeral loopback port.
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def _serve():
        try:
            serve_conn(srv.accept()[0])
        except BaseException:
            traceback.print_exc()

    threading.Thread(target=_serve, daemon=True).start()
    url = f"socket://127.0.0.1:{port}"
    print(f"fake device listening on {url}")

    # 2. Env overrides must be set BEFORE ConfigLoader collects env.
    # SCENESENSE_SIMULATION=false is required: this machine's config.local.yaml
    # has simulation: true, and _factory() checks simulation BEFORE serial_port
    # — the boilerplate SimulatedTransport would answer instead of the socket.
    os.environ["SCENESENSE_SERIAL_PORT"] = url
    os.environ["SCENESENSE_SIMULATION"] = "false"

    # 3. Repo root on sys.path (script dir is sys.path[0], not CWD).
    sys.path.insert(0, os.getcwd())
    from app.device.serial_controller import SerialController
    from app.events.event_bus import EventBus
    from app.logger import Logger
    from config.loader import ConfigLoader

    config = ConfigLoader().load()
    assert config["serial_port"] == url, (
        f"env override did not land: config['serial_port']={config['serial_port']!r}"
    )
    print(f"config seam OK: serial_port={config['serial_port']!r}")

    # 4. Real controller + bus; synthetic scene fires ScentTriggered directly.
    bus = EventBus(logger=Logger("spike.bus"))
    controller = SerialController(bus, config=config, logger=Logger("spike.device"))
    controller.start()
    err = bus.publish(
        "ScentTriggered", {"scent": "Pine", "intensity": 0.8, "duration": 5.0}
    )
    assert err is None, f"publish failed: {err}"

    # 5. Lazy connect + handshake + activate/ack all fit well inside 3 s.
    time.sleep(3.0)
    controller.stop()
    srv.close()

    # 6. Assert on what the device actually saw on the wire.
    types = [m.get("type") for m in received]
    assert "hello" in types, f"no hello received; saw {types}"
    activates = [m for m in received if m.get("type") == "activate"]
    assert activates, f"no activate received; saw {types}"
    payload = activates[0].get("payload", {})
    assert payload.get("cartridge") == "pine", f"bad cartridge: {payload}"
    assert payload.get("intensity") == 80, f"bad intensity: {payload}"
    assert payload.get("duration") == 5.0, f"bad duration: {payload}"

    print("PASS")
    for m in received:
        print("  received:", json.dumps(m, separators=(",", ":")))


if __name__ == "__main__":
    main()
```

**Verified 2026-12-30: PASS** — fake device over `socket://`; hello +
activate(`pine`, intensity 80, duration 5.0) + ack observed on the wire;
controller logged `device handshake complete` and `activate cmd-2
acknowledged`. The spike also surfaced the two pitfalls this runbook now
covers: `ScentTriggered` carries decision-engine **scent** names (`Pine`, not
`Forest` — the scene→scent mapping happens upstream), and a machine-local
`simulation: true` silently preempts `serial_port`.