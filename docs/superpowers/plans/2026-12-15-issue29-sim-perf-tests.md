STATUS: APPROVED

# Issue #29 (remaining) — Hardware Simulation + Performance Tests Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integration-level tests proving the Device Controller's protocol semantics through the real `SimulatedTransport`, plus deterministic CI-runnable tests for the capture-FPS and <500 ms end-to-end budgets.

**Architecture:** Test-only change. QA owns two new files under `tests/integration/`; Dev owns two implementation-doc updates. Scenario behaviour is expressed as test-side subclasses of the real `SimulatedTransport` (no `app/` changes, no new seams). Timing assertions use shipped budgets with deliberate margin.

**Tech Stack:** pytest, existing suite patterns (`FakeTransport`, `RecordingSim`, `_wait_until`, `_FakeMss`, hermetic `boot` fixture), PySide6-free CI subset.

**Spec:** `docs/superpowers/specs/2026-12-15-issue29-sim-perf-tests-design.md`

## Global Constraints

- No `app/` changes; no new dependencies; no display/port/GPU/torch/weights in tests.
- Zero new ruff findings; coverage gate stays green (`--cov-fail-under=87`).
- Wall-clock assertions: ≥1.6× margin over expected; never tighter than the product criterion.
- Hermetic config: patch the config seam; never read the developer's `config.local.yaml`.
- Ownership: QA owns `tests/`; Dev owns `docs/implementation/TESTING.md` + `PERFORMANCE.md`; PM owns spec/plan/ledger/knowledge docs.
- Local runs: `.venv/Scripts/python -m pytest -p no:cacheprovider`; commits end with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.

## Review Focus

- Malformed controller output would pass a lax sim — pin with strict envelope checks in the scenario sims (Task 1, FR1).
- Same-id vs fresh-id confusion double-fires the diffuser on real hardware — pin by asserting ids on the wire, not logs (Task 1, FR2/FR3/FR4).
- Config drift (fps or quorum lowered) silently breaks the 500 ms budget — pin with config-driven arithmetic (Task 2, FR10).
- Loaded CI machine jitters thread handoffs — margins + documented disposition (Task 2, FR9; spec R1).
- Daemon threads or patched transports leak across tests — fixture teardown joins/stops everything; tests pass alone and in suite order (Tasks 1–2 verification steps).

---

### Task 1: Hardware simulation scenario tests (QA)

**Files:**
- Create: `tests/integration/test_simulated_device_scenarios.py`

**Interfaces:**
- Consumes: `app.device.serial_controller.SerialController(event_bus, config=..., logger=..., transport=...)`; `app.device.transport.SimulatedTransport` (`write_line`, `read_line(timeout)`, `close()`, `is_open`); `app.device.protocol.ERROR_CODES` (frozenset of the nine codes), `parse_message`, `to_wire`; house helpers: `_StubLogger`/`_RecordingStubLogger`, `_wait_until(predicate, timeout, interval)` (copy the pattern from `tests/unit/device/test_serial_controller.py`).
- Produces: nothing consumed by later tasks (docs in Task 3 reference the file and test names).

**Pinned decisions:**

- One scenario base class in the test file:

