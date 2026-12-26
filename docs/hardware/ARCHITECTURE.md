# SceneSense Hardware Architecture & Wiring — Validation Build

Status: **provisional build reference.** Hardware is unvalidated (issue #20 is the
first time the firmware meets a real board); the 12 V actuator rail is a sourcing-driven
choice, not a ratified design change. Promoted from the local build workspace
(`output/hardware-architecture.md`) at owner request 2026-12-26; re-validate the wiring
truth against the built board at #20.

Diagrams below are **mermaid**: GitHub renders them natively in markdown.

Companion file: `docs/hardware/WIRING.md` (pin-to-pin wiring view). The parts-and-links
shopping list lives in a local, untracked build workspace.
Authoritative repo docs: `docs/hardware/PROTOCOL.md` (wire format), `docs/hardware/ESP32.md`
(board class), `docs/hardware/DIFFUSER.md` (design + safety), `docs/hardware/SCENT_CARTRIDGES.md`,
`firmware/scenesense_esp32/config.h` (pins), `firmware/README.md` (toolchain + caveats).

---

## 1. Big picture

Signal architecture — the PC does all thinking, the ESP32 does only actuation. Power and
ground topology is §4.

```mermaid
flowchart TB
    subgraph PC["PC (Windows) — SceneSense app · all thinking happens here"]
        direction LR
        CAP["Screen capture<br/>game window"] --> AI["CLIP AI<br/>scene recognition"] --> STAB["Stabilizer<br/>thresholds + hysteresis"] --> DEC["Decision engine<br/>cooldowns + mappings"] --> BUS["Event bus<br/>ScentTriggered"] --> SER["Serial controller<br/>JSON at 115200 baud"]
    end

    subgraph BOARD["ESP32 DevKit V1 (WROOM-32) — firmware · actuation only"]
        FW["Parse commands<br/>drive GPIO · report status"]
    end

    SER -.->|"Micro-USB cable<br/>5 V power + serial"| FW

    FW -->|"GPIO 18"| MA["MOSFET module"] --> VA["Valve — pine"]
    FW -->|"GPIO 19"| MB["MOSFET module"] --> VB["Valve — sea breeze"]
    FW -->|"GPIO 21"| MC["MOSFET module"] --> VC["Valve — petrichor"]
    FW -->|"GPIO 22"| MD["MOSFET module"] --> VD["Valve — smoke"]
    FW -->|"GPIO 5 (strapping — verify)"| ME["MOSFET module"] --> VE["Valve — cold mint"]
    FW -->|"GPIO 23 · PWM 5 kHz"| MF["MOSFET module"] --> VF["Fan — airflow"]
```

Division of labor: **the PC does all thinking** (vision, stabilization, decisions,
cooldowns); **the ESP32 does only actuation** (parse a command, drive a pin for a
duration, report status). No AI, no Wi-Fi needed on the device.

---

## 2. Component inventory & roles

| Component | Qty | Role in the system | Why it's required |
|-----------|-----|--------------------|-------------------|
| ESP32 DevKit V1 (WROOM-32, CP2102/CH340) | 2 (1 spare) | The device's only brain: USB serial endpoint + GPIO actuator controller | Runs the firmware; converts host commands into pin actuation. Must be classic ESP32 — firmware compiles for `esp32:esp32:esp32` only |
| 12 V mini solenoid valve, normally closed | 5 | One per scent cartridge (pine, cold_mint, petrichor, sea_breeze, smoke): energized = opens the air/water path, de-energized = sealed | NC means a scent flows **only while commanded** and stops on power loss — safe failure mode |
| MOSFET driver module (IRF520-class, logic-level) | 6 | Low-side switch: ESP32 GPIO (milliamps) → coil/fan (hundreds of milliamps) | DIFFUSER.md safety rule: **never drive a coil from a GPIO directly** — coils draw far more than a pin can source and generate kill-worthy back-EMF |
| 1N4007 flyback diode | ~10 (1 per coil + spares) | Clamps the inductive spike a coil generates at switch-off | Without it the spike arcs the MOSFET and couples noise into the ESP32 (flaky serial, random reboots) |
| Inline fuse holder + fuses | 1 set | Protects the 12 V actuator rail against short/overcurrent | DIFFUSER.md requires an inline fuse on the actuator supply |
| 12 V DC adapter, 2 A (3 A if running 3+ valves at once) | 1 | Powers valves + fan | Keeps actuator current off the PC's USB port (§4 budget) |
| Fan, 40–80 mm, 12 V brushless | 1 | Airflow: pushes air through/over the opened cartridge path so scent reaches the room | Phase 1 diffusion design; GPIO 23 PWM (5 kHz, 8-bit duty) controls speed |
| Breadboard + jumper wires | 1 | Validation build surface | Housing/3D print is deferred until #20 passes — don't solder before the firmware works |
| Micro-USB data cable | 1 | PC ↔ ESP32: serial data + 5 V board power | Classic DevKit V1 is Micro-USB (DIFFUSER.md says USB-C — same 5 V electrically; a Type-C board variant exists if you want the exact connector) |
| Status LED (5 mm) + 220 Ω resistor | 1 (optional) | Visual boot/command heartbeat on GPIO 2 | Nice for bring-up; GPIO 2 is flagged in the firmware README — skip during validation if it misbehaves |
| USB wall charger 5 V 2 A *(alt power)* | 0–1 | Can power the board instead of the PC (e.g., headless runs) | Optional — during validation the PC's USB port is the natural source |

