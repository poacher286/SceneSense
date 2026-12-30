# SceneSense Wokwi Test Plan — SIM-001..SIM-012

Validates the real SceneSense ESP32 firmware (`firmware/scenesense_esp32/`) in
the Wokwi simulation defined by `diagram.json` + `wokwi.toml` in this
directory. Scenario IDs and expected results follow
`docs/SceneSense_Wokwi_Claude_Implementation_Brief.md` §7.2.

## Run modes

| Mode | How | Requires | Status |
|------|-----|----------|--------|
| **A. Automated** | `wokwi-cli . --scenario scenario.yaml --timeout 90000` (from this directory), or the `wokwi` CI job | Wokwi CLI + `WOKWI_CLI_TOKEN` (see README "Wokwi CI") | **VERIFIED** — first full run passed 2026-12-29 in CI (PR #127, wokwi-cli 0.29.1): all 115 steps, "Scenario completed successfully". The CI job is manual-only since 2026-12-30 (D-019): dispatch from the Actions tab. |
| **B. Manual** | Wokwi for VS Code: build firmware, `Wokwi: Start Simulator`, type protocol lines into the serial monitor, watch the LED indicators | VS Code + Wokwi extension + arduino-cli toolchain (README "Prerequisites") | Procedure below. Fully reproducible without any token. |

Current verification state (2026-12-29): firmware **compiles clean** with the
pinned toolchain; `diagram.json` passes `wokwi-cli lint` (one info: the ESP32
DevKit V1 part is flagged "undocumented" by Wokwi's registry — it is a real,
widely-used board part). **Mode A has been executed and passed**: the full
scenario (all 12 SIM IDs, 115 steps) ran green in CI on PR #127
(run 52546165060, wokwi-cli 0.29.1) — "Scenario completed successfully";
the `wokwi` CI job recorded each run's result there (serial log uploaded as
the `wokwi-serial-log` artifact); since 2026-12-30 the job is manual-only
(D-019 — dispatch from the Actions tab, results still land there). **Mode B
(manual) has not been run yet.** Everything below is the plan; the CI run
log is the result record for mode A.

Per brief §7.1, when a run happens, record for each scenario: actual result,
pass/fail, and mode (automated/manual). Keep logs out of the repo (`.gitignore`
already covers `build/`, `*.log`, `serial_logs/`).

## Protocol quick reference

Newline-delimited compact JSON on the simulated serial monitor (115200).
Commands in, responses out. Responses are `\n`-terminated. Error codes are the
nine stable strings in `firmware/scenesense_esp32/config.h`.

## Scenarios

Output-state notation: `D18=1` means the GPIO18 net is HIGH → the pine valve
indicator LED lights. Pins per `config.h`: pine=18, cold_mint=5, petrichor=21,
sea_breeze=19, smoke=22, fan PWM=23, status LED=2.

### SIM-001 — Boot and safe state

- **Stimulus:** none (start simulation).
- **Expected serial:** `[scenesense] firmware 1.0.0 ready`.
- **Expected output state:** all five valve LEDs OFF (D18/D5/D21/D19/D22 LOW),
  fan indicator OFF (D23 duty 0), status LED solid ON (D2 HIGH = ready).
- **Automation:** `wait-serial` + `expect-pin` in `scenario.yaml`.

### SIM-002 — Serial handshake

- **Stimulus:**
  1. `{"id":"t1","type":"hello"}`
  2. `{"id":"t2","type":"heartbeat"}`
  3. `{"id":"t3","type":"status"}`
- **Expected serial (one line each):**
  1. `{"id":"t1","type":"hello_response","payload":{"device":"ESP32","firmware":"1.0.0","status":"ready"}}`
  2. `{"id":"t2","type":"heartbeat_response"}`
  3. `{"id":"t3","type":"status_response","payload":{"state":"ready","uptime":<s>,"firmware":"1.0.0"}}` (uptime increasing)
- **Expected output state:** unchanged (all safe).
- **Automation:** `write-serial` + `wait-serial` in `scenario.yaml`.

### SIM-003..SIM-007 — Individual scent channels

