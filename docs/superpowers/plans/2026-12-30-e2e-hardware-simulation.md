STATUS: APPROVED (PLAN: APPROVED, 2026-12-30 — Plannotator, zero annotations; executed inline, merged via PR #132)

# End-to-End Hardware Simulation Runbook — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a runbook that runs the full SceneSense pipeline — screen → capture → CLIP → stabilizer → decision engine → serial wire → real ESP32 firmware in Wokwi → fan/valve outputs — against the Wokwi-simulated device over RFC2217, with the app-side serial seam proven first by a throwaway spike.

**Architecture:** Documentation-only deliverable (`simulation/e2e/README.md` + one cross-link in `simulation/wokwi/README.md`). **Correction (shipped in `04d1df9`, PR #132):** this plan claimed no app code changes — the execution spike falsified that: installed pyserial 3.5's `serial.Serial` is the raw win32 class with no URL dispatch, so `SerialTransport`'s default factory became `serial.serial_for_url` (one line + a real-loopback-socket regression test; ledgered ruling — the spec carries the correction paragraph). A throwaway spike script (never committed; a re-runnable copy is embedded in the runbook appendix) proves the seam — `SCENESENSE_SERIAL_PORT` env → `ConfigLoader` → `SerialController` → pyserial URL → hello/activate/ack round-trip — against a stdlib fake TCP device before the runbook claims it works.

**Tech Stack:** Python 3 (repo venv `.venv`), pyserial 3.5 URL handlers, stdlib `socket`/`json` (spike), Wokwi VS Code extension + RFC2217 serial server, PowerShell (user platform), arduino-cli (already installed).

**Spec:** `docs/superpowers/specs/2026-12-30-e2e-hardware-simulation-design.md` (approved via Plannotator 2026-12-30)

## Global Constraints

- Zero app code changes; zero new dependencies (design: Goals/Non-goals). **Amended at execution:** one app-code change shipped (`04d1df9` — `serial_for_url` default factory + regression test); see the Architecture correction.
- The `rfc2217ServerPort` line in `simulation/wokwi/wokwi.toml` is a local-only edit — **never committed** (existing rule in `simulation/wokwi/README.md`).
- Never modify `firmware/`. This is not hardware validation: issue #20 stays open; every claim in the runbook is logic-level only (same non-goals as the Wokwi README — no electrical-safety or real-actuator claims).
- Spike scripts live in `$CLAUDE_JOB_DIR/tmp/e2e_spike/` and are never committed; the runbook appendix embeds the final script text so it stays re-runnable.
- No secrets anywhere: never write a Wokwi token or license value into any file, commit, or chat message.
- All commands target Windows/PowerShell and resolve from the repo root; file references are repo-root-relative.
- Runbook location is fixed: `simulation/e2e/README.md`. Cross-link edit confined to `simulation/wokwi/README.md`.
- Work commits on branch `docs/e2e-sim-runbook` cut from current local `main` (which already carries the design-doc commit `5fb527d`); main is protected — finish with push + PR per repo convention.

## Review Focus

Failure modes the spec implies but no task's tests exercise; each is pinned to a step below.

1. **No connection at boot** — `SerialController._run` connects lazily on the first queued command; a user watching the app log after boot sees no handshake and concludes the bridge is broken. → Pinned: Task 2 Step 3 grep requires the runbook to state the lazy-connect expectation explicitly.
2. **Hidden Wokwi tab pauses the simulation** — handshake then times out and looks like an app bug (documented Wokwi behavior). → Pinned: Task 2 Step 3 grep requires the tab-visible troubleshooting entry.
3. **Env override silently not applied** — wrong var name or confusion with `config.local.yaml` (env overrides win per the documented load order). → Pinned: Task 1 spike drives the exact env path (`SCENESENSE_SERIAL_PORT`) and must PASS; Task 2 Step 3 grep requires the var name verbatim.
4. **2–3 s mapped durations** — channel LEDs flash briefly; the user misses the visual payoff. → Pinned: Task 2 Step 3 grep requires the observability note + the extend-duration tip (cap 10 s, `FIRMWARE_MAX_DURATION_S`).
5. **Demo content unavailable or on the wrong monitor** — calibration library is local-only; capture grabs the selected/primary monitor. → Pinned: Task 2 Step 3 grep requires the any-image fallback + `monitor_index` note.
6. **Known recognition misses read as bridge failure** — Forest gap (D-002) and the accepted shipped trade mean some ground-truth images won't fire. → Pinned: Task 2 Step 3 grep requires the honesty note.

---

### Task 1: Throwaway spike — prove the serial seam over `socket://`

**Files:**
- Create (throwaway, never committed): `$CLAUDE_JOB_DIR/tmp/e2e_spike/spike.py`
- No repo files change.

**Interfaces:**
- Consumes: `SerialController(event_bus, config=..., logger=...)` + `.start()` (`app/device/serial_controller.py`); `EventBus` (`app/events/event_bus.py`); `ConfigLoader().load()` (`config/loader.py`); pyserial `socket://` URL handling via `SerialTransport` (`app/device/transport.py`). Fake-device response JSON shapes copied verbatim from `SimulatedTransport.write_line` (`app/device/transport.py` lines ~89–104): `hello_response` with `payload {"device": "ESP32", "firmware": "1.0.0", "status": "ready"}`, `heartbeat_response`, and bare `ack` echoing the request `id` — all newline-terminated per `to_wire` in `app/device/protocol.py`.
- Produces: recorded evidence (server-received command log + controller log lines + PASS) that Task 2's runbook cites as "Verified 2026-12-30" and embeds verbatim in its appendix.

- [ ] **Step 1: Confirm the three pinned facts before writing code**

Read and note: (a) the env-override mapping in `config/loader.py` (`_ENV_PREFIX = "SCENESENSE_"` — confirm the exact env name for `serial_port`, expected `SCENESENSE_SERIAL_PORT`); (b) `EventBus.publish` signature and the `ScentTriggered` bus string in `app/events/event_bus.py` / `app/events/events.py`; (c) the `SimulatedTransport` response shapes listed in Interfaces above. If any fact differs from what this plan assumes, use the real one and note the deviation in the commit-less output record.

- [ ] **Step 2: Write `spike.py`**

One self-contained script, stdlib + repo venv only:
- A `threading.Thread` daemon running a TCP server on `127.0.0.1` port `0` (OS-assigned; read the real port back from the socket). Newline-delimited JSON both ways. On each received command: append the parsed `type` + key payload fields to a `received` list, then respond per the copied shapes: `hello` → `hello_response` (ready), `activate` → `ack` (echo `id`), `heartbeat` → `heartbeat_response`, unparsable → the `SimulatedTransport` nack shape.
- Main flow, in order: `os.environ["SCENESENSE_SERIAL_PORT"] = f"socket://127.0.0.1:{port}"` → `config = ConfigLoader().load()` → assert `config["serial_port"]` equals that URL (proves the env path) → build `EventBus` + `SerialController(bus, config=config, logger=<repo Logger>)` → `ctrl.start()` → publish `ScentTriggered` with `{"scent": "Forest", "intensity": 0.8, "duration": 5.0}` → sleep ~3 s → assertions:
  ```python
  assert any(m["type"] == "hello" for m in received)
  act = next(m for m in received if m["type"] == "activate")
  assert act["payload"]["cartridge"] == "pine"   # Forest -> pine, SCENT_TO_CARTRIDGE
  assert act["payload"]["intensity"] == 80       # 0.8 * 100, rounded
  ```
- Print `PASS` plus the full `received` log, or the failing assert. Close the controller and server on exit.

- [ ] **Step 3: Run the spike**

Run: `.venv/Scripts/python.exe "$CLAUDE_JOB_DIR/tmp/e2e_spike/spike.py"` (from repo root; `$CLAUDE_JOB_DIR/tmp` is this session's scratch dir)
Expected: `PASS`, received log shows `hello` then `activate` (cartridge `pine`), and the controller's logger output shows `device handshake complete` and `activate ... acknowledged`.

- [ ] **Step 4: On failure, diagnose — do not paper over**

If the seam fails, fix the spike script first (likely causes: env-name mismatch, wrong publish signature, missing newline in responses). A genuine controller/pyserial failure is a stop-and-report: the runbook must not claim a verified seam.

- [ ] **Step 5: Record — no commit**

Keep the PASS output and the final `spike.py` text; Task 2 consumes both. Nothing is committed in this task (throwaway by design — Global Constraints).

---

### Task 2: Runbook + cross-link

**Files:**
- Create: `simulation/e2e/README.md`
- Modify: `simulation/wokwi/README.md` (one cross-link)

**Interfaces:**
- Consumes: Task 1's `spike.py` text + PASS evidence (appendix + verification note); pinned values below.
- Produces: the committed runbook; the cross-link line in the Wokwi README.

Pinned values the runbook must use verbatim (all confirmed against the repo 2026-12-30):
- Env path: `$env:SCENESENSE_SERIAL_PORT = "rfc2217://localhost:4000"; python -m app.main` (repo root).
- Scene→scent→cartridge→GPIO (from `config/loader.py` `scene_mappings` + `SCENT_TO_CARTRIDGE` + `firmware/scenesense_esp32/config.h`): Forest→Pine→`pine`→GPIO 18; Rain→Petrichor→`petrichor`→GPIO 21; Ocean→SeaBreeze→`sea_breeze`→GPIO 19; Snow→ColdMint→`cold_mint`→GPIO 5; Fire→Smoke→`smoke`→GPIO 22; fan GPIO 23; status LED GPIO 2. Mapped durations are 2.0–3.0 s; firmware cap 10 s (`FIRMWARE_MAX_DURATION_S`).
- Demo sequence (all files confirmed present in `C:\Users\poach\scenesense-calibration\ac_renders\`):
  | Image | Ground truth | Expected scent/cartridge |
  |---|---|---|
  | `bf_1.jpg` | Fire | Smoke (`smoke`) |
  | `bf_2.jpg` | Ocean | SeaBreeze (`sea_breeze`) |
  | `syn_2.jpg` | Rain | Petrichor (`petrichor`) |
  | `val_0.jpg` | Snow | ColdMint (`cold_mint`) |
  | optional `bf_0.jpg` | Forest+Ocean | Pine+SeaBreeze — SS-012 mixture demo |
- Local-only `wokwi.toml` edit: `rfc2217ServerPort = 4000` under `[wokwi]`; never committed.
- One-time setup commands: `winget install Microsoft.VisualStudioCode`; `code --install-extension wokwi.wokwi-vscode`; license via F1 → "Wokwi: Request a new License" (free account).
- Firmware rebuild command copied string-identical from `simulation/wokwi/README.md` ("Build the firmware" section).

- [ ] **Step 1: Write `simulation/e2e/README.md`**

Prose is the implementer's; the section list and required content are fixed:
1. **What this is / what this proves** — the full pipeline against the real firmware in Wokwi; logic-level evidence only; #20 stays open; no electrical-safety claim (point at the Wokwi README non-goals).
2. **One-time setup** — the three setup commands above; note arduino-cli and the firmware build artifacts already exist on the dev machine.
3. **Per run** — (a) optional firmware rebuild if `firmware/` changed; (b) the local `wokwi.toml` edit with a bold never-commit warning; (c) open `simulation/wokwi/` in VS Code → F1 "Wokwi: Start Simulator" → expect `[scenesense] firmware 1.0.0 ready` in the serial monitor; keep the tab visible; (d) the app command (env path pinned above; alternative: `serial_port` via `config.local.yaml` / settings UI); (e) **expectation-setting: the device connects lazily — handshake happens on the first scent trigger, not at boot**; (f) the demo-sequence table with a "hold each image a few seconds until the app log shows `Stable scene`" instruction and the fullscreen-display tip (browser F11); (g) an observation guide with the three views — app log stages (`Capture metrics` → `[DEBUG]` per-frame scores → `Stable scene: ...` → decision → `ScentTriggered` → `activate <id> sent` (DEBUG) → `activate <id> acknowledged` (INFO)), Wokwi serial monitor (activate JSON → ack), sim window (channel LED + fan per the pinned GPIO table), plus the observability note: durations are 2–3 s so LEDs flash briefly; extend via `decision.scene_mappings.<scene>.duration` in `config.local.yaml` up to the 10 s firmware cap.
4. **First-run checklist** — boot banner seen; handshake logged on first trigger; `ack` per activate; LED changes on the sim window; heartbeats ~every 5 s when idle; cooldown note (the same scene will not re-fire inside the decision cooldown — switch scenes to fire again).
5. **Troubleshooting** (table) — hidden tab pauses the sim; `device not ready` handshake retries (firmware booting / sim paused); port 4000 already in use; slow first CLIP load (weights cache); image on a non-selected monitor (`monitor_index`); recognition misses are flow data, not bridge failure (Forest gap D-002, accepted shipped trade — any fullscreen image works, the library is a convenience); env var typos (`SCENESENSE_` prefix; env overrides `config.local.yaml`).
6. **Appendix — verify the app-side seam without Wokwi** — embed the Task 1 `spike.py` text verbatim in a fenced code block, run instructions (`.venv/Scripts/python.exe <path>`), and the line: "Verified 2026-12-30: PASS — fake device over `socket://`; hello + activate(pine, intensity 80) + ack observed" (adjust wording to the actual recorded evidence).

- [ ] **Step 2: Add the cross-link to `simulation/wokwi/README.md`**

One pointer sentence in or next to the "Open and run (manual mode)" section: for running the full SceneSense pipeline (screen → AI → decision → wire → firmware) against this simulation, see `simulation/e2e/README.md`.

- [ ] **Step 3: Verification pass (the test cycle for this documentation task)**

Run checks from the repo root and confirm each:
1. `python -m ruff check app tests` and `python -m pytest -q` still green (no repo code changed — this proves the doc-only claim).
2. Grep the new runbook for each required element (each is a Review-Focus pin): the never-commit warning on `rfc2217ServerPort`; the lazy-connect expectation; `SCENESENSE_SERIAL_PORT` verbatim; the tab-visible troubleshooting entry; the duration-observability note with the 10 s cap; the any-image fallback + `monitor_index`; the Forest-gap honesty note; the appendix spike script; the #20/stays-open statement.
3. Fact-check against the repo: GPIO numbers in the runbook match `firmware/scenesense_esp32/config.h`; the rebuild command matches `simulation/wokwi/README.md` string-identically; the five demo image paths exist on disk; scent/cartridge names match `SCENT_TO_CARTRIDGE` and `scene_mappings`.

- [ ] **Step 4: Commit on the feature branch**

```bash
git switch -c docs/e2e-sim-runbook   # from main, which carries 5fb527d (design doc)
git add -- simulation/e2e/README.md simulation/wokwi/README.md docs/superpowers/plans/2026-12-30-e2e-hardware-simulation.md
git commit -m "docs(sim): e2e runbook — full pipeline against the Wokwi-simulated ESP32 via RFC2217"
```
(End the message with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.)

- [ ] **Step 5: Finish the branch**

Push and open a PR per repo convention (main is protected; owner merges). Per the owner's standing expectation, offer the scenesense-pm whole-branch review before calling the PR merge-ready. PR description ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.