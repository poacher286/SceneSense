STATUS: APPROVED

# Spec — Issue #29 remaining subtasks: hardware simulation + performance tests

- **Feature ID:** 29 (remaining subtasks; coverage subtask shipped in PR #45)
- **Date:** 2026-12-15
- **Owner:** PM (SceneSense)
- **Type:** test-only + docs. No `app/` code changes expected (see Approaches).

## Objective

Deliver the two remaining subtasks of issue #29 (Phase 1 §12 Testing):

1. **Hardware simulation** — integration-level tests that exercise the
   decision→device path and the controller's resilience behaviours through the
   real `SimulatedTransport` class: handshake gating, activate ACK flow,
   same-id retry, reconnect + fresh-id resend, heartbeat, and the nine stable
   error codes — all without hardware, all CI-runnable.
2. **Performance tests** — deterministic, CI-runnable tests for the two
   budgets named in the issue: capture FPS pacing (including the SS-010
   overrun rule) and the <500 ms end-to-end latency budget from SS-008
   (vote-phase), using synthetic frames and simulated stages only.

## Problem statement

- `SimulatedTransport` (`app/device/transport.py`) is the behavioural
  contract issue #20's firmware must match, and `tests/unit/device/` proves
  controller logic against a *scripted* `FakeTransport`. Nothing integration-
  level proves the shipped pieces compose: the decision engine's output
  reaching the wire as a protocol-correct `activate`, nor the documented
  retry/reconnect/heartbeat/nack semantics running against
  `SimulatedTransport` itself. Existing `tests/integration/test_device_pipeline.py`
  covers only the happy path (ScentTriggered published directly → activate →
  ack) plus bootstrap wiring.
- The performance subtasks have no real tests: `test_pipeline_loop_captures_at_configured_fps`
  asserts only a lower bound (`>= 3` calls in 0.5 s — passes for a spinning
  loop); nothing tests the overrun/no-burst rule; the <500 ms criterion exists
  only as a pure-arithmetic stabilizer test (`TestLatencyBudget`) and manual
  hardware verification (SS-010 T5). CI has no display and no GPU, so the
  tests must be synthetic-input and deterministic-within-margin.

## User scenarios

- **QA / firmware author (#20):** runs the suite on CI, sees the controller's
  documented protocol semantics proven against `SimulatedTransport`, and gets
  a named, executable reference for what firmware must answer (gating,
  dedupe-by-id exposure, nack codes) before touching hardware.
- **PM / maintainer:** a config or refactor change that breaks pacing or the
  latency budget reddens CI instead of being discovered on a real display.
- **Contributor:** local runs (`.venv/Scripts/python -m pytest -p no:cacheprovider`)
  reproduce everything CI runs; no display, serial port, GPU, or model
  weights needed.

## Functional requirements

### Hardware simulation (new file `tests/integration/test_simulated_device_scenarios.py`, QA-owned)

Scenario transports are **test-side subclasses of the real
`SimulatedTransport`** (precedent: `RecordingSim` in
`tests/integration/test_device_pipeline.py`, `FakeTransport` in
`tests/unit/device/test_serial_controller.py`). No `app/` changes.

- **FR1 — decision→device full path.** A hermetic `Bootstrap` boot (config
  patched: `simulation: true` + fast protocol; fake mss; AI feed silenced;
  recording `SimulatedTransport` class patch) with the **real shipped
  wiring**: three consecutive Forest `SceneDetectedEvent`s published on the
  real bus produce exactly one `activate` for cartridge `pine` on the wire
  (shipped mapping), with a correct `{id, type, payload, timestamp}`
  envelope, and the ack is logged. Booting through `Bootstrap` (rather than
  hand-wiring the modules) is deliberate: a hand-rolled copy of the wiring
  can drift from the shipped one and dead-ends (QA round 1, QA-01 —
  measured zero activates without the bootstrap subscriptions).
- **FR2 — handshake gating.** Sim answers `booting` for the first N hellos,
  then `ready`: controller retries hello with a **fresh id** each attempt
  (assert distinct ids), sends no `activate` before `ready`, and completes
  once ready.
- **FR3 — same-id retry.** Sim swallows the first activate response:
  controller retransmits with the **same id** and accepts the later ack.
- **FR4 — reconnect + fresh-id resend.** Sim stays silent on activate
  through all retries: controller exhausts attempts, reconnects (transport
  closed and re-handshaked), then resends **exactly once with a fresh id**
  (assert resend id ≠ original id, exactly one resend), ack accepted.
- **FR5 — heartbeat.** Connected + idle: a `heartbeat` reaches the wire and
  is answered. Variant: heartbeat unanswered → controller marks the device
  disconnected (warning logged; reconnect happens on the next command).
- **FR6 — stable error codes.** Sim nacks an activate with each of the nine
  `protocol.ERROR_CODES` (parametrized): the nack is definitive (exactly one
  activate on the wire, no retry) and the code is surfaced in the warning log.
  Parametrizing over `ERROR_CODES` pins the nine-code contract the firmware
  must not extend.

### Performance tests (new file `tests/integration/test_performance_budget.py`, QA-owned)

All timing assertions use the shipped budget with deliberate margin; no
assertion is tighter than the criterion it guards. Fake mss (instant grab),
stubbed AI feed, simulated device — no display, GPU, weights, or port.

- **FR7 — capture FPS pacing window.** With shipped `capture_fps=10` and an
  instant stub grab, the capture loop runs ≈10 iterations/second over a ~1 s
  window: iteration count within a generous window ([5, 16] — the upper
  bound keeps the ≥1.6× margin rule with expected ≈10) — proving the loop
  paces at the configured rate, neither spinning (unbounded upper violation)
  nor crawling.
- **FR8 — overrun never bursts (SS-010 rule).** A uniform slow grab cannot
  discriminate the rule (every pacing variant runs back-to-back when work >
  interval — Dev round 1). The stub therefore alternates: ~3 slow grabs
  (0.3 s, accumulating missed deadlines), then instant grabs. The shipped
  skip-missed-deadlines loop paces the fast phase at the frame interval; a
  deadline-replaying loop would burn the accumulated lag as a catch-up
  burst. Assert the fast-phase iteration count stays far below the burst
  count (bound chosen so shipped ≈5 vs replay ≈11 separate with margin).
- **FR9 — end-to-end latency < 500 ms (SS-008 vote-phase budget).** Boot the
  pipeline hermetically (shipped defaults + `simulation: true`, fake mss,
  recording sim transport, stub AI that is silent until the test flips a
  flag). From the **first new-scene prediction** (t0, recorded by the stub)
  to the **activate on the wire** (t1): assert `t1 − t0 < 0.5 s` and the
  cartridge matches the shipped mapping. t0 convention matches
  PERFORMANCE.md's "≈0.3 s from first to third detection" model, so the
  assertion covers vote phase + stabilizer + decision + bus + device handoff.
- **FR10 — budget arithmetic pins shipped config.** A zero-wall-clock test
  computes the vote-phase cost from the **shipped config**
  (`stabilizer.buffer_size`, `capture_fps`) and asserts
  `(buffer_size + 1) / capture_fps ≤ 0.5 s`. Lowering fps or quorum below
  the budget reddens this test instead of silently breaking SS-008.
  (Supplements — does not replace — the existing arithmetic
  `TestLatencyBudget` in the stabilizer tests.)

### Non-functional requirements

- **NFR1 — CI-runnable and hermetic.** No display, serial port, GPU, torch,
  or model weights. Config is hermetic: tests must not depend on the
  developer's gitignored `config.local.yaml` — patch `ConfigLoader.load`
  with a controlled dict (the existing `boot` fixture in
  `tests/unit/test_bootstrap_boot.py` is NOT config-hermetic: it merges the
  untracked local overlay, so it passes locally and would fail on CI; QA
  round 1, QA-05). Ambient `SCENESENSE_*` env is already scrubbed by
  `tests/conftest.py`. Small test helpers are copied per file (house style:
  `_quiet_console_handlers` is already duplicated); no cross-directory test
  imports (`tests/` and `tests/unit/` lack `__init__.py` — QA-06).
- **NFR2 — no new dependencies.** pytest + existing suite only.
- **NFR3 — no new flake family.** Wall-clock assertions carry ≥1.6× margin
  over expected values; sleeps dominate the measured paths, not CPU work
  (the known `test_process_latency` flake was a sub-millisecond CPU
  assertion under the coverage tracer — do not repeat that shape).
- **NFR4 — suite time budget.** Added wall time ≤ ~10 s locally and in CI.
- **NFR5 — zero new ruff findings; coverage floor stays green** (ratchet
  rule applies if measured coverage crosses an integer boundary).
- **NFR6 — QA owns `tests/`; Dev owns docs (`docs/implementation/TESTING.md`,
  `docs/implementation/PERFORMANCE.md`); no simultaneous edits to one file.**

## Acceptance criteria

- **AC1.** `tests/integration/test_simulated_device_scenarios.py` implements
  FR1–FR6 against the real `SimulatedTransport` (subclasses only for
  scenario behaviour) and passes repeatedly: ≥3 consecutive isolated runs of
  the new file, and ≥2 consecutive runs under `--cov`.
- **AC2.** `tests/integration/test_performance_budget.py` implements FR7–FR10
  and passes under the same repetition bar.
- **AC3.** Full local suite: `python -m pytest -p no:cacheprovider` green
  **except for the known intermittent** `test_process_latency`. Operational
  definition (QA round 1, QA-03: on the dev box that test currently fails
  ~40% of isolated runs with nothing else loaded, so "0 failed on this box"
  is not a meaningful bar): if a full-suite run fails only that test by
  name, verify it in isolation, record the run, and apply the AC7
  disposition (one recorded re-run; never edit the test or a gate). CI on
  Linux is the authoritative gate.
- **AC4.** Coverage gate green locally with the CI command line
  (`--cov --cov-fail-under=87`); number recorded from the run.
- **AC5.** `ruff check app tests` adds zero findings over the ~83-finding
  pre-existing baseline (compare changed/new files via
  `git show HEAD:<file> | ruff check --stdin-filename <file> -` where
  applicable; new files must be clean).
- **AC6.** `docs/implementation/TESTING.md` documents the new integration
  surface (simulation scenarios, performance budgets, where they live, the
  margin/disposition rules); `docs/implementation/PERFORMANCE.md` records
  that the budgets are now automated and how.
- **AC7.** CI on the PR is green (lint + test jobs). If the known
  intermittent `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency`
  fires: report by name, exactly one recorded re-run, never edit the test or
  the gate.
- **AC8.** Issue #29 gets a status comment; the PR description carries
  `Closes #29` so it auto-closes on merge (both remaining subtasks delivered
  by this PR).

## Error handling (test-code)

- Scenario sims fail loudly **by recording, not raising**: the controller
  classifies a raised `ValueError` as a dead port (`_write`) and swallows the
  rest (`_run`), so a raise becomes a silent disconnect, never a failure
  (Dev round 1, F-01). Sims record protocol violations (unparsable lines,
  non-str ids) in `strict_errors`; every scenario asserts it is empty.
- Every wait uses the existing `_wait_until` polling pattern with an
  explicit deadline; no bare `sleep`-then-assert.
- Teardown stops the controller/app in `finally` or fixtures so daemon
  threads never outlive monkeypatch patches (existing house pattern).

## Edge cases

- **Fresh vs same id (FR2/FR3/FR4):** asserted on the wire, not via logs —
  the wire is the firmware-facing contract.
- **Nack vs timeout:** FR6 proves nack is definitive (no retry) while FR3
  proves timeout retries — both directions of the ack contract.
- **Heartbeat interference:** scenario configs keep `heartbeat_seconds` far
  from the assertion windows except in FR5, where it is the subject.
- **Existing weak FPS test** (`test_pipeline_loop_captures_at_configured_fps`,
  lower bound only) is left untouched; FR7 supersedes its assertion role
  without deleting a passing test.
- **Known intermittent:** the new wall-clock tests must not lengthen or
  perturb `test_process_latency`'s runtime (they run serially; no shared
  state).

## Privacy / security

None: no screen data, no network, no new collection. Tests use synthetic
arrays and in-memory transports.

## Performance expectations (of the tests themselves)

See NFR3/NFR4. The tests assert the product's budgets; they do not tighten
them. Measured numbers are recorded in the plan's evidence, not gated beyond
the stated budgets.

## Out of scope

- Real-display capture FPS verification and real CLIP inference timing
  (need hardware/weights; remain manual per TESTING.md "Hardware Testing",
  already verified SS-010/SS-009).
- Real serial hardware tests (TESTING.md: excluded from normal CI).
- `app/` changes of any kind (incl. a transport-factory seam on
  `SerialController` — the injected-transport seam suffices; see Approaches).
- A new `tests/performance/` directory (TESTING.md's aspirational layout;
  the repo convention is unit/integration — CLAUDE.md).
- pytest-benchmark, memory/CPU profiling, stress/soak tests.
- Raising the coverage floor unless measured coverage crosses an integer
  boundary (then raise it in this PR per the ratchet rule).

## Risks

- **R1 — new wall-clock tests become flaky on loaded CI.** Mitigation: NFR3
  margins (budget-criterion assertions at ~2× headroom; rate windows with
  ≥1.6× margin), sleep-dominated paths. Disposition if one fires: treat like
  the known intermittent — report by name, one recorded re-run, never weaken;
  if it proves structurally flaky, the fix is widening margins or converting
  to arithmetic, not retry-until-green.
- **R2 — scenario sims drift from `SimulatedTransport`'s real behaviour.**
  Mitigation: scenarios subclass the real class and override only the
  response policy; a contract change in `SimulatedTransport` surfaces as a
  test failure, which is the point.
- **R3 — FR9 measures thread handoff jitter, not just the budget.** The 0.5 s
  criterion is exactly what SS-008 promises end-to-end, so measuring the
  real handoff is the honest test; margins per R1.
- **R4 — suite runtime creep in CI.** Bounded by NFR4; recorded in the plan
  evidence.

## Approaches

**A — Test-side scenario subclasses of `SimulatedTransport`; zero `app/`
changes (chosen).** The controller already accepts an injected transport;
`FakeTransport`'s "close() recorded, device still there" pattern and
`RecordingSim` prove subclasses suffice for reconnect and observation
scenarios. Smallest diff, no production surface touched, and the tests
exercise the *real* sim class that firmware #20 will mirror. Trade-off:
scenario logic lives in tests (fine — it is test scaffolding, not product
code).

**B — Add a `transport_factory` seam to `SerialController` and scenario
sims in `app/`.** Cleaner DI story, but adds production API nobody asked
for, widens the PR into `app/` (review + coverage + firmware-contract
surface), and duplicates what injection already provides. Rejected.

**C — Hardware-in-the-loop only (defer everything until the ESP32 arrives).**
Contradicts the issue's intent (test the Device Controller end-to-end
*without* hardware) and leaves #29 open indefinitely. Rejected.

**Perf approach choice:** wall-clock windowed assertions with margin
(chosen) vs fake-clock arithmetic only. Fake clocks require patching
`time.perf_counter`/`Event.wait` inside `Bootstrap._capture_loop` —
brittle against refactors and proves arithmetic we already prove in
FR10, not that the loop actually paces. Windowed real-clock tests with
generous bounds measure the real thing (NFR3 discipline). FR9 deliberately
measures the true multi-thread handoff because that is what the 500 ms
criterion covers.

## Chosen

Approach A + windowed perf tests. Rationale: smallest complete change,
zero production surface, firmware-facing contract proven at integration
level, everything CI-runnable today.