Not in this build (deferred, per DIFFUSER.md / SCENT_CARTRIDGES.md): scent cartridge media
and refill mechanics, 3D-printed PLA/PETG housing, RGB LED as a finished-device indicator.

---

## 3. How the device connects to the PC

**Physical layer.** One Micro-USB cable from a PC USB port to the DevKit's Micro-USB socket.
That single cable provides:
1. **5 V power** to the board (board regulator runs the ESP32; header 3V3 can feed module logic).
2. **Serial link** through the onboard USB-UART bridge (CP2102 or CH340) — TX/RX appear to
   Windows as a COM port.

**Windows side.** Device Manager → Ports (COM & LTP) shows the port (CP2102 usually
enumerates without drivers on Win10/11; CH340 clones may need the Silicon Labs/CH340 driver
once). Arduino IDE → Tools → Port lists the same port for flashing.

**Host app configuration.** `serial_port` defaults to **null** (device control disabled —
owner ruling 2026-12-24). For validation set it to the discovered port, e.g.:

```yaml
# config.local.yaml (written by `python -m app.ui`) or SCENESENSE_SERIAL_PORT env
serial_port: COM5        # match Device Manager; null = controller idle
```

The SerialController then does lazy connect + handshake, same-id retries, reconnect with
fresh-id resend, and idle heartbeat (all host-side reliability, per PROTOCOL.md).

**Wire format (summary — PROTOCOL.md is authoritative).** JSON lines over serial at
**115200 baud** (`config.h` BAUD_RATE), max line 512 bytes. Host sends `hello`
(handshake; firmware replies with FW_VERSION 1.0.0 / PROTOCOL_VERSION 1.0) and `activate`
(cartridge name + duration). Firmware clamps duration to **MAX_DURATION_S = 10 s**, drives
the cartridge's GPIO, reports status/ack back. The host never sends `reset` in v1.

**Flashing the firmware** (same cable, same port): Arduino IDE / arduino-cli, board
"ESP32 Dev Module", **esp32 core 2.x** (3.x will not compile — `ledcSetup` removed),
**ArduinoJson 6.x** (7.x removed APIs):

```bash
arduino-cli compile --fqbn esp32:esp32:esp32 firmware/scenesense_esp32
arduino-cli upload  --fqbn esp32:esp32:esp32 -p COM5 firmware/scenesense_esp32
```

Status: firmware is **compile-verified 2026-12-26** (arduino-cli 1.6.1, esp32
core 2.0.17, ArduinoJson 6.21.5 — clean, zero source changes; record in
`firmware/README.md`). Hardware validation still pending.

---

## 4. Power architecture — two rails, one ground

| Rail | Source | Loads | Expected current |
|------|--------|-------|------------------|
| **Logic (5 V)** | PC USB port | ESP32 board, status LED, module logic pins | ~0.1–0.2 A — trivially within USB |
| **Actuator (12 V)** | 12 V adapter → inline fuse | 5 valve coils, fan | 1 valve: 0.4–0.6 A · fan: 0.1–0.25 A · **worst case all 5 valves + fan: ~2.5–3.2 A** |

Rules:

1. **Fuse first in the 12 V (+) line**, sized at or below the adapter/wiring rating
   (2 A adapter → 2 A fuse; 3 A → 3 A). The fuse protects the wiring, not the device.