One scenario per channel; same shape, different cartridge/pin.

| ID | Cartridge | GPIO | Stimulus id |
|----|-----------|------|-------------|
| SIM-003 | pine | 18 | c1 |
| SIM-004 | cold_mint | 5 | c2 |
| SIM-005 | petrichor | 21 | c3 |
| SIM-006 | sea_breeze | 19 | c4 |
| SIM-007 | smoke | 22 | c5 |

- **Stimulus (SIM-003 example):**
  `{"id":"c1","type":"activate","payload":{"cartridge":"pine","intensity":50,"duration":2}}`
- **Expected serial:** `{"id":"c1","type":"ack"}` immediately (< 50 ms).
- **Expected output state:** ONLY the intended valve LED on; the other four
  valve LEDs off; fan indicator lit (duty ∝ intensity — at intensity 50 the
  orange LED glows dimmer/flickers vs. full duty; see SIM-008 note); status
  LED blinks ~4 Hz; after ~2 s everything returns to safe (valve LED off,
  fan off, status solid).
- **Automation:** `expect-pin` per channel in `scenario.yaml` (the scenario
  uses intensity 100 for pine so the fan pin reads a clean 1; see SIM-008).

### SIM-008 — Fan control

The protocol has **no standalone fan command** — the fan runs alongside
diffusion at `duty = intensity * 255 / 100` (LEDC 5 kHz, 8-bit), and `stop`
zeroes it.

- **Stimulus:**
  1. `{"id":"c6","type":"activate","payload":{"cartridge":"pine","intensity":100,"duration":5}}`
  2. `{"id":"c7","type":"stop"}`
- **Expected serial:** ack for both.
- **Expected output state:** during diffusion the fan indicator is lit (at
  intensity 100 duty = 255/255 → constant HIGH, so `expect-pin D23=1` is a
  valid automation check); after `stop` the fan indicator is off within one
  loop tick.
- **Boundary values (manual):** intensity 0 → valve opens but fan duty 0
  (no airflow — documented firmware behavior); intensity 100 → full duty.
  Intermediate duties are **not automatable** with `expect-pin` (it checks a
  static level, not PWM duty); observe the fan LED brightness/flicker
  manually, or accept the compile-level guarantee.
- **Automation:** on/off at intensity 100 + stop → automated; duty linearity
  1..99 → **manual only**.

### SIM-009 — Invalid command (rejected; outputs remain safe)

- **Stimulus / expected serial (one line each, in order):**
  1. `{"id":"b1","type":"activate","payload":{"cartridge":"rain","intensity":50,"duration":2}}` → `{"id":"b1","type":"nack","payload":{"error":"invalid_cartridge"}}`
  2. same with `"intensity":150` → `"error":"invalid_intensity"`
  3. same with `"intensity":50.5` (non-integer) → `"error":"invalid_intensity"`
  4. same with `"duration":0` → `"error":"invalid_duration"`
  5. same with `"duration":11` → `"error":"invalid_duration"`
- **Expected output state:** no valve/fan LED ever lights; status LED stays
  solid.
- **Automation:** automated in `scenario.yaml` (nack substrings + final
  pin checks).

### SIM-010 — Malformed input (rejected or ignored safely)

- **Stimulus / expected serial:**
  1. `this is not json` → `{"type":"nack","payload":{"error":"invalid_json"}}` (no `id` key — the line has none)
  2. a single line **longer than 511 chars** (e.g. 600 `x` characters) → exactly **one** `invalid_json` nack for the whole line; the discarded tail is not re-parsed
  3. `{"id":"b9","type":"dance"}` (unknown type) → `"error":"invalid_command"`
  4. `{"id":"b10","type":"activate"}` (missing payload) → `"error":"invalid_payload"`
- **Expected output state:** unchanged, safe, after every line.
- **Automation:** presence of each nack is automated; the **"exactly one
  nack"** property of the over-long line is **manual** (count the response
  lines in the serial monitor during a manual run).

### SIM-011 — Reboot/reset (outputs return to safe state)

