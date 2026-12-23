STATUS: APPROVED

# ESP32 Firmware (issue #20) — design

## Objective

Ship the device-side firmware for the ESP32 diffuser controller so the flashed
board parses host commands per `docs/hardware/PROTOCOL.md`, actuates the right
cartridge valve + fan, and reports status back for ACK handling. Hardware
validation is gated on the owner (no physical ESP32 in this environment); this
spec covers the firmware implementation, host-side parity protection, and an
owner validation checklist.

## Problem statement

Issue #20 is the only open Phase 1 issue. The host side is merged (PR #37) and
simulation-verified; `SimulatedTransport` in `app/device/transport.py` is the
recorded behavioral reference the firmware must mirror. No firmware code
exists, and the issue also establishes where firmware lives in the repo.

## Binding contract (from the record, not invented here)

- Framing: newline-delimited compact JSON; envelope `{id, type, payload, timestamp}`
  (host plan pinned this; PROTOCOL.md leaves framing open).
- Cartridge vocabulary: `pine`, `cold_mint`, `petrichor`, `sea_breeze`, `smoke`
  (supersedes SCENT_CARTRIDGES.md naming).
- Responses: `hello_response` `{payload: {device, firmware, status: ready|booting}}`,
  `heartbeat_response` `{id, type}`, `ack`/`nack` with `payload.error` drawn
  only from the nine stable codes.
- Host retry semantics: activate retried with the SAME id on timeout, once with
  a FRESH id after reconnect. The firmware must dedupe by id or treat
  re-activate as replace so one scene change never diffuses twice.
- Logging: do not over-log received lines.

## Functional requirements

- FR1 Serial parser: read newline-delimited lines from USB serial at 115200
  8N1; reject over-long lines and malformed/non-object JSON with
  `nack invalid_json`; unknown `type` with `nack invalid_command`; missing or
  non-string `id`/`type` with `nack invalid_payload`.
- FR2 Commands: `hello`, `activate`, `stop`, `heartbeat`, `status`, `reset`
  (the PROTOCOL.md Phase 1 command set; the host currently sends only the
  first, third-via-stop-never, and second — `stop`/`status`/`reset` exist in
  the binding doc and are cheap).
- FR3 Activate validation: unknown cartridge -> `invalid_cartridge`;
  non-integral or out-of-range intensity (0-100) -> `invalid_intensity`;
  duration <= 0 or > 10 s (ESP32.md Maximum Runtime) -> `invalid_duration`;
  missing/wrong-typed payload fields -> `invalid_payload`.
- FR4 Actuation: open exactly one cartridge valve, run the fan at PWM duty
  proportional to intensity, auto-close after the duration via a non-blocking
  timer (never block the loop); `stop` closes immediately. Replace semantics:
  a new activation with a different id cancels the running one.
- FR5 Dedupe: an `activate` repeating the last activate id is acked without
  re-firing (same-id host retry must not double-diffuse).
- FR6 Fan control: LEDC PWM on the fan pin; duty = intensity percent.
- FR7 Timer management: per-activation deadline capped at MAX_DURATION_S;
  safe startup (all outputs off in `begin()`).
- FR8 Status reporting: `hello_response` (device/firmware/status),
  `status_response` `{payload: {state, uptime, firmware}}` where state is
  `ready` or `busy`; heartbeat answered silently at log level.

## Non-functional requirements

- NFR1 ACK latency target < 50 ms (PROTOCOL.md): ack immediately on accept;
  diffusion runs in the background.
- NFR2 No host-side behavior change: the host suite must stay green; no
  config changes (config-sync test untouched).
- NFR3 Host-side parity test pins the firmware's cartridge vocabulary, error
  codes, and protocol version to `app/device/protocol.py`.
- NFR4 Firmware must NOT be claimed compile- or hardware-verified on this
  machine (no ESP32 toolchain present; disclosed in the PR).

## Approaches

1. **Arduino framework sketch under `firmware/scenesense_esp32/`** (chosen):
   arduino-cli/Arduino-IDE compatible; ESP32.md already sketches `.cpp`/`.h`
   modules; lowest-friction path for the owner to flash a DevKit-class board;
   ArduinoJson 6.x for parsing. Trade-off: less "industrial" than ESP-IDF.
2. ESP-IDF component: more structure, heavier toolchain and owner setup, and
   the record never mentions ESP-IDF. Rejected: setup cost without record support.
3. PlatformIO project: same code, but adds a third tool as a hard requirement
   when arduino-cli compiles the identical sketch. Rejected.

The framework choice (Arduino) is NOT pinned by the record — it is a
disclosed judgment call; the wire contract is framework-independent.

## Firmware location decision

The issue says "this issue also establishes where firmware lives in the repo"
without naming a spot; ESP32.md sketches `firmware/` with module files. Chosen:
`firmware/scenesense_esp32/` (sketch dir name = `.ino` name, arduino-cli
convention). Disclosed.

## Edge cases

- Same-id activate retry -> ack, no re-fire (FR5).
- New activate while running -> replace (valve/fan switch, single timer).
- Line longer than the buffer -> `invalid_json`, resync at next newline.
- Garbage/non-object JSON -> `invalid_json` with no id echo.
- `reset` -> ack, then `ESP.restart()`.

## Privacy/security

USB serial is a trusted local link (PROTOCOL.md Phase 1 assumption). No
network, no data collection, no new sensitive-data surface.

## Out of scope

- Hardware flashing/validation (owner-gated; checklist delivered).
- Busy-nack path for activate (replace semantics chosen; `busy` code exists in
  the vocabulary but is not emitted for activate).
- OTA, telemetry, wireless transports, purge cycles (future phases).
- Four-pattern LED states from ESP32.md reduced to: solid = ready,
  ~4 Hz blink = diffusing. Disclosed simplification.

## Acceptance criteria

- AC1 Firmware sources implement FR1-FR8 and live under `firmware/`.
- AC2 `python -m pytest` green including the new parity test; no new ruff
  findings on changed files.
- AC3 Owner checklist (build/flash/pair/end-to-end) in `firmware/README.md`.
- AC4 PR states "compile-unverified locally" and never claims hardware testing.

## Risks

- Compile-unverified: no toolchain here; API drift (ArduinoJson 6 vs 7,
  LEDC 2.x vs 3.x) is the main compile risk — mitigated by pinning versions in
  the README and keeping to long-stable APIs.
- Pin map: ESP32.md documents four valves for five cartridges; `cold_mint`
  pin (GPIO5) is a judgment call to verify on the real board.