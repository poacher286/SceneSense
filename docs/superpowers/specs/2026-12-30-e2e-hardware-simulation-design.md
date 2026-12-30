# End-to-End Hardware Simulation Runbook — Design

**Date:** 2026-12-30
**Status:** ✅ **Approved 2026-12-30** — approved via Plannotator (zero annotations); shipped in PR #132
**Size:** Small change (one new runbook + one cross-link; throwaway verification spike, not committed)

## Intent

The owner wants one solid, repeatable way to see — and understand — the entire
SceneSense flow running together: screen content → capture → CLIP →
stabilizer → decision engine → serial wire → **real ESP32 firmware** →
fan/valve outputs. Two hardware simulations already exist (Wokwi chip-level,
Velxio board-level) and the app has an in-process `SimulatedTransport`, but
nothing connects the app pipeline to the real firmware. This change adds the
connecting runbook: the real app drives the Wokwi-simulated ESP32 over
RFC2217 serial forwarding.

## What exists (recon, 2026-12-30)

- `serial_port` config accepts any non-empty string (`config/loader.py`
  validation). **Correction (throwaway spike, 2026-12-30):** the original
  "zero app code changes" claim is falsified — pyserial dispatches
  `rfc2217://`/`socket://` URLs only through `serial.serial_for_url`, not the
  `serial.Serial` constructor `SerialTransport` used (Win32 `CreateFile`
  rejects the URL string). Minimal fix shipped with the runbook: `SerialTransport`
  default factory → `serial.serial_for_url` (one line; plain COM paths fall
  through to the native Serial class unchanged; regression test in
  `tests/unit/device/test_transport.py`). The user-facing story stays
  config-only. The spike also found the runbook must set
  `SCENESENSE_SIMULATION=false` — a machine-local `simulation: true` routes
  the controller to the in-process boilerplate device before `serial_port`
  is ever consulted (`serial_controller.py` `_factory`).
- The RFC2217 serial server is a Wokwi VS Code extension feature
  (docs.wokwi.com/vscode/project-config); `simulation/wokwi/README.md`
  already blesses this path (local-only `rfc2217ServerPort` line, never
  committed).
- Machine state: no VS Code installed (winget available), arduino-cli present,
  firmware build artifacts present, repo venv has torch 2.13.0+cu130 (CUDA
  available) and pyserial 3.5.
- Demo content exists: `C:\Users\poach\scenesense-calibration` — 56 images
  (AC renders + royalty-free photos) + `labels.json` ground truth; the very
  assets the shipped CLIP config was tuned on.
- Firmware serial output is the boot banner + protocol responses only; the
  fan/valve end of the flow is **visual** (channel LEDs in the sim window).

## Goals

- A runbook at `simulation/e2e/README.md` walking the owner through:
  one-time setup → firmware build → simulator start with RFC2217 → app
  pointed at the simulated device → displaying scene content → observing
  every stage live, with expected output at each stage.
- The app-side seam proven by a throwaway spike before the runbook claims it.
- A cross-link from `simulation/wokwi/README.md` to the runbook.

## Non-goals

- No app code changes; no new simulation technology; no CI integration
  (RFC2217 needs a visible GUI session).
- Not hardware validation: issue #20 stays open. This is an understanding
  tool; its results are logic-level evidence only (same non-goals as the
  Wokwi README — no claim about electrical safety or real actuators).
- No Velxio integration (no headless/external-serial path; the visual focus
  is Wokwi).
- No automated VS Code install or Wokwi license activation (owner-side,
  one-time; I can run the winget + extension-install commands if asked —
  license activation itself is an interactive browser flow).

## Approaches

- **A — VS Code + Wokwi extension + RFC2217 (chosen).** The documented path,
  zero app code, and the visual tail: a channel LED lights when the decision
  engine fires. Cost: one-time VS Code + extension + free license activation
  (the owner already has a Wokwi account — the CI token). The sim tab must
  stay visible or the simulation pauses.
- **B — headless wokwi-cli + bridge runner (rejected).** ~100 lines of new
  code bridging the CLI's stdin/stdout into `SerialController`'s existing
  `transport=` seam; single-log flow view but no visual tail, and the token
  requirement for plain (non-scenario) runs is unverified. Stays as the
  fallback if A proves impossible.
- **C — manual viewing of the existing sims (rejected).** Does not connect
  the app pipeline; the owner asked for the full screen-to-fan path.

Owner picked A (2026-12-30).

## Verification

- **Throwaway spike (not committed):** a small fake device TCP line server;
  run the real app with `serial_port: socket://localhost:<port>`; confirm the
  hello handshake completes and `SerialController` logs the device ready.
  `socket://` proves the app-side seam (config → pyserial URL handler →
  controller timing over a network transport). The rfc2217 leg is Wokwi's
  documented feature and is verified on the owner's first run via the
  runbook's expected-output checklist.
- **Runbook first-run checklist** (doubles as the verification script for the
  Wokwi leg): boot banner in the serial monitor → handshake line in the app
  log → `activate` sent on a scene transition → firmware `ack` → channel LED
  change in the sim window.

## User-side one-time setup (runbook content)

1. Install VS Code (winget or installer) + the Wokwi for VS Code extension.
2. Activate the free Wokwi license (F1 → "Wokwi: Request a new License").
3. Nothing else: firmware build, the local `wokwi.toml` edit, app config,
   and content display are all per-run steps in the runbook.

## Left to the builder

- Runbook structure/wording; a suggested demo sequence drawn from
  `labels.json` (e.g., forest → fire → ocean, each with the expected scent
  and cartridge); troubleshooting entries (hidden-tab pause, port already
  in use, handshake-retry warnings, slow first CLIP load).
- The throwaway spike script (job tmp, never committed).
- The cross-link edit in `simulation/wokwi/README.md`.