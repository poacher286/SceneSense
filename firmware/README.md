# SceneSense ESP32 Firmware

Device-side firmware for the scent diffuser (issue #20). The wire contract is
`docs/hardware/PROTOCOL.md` (binding), as pinned by the merged host wire layer
(`app/device/protocol.py`, PR #37): newline-delimited compact JSON, envelope
`{id, type, payload, timestamp}`, cartridge vocabulary `pine`, `cold_mint`,
`petrichor`, `sea_breeze`, `smoke`, and the nine stable error codes.

> **Status: compile-verified 2026-12-26, hardware-unexercised.** The sketch
> compiles clean with zero errors and zero source changes (arduino-cli 1.6.1,
> esp32 core 2.0.17, ArduinoJson 6.21.5 — see Toolchain notes below). It has
> never been run on hardware; everything below is unexercised until the
> owner's validation checklist (end of this file) is run against a real board.

## Layout

| File | Role |
|------|------|
| `scenesense_esp32.ino` | boot, serial line reader, dispatch, status LED |
| `config.h` | versions, pins, PWM, max duration, error codes, cartridge tables |
| `protocol.h` / `protocol.cpp` | JSON parse/validate, response builders, command dispatch |
| `controller.h` / `controller.cpp` | valve/fan actuation, non-blocking diffusion timer |

Host-side guard: `tests/unit/device/test_firmware_protocol_parity.py` pins the
cartridge vocabulary, valve-pin table, error codes, and protocol version in
`config.h` to the host constants. It does not check anything about behavior.

## Target hardware

Classic ESP32 (ESP32-WROOM-32, DevKitC-class, USB-UART) per
`docs/hardware/ESP32.md`. Wiring per that doc and `docs/hardware/DIFFUSER.md`:
every valve/fan is driven through a MOSFET driver — never a solenoid coil
directly from a GPIO.

Pin map (see `config.h`): pine=18, sea_breeze=19, petrichor=21, smoke=22,
**cold_mint=5 (judgment call — ESP32.md documents only four valves)**,
fan PWM=23, status LED=2 (the doc's choice; GPIO2 is a strapping pin — verify
on your board before first flash).

## Build and flash (owner)

Toolchain: Arduino IDE or `arduino-cli` with the ESP32 core.

1. Install the ESP32 board support (Arduino IDE: Boards Manager -> "esp32 by
   Espressif"; or `arduino-cli core install esp32:esp32`). **Use core 2.x** —
   core 3.x does NOT compile this sketch: it removed `ledcSetup`/
   `ledcAttachPin`/channel-based `ledcWrite` (replaced by pin-based
   `ledcAttach`/`ledcWriteChannel`), which `controller.cpp` uses.
2. Install the **ArduinoJson** library, **version 6.x** (Library Manager:
   "ArduinoJson" by Benoit Blanchon). Version 7 removed the APIs used here.
3. Compile and flash:

   ```
   arduino-cli compile --fqbn esp32:esp32:esp32 firmware/scenesense_esp32
   arduino-cli upload  --fqbn esp32:esp32:esp32 -p <COM_PORT> firmware/scenesense_esp32
   ```

   (Or open the sketch in the Arduino IDE and upload; board
   "ESP32 Dev Module".) If compilation fails, the most likely causes are an
   arduino-esp32 3.x core (see step 1) or ArduinoJson 7 installed — report
   the exact error back rather than editing the contract.

## Simulation (Wokwi)

The sketch runs unmodified in the Wokwi ESP32 simulation — see
`simulation/wokwi/README.md` for setup/run instructions, the SIM-001..SIM-012
test plan (`simulation/wokwi/test-plan.md`), and what the simulation cannot
prove. Quick start from the repo root:

```
arduino-cli compile --fqbn esp32:esp32:esp32 --output-dir simulation/wokwi/build firmware/scenesense_esp32
```

then open `simulation/wokwi/` in VS Code with the Wokwi extension and run
`Wokwi: Start Simulator`. The firmware compile gate (pinned arduino-cli
1.6.1 / esp32 core 2.0.17 / ArduinoJson 6.21.5) is in `.github/workflows/ci.yml`.

## Hardware validation checklist (owner-gated)

None of these have been performed. Do them in order; tick as you go. Note:
firmware responses are `\r\n`-terminated (`Serial.println` on ESP32); a serial
terminal may show a trailing CR after the JSON — the host strips it, so this
is cosmetic, not a mismatch.

- [x] **Compile**: step 3 above succeeds with zero errors — **done 2026-12-26**
      (arduino-cli 1.6.1 / esp32 core 2.0.17 / ArduinoJson 6.21.5; flash 21%,
      RAM 6%; no source fixes required).
- [ ] **Flash + boot**: board enumerates on USB; serial monitor at 115200 shows
      `[scenesense] firmware 1.0.0 ready`.
- [ ] **Wiring sanity**: with no activation, all valve outputs read LOW and the
      fan is off; status LED solid. Verify the cold_mint GPIO5 and LED GPIO2
      choices against your actual board.
- [ ] **Handshake**: send `{"id":"t1","type":"hello"}` + Enter on a serial
      terminal (or pyserial); expect one line
      `{"id":"t1","type":"hello_response","payload":{"device":"ESP32","firmware":"1.0.0","status":"ready"}}`.
- [ ] **Heartbeat**: send `{"id":"t2","type":"heartbeat"}`; expect
      `{"id":"t2","type":"heartbeat_response"}`.
- [ ] **Activate (single)**: send
      `{"id":"t3","type":"activate","payload":{"cartridge":"pine","intensity":50,"duration":2}}`;
      expect `{"id":"t3","type":"ack"}` immediately, then ~2 s of fan + pine
      valve, LED blinking, then everything off.
- [ ] **Validation nacks**: `cartridge:"rain"` -> `invalid_cartridge`;
      `intensity:150` -> `invalid_intensity`; `duration:0` or `duration:11` ->
      `invalid_duration`; garbage line -> `nack` with `invalid_json`.
- [ ] **Dedupe**: resend the exact same `activate` id twice; the second must
      ack WITHOUT re-firing the diffuser.
- [ ] **Replace + stop**: activate, then activate a different cartridge mid-run
      (valve switches, one timer); activate then `{"id":"t9","type":"stop"}`
      (everything off immediately).
- [ ] **Status**: `{"id":"t8","type":"status"}` -> `status_response` with
      `state` `ready` (idle) / `busy` (during diffusion) and increasing uptime.
- [ ] **Host pairing**: note the board's COM port; in SceneSense set
      `serial_port` to it and `simulation: false` (settings UI or
      `config.local.yaml`), then run `python -m app.main` and confirm the log
      shows `device handshake complete` and `activate cmd-N acknowledged` on
      scene changes — and the diffuser fires once per scene change.
- [ ] **Soak**: leave the app running an hour; heartbeats every 5 s must not
      drop the connection, and no double-fire should be observable.

Known limits to watch during validation: the fan duty is linear in intensity
(intensity 0 opens the valve with the fan stopped — no airflow, no scent);
`reset` reboots the board (ack first, then `ESP.restart()`).

## Compile-validation record (2026-12-26)

First compile of this sketch, on the development machine (no board attached —
compile only, no upload attempted):

| Component | Version |
|-----------|---------|
| arduino-cli | 1.6.1 (winget `ArduinoSA.CLI`, MSI) |
| esp32 core | **2.0.17** (the last 2.x line — 3.x removed `ledcSetup`, per step 1) |
| ArduinoJson | **6.21.5** (last 6.x; library manager resolves `@6.21.5`) |
| FQBN | `esp32:esp32:esp32` |

Result: **zero errors, zero warnings of note, zero source changes.**
`Sketch uses 278881 bytes (21%)` of flash; `Global variables use 22096 bytes
(6%)` of RAM. The core-2.x/ArduinoJson-6.x warnings in step 1 were the only
traps and neither fired. Two environment notes for reproducing: arduino-cli's
default user directory must exist (create it or `arduino-cli config set
directories.user <path>` before `lib install`), and the sketch compiles
unmodified — if a future edit breaks the build, the step-1 causes are still
the first suspects. (Recompiled clean the same day after the single-nack
over-long-line fix in `scenesense_esp32.ino`; flash 278,909 bytes / 21%.)

## Decisions and deviations (recorded in docs/DECISIONS.md D-013)

- Arduino framework chosen (record does not pin a framework); `firmware/
  scenesense_esp32/` sketch layout per arduino-cli convention, deviating from
  the aspirational `firmware/esp32/src/include` sketch in
  `docs/architecture/PROJECT_STRUCTURE.md`.
- Same-id activate is deduped (ack, no re-fire); different-id activate while
  running replaces. The `busy` error code is never emitted for activate.
- `hello` always answers `status: "ready"` (the booting window is not
  observable over serial).
- LED reduced to two patterns (solid ready, blink diffusing) instead of the
  four in ESP32.md.