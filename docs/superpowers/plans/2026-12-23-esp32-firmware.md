STATUS: APPROVED

# ESP32 Firmware (issue #20) — implementation plan

Companion to `docs/superpowers/specs/2026-12-23-esp32-firmware-design.md`
(same date). Right-sized: one branch, one MR.

## Technical solution

Arduino-framework sketch `firmware/scenesense_esp32/` (classic ESP32,
DevKitC-class, per ESP32.md). Modules follow the ESP32.md sketch, consolidated
where the doc's split would be boilerplate:

| File | Role |
|------|------|
| `scenesense_esp32.ino` | boot, serial line reader/overflow resync, dispatch, LED |
| `config.h` | versions, pins, fan PWM, max duration, nine stable error codes, cartridge name + valve-pin tables |
| `protocol.h` / `protocol.cpp` | JSON parse/validate, response builders, command dispatch |
| `controller.h` / `controller.cpp` | valve/fan actuation, non-blocking diffusion timer, safe startup |

Dependencies: Arduino core for ESP32 **2.x** (3.x removed the LEDC channel
API this sketch uses), ArduinoJson 6.x. Both pinned in `firmware/README.md`.

## Affected modules

- New: `firmware/scenesense_esp32/*` (5 files + README), 
  `tests/unit/device/test_firmware_protocol_parity.py`,
  `docs/hardware/` — no change (PROTOCOL.md stays binding as-is),
  `docs/superpowers/specs|plans/2026-12-23-esp32-firmware*`,
  `docs/DECISIONS.md` (new D-013), `docs/development/TASKS.md` (§10 status).
- Unchanged: `app/device/*` (no parity gap found — SimulatedTransport already
  mirrors the contract), `config.yaml`, CI.

## Data flow

Host `SerialController` -> newline JSON -> firmware line reader ->
`handle_request()` -> validate -> `controller::start/stop` + ack/nack line ->
host `_wait_for`. Activation runs on a `millis()` deadline checked in `loop()`.

## Key semantics (pinned by issue #20 / host code)

- Dedupe: last activate id remembered; same-id repeat -> ack without re-fire.
- Replace: different-id activate while running -> stop() then start new.
- Ack immediately; diffusion duration never blocks the loop (NFR1).
- Duration range `(0, 10]` seconds; intensity integral 0-100 -> LEDC duty.
- `hello` always answers `status: "ready"` after setup (the booting window is
  not observable over serial — disclosed).

## Test strategy

- Host suite stays green (no host behavior change).
- New parity test extracts the cartridge-name table, `ERR_*` error-code macros,
  `PROTOCOL_VERSION`, and valve-pin table from `config.h` and compares to
  `app/device/protocol.py` + `serial_controller.py` constants.
- Firmware compile/flash verification is owner-gated: checklist in
  `firmware/README.md`; PR states compile-unverified locally.

## Implementation sequence

1. Spec + plan (this pair of docs).
2. Firmware sources.
3. Parity test + full suite + ruff baseline check.
4. Docs: README checklist, DECISIONS D-013, TASKS.md §10 status.
5. Independent whole-branch review; fixes; push; PR; watch CI.

## Rollback

Pure addition (new directory, new test, docs); reverting the merge commit is
safe. No config, no host behavior, no migration.

## Definition of done

AC1-AC4 from the spec, plus independent review pass complete, CI green.