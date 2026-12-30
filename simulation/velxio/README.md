# SceneSense Velxio Simulation (full-scale)

Board-level simulation of the complete diffuser hardware on
[Velxio](https://velxio.dev): the **real** ESP32 firmware
(`firmware/scenesense_esp32/`) running against the full physical stage — five
valve channels + fan + status LED, each with a MOSFET driver, gate network,
flyback diode and coil/blower stand-in, on a 12 V rail with bulk + decoupling.
Complements [`simulation/wokwi/`](../wokwi/README.md) (chip-level GPIO/protocol
regression, CI on manual dispatch since D-019): Velxio adds what Wokwi cannot
model — the driver stage and real component physics (over-power resistors,
over-current FETs are caught).

## Contents

| File | Role |
|------|------|
| `scenesense-fullscale.vlx` | The project. Import in Velxio via **File → Import project**, then Run. |
| `gen_fullscale.py` | Source of truth: reads `firmware/scenesense_esp32/`, applies the sim shim, rebuilds the `.vlx` next to itself. |

Regenerate after any firmware change:

```
python simulation/velxio/gen_fullscale.py
```

## Firmware copy — read this first

The `.vlx` embeds a copy of the six firmware files. Five are verbatim;
`controller.cpp` carries a **version-conditional LEDC sim shim**, because Velxio
compiles with arduino-esp32 core 3.x (which removed `ledcSetup`/`ledcAttachPin`/
channel-based `ledcWrite`) while the repo firmware targets core 2.0.17. The shim
only changes how fan PWM is attached/written — protocol, timing and semantics
are untouched, and on core 2.x the `#else` branch is the original code path.
**The repo firmware is not modified by this directory.** If the firmware changes,
regenerate the `.vlx`; the embedded copy is a build artifact, not a fork.

## Disclosed stand-ins

- **Driver FET:** a 2N7000 per channel stands in for the AO3400A-class
  logic-level FET of the physical build (the Velxio catalog has no suitable
  power FET). Stand-in currents are real: valves ~120 mA, fan ~176 mA — under
  the 2N7000's 200 mA `I_D`. The IRLZ44N 500 mA operating point was covered by
  an earlier Circuits Nerd prototype (not committed).
- **Coil/blower:** no solenoid or motor part exists in the catalog → R+L
  stand-ins (valves 100 Ω/2 W, fan 68 Ω/5 W at 12 V). Wattages were corrected
  after Velxio's circuit-check engine caught the first pass: a 0.25 W resistor
  burned out at 1.31 W, and a 47 Ω fan stand-in pushed 201.9 mA through the FET.
- **Fuse:** no fuse part exists → the PSU's 1 A `currentLimit` plays the fuse role.
- **ArduinoJson:** Velxio ships 7.x; the firmware compiles through the deprecated
  `DynamicJsonDocument` compat alias (one warning). The repo pins 6.21.5.

## Verified (2026-12-29)

Full protocol session replayed against the running sim — boot banner, hello,
heartbeat, activate, same-id dedupe (ack, no re-fire), mid-run replace, status
(`busy`), stop, all four nack paths (`invalid_cartridge` / `invalid_intensity` /
`invalid_duration` / `invalid_json`), reset (ack → `SW_CPU_RESET` → ready), and
post-reset activate. Circuit checks clean, SPICE 35 nets, sketch 259,840 bytes (8%).
Durations in the demo session were bumped for observability, not protocol limits.

**Not covered:** the same physical non-goals as the Wokwi sim — valve flow,
airflow, scent behavior, noise, thermal, electrical safety. A lit indicator LED
is not evidence that the real valve driver is safe. There is **no CI** for this
directory: Velxio has no verified headless run path, so this is an on-demand
validation artifact, not a regression gate.

## Owner handoff

Physical validation remains Gates 0–4 (`docs/SceneSense_Hardware_Shopping_List.md`
§7; issue #20 open). This simulation is pre-bench evidence only.