# SceneSense Hardware Shopping List — ESP32 + Single-Channel Diffuser Validation

**Document:** `docs/hardware/PROTOTYPE_BOM.md`  
**Prepared:** 2026-12-27  
**Purpose:** Issue #20 hardware validation  
**Architecture:** Classic ESP32-WROOM-32E + USB serial + separate regulated 12V actuator rail  
**Procurement strategy:** Build and validate one complete scent channel first. Expand to five only after the valve, airflow path, and safety behaviour pass the acceptance checks.

> **Important:** This is a prototype BOM, not a production-certified design. Do not buy five valves or five driver channels before the first channel works. Supplier stock, exact variants, and prices change; confirm the full model code and electrical datasheet before ordering.

---

## 1. Recommended architecture

- The Windows SceneSense application runs capture, recognition, stabilization, decision logic, and event orchestration.
- The ESP32 handles GPIO control, actuator interlocks, status reporting, watchdog behaviour, and serial communication.
- The ESP32 is powered from the PC over USB and uses the same cable for serial communication.
- Solenoid valves and the blower use a separate regulated **12V DC** supply.
- For non-isolated low-side MOSFET drivers, connect ESP32 GND and 12V supply negative together. Keep the 12V positive rail away from ESP32 power pins.
- Firmware should permit **only one scent valve to be energized at a time** unless a later power-budget and airflow test explicitly validates simultaneous operation.

### Air path

`Air intake → blower → selected cartridge / scent media → mixing chamber → outlet`

The valve must be suitable for low-pressure air. A generic RO/water valve that requires a pressure differential is not suitable merely because a seller says it can handle air.

---

## 2. Buy first — one-channel validation cart

These are the parts to purchase before expanding to five scent channels.

