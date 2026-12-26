# SceneSense Wiring — Pin-to-Pin Reference (Validation Build)

Status: **provisional build reference.** Hardware is unvalidated (issue #20 is the first time the
firmware meets a real board); the 12 V actuator rail is a sourcing-driven choice, not a ratified
design change. Pin truth below is copied from `firmware/scenesense_esp32/config.h`; the channel
pattern is low-side MOSFET switching per the safety rules in `docs/hardware/DIFFUSER.md` (never
drive a coil from a GPIO directly). This file is the **bench view**: one place that says, per wire,
which pin it starts at, which terminal it ends at, and which direction it travels.

Companions: `docs/hardware/PROTOCOL.md` (wire format), `docs/hardware/ESP32.md` (board class),
`docs/hardware/DIFFUSER.md` (design + safety). The full architecture write-up and the shopping
list live in a local, untracked build workspace; this file is the consolidated wiring truth.

---

## 0. Direction legend — what goes in, what goes out

The ESP32 in this build is **output-only on every GPIO it uses**: the PC does all thinking, the
board only switches things. The only thing that goes *into* the board is the Micro-USB cable
(5 V power + serial). Everything else leaves the board as a 3.3 V logic signal and comes back as
switched power from the MOSFET modules.

| Symbol | Meaning |
|--------|---------|
| `OUT` | Signal or power leaves this pin/terminal |
| `IN` | Signal or power enters this pin/terminal |
| `PWR+` | Fused +12 V actuator rail |
| `GND` | Common ground rail — the one mandatory tie point of the build |

---

## 1. ESP32 DevKit V1 — every pin that matters

| Pin | Direction | Goes to | Notes |
|-----|-----------|---------|-------|
| GPIO 18 | OUT | Channel 1 module IN | valve **pine** |
| GPIO 19 | OUT | Channel 2 module IN | valve **sea breeze** |
| GPIO 21 | OUT | Channel 3 module IN | valve **petrichor** |
| GPIO 22 | OUT | Channel 4 module IN | valve **smoke** |
| GPIO 5 | OUT | Channel 5 module IN | valve **cold mint** — strapping-flagged; verify at boot, remap if it misbehaves |
| GPIO 23 | OUT | Channel 6 module IN | fan PWM, 5 kHz / 8-bit duty |
| GPIO 2 | OUT | 220 Ω → status LED anode | optional; strapping-flagged; skip if it causes boot trouble |
| 3V3 | OUT | Module VCC pins | only if the module clone needs logic power (some run from IN alone) |
| GND (any) | GND | Ground rail | one of these GNDs is the **mandatory tie** to 12 V (−), §5 |
| Micro-USB | IN | PC USB port | 5 V power + serial; TX/RX live on GPIO 1/3 — never wire anything there |

**Do not touch / cannot use:** GPIO 0 (boot strapping), 1 & 3 (USB serial), 6–11 (SPI flash —
touching = bricked boot), 34–39 (**input-only**, cannot drive anything).

**Spare safe outputs** if GPIO 5 or 2 misbehave (remap in `config.h`): 4, 13, 14, 25, 26, 27, 32, 33.

---

## 2. Valve channels — the same five wires, six times

Every valve channel is identical; only the GPIO and the load name change. Filled example = channel 1
(pine, GPIO 18):

| # | From (source → direction) | To (destination) | Wire |
|---|---------------------------|------------------|------|
| 1 | GPIO 18 `OUT` | module **IN** | 3.3 V logic jumper |
| 2 | ESP32 3V3 `OUT` | module **VCC** | logic power, only if the clone needs it |
| 3 | module **GND** | ground rail `GND` | reference — no module may float without it |
| 4 | `PWR+` fused rail | module **supply terminal** AND valve **coil lead A (+)** | two pigtails off the rail (or a jumper from the module terminal) |
| 5 | module **switched OUT** terminal | valve **coil lead B (−)** | switched return — the only wire the module commands |
| 6 | 1N4007 across the coil | **band (cathode) → lead A (+)**, plain end → lead B | clamps the coil's switch-off spike |

Pin per channel (order matches `config.h` `CARTRIDGE_NAMES`):

| Channel | Cartridge | GPIO | Module | Load |
|---------|-----------|------|--------|------|
| 1 | pine | 18 | M1 | valve coil |
| 2 | sea breeze | 19 | M2 | valve coil |
| 3 | petrichor | 21 | M3 | valve coil |
| 4 | smoke | 22 | M4 | valve coil |
| 5 | cold mint | 5 | M5 | valve coil |
| 6 | (airflow) | 23 | M6 | fan |

Diode polarity is the one thing people get wrong: **the band faces the + side.** Reversed, the diode
shorts the 12 V rail the moment the valve energizes.

---

## 3. Fan channel (GPIO 23)