```python
class ScenarioSim(SimulatedTransport):
    """Real SimulatedTransport + scenario hooks. close() records the close
    but keeps is_open True — FakeTransport precedent: the device is still
    physically there, the controller must reconnect."""
```

  - `write_line` override: parse with `parse_message`; **record violations** in `self.strict_errors` for unparsable lines or messages without a str `id` — do NOT raise (F-01: the controller's `_write` catches `ValueError` as a dead port and `_run` swallows the rest, so a raise becomes a silent disconnect, never a test failure). Every scenario test asserts `sim.strict_errors == []` in teardown or at the end.
  - Record every parsed message in `self.written`; delegate response policy to overridable per-type methods (`_on_hello(msg)`, `_on_heartbeat(msg)`, `_on_other(msg)`) whose defaults reproduce `SimulatedTransport`'s canned behaviour by calling `self._respond(...)` (unknown types are acked, matching the canned default — F-01 consistency).
  - `self.closes` counter; `close()` increments, does NOT set `_closed`, and clears `_pending` under `self._lock` (F-05: a stale queued response must not satisfy a post-reconnect handshake — `_handshake` matches by type only).
- Configs: `protocol={"timeout_ms": 150, "retries": 2, "heartbeat_seconds": 5}` for FR1–FR4/FR6; FR5 uses `heartbeat_seconds: 0.2`, `retries: 0`, **and the same `timeout_ms: 150`** so the heartbeat-timeout wait is deterministic (F-06).
- Scent event shape: the `_scent(...)` dict pattern from `tests/unit/device/test_serial_controller.py`.
- **Injection vs class patch (QA counter-question 2):** FR2–FR6 inject `ScenarioSim` via `SerialController(..., transport=sim)` (unit-test precedent). FR1 patches the `app.device.serial_controller.SimulatedTransport` class with a recording subclass so the controller bootstrap materializes it (`_factory` resolves the module global at call time).
- **FR1 boots through a hermetic `Bootstrap`** (QA-01 ruling: a hand-rolled copy of the wiring dead-ends — measured zero activates without the bootstrap subscriptions; the Bootstrap route tests the shipped wiring and cannot drift): patch `config.loader.ConfigLoader.load` to a controlled dict (`copy.deepcopy(config.loader.DEFAULT_CONFIG` + `simulation: True` + `protocol={"timeout_ms": 300, "retries": 1, "heartbeat_seconds": 5}`), patch `_FakeMss` (copied helper) into `app.capture.capture.mss` / `app.capture.monitor.mss`, silence `AIEngine.on_frame_captured` before `start()`, `_quiet_console_handlers` per house pattern, then `app.start()`; publish three `SceneDetectedEvent`s with `scores={"Forest": 0.9}` from the test thread; `_wait_until` for the `pine` activate; assert the exact payload `{"cartridge": "pine", "intensity": 35, "duration": 2.0}` and envelope keys; assert `strict_errors == []`; teardown `app.stop()`. Do NOT reuse the existing `boot` fixture — it is not config-hermetic (QA-05).
- FR4's sim flips its silence knob in `close()` (device "recovers" across the reconnect), otherwise the resend is never acked and the controller ends at "giving up after resend" (F-04, Dev-measured: silence-lifted variant completes in ~0.62 s).

- [ ] **Step 1: Write FR1** — `test_decision_path_reaches_simulated_device`, hermetic-Bootstrap route per the pinned decision: three Forest predictions → exactly one `activate` on the wire with `payload == {"cartridge": "pine", "intensity": 35, "duration": 2.0}` and envelope keys `{id, type, payload, timestamp}`; ack logged ("acknowledged"); `strict_errors == []`.
- [ ] **Step 2: Write FR2** — `test_booting_device_gates_handshake_until_ready`: sim answers `booting` to the first two hellos; assert ≥3 hellos on the wire with **distinct ids**, zero `activate` before the ready hello_response, then activate+ack after.
- [ ] **Step 3: Write FR3** — `test_activate_timeout_retries_with_same_id`: sim swallows the first activate response only; assert two `activate` messages with the **same id**, then ack accepted (INFO "acknowledged").
- [ ] **Step 4: Write FR4** — `test_reconnect_resends_once_with_fresh_id`: sim silent on activate for all attempts; assert `1 + retries` same-id attempts, `closes >= 1`, a second `hello` after the close, **exactly one** resend with id ≠ original, then ack.
- [ ] **Step 5: Write FR5** — `test_heartbeat_while_idle_and_timeout_disconnects`: (a) connected+idle → `heartbeat` on the wire within the window, answered; (b) sim silent on heartbeat → warning containing "timed out" and controller marks disconnected (next command triggers a fresh hello).
- [ ] **Step 6: Write FR6** — `test_nack_codes_are_definitive`, `@pytest.mark.parametrize("code", sorted(ERROR_CODES))`: sim nacks the activate with `code`; assert exactly one activate on the wire (no retry) and the code string in the warning log.
- [ ] **Step 7: Run the file** — `.venv/Scripts/python -m pytest -p no:cacheprovider tests/integration/test_simulated_device_scenarios.py -v`; expected: all pass. Run it **3× consecutively**; expected: 3× green (AC1).
- [ ] **Step 8: Negative checks (test quality evidence, not committed):** at least two mutations via scratch monkeypatch runs proving the assertions bite — e.g. (a) make the resend use the same id (FR4 must redden), (b) retry on nack (FR6 must redden). Record command + output in the ledger.
- [ ] **Step 9: Ruff + commit** — `.venv/Scripts/python -m ruff check tests/integration/test_simulated_device_scenarios.py` (new file must be clean); commit.

### Task 2: Performance budget tests (QA)

**Files:**
- Create: `tests/integration/test_performance_budget.py`

**Interfaces:**
- Consumes: `Bootstrap`, `Frame`, `ScreenCapture.capture_once` patch seam, `config.loader.ConfigLoader.load` patch seam, `app.device.serial_controller.SimulatedTransport` patch seam (bootstrap's controller with `simulation: true` materializes it at call time via `_factory`). House patterns `_FakeMss`/`_FakeShot`/`_quiet_console_handlers` are **copied into the new file** (house style; `tests/` and `tests/unit/` lack `__init__.py`, so cross-directory imports are fragile — QA-06). Do not reuse the `boot` fixture (not config-hermetic — QA-05).
- Produces: nothing consumed by later tasks.

**Pinned decisions:**

- Hermetic config: `monkeypatch.setattr("config.loader.ConfigLoader.load", lambda self: <dict>)` where `<dict>` = `copy.deepcopy(DEFAULT_CONFIG)` from `config.loader` with `{"simulation": True, "capture_fps": 10, "protocol": {"timeout_ms": 300, "retries": 1, "heartbeat_seconds": 5}}` overlaid. `Bootstrap.load_configuration` calls `ConfigLoader().load()`, so the patch covers boot. (Do not rely on shipped `config.yaml`/`config.local.yaml`.)
- FR7/FR8 count loop iterations by patching `ScreenCapture.capture_once` with a stub that appends `(time.perf_counter(), ...)`. **Boot contributes a nondeterministic 1–2 calls** (diagnostics + one capture-loop iteration that races in before `start()` returns — QA-04 measured 2), so count only iterations with `t >= t_boot_end` (timestamp recorded after `start()` returns), never a fixed subtraction. **Both tests must also silence the AI feed before `start()`** (F-03, house pattern from `tests/unit/test_bootstrap_boot.py`): `monkeypatch.setattr("app.ai.ai_engine.AIEngine.on_frame_captured", lambda self, frame: None)` — unpatched, CI would hit the latched torch-import degradation (which also writes `logs/crash_reports/` JSON during the run) and local runs would load real CLIP and distort the window. Use `_quiet_console_handlers` as in the boot fixture.
- FR7 window: stub returns `Frame(np.zeros((4, 4, 3), dtype=np.uint8), 4, 4, time.time())` instantly; run ~1.0 s at `capture_fps=10`, assert `5 <= loop_iterations <= 16` (expected ≈10; QA-07: 15 violated the ≥1.6× margin rule, 16 keeps it; spin still violates by orders of magnitude).
- FR8 (redesigned per F-02 — the original uniform-slow stub cannot discriminate skip-vs-replay because every pacing variant runs back-to-back when work > interval): stub sleeps 0.3 s for the **first 3 calls** (slow phase ≈0.9 s, accumulating ~0.6 s of missed deadlines), then returns instantly (fast phase, run ~0.5 s). Assert the **fast-phase** iteration count `<= 8`: the shipped skip-missed-deadlines loop paces at ~0.5/0.1 ≈ 5; a deadline-replaying loop would additionally burn the accumulated lag as a burst (~+6 back-to-back iterations ≈ 11). Measure the actual counts as evidence; if the separation is not demonstrated, re-measure before committing (Dev flagged the burst prediction as unproven).
- FR9: patch `app.ai.ai_engine.AIEngine.on_frame_captured` with a stub that stays silent until `flag` is set, then publishes `SceneDetectedEvent` with `{"scene": "Forest", "confidence": 0.9, "scores": {"Forest": 0.9}}` and records `t0 = time.perf_counter()` on the **first** publish only. Patch `app.device.serial_controller.SimulatedTransport` with a recording subclass (records `activate` messages + arrival timestamps). Flip the flag, poll for the `pine` activate (≤2 s hard timeout), assert `t1 - t0 < 0.5` and exactly one activate.
- FR10: zero wall clock — read shipped `DEFAULT_CONFIG`: `assert (DEFAULT_CONFIG["stabilizer"]["buffer_size"] + 1) / DEFAULT_CONFIG["capture_fps"] <= 0.5`. Pinning `DEFAULT_CONFIG` (not the runtime merge) is deliberate: the shipped config-sync test enforces `config.yaml == DEFAULT_CONFIG`, so a `config.yaml`-only drift cannot slip past this test either (QA-08).

- [ ] **Step 1: Write FR7 + FR8** (names: `test_capture_loop_paces_at_configured_fps`, `test_capture_loop_skips_missed_deadlines_without_bursting`) per the pinned windows, including the AI-silence patch. For FR8, print the measured slow/fast-phase counts in a scratch run first and confirm the ≤8 bound separates shipped behavior (~5) from a replay burst (~11) before finalizing the assertion.
- [ ] **Step 2: Run FR7/FR8 3× consecutively** — expected: 3× green.
- [ ] **Step 3: Write FR9** (`test_end_to_end_vote_phase_within_500ms`) and **FR10** (`test_shipped_config_fits_500ms_vote_budget_arithmetically`) per the pinned decisions.
- [ ] **Step 4: Run FR9 3× consecutively** (and once under `--cov`) — expected: green; record measured `t1 - t0` values in the ledger.
- [ ] **Step 5: Full suite + coverage gate** — `.venv/Scripts/python -m pytest -q -p no:cacheprovider --cov --cov-report=term-missing --cov-fail-under=87`; expected: all green, coverage number recorded (AC3/AC4). Known intermittent disposition applies if `test_process_latency` fires.
- [ ] **Step 6: Negative check (not committed):** scratch mutation proving FR9 bites — e.g. stub AI publishes on every call from boot (stray predictions distort timing) or assert flipped to `< 0.05`; FR10 redden by monkeypatching `DEFAULT_CONFIG["capture_fps"] = 1` in a scratch run. Record output.
- [ ] **Step 7: Ruff + commit** — new file clean; commit.

### Task 3: Implementation-doc updates (Dev)

**Files:**
- Modify: `docs/implementation/TESTING.md`
- Modify: `docs/implementation/PERFORMANCE.md`

**Interfaces:** Consumes the shipped test names from Tasks 1–2. Produces nothing.

- [ ] **Step 1: TESTING.md** — extend the Integration Testing and Performance Testing sections: name the two new files and what each proves; add the simulation-scenario rule (subclass the real `SimulatedTransport`; strict sims; FakeTransport close pattern) and the perf margin/disposition rule (≥1.6× margin, budget-criterion-only assertions, flake disposition by name + one re-run). Update Appendix B commands if useful. Keep the Coverage Gate section untouched.
- [ ] **Step 2: PERFORMANCE.md** — under "Current State", record that the <500 ms vote-phase budget and capture pacing are now automated (FR7–FR10 names, measured numbers from Task 2 evidence), and that real-display/real-CLIP timing remains manual (SS-010/SS-009).
- [ ] **Step 3: Commit** docs only.

### Task 4: Gates, review, PR (PM)

- [ ] **Step 1: Gates** — Dev gate, QA gate, PM gate; cite Tasks 1–3 executed evidence from branch HEAD (suite runs, coverage number, ruff baseline diff, negative checks, suite wall-time delta vs 322-test baseline ≤ ~10 s per NFR4).
- [ ] **Step 2: Whole-branch review** — one fresh reviewer, most capable model, `superpowers:requesting-code-review` template + review package. Critical/Important → one TDD-verified fix pass; Minors → ledger + final message.
- [ ] **Step 3: Knowledge docs** — `docs/DECISIONS.md` entries for the approach rulings; `docs/development/TASKS.md` §12 status note for the PR (full status refresh post-merge).
- [ ] **Step 4: Push + PR** — `gh pr create` with feature summary, spec/plan links, tests + results, known limitations, `Closes #29`, trailer `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. Watch CI to green (intermittent disposition per AC7). Never merge; never delete the branch.
- [ ] **Step 5: Issue hygiene** — status comment on #29 summarizing what shipped.

## Rollback considerations

Test-only + docs: revert the PR merge; nothing in `app/` or CI config changes. If a new test proves structurally flaky post-merge, the remedy is widening margins or converting to arithmetic in a follow-up — never deleting the gate silently.

## Definition of done

AC1–AC8 of the spec satisfied with recorded evidence; PR open with green CI; issue commented; no branch deletion.