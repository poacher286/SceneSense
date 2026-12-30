# SceneSense Smoke-Test BOM — Bare-Minimum Logic Bench (LEDs as Loads)

Status: **smoke-test subset.** The smallest real-hardware cart that reproduces the Wokwi
simulation (`simulation/wokwi/diagram.json`) one-to-one: every output channel drives a 5 mm LED
instead of its physical load. It validates GPIO logic, the serial wire protocol, PWM dimming, and
status patterns on real silicon — the logic-level half of issue #20. It is **not** hardware
validation: airflow, scent delivery, and valve physics still require the full bench
(`docs/SceneSense_Hardware_Shopping_List.md`; per-channel driver design in
`docs/hardware/WIRING.md`). Issue #20 stays open until those gates run.

Companions: `docs/hardware/WIRING.md` (bench wiring truth), `docs/hardware/ESP32.md` (board
class), `simulation/e2e/README.md` (software runbook — applies verbatim minus the RFC2217 bridge).

---

## 1. Bill of materials (≈ $10–15)

| # | Item | Qty | Notes |
|---|------|----:|-------|
| 1 | ESP32 DevKit V1 board | 1 | Classic ESP32-WROOM-32E DevKit-style, CP2102 or CH340 USB bridge — the board class `docs/hardware/ESP32.md` specifies and the diagram simulates. Same board as the full BOM's item 1; do not substitute S3/C3/C6/S2. |
| 2 | 5 mm LEDs | 7 | One per output channel. Colors below are the diagram's; any color works (§4.1). |
| 3 | Resistors, 220 Ω, 1/4 W | 7 | One per channel — the diagram's value exactly. |
| 4 | USB cable (the board's connector type) | 1 | Power **and** serial — the only cable into the board. |
| 5 | Breadboard + male-to-male jumpers | 1 | Wiring vehicle for seven identical channels; not part of the device. |

## 2. Channel map

Pins are copied from `firmware/scenesense_esp32/config.h` — the same source as `diagram.json`
and `docs/hardware/WIRING.md`.

| GPIO | Channel | Diagram LED | Behavior on the bench |
|------|---------|-------------|------------------------|
| 18 | valve — pine | green | ON while the valve is energized |
| 5 | valve — cold_mint | cyan | ⚠ strapping pin — config.h: "verify against the actual board before first flash" |
| 21 | valve — petrichor | purple | ON while the valve is energized |
| 19 | valve — sea_breeze | blue | ON while the valve is energized |
| 22 | valve — smoke | white | ON while the valve is energized |
| 23 | fan (LEDC PWM, 5 kHz, 8-bit) | orange | brightness = intensity % (duty) — see §4.4 |
| 2 | status | red | solid = ready; ~4 Hz blink = diffusing |

## 3. Wiring — one rule, seven times

GPIO → 220 Ω series resistor → LED anode (long leg); LED cathode (short leg) → GND. Identical to
every connection in `diagram.json`. No 12 V, no MOSFETs, no coils at this stage — the LED *is*
the load. The real per-channel driver design (MOSFET, flyback, fused 12 V rail) lives in
`docs/hardware/WIRING.md`; never drive a coil from a GPIO directly.

## 4. Practical notes

1. **LED forward voltage vs 3.3 V.** Blue/white/cyan/purple LEDs (Vf ≈ 2.7–3.2 V) may glow dim
   or not at all from a 3.3 V pin — Wokwi idealizes this. Red/orange/green (Vf ≈ 1.8–2.2 V) are
   safe. Color is cosmetic in a smoke test; substitute freely.
2. **Strapping pins.** GPIO5 and GPIO2 are strapping pins; config.h and the diagram both flag
   them "verify on the board". An LED-to-GND load is very unlikely to break boot, but if the
   board refuses to flash or boots oddly, remove those two LEDs and retry.
3. **First-sight state.** On power-up the firmware drives all valve pins LOW (safe startup,
   `controller.cpp`) and the status LED solid: expect every valve LED dark, status red solid.
4. **Fan brightness.** Duty = intensity %, and decision-engine intensities land around 0.20–0.34
   in practice → the fan LED glows at roughly a quarter to a third brightness, distinctly dimmer
   than a valve LED. Dim-but-clearly-on is the pass criterion, not bright.

## 5. Running the smoke test

1. Flash the firmware with arduino-cli (fqbn `esp32:esp32:esp32`, the same target the CI
   firmware job compiles).
2. Point the app at the board's COM port (`serial_port: COMx`) with `simulation: false` — no
   Wokwi, no RFC2217 bridge; the USB cable *is* the transport.
3. Run the e2e flow per `simulation/e2e/README.md` (minus the bridge steps). Expected per
   trigger: exactly one valve LED on (replace semantics — one valve at a time), the fan LED
   glowing at duty, status blinking while diffusing, then back to solid.
4. Pass criterion: LED behavior matches what the same scene produced in simulation — the wire is
   deterministic given the activations, so a sim-verified scene is the bench's acceptance test.

## 6. What this proves / doesn't prove

**Proves on real silicon:** GPIO pin mapping, boot-safe output states, wire-protocol handling
(hello / activate / ack / heartbeat), PWM dimming, status-LED patterns, USB-serial timing.

**Doesn't prove:** anything about airflow, scent, valve actuation, 12 V safety, or acoustics —
those are the full-BOM gates (issue #20, Gates 0–4).