| # | Component | Buy now | Specification / selection rule | Candidate supplier / reference |
|---|---|---:|---|---|
| 1 | ESP32 development board | 1 | Classic ESP32 with **ESP32-WROOM-32E**, 30-pin DevKit-style board, USB-UART bridge (CP2102 or CH340). Do not substitute ESP32-S3/C3/C6/S2 without changing and validating the firmware target. | [Espressif ESP32-DevKitC V4 guide](https://documentation.espressif.com/esp-dev-kits/en/latest/esp32/esp32-devkitc/user_guide.html) · [Robogears ESP32-WROOM-32 CP2102 listing](https://www.robogears.in/shop/controllers-systems-56/141425-esp32-wroom-32-30-pin-development-board-cp2102-micro-usb-3337) |
| 2 | Direct-acting solenoid valve | **1 sample only** | Preferred candidate: **AirTAC 2V02506FG** or exact equivalent: 2/2-way, normally closed, **direct-acting**, **12V DC coil**, 1/8-inch G-thread port, compatible with air at zero/very-low differential pressure. Confirm the exact coil voltage and coil current on the supplier quote/datasheet. | [AirTAC India 2V series product page / distributor enquiry](https://airtac-india.in/product/24_airtac-2v-series-fluid-control-valve-2-2-way/) · [AirTAC 2V series specifications](https://www.airtacs.com/collections/2v) |
| 3 | 3.3V logic-level MOSFET driver | 2 channels | Use a documented low-side driver board with a genuine **AO3400A** or another MOSFET whose RDS(on) is specified at **VGS ≤ 2.5–3.0V**. Board must have adequate copper/terminal rating for the measured coil/fan current, gate pull-down, and accessible G/D/S or IN/GND/OUT terminals. One channel for the valve and one for the blower. **Do not buy IRF520 modules.** | [AO3400A manufacturer specifications](https://www.aosmd.com/products/mosfets/low-voltage-mosfets-12v-30v/ao3400a) · [AO3400A datasheet](https://www.aosmd.com/sites/default/files/res/datasheets/AO3400A.pdf) |
| 4 | 12V centrifugal blower | 1 | 5015-size (50 × 50 × 15mm) 12V DC centrifugal blower is a **prototype airflow candidate**, not a final acoustics selection. Check its rated/start current and pressure-flow curve. Do not assume the generic 5015 listing is quieter than the product target. | [52Pi 5015 blower reference/specifications](https://wiki.52pi.com/index.php/F-0006) · [The Pi Hut 5015 12V blower reference](https://thepihut.com/products/5015-12v-blower-fan) |
| 5 | Regulated 12V power adapter | 1 | Fixed **12V DC, 3A** regulated adapter from a reputable supplier, with over-current, short-circuit, and over-voltage protection. Use only for the actuator rail. Final current requirement must be recalculated from the selected valve and blower datasheets. | [FEDUS 12V 3A adapter listing](https://www.amazon.in/FEDUS-Adapter-Powers-Monitor-100-240V/dp/B08JM4YN63) — verify exact 12V/3A output and safety markings before purchase. |
| 6 | Flyback diode | 2–5 | One diode per DC solenoid coil. 1N4007 is acceptable for initial low-frequency coil switching if the measured coil current is within the diode rating. Cathode/banded end to +12V; anode to the MOSFET/coil-negative node. Do not automatically place this diode across a brushless fan; follow the fan datasheet. | [Vishay 1N4007 at Robu](https://robu.in/product/1n4007-e3-73-vishay-1n4007-e3-73-standard-recovery-diode-1-kv-1-a-single-1-1-v-30-a) |
| 7 | Inline fuse holder + fuse assortment | 1 holder + assorted fuses | Install the fuse in the **12V positive lead close to the adapter output**. Buy an assortment (for example 1A, 1.5A, 2A, 3A); select the installed fuse only after measuring the loads and checking wire/connector ratings. Do not assume a fuse value before the final load is known. | [Example fuse/holder set](https://www.amazon.in/Pack-AWG-Inline-Fuse-Holder/dp/B0B3J33H38) |
| 8 | Bulk capacitor | 1 | 470–1000µF, **25V** electrolytic across the 12V rail near the driver/load distribution. Observe polarity. | Any reputable electronics supplier. |
| 9 | Ceramic bypass capacitor | 1–2 | 100nF (0.1µF), 25V or higher ceramic capacitor across the 12V rail near the driver board. | Any reputable electronics supplier. |
| 10 | Gate pull-down resistors | 2 initially | 100kΩ, one from each MOSFET gate to source/ground, unless already fitted on the driver board. This helps keep outputs OFF during ESP32 reset/boot. | Any reputable electronics supplier. |
| 11 | Gate series resistors | 2 initially | 100–220Ω in series between GPIO and MOSFET gate, unless already fitted on the driver board. | Any reputable electronics supplier. |
| 12 | Wiring and terminals | 1 set | Screw terminals or a suitable distribution PCB for 12V loads. Use wire gauge appropriate to measured current and cable length. Keep power wiring separate from signal wiring. | Local electronics supplier. |
| 13 | USB data cable | 1 | Correct connector for the purchased board (many classic DevKit V1 boards use Micro-USB; some variants use USB-C). Must support data, not charge-only. | [Ambrane USB cable reference](https://www.amazon.in/dp/B082LZGK39) — confirm connector type for the chosen board. |
| 14 | Digital multimeter | 1 | Measure supply voltage, coil/fan current (using the meter's rated current input correctly), continuity, and MOSFET voltage drop. Strongly recommended before powering the actuators. | Reputable meter from a local electronics supplier. |

### Valve model detail

For the AirTAC family, the intended branch is **2V025**, not 2V130/2V250:

- `2V025`: direct-acting, normally-closed 2/2-way valve.
- `06`: 1/8-inch port.
- `F`: 12V DC coil.
- `G`: G-thread port variant.
- Ask the Indian distributor to confirm the full order code **2V02506FG**, exact electrical entry/connector, coil power/current, operating pressure range, and seal material in writing.

AirTAC's India page describes 2V025 as direct acting and NC, and distinguishes the larger 2V130/2V250 internally piloted series. The 2V025 family is listed for air, water, and oil, with VITON seals; this does **not** automatically prove compatibility with every fragrance formulation. Test the actual scent media/vapour and tubing materials before prolonged operation.

---

## 3. Full five-scent expansion BOM — buy only after one channel passes

| Component | Total for five-scent build | Additional quantity after validation | Notes |
|---|---:|---:|---|
| ESP32-WROOM-32E DevKit | 1 | 0 | One controller is sufficient; an optional spare board is not required for the prototype. |
| Matching 12V direct-acting NC valves | 5 | 4 | Buy four more only after the first selected valve passes low-pressure airflow and material-compatibility tests. Keep all five exact variants identical where possible. |
| MOSFET driver channels | 6 | 4 | Five valve channels plus one blower channel. The first cart already includes two. |
| Flyback diodes | 5 | 4 | One per solenoid coil. |
| 100kΩ gate pull-downs | 6 | 4 | One per MOSFET channel, unless fitted on each driver board. |
| 100–220Ω gate resistors | 6 | 4 | One per MOSFET channel, unless fitted on each driver board. |
| Cartridge holders / chambers | 5 | 4 | Must seal adequately and prevent unwanted cross-flow between inactive cartridges. |
| Compatible tube/barb fittings | As required | As required | Match valve thread (for example G1/8) to the selected hose size. Confirm the tubing and seals resist the chosen fragrance ingredients. |
| 12V regulated adapter | 1 | 0 | Recalculate supply capacity if firmware permits more than one valve to energize simultaneously. |
| 12V distribution/fuse board | 1 | 0 | Use a rated PCB/terminal distribution block; do not distribute actuator current through a solderless breadboard. |

**Expansion rule:** Do not assume the 12V 3A adapter is sufficient for five valves simultaneously. The firmware should interlock valves so only one is energized at a time. If simultaneous operation is later required, calculate supply capacity from measured worst-case current, fan startup current, wiring limits, and appropriate derating.

---

## 4. GPIO pin map for the classic ESP32-WROOM-32E

Use output-capable GPIOs and avoid ESP32 boot-strapping pins for actuator outputs.

| Function | GPIO | Notes |
|---|---:|---|
| Valve — Pine | 18 | MOSFET gate input |
| Valve — Sea Breeze | 19 | MOSFET gate input |
| Valve — Petrichor | 21 | MOSFET gate input |
| Valve — Smoke | 22 | MOSFET gate input |
| Valve — Cold Mint | 25 | MOSFET gate input |
| Blower | 23 | MOSFET gate input; start with ON/OFF, not PWM |
| Status LED | 26 | External LED with 220Ω series resistor, if needed |

Avoid using GPIO0, GPIO2, GPIO5, GPIO12, and GPIO15 for actuator outputs because they are ESP32 strapping pins. Avoid GPIO1/GPIO3 for actuators because they are commonly used for UART programming/logging. GPIO6–GPIO11 are used by module flash. GPIO34–GPIO39 are input-only on the classic ESP32.

**Firmware action:** Update `firmware/scenesense_esp32/config.h` and the canonical hardware pin-map documentation together. Verify there are no duplicate assignments and all outputs are configured to OFF before serial handshake or normal operation.

---

## 5. Electrical wiring reference

### One solenoid channel — low-side N-channel MOSFET

1. 12V adapter positive → main fuse → solenoid coil positive.
2. Solenoid coil negative → MOSFET drain (D).
3. MOSFET source (S) → 12V adapter negative / common ground.
4. ESP32 GPIO → (100–220Ω series resistor, if not on driver) → MOSFET gate (G).
5. 100kΩ resistor from MOSFET gate to source/ground (if not on driver).
6. ESP32 GND → 12V adapter negative/common ground.
7. Flyback diode directly across the solenoid coil: **banded cathode to +12V; anode to coil-negative/MOSFET-drain node**.
8. 470–1000µF capacitor across the 12V rail near the driver board, observing polarity.

### Power separation

- ESP32: PC USB only for this prototype.
- Valves and blower: external regulated 12V supply.
- Never connect 12V to ESP32 3V3, 5V, VIN, or GPIO pins.
- Never power a valve or fan directly from an ESP32 GPIO.
- Use a common ground for non-isolated MOSFET control, but keep actuator current out of ESP32 ground traces and thin signal wiring.
- Do not use a solderless breadboard for solenoid/fan current paths.

### Fan note

A two-wire brushless blower is normally driven at its rated supply voltage. Begin with simple ON/OFF switching. Do not assume the fan supports 5kHz supply-side PWM; check the exact fan specification first. Do not add a flyback diode across the fan unless its manufacturer recommends it; its internal commutation electronics make it different from a bare solenoid coil.

---

## 6. Items explicitly NOT to buy

| Item | Why it is excluded |
|---|---|
| IRF520 MOSFET driver module | Not a dependable 3.3V ESP32 gate-drive solution. Its low on-resistance is not specified at 3.3V gate drive. |
| Generic RO / water solenoid valve advertised as “air/water” | Many are pilot-operated or need a minimum pressure differential. A low-pressure fan may not open them. |
| Five valves before the first test | The first valve must prove low-pressure operation, acceptable airflow, leakage behaviour, and material compatibility. |
| Generic 4010 axial fan as the default final blower | It may not overcome cartridge/duct resistance. Test a centrifugal blower first; select the final fan using its pressure-flow curve and measured noise. |
| Adjustable unregulated 3–12V wall adapter | Use a fixed regulated 12V supply with appropriate protection. |
| ESP32-S3/C3/C6/S2 board as a drop-in replacement | The current firmware target and board pinout are for the classic ESP32. A different family needs an explicit firmware/board validation change. |
| Solderless breadboard for actuator power | Contact resistance and current handling are unsuitable for solenoid/fan power distribution. |

---

## 7. Validation sequence and acceptance checks

### Gate 0 — Firmware/toolchain

- [ ] Compile firmware for `esp32:esp32:esp32` using the project's pinned Arduino ESP32 core 2.x and ArduinoJson 6.x versions.
- [ ] Confirm all GPIO assignments are unique and match this BOM.
- [ ] Confirm all valve/fan outputs default to OFF during boot, reset, serial disconnect, and firmware error.
- [ ] Confirm command retries cannot cause duplicate physical activation. Use command/session IDs and a bounded idempotency cache or another explicitly documented deduplication strategy.

### Gate 1 — Electrical bench test (no fragrance media)

- [ ] Verify the adapter is 12V DC under no-load and representative load.
- [ ] Confirm polarity before connecting the ESP32 or driver.
- [ ] Measure the selected valve coil resistance/current and blower rated/startup current from datasheet and measurement.
- [ ] Verify MOSFET gate is driven correctly by 3.3V GPIO and the MOSFET remains OFF while ESP32 boots/resets.
- [ ] Check MOSFET/driver temperature during repeated switching.
- [ ] Verify fuse value is appropriate for measured normal and startup current, and does not exceed wire/connector ratings.

### Gate 2 — One-channel airflow test

- [ ] Verify the valve is truly 12V DC, normally closed, direct acting, and capable of opening at the low differential pressure generated by the blower.
- [ ] Test blower alone, then blower + valve, then blower + valve + empty cartridge housing.
- [ ] Measure outlet airflow and/or differential pressure before adding scent media.
- [ ] Check for unintended leakage through the closed valve and cross-flow into inactive channels.
- [ ] Measure noise at the intended user distance; the 5015 is a prototype candidate, not a confirmed <30dBA final component.
- [ ] Confirm the valve body, seal, tubing, and cartridge materials are compatible with the actual fragrance formulation.

### Gate 3 — Controlled scent test

- [ ] Start with low output, short exposure, and controlled ventilation.
- [ ] Do not atomize or spray liquids toward the user.
- [ ] Confirm no visible liquid carry-over, droplets, leakage, overheating, or unexpected release.
- [ ] Verify a hardware disconnect or application crash returns all outputs to OFF.
- [ ] Define conservative activation duration, cooldown, and session-level exposure limits before any prolonged user testing.

### Gate 4 — Expand to five cartridges

- [ ] Purchase the remaining four valves and four driver channels only after Gates 0–3 pass.
- [ ] Validate inactive-channel isolation and scent carry-over between cartridges.
- [ ] Validate the 12V supply under the worst permitted simultaneous load.
- [ ] Run extended repeated-cycle tests and inspect connector, wire, MOSFET, and coil temperatures.

---

## 8. Purchase checklist

### Buy for the first prototype

- [ ] 1 × ESP32-WROOM-32E classic DevKit board
- [ ] 1 × AirTAC 2V025 series 12V DC, normally-closed, direct-acting valve sample (request exact code **2V02506FG** or distributor-confirmed equivalent)
- [ ] 2 × documented 3.3V-compatible low-side MOSFET driver channels (AO3400A-based or equivalent)
- [ ] 1 × 12V 5015 centrifugal blower candidate
- [ ] 1 × regulated 12V 3A adapter
- [ ] 1 × inline fuse holder + fuse assortment
- [ ] 2–5 × 1N4007 diodes (one per valve coil as channels are added)
- [ ] 1 × 470–1000µF 25V electrolytic capacitor
- [ ] 1–2 × 100nF ceramic capacitors
- [ ] 2 × 100kΩ resistors
- [ ] 2 × 100–220Ω resistors
- [ ] 1 × screw-terminal / wiring assortment
- [ ] 1 × suitable USB data cable
- [ ] 1 × digital multimeter, if not already owned
- [ ] 1 × matched G1/8-to-hose-barb fitting set for the selected valve and tube size
- [ ] 1 × sample cartridge housing / passive scent-media holder

### Buy only after the first channel passes

- [ ] 4 × matching 12V direct-acting NC valves
- [ ] 4 × additional MOSFET driver channels
- [ ] 4 × additional flyback diodes
- [ ] 4 × additional resistor sets (gate pull-down + series gate resistor)
- [ ] Remaining cartridge housings, seals, tubing, and fittings
- [ ] Any upgraded power distribution board or adapter required by measured load

---

## 9. Reference links and technical basis

- [Espressif ESP32-DevKitC V4 guide](https://documentation.espressif.com/esp-dev-kits/en/latest/esp32/esp32-devkitc/user_guide.html) — board variants, WROOM-32E, USB-to-UART and Micro-USB reference.
- [Espressif ESP32-WROOM-32E datasheet](https://www.espressif.com/sites/default/files/documentation/esp32-wroom-32e_esp32-wroom-32ue_datasheet_en.pdf) — boot-strapping pin details.
- [AirTAC India 2V series page](https://airtac-india.in/product/24_airtac-2v-series-fluid-control-valve-2-2-way/) — 2V025 direct-acting/NC family and India distributor enquiry.
- [AirTAC 2V series specifications](https://www.airtacs.com/collections/2v) — 2V025 direct-acting family, port/orifice and variant information; confirm the exact order code with the supplier.
- [AO3400A product page](https://www.aosmd.com/products/mosfets/low-voltage-mosfets-12v-30v/ao3400a) — 30V N-channel MOSFET; RDS(on) specified at VGS = 2.5V.
- [52Pi 5015 blower reference](https://wiki.52pi.com/index.php/F-0006) — example 12V blower electrical, airflow, pressure, and noise figures.
- [1N4007 reference listing](https://robu.in/product/1n4007-e3-73-vishay-1n4007-e3-73-standard-recovery-diode-1-kv-1-a-single-1-1-v-30-a) — example diode purchase source.

**No fixed total price is stated:** valve, driver-board, blower, adapter, and shipping prices vary, and the correct valve/MOSFET module must be confirmed before a reliable total can be calculated.

---

## Final purchasing decision

**Order the one-channel validation cart first. Do not order the four expansion valves yet.** The key go/no-go criteria are: (1) valve opens reliably at the blower's low pressure, (2) sufficient airflow remains through the cartridge, (3) no unintended leakage or cross-flow occurs, and (4) electrical and scent-material safety checks pass.