2. **Common ground is mandatory:** 12 V adapter (−) must tie to ESP32 GND (and every
   module's GND). Without a shared reference the 3.3 V IN signals float — valves fire
   randomly or never fire, and serial gets noisy.
3. If you plan to run 3+ valves simultaneously, use the 3 A adapter (or stagger
   activations) — 2 A will brown out.
4. Keep the 12 V wiring short and twisted where practical; the diodes (§6) do the rest.

Rail topology:

```mermaid
flowchart LR
    subgraph LOGIC["Logic rail — 5 V from the PC"]
        USBP["PC USB port"] --> ESPB["ESP32 board<br/>3V3 header feeds module logic if needed"]
    end

    subgraph ACT["Actuator rail — 12 V from the adapter"]
        ADP["12 V adapter<br/>2 A (3 A if 3+ valves run together)"] --> FUSE["Inline fuse<br/>sized to the adapter"]
        FUSE --> PLUS["+12 V fused rail"]
        PLUS --> COILS["5x valve coils"]
        PLUS --> FANP["Fan"]
        COILS --> MSW["MOSFET modules<br/>switch the - side"]
        FANP --> MSW
        MSW --> GR["GND rail"]
    end

    GR --- TIE["COMMON GROUND — mandatory tie:<br/>12 V (-) to ESP32 GND"]
    ESPB --- TIE
```

---

## 5. GPIO map

From `firmware/scenesense_esp32/config.h`:

| GPIO | Function | Direction | Notes |
|------|----------|-----------|-------|
| 18 | valve pine | output | safe |
| 19 | valve sea_breeze | output | safe |
| 21 | valve petrichor | output | safe |
| 22 | valve smoke | output | safe |
| 5 | valve cold_mint | output | **strapping-flagged in firmware README — judgment call; verify on board** |
| 23 | fan PWM | output | LEDC 5 kHz, 8-bit duty (0–255) |
| 2 | status LED | output | **strapping-flagged — verify on board; optional** |

Do-not-touch / do-not-use pins:

| GPIO | Why |
|------|-----|
| 1, 3 | USB serial TX/RX — flashing and the serial console live here |
| 6–11 | SPI flash (the WROOM's memory) — touching = bricked boot |
| 0 | boot-mode strapping (the BOOT button) |
| 34–39 | **input-only** — cannot drive a valve, fan, or LED |

If GPIO 5 or 2 misbehaves at boot (strapping pins interact with whatever hangs off them),
spare safe output pins to remap `config.h` to: **4, 13, 14, 25, 26, 27, 32, 33**.

---

## 6. Channel wiring detail

**The generic module pattern (low-side switching).** Clones vary in silkscreen — check
your board's labels; the pattern below is what the IRF520-class modules do:

```
logic side (3-pin header):   IN  ← ESP32 GPIO (3.3 V is fine)
                             VCC → ESP32 3V3 (if the module needs logic power;
                                   some clones run from IN alone)
                             GND → common ground rail

load side (screw terminals): fused +12 V → module supply terminal
                             module switched output → load (-)
                             load (+) → fused +12 V
```

The same idea as one concrete circuit (valve channel, pine / GPIO 18):

```mermaid
flowchart TB
    GPIO["ESP32 GPIO 18 — valve pine"] -->|"3.3 V logic signal"| IN["Module IN pin"]
    V33["ESP32 3V3 pin"] -.->|"logic power, if the module needs it"| VIN["Module VCC pin"]
    IN --> SW["IRF520 low-side switch"]
    VIN --> SW
    MG["Module GND pin"] --- GR["GND rail"]
    ESPG["ESP32 GND pin"] --- GR
    P12["+12 V fused rail"] --> CA["Coil lead A (+)"]
    CA --> COIL["Solenoid coil"]
    COIL --> CB["Coil lead B (-)"]
    CB --> OUT["Module switched output"]
    OUT --> SW
    DIODE["1N4007 flyback diode<br/>BANDED END to lead A (+ side)"] -.->|"across the coil"| CA
```

**Valve channels (×5) — identical per channel**, e.g. pine on GPIO 18:

| Step | Wire |
|------|------|
| 1 | GPIO 18 → module IN |
| 2 | module VCC → ESP32 3V3 (if needed), module GND → GND rail |
| 3 | fused +12 V → module supply terminal **and** valve coil lead A |
| 4 | module switched output → valve coil lead B |
| 5 | **1N4007 across the coil: banded end (cathode) to lead A (+12 V side), plain end to lead B** |

Repeat for: sea_breeze=19, petrichor=21, smoke=22, cold_mint=5.
Diode polarity is the one thing people get wrong: **the band faces the + side.**
Reverse it and the diode shorts the supply the moment you energize the valve.

**Fan channel (GPIO 23):** same pattern; load = fan (red → fused +12 V and module supply,
black → module switched output). A diode across the fan is optional (it's not a bare coil)
but cheap. Firmware PWMs this pin 5 kHz / 8-bit for speed control.

**Status LED (GPIO 2, optional):** GPIO 2 → 220 Ω → LED anode; LED cathode → GND rail.
No diode needed. Skip entirely if GPIO 2 causes boot trouble.

---

## 7. End-to-end signal flow (a scent firing)

```mermaid
sequenceDiagram
    participant Game as Game window
    participant Cap as Screen capture
    participant AI as CLIP AI
    participant Stab as Stabilizer
    participant Dec as Decision engine
    participant Bus as Event bus
    participant SC as Serial controller (PC thread)
    participant FW as ESP32 firmware
    participant Act as Valve + fan

    Game->>Cap: new frame
    Cap->>AI: newest frame (frame slot)
    AI->>Stab: scene prediction
    Stab->>Dec: stabilized scene
    Dec->>Bus: ScentTriggered (cartridge, duration)
    Bus->>SC: callback (device-serial thread)
    SC->>FW: activate command (JSON line, 115200 baud)
    FW-->>SC: ack / status
    FW->>Act: cartridge GPIO HIGH through its MOSFET
    Note over FW,Act: duration capped at MAX_DURATION_S = 10 s
    FW->>Act: GPIO LOW when duration elapses
    Note over Act: NC valve seals — scent flows only while powered
```

Everything left of "USB serial" is PC-side software (already shipped and tested); the
hardware build only has to get the right side right.

---

## 8. Bring-up & validation checklist (issue #20)

Do these in order — each step isolates one failure domain:

1. **Flash the bare board** (nothing else connected): toolchain per §3. First compile —
   fix whatever core-2.x/ArduinoJson-6 issues surface; record them in the firmware README.
2. **Serial monitor @115200:** send/observe the `hello` handshake; confirm FW_VERSION and
   PROTOCOL_VERSION come back. This proves USB serial + firmware parsing.
3. **One valve channel on the breadboard** (pine/GPIO 18 + module + diode + fused 12 V,
   common ground): `activate pine` → coil clicks, valve opens, closes after duration.
   This proves GPIO → MOSFET → coil → diode chain. **Fuse the rail before first power-up.**
4. **Fan channel** (GPIO 23): activate fan at a few duty levels; confirm speed changes.
5. **Add remaining 4 valve channels** one at a time, testing each.
6. **Strapping-pin verification:** with cold_mint (GPIO 5) and LED (GPIO 2) wired, confirm
   the board still boots and enters flash mode normally. If not, remap per §5 spares and
   note the finding in `config.h` comments.
7. **Host integration:** set `serial_port` in config, run `python -m app.main`, trigger a
   scene (or simulate), watch a real valve fire from the full pipeline.
8. **Only then:** design the permanent wiring/housing (DIFFUSER.md), and re-validate this
   doc's wiring truth against the built board.

---

## 9. Known caveats (read before assembling)

- **Compile-unverified firmware** — steps 1–2 may surface toolchain drift; that's expected
  and is part of #20's deliverable, not a blocker to buying parts.
- **IRF520 modules run warm** at 0.5–0.6 A coil current (the MOSFET is not true
  logic-level); warm-to-touch is normal, keep wires from bundling around it, add the
  clip-on heatsink if it gets too hot.
- **Module silkscreen varies between clones** — §6 describes the pattern, not exact
  terminal names; trace which terminal is switch-output before wiring a load to it.
- **GPIO 5 / GPIO 2 caveats** come from `firmware/README.md` — treat them as "verify on
  your board," with §5 spares as the escape hatch.
- **12 V valves need working pressure** (0.02–0.8 MPa typical): they are not gravity-feed
  valves. For a scent-diffuser air path a small pump or bulb reservoir upstream may be
  needed — cartridge/airflow design lives in DIFFUSER.md and is deliberately out of scope
  for this validation build.
- **Micro-USB, not USB-C** on the classic DevKit V1 (see §3).
- Prices/stock in the shopping list are a 2026-12-25 snapshot; re-verify at order time.