Same five wires as a valve channel; the load is the fan instead of a coil:

| # | From | To | Wire |
|---|------|----|------|
| 1 | GPIO 23 `OUT` (PWM) | M6 **IN** | logic jumper |
| 2 | M6 **VCC** / **GND** | 3V3 / ground rail | as §2 rows 2–3 |
| 3 | `PWR+` | M6 supply terminal AND fan **red (+)** | supply |
| 4 | M6 **switched OUT** | fan **black (−)** | switched return |
| 5 | diode across fan | optional (not a bare coil), cheap | — |

---

## 4. Status LED (GPIO 2, optional)

GPIO 2 `OUT` → 220 Ω resistor → LED **anode**; LED **cathode** → ground rail. No diode needed.
Skip entirely if GPIO 2 causes boot trouble (§1).

---

## 5. Power and ground — the two rails and the one tie

| Wire | From → To | Direction |
|------|-----------|-----------|
| USB cable | PC USB port → board Micro-USB | IN: 5 V + serial |
| Adapter (+) | 12 V adapter → inline fuse → `PWR+` rail | OUT, fused first — always |
| Adapter (−) | 12 V adapter → ground rail | OUT |
| **The tie** | ground rail ↔ ESP32 GND | **mandatory**: without it the 3.3 V IN signals float and valves fire randomly or never |
| Rail loads | `PWR+` → module supply terminals, coil lead As, fan red | OUT |

Current budget: 1 valve 0.4–0.6 A, fan 0.1–0.25 A; worst case all five + fan ≈ 2.5–3.2 A → a 2 A
adapter browns out if 3+ valves run together (use 3 A or stagger). Keep the 12 V wiring short and
twisted where practical; the flyback diodes do the rest.

---

## 6. Whole build, one picture

```mermaid
flowchart LR
    subgraph ESP32["ESP32 DevKit V1 — outputs only"]
        direction TB
        P18["GPIO 18 OUT"]
        P19["GPIO 19 OUT"]
        P21["GPIO 21 OUT"]
        P22["GPIO 22 OUT"]
        P5["GPIO 5 OUT"]
        P23["GPIO 23 OUT PWM"]
        V33["3V3 OUT"]
        EG["GND"]
    end

    subgraph CH1["ch1 pine"]
        M1["MOSFET<br/>IN · VCC · GND"]
        C1["coil A(+) B(−)<br/>+ 1N4007 band→A"]
    end
    subgraph CH2["ch2 sea breeze"]
        M2["MOSFET"]
        C2["coil + diode"]
    end
    subgraph CH3["ch3 petrichor"]
        M3["MOSFET"]
        C3["coil + diode"]
    end
    subgraph CH4["ch4 smoke"]
        M4["MOSFET"]
        C4["coil + diode"]
    end
    subgraph CH5["ch5 cold mint"]
        M5["MOSFET"]
        C5["coil + diode"]
    end
    subgraph CH6["ch6 airflow"]
        M6["MOSFET"]
        C6["fan red(+) black(−)"]
    end

    P18 -->|"IN logic"| M1
    P19 -->|"IN logic"| M2
    P21 -->|"IN logic"| M3
    P22 -->|"IN logic"| M4
    P5 -->|"IN logic"| M5
    P23 -->|"IN logic"| M6
    V33 -.->|"logic power if needed"| CH1
    V33 -.-> CH2
    V33 -.-> CH3
    V33 -.-> CH4
    V33 -.-> CH5
    V33 -.-> CH6

    ADP["12 V adapter"] -->|"+"| FUSE["inline fuse"] --> R12["PWR+ rail"]
    R12 -->|"supply + coil A / fan red"| CH1
    R12 --> CH2
    R12 --> CH3
    R12 --> CH4
    R12 --> CH5
    R12 --> CH6
    M1 -->|"switched OUT → coil B"| C1
    M2 --> C2
    M3 --> C3
    M4 --> C4
    M5 --> C5
    M6 -->|"switched OUT → fan black"| C6

    ADP -->|"−"| GR["GND rail"]
    GR --- TIE["mandatory tie<br/>12 V(−) ↔ ESP32 GND"]
    EG --- TIE
    GR -.->|"module GNDs ×6"| CH1
    GR -.-> CH6
```

---

## 7. Sanity checks before first power

1. Fuse in the 12 V (+) line, sized to the adapter — before anything else is powered.
2. Ground rail tied to ESP32 GND (the tie, §5) — first connection made, last one removed.
3. Every coil diode: band faces the + side (§2 row 6).
4. Module silkscreen varies between clones — trace which terminal is the switched output before
   hanging a load on it.
5. Bring-up order: bare-board flash → serial handshake → one valve channel → fan → remaining
   channels → strapping-pin check → host integration (the issue #20 checklist).