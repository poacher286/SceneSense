# SceneSense Wokwi Simulation

Runs the **real** SceneSense ESP32 firmware (`firmware/scenesense_esp32/`)
in the [Wokwi](https://wokwi.com/) simulator against a diagram that represents
the diffuser's outputs: five scent valve channels, the fan, and the status
LED. Purpose (per `docs/SceneSense_Wokwi_Claude_Implementation_Brief.md`):
validate firmware behavior and control logic **before** the physical
prototype is assembled. There is no simulator-specific firmware adapter —
the sketch runs unmodified.

## What this covers / what it does not

**Covers:** boot safe-state, the serial protocol (hello/heartbeat/activate/
stop/status/reset), ACK/NACK validation paths, per-channel GPIO mapping,
fan PWM on/off, dedupe/replace semantics, reset behavior — see
[`test-plan.md`](test-plan.md) (SIM-001..SIM-012).

**Does not cover** (brief §10 explicit non-goals — these need the physical
bench): valve opening pressure or flow coefficient; airflow through a real
scent cartridge; fragrance intensity/mixing/residual scent/dispersion; human
exposure, inhalation safety, material compatibility; fan noise, vibration,
bearing life, thermal performance; real MOSFET temperature under load; power
supply transient performance; real-world duplicate physical actuation under
all USB/serial failure modes. **A lit simulated LED is not evidence that a
real valve driver is electrically safe.**

The diagram uses **LED indicators as placeholders** for the MOSFET driver +
coil/fan load of each channel (Wokwi has no scene-accurate solenoid/blower
part, and its analog engine is basic by design). No driver stage, 12 V rail,
fuse, or flyback diode is modeled — those are physical-build concerns
("Circuit notes" below). The diagram annotates this in-diagram: per-channel
driver text (AO3400A + flyback + 12 V coil wiring), the power/common-ground
rules, and the air path are `wokwi-text` blocks around the board, so the
architecture is readable even though only the GPIO logic is simulated.

## Prerequisites

| Tool | Version | Why |
|------|---------|-----|
| `arduino-cli` | 1.6.1 | builds the firmware (same version as the firmware/README.md compile record) |
| esp32 Arduino core | **2.0.17** | core 3.x removed `ledcSetup`/`ledcAttachPin` — the sketch will NOT compile on 3.x |
| ArduinoJson | **6.21.5** | v7 removed the APIs used here |
| Wokwi for VS Code | any current | interactive simulation (manual mode) |
| Wokwi CLI + `WOKWI_CLI_TOKEN` | CLI 0.29.x at time of writing | automated scenario runs only (see "Wokwi CI") |

One-time setup (Windows/PowerShell shown; Linux/macOS analogous):

```
arduino-cli core install esp32:esp32@2.0.17
arduino-cli lib install "ArduinoJson@6.21.5"
```

Install the [Wokwi for VS Code extension](https://marketplace.visualstudio.com/items?itemName=wokwi.wokwi-vscode)
for manual runs.

## Build the firmware

From the **repository root**:

```
arduino-cli compile --fqbn esp32:esp32:esp32 --output-dir simulation/wokwi/build firmware/scenesense_esp32
```

Artifacts: `simulation/wokwi/build/scenesense_esp32.ino.bin` (flashed into
the virtual board) and `.ino.elf` (symbols; speeds up simulation). `wokwi.toml`
points at both. The `build/` directory is gitignored.

## Open and run (manual mode)

**VS Code (no token needed):**

1. Build the firmware (above).
2. Open `simulation/wokwi/` as the VS Code workspace folder (it must contain
   `wokwi.toml` + `diagram.json` at its root).
3. `F1` → **Wokwi: Start Simulator**. The ESP32 boots; the serial monitor
   shows `[scenesense] firmware 1.0.0 ready`.
4. Follow [`test-plan.md`](test-plan.md) mode B: type protocol lines into the
   serial monitor and watch the LED indicators.

**Wokwi web editor (no local install):** create a project at
<https://wokwi.com> (board "ESP32 DevKit V1"), then paste the contents of
`diagram.json` into the diagram editor tab and the built firmware binary per
the Wokwi prompt. Note the web editor simulates the diagram only — it does
not read `wokwi.toml`, so point it at your build output if asked for
firmware; the VS Code route above is the faithful one.

**Just want to see the layout?** The web editor route above renders the
whole design from `diagram.json` alone — board, LED channels, and annotation
blocks; the firmware binary is only needed to *start* the simulation, not to
view the circuit. (There is no CI screenshot: `wokwi-cli` captures a single
chip's framebuffer, not the full diagram canvas.)

Serial input quirk: since extension 2.1.0 the VS Code serial terminal sends
typed lines blindly (no echo; Enter sends line + `\n`, which the firmware
tolerates). For a typed-input experience, add `rfc2217ServerPort = 4000` to
the `[wokwi]` section of `wokwi.toml` and connect with PuTTY (telnet mode)
or pyserial (`rfc2217://localhost:4000`) — see
[Wokwi serial port forwarding](https://docs.wokwi.com/vscode/project-config).
(Do not commit that line; it is a local convenience.)

To run the **full SceneSense pipeline** (screen → capture → AI → decision →
wire → firmware) against this simulation instead of typing protocol lines by
hand, see [`simulation/e2e/README.md`](../e2e/README.md).

Board note: the diagram uses `wokwi-esp32-devkit-v1` (the classic ESP32
DevKit V1, matching the firmware target `esp32:esp32:esp32`). `wokwi-cli
lint` flags it "undocumented" in Wokwi's parts registry — it is a real,
widely used board part listed in the
[diagram-format docs](https://docs.wokwi.com/diagram-format); the info is
about doc coverage, not validity.

## Automated runs (Wokwi CLI)

Requires a token (never commit it):

```
wokwi-cli . --scenario scenario.yaml --timeout 90000
```

`scenario.yaml` drives SIM-001..SIM-012 in one simulation run via the
documented scenario API (`write-serial` / `wait-serial` / `expect-pin`).
**Verified 2026-12-29**: the first full run passed in CI (PR #127, wokwi-cli
0.29.1 — "Scenario completed successfully"). The `wokwi` CI job below is
manual-only since 2026-12-30 (D-019) — it no longer re-runs on every PR. The
scenario API is still alpha; a CLI upgrade can break the file, so treat a red
`wokwi` job as possible API drift first.

## Wokwi CI (manual-only)

The `wokwi` job in `.github/workflows/ci.yml` runs this scenario on demand —
**workflow_dispatch only** since 2026-12-30 (D-019). It never runs on PRs
(per-PR Actions minutes + Wokwi token quota, and it was the slowest check);
trigger it from the Actions tab when `firmware/` or `simulation/` changes.
Pinned arduino-cli 1.6.1 + esp32 core 2.0.17 + ArduinoJson 6.21.5 build the
firmware into `simulation/wokwi/build/`, then checksum-verified wokwi-cli
0.29.1 runs `scenario.yaml` (90 s simulated-time cap) and uploads the
serial log as an artifact. It authenticates via the `WOKWI_CLI_TOKEN`
repository secret (owner-created 2026-12-29). Branch protection requires
lint + test only; the job is not a required check.

Token hygiene (unchanged): never paste the token into chat, commits, logs,
or any tracked file; the workflow references it only via
`${{ secrets.WOKWI_CLI_TOKEN }}`. Rotate it at
<https://wokwi.com/dashboard/ci> if it ever leaks.

## Circuit notes (physical build — NOT simulated)

Sourced from `docs/hardware/WIRING.md` and `docs/hardware/DIFFUSER.md`;
these are physical-electrical claims, distinct from the simulation
observations above.

- **Low-side switching:** every valve/fan is driven through a logic-level
  N-channel MOSFET (AO3400A-class, RDS(on) specified at VGS ≤ 2.5–3.0 V —
  never an IRF520 module). GPIO → gate series resistor (100–220 Ω) → gate;
  100 kΩ gate pull-down to keep the output OFF during ESP32 boot/reset.
- **Flyback:** one diode per solenoid coil (1N4007 acceptable for initial
  low-frequency switching), **band/cathode to +12 V, anode to the
  coil-negative/MOSFET-drain node**. Reversed, it shorts the rail when the
  valve energizes. No flyback diode across the brushless fan unless its
  manufacturer says so.
- **Supply separation / common ground:** ESP32 powered from PC USB only;
  valves/blower from a separate regulated 12 V rail. Non-isolated drivers
  require the mandatory tie: 12 V (−) ↔ ESP32 GND, without which gate
  signals float. Keep actuator current out of ESP32 ground traces. Never
  connect 12 V to ESP32 3V3/5V/VIN/GPIO. No solderless breadboard for
  actuator current.
- **Fuse:** inline fuse in the 12 V (+) lead, close to the adapter output;
  value chosen only after measuring real load currents (WIRING.md budget:
  ~2.5–3.2 A worst case all five + fan). Bulk 470–1000 µF/25 V + 100 nF
  bypass near the driver distribution.

## Known issues

- **Pin-map inconsistency across docs:** `firmware/scenesense_esp32/config.h`
  is canonical (pine=18, cold_mint=5, petrichor=21, sea_breeze=19,
  smoke=22, fan=23, LED=2). `docs/SceneSense_Hardware_Shopping_List.md` §4
  and brief §3.1 propose a different map (valves 18/19/21/22/25, LED 26) —
  those are drafts/proposals and were NOT applied. The shopping-list doc
  itself flags a firmware action for its map; whoever owns that doc must
  reconcile it with `config.h` + `tests/unit/device/test_firmware_protocol_parity.py`
  (which pins the config.h table) before any pin change.
- **GPIO2 / GPIO5 are strapping pins** on real hardware (flagged in
  `config.h`, `docs/hardware/WIRING.md` §1). Wokwi simulates them as
  ordinary GPIOs; boot behavior on a real board is unverified.
- **Scenario API is alpha** (wokwi-cli 0.29.x): the run is verified green in
  CI, but a CLI upgrade can break `scenario.yaml` — see "Automated runs".
- Firmware has never run on physical hardware (issue #20 open).

## Physical validation handoff

The simulation is a pre-bench smoke test only. The owner's acceptance
sequence is **Gates 0–4 in
`docs/SceneSense_Hardware_Shopping_List.md` §7** (firmware/toolchain →
electrical bench → one-channel airflow → controlled scent → five-cartridge
expansion); do not duplicate or skip it. Wokwi-specific delta before Gate 1:

- [ ] Run test-plan.md mode B (manual) once and record results per §7.1 of
      the brief; file any firmware bug it surfaces before touching hardware.
- [ ] Treat every SIM result as logic-level only: pin states and serial
      responses, never electrical safety.
- [ ] Re-verify the GPIO2/GPIO5 strapping judgment call on the actual board
      (Gate 0/1 items) — the simulation cannot catch it.
- [ ] Follow the brief §11 rule: validate **one** complete channel physically
      before populating five.

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| `firmware binary ... not found in workspace` | Build first (command above); paths in `wokwi.toml` are relative to it and use forward slashes. |
| Compile errors mentioning `ledcSetup`/`ledcAttachPin` | esp32 core 3.x installed — install/switch to 2.0.17. |
| Compile errors in ArduinoJson | v7 installed — install 6.21.5. |
| No serial output | The board must be first in the diagram for the serial monitor to attach (it is); make sure the simulator tab is visible or the sim may pause. |
| Typed serial commands seem ignored | Blind-typing quirk (no echo since ext. 2.1.0); press Enter to send. Or use the RFC2217 option. |
| `expect-pin` rejects `D18`-style names in scenario runs | Alpha API drift — retry with raw GPIO numbers (`"18"`). |
| `wokwi-cli lint` info about undocumented part | Expected for `wokwi-esp32-devkit-v1`; see board note above. |

## References (verified 2026-12-29)

- diagram.json format + supported boards: <https://docs.wokwi.com/diagram-format>
- wokwi.toml / firmware paths / RFC2217: <https://docs.wokwi.com/vscode/project-config>
- ESP32 simulation features (GPIO, LEDC PWM ✔): <https://docs.wokwi.com/guides/esp32>
- CLI install/usage/lint: <https://docs.wokwi.com/wokwi-ci/cli-installation>, <https://docs.wokwi.com/wokwi-ci/cli-usage>
- Automation scenarios (alpha): <https://docs.wokwi.com/wokwi-ci/automation-scenarios>
- Part references: [wokwi-led](https://docs.wokwi.com/parts/wokwi-led), [wokwi-resistor](https://docs.wokwi.com/parts/wokwi-resistor)
- Repo: `firmware/README.md` (build + validation record), `docs/hardware/PROTOCOL.md` (wire contract), `docs/hardware/WIRING.md` (physical wiring)