- **Stimulus:**
  1. `{"id":"f1","type":"activate","payload":{"cartridge":"pine","intensity":50,"duration":5}}` (get a valve running)
  2. `{"id":"r1","type":"reset"}`
- **Expected serial:** `{"id":"r1","type":"ack"}` first, then the board
  reboots: ROM boot logs, then `[scenesense] firmware 1.0.0 ready` again.
- **Expected output state:** pine valve LED off immediately after ack
  (restart path), and after reboot everything safe again (all valves off,
  fan off, status solid).
- **Automation:** automated in `scenario.yaml` (placed **last** — the reboot
  ends the run).

### SIM-012 — Reconnect/retry (dedupe + replace semantics; no unintended activation)

Mirrors the host's retry behavior (`app/device/serial_controller.py`:
same-id resend on timeout) and the firmware's dedupe-by-id contract.

- **Stimulus:**
  1. `{"id":"d1","type":"activate","payload":{"cartridge":"pine","intensity":50,"duration":3}}` → ack; pine valve on.
  2. **Resend the exact same line** (same id `d1`) ~0.5 s later → ack **without re-firing** (timer not extended).
  3. Wait past the original 3 s end → pine valve must be OFF. If the
     duplicate had re-fired, it would still be ON at this check — that is
     the automation assertion.
  4. `{"id":"t9","type":"hello"}` (new host session) → then resend id `d1`
     again → this time it **must fire** (hello resets `lastId`).
  5. Replace: activate `sea_breeze` id `e1` duration 5, then activate
     `petrichor` id `e2` duration 2 mid-run → ack; sea_breeze valve off,
     petrichor on (valve switches, one timer); after ~2 s petrichor off.
- **Expected output state:** no double diffusion; one valve at a time
  (replace semantics); everything safe at the end.
- **Automation:** automated in `scenario.yaml`. Timing (from the first ack
  t0): explicit 500 ms gap, resend at ~t0+0.5 s, pin check ~2.8 s after the
  resend (~t0+3.3 s) — inside the window (t0+3.0 s deduped timer end,
  ~t0+3.5 s would-be re-fire end), so a re-fire would still read HIGH and
  fail the check. If step pacing makes it flaky on first run, scale the two
  delays proportionally and note it.
- **Documented risk (brief §6.4):** the host builds fresh command ids per
  app launch and `hello` resets the firmware's dedupe latch, so a reconnect
  with a *reused* id could in principle re-fire. The firmware comment in
  `protocol.cpp` records why this is accepted (stale ids would otherwise
  swallow a new session's first activate). Physical duplicate-actuation under
  all USB/serial failure modes is a brief §10 non-goal — not simulatable.

## What this plan cannot prove (brief §10 non-goals)

Valve opening pressure/flow, airflow through a real cartridge, scent
intensity/mixing/residue, human exposure safety, fan noise/vibration/bearing
life/thermals, real MOSFET temperature, PSU transients under real load, and
real-world duplicate physical actuation. These need datasheet review, bench
measurements, and the physical prototype (see README "Physical validation
handoff"). A lit simulated LED is **not** evidence a real valve driver is
electrically safe.

## Known simulator caveats affecting these scenarios

- **Strapping pins:** Wokwi's ESP32 simulation does not document boot-mode
  strapping-pin modeling; GPIO2 (status LED) and GPIO5 (cold_mint) are
  exercised as ordinary GPIOs here. Real-board boot behavior on those pins
  is a separate validation item (`firmware/README.md` checklist, `docs/hardware/WIRING.md` §1).
- **LED indicators are placeholders** for MOSFET driver + coil/fan loads; the
  diagram models no driver stage, no 12 V rail, no flyback (see README
  "Circuit notes").
- **VS Code serial input quirk:** since Wokwi-for-VS Code 2.1.0 the serial
  terminal accepts typed lines but does not echo them (blind typing works;
  Enter sends the line + `\n`, which the firmware tolerates). Alternatively
  enable `rfc2217ServerPort` in `wokwi.toml` and drive the sim with any
  RFC2217-capable terminal (PuTTY telnet mode) or pyserial.