# SceneSense Testing Strategy

> **Version:** 1.0  
> **Status:** Phase 1 Design  
> **Module:** `testing`

---

# Table of Contents

1. Purpose
2. Testing Philosophy
3. Testing Pyramid
4. Test Levels
5. Test Environment
6. Unit Testing
7. Integration Testing
8. End-to-End Testing
9. Performance Testing
10. Hardware Testing
11. Manual Testing
12. Regression Testing
13. Test Data
14. CI/CD Integration
15. Future Improvements

---

# Purpose

Testing ensures that every component of SceneSense works correctly, independently, and together.

Since SceneSense is a **real-time event-driven system**, testing must validate:

- Correctness
- Performance
- Reliability
- Hardware communication
- AI accuracy
- Recovery from failures

The goal is to detect defects early and maintain confidence as the project evolves.

---

# Testing Philosophy

SceneSense follows four principles:

- Test every module independently.
- Test interactions between modules.
- Automate repetitive tests.
- Keep hardware-independent tests separate from hardware-dependent tests.

Every new feature should include corresponding automated tests.

---

# Testing Pyramid

```text
                 End-to-End
              ───────────────
             Integration Tests
          ──────────────────────
              Unit Tests
```

Approximate distribution:

| Test Type | Target Coverage |
|------------|-----------------|
| Unit Tests | 70% |
| Integration Tests | 20% |
| End-to-End Tests | 10% |

Unit tests should form the majority of the test suite.

---

# Project Test Structure

```
tests/

unit/

integration/

e2e/

performance/

hardware/

fixtures/

test_data/

conftest.py
```

---

# Testing Environment

Recommended setup:

| Component | Tool |
|-----------|------|
| Framework | pytest |
| Mocking | unittest.mock |
| Coverage | pytest-cov |
| Benchmarking | pytest-benchmark |
| Linting | ruff |
| Static Typing | mypy |

---

# Unit Testing

Each module should be tested in complete isolation.

Modules:

```
Capture

AI

Stabilizer

Decision

Mapping

Event Bus

Device

Configuration
```

Dependencies should be mocked.

---

## Example Unit Test

```python
def test_duplicate_scene_is_ignored():
    engine = DecisionEngine(...)

    result = engine.process("Forest")
    result = engine.process("Forest")

    assert result is None
```

---

# Integration Testing

Integration tests verify communication between modules.

Examples:

```
Capture

↓

AI
```

```
AI

↓

Stabilizer
```

```
Decision

↓

Device
```

These tests use real implementations whenever practical.

## Simulated Device Scenarios (issue #29)

`tests/integration/test_simulated_device_scenarios.py` proves the device controller's
documented protocol semantics against the real `SimulatedTransport` — zero hardware,
zero display, runs in CI:

| Test | Requirement | What it proves |
|------|-------------|----------------|
| `test_decision_path_reaches_simulated_device` | FR1 | Decision → device full path through a hermetic `Bootstrap`: three Forest predictions produce exactly one `activate` on the wire with payload `{"cartridge": "pine", "intensity": 35, "duration": 2.0}` |
| `test_booting_device_gates_handshake_until_ready` | FR2 | Handshake repeats with distinct ids until the device is ready; no activate before it |
| `test_activate_timeout_retries_with_same_id` | FR3 | A timed-out command is retried with the **same** id |
| `test_reconnect_resends_once_with_fresh_id` | FR4 | After the link drops and reconnects, the command is resent **exactly once** with a fresh id |
| `test_heartbeat_while_idle_and_timeout_disconnects` | FR5 | Idle links are kept alive by heartbeats; a silent device times out and is marked disconnected |
| `test_nack_codes_are_definitive` | FR6 | All nine stable NACK codes (`ERROR_CODES`) are definitive: no retry, the code is logged |

**Scenario rule: subclass the real `SimulatedTransport`, never hand-roll a transport.**
A scenario subclass (`ScenarioSim`) may only add scenario behaviour; response policy
delegates to the canned implementation. Two traps define the pattern:

- **Record violations, do not raise.** The controller classifies a raised `ValueError`
  as a dead port and swallows everything else, so a raise from a sim becomes a silent
  disconnect rather than a test failure. Protocol violations (unparsable lines, non-str
  ids) land in `sim.strict_errors`, and every scenario asserts `strict_errors == []`.
- **`close()` follows the `FakeTransport` precedent:** the device is still physically
  there, so `is_open` stays `True` (the controller must reconnect), but `_pending` is
  cleared — a stale queued response must not satisfy a post-reconnect handshake.

---

# End-to-End Testing

An end-to-end test validates the complete application pipeline.

```text
Screen

↓

Capture

↓

AI

↓

Stabilizer

↓

Decision

↓

Mapping

↓

Device

↓

ESP32
```

The objective is to verify that a visual scene results in the expected scent command.

---

# Performance Testing

Performance tests measure latency and throughput.

Metrics:

- Capture FPS
- AI inference time
- Decision latency
- Event queue latency
- Serial response time
- End-to-end latency

Example targets:

| Metric | Target |
|----------|--------|
| Capture | 5 FPS |
| AI Inference | < 200 ms |
| Decision Engine | < 1 ms |
| Event Dispatch | < 5 ms |
| Device Response | < 100 ms |
| End-to-End | < 500 ms |

## Automated Performance Budgets (issue #29)

`tests/integration/test_performance_budget.py` turns the criteria above into
deterministic, CI-runnable checks (fake mss, stubbed AI feed, simulated device):

| Test | Requirement | What it proves |
|------|-------------|----------------|
| `test_capture_loop_paces_at_configured_fps` | FR7 | The capture loop runs at the configured rate: ~10 iterations/s at `capture_fps=10`, accepted in the window `[5, 16]` |
| `test_capture_loop_skips_missed_deadlines_without_bursting` | FR8 | After a slow phase the loop skips missed deadlines instead of replaying them: ~5 fast-phase iterations vs a ~12-iteration replay burst, bound `<= 8` |
| `test_end_to_end_vote_phase_within_500ms` | FR9 | First prediction → `activate` on the wire stays inside the <500 ms criterion (~0.25–0.27 s measured) |
| `test_shipped_config_fits_500ms_vote_budget_arithmetically` | FR10 | Zero wall clock: `(stabilizer.buffer_size + 1) / capture_fps <= 0.5` on the shipped `DEFAULT_CONFIG` |

**Margin and disposition rules:**

- Wall-clock assertions are made only at the product budget criterion with at least
  **1.6× margin** around the expected value (FR7's window; FR9 asserts exactly the
  criterion, never a tightened number).
- Count loop iterations by **timestamp** (`time.perf_counter()` per call), never by a
  fixed call offset — boot contributes nondeterministic extra iterations.
- Silence the AI feed before `start()` in every test that boots the app, or local runs
  load real CLIP and CI hits the latched torch-import degradation.
- Config is hermetic: patch `ConfigLoader.load`; the untracked `config.local.yaml` is
  never read.
- **CI (Linux) is the authoritative runner.** A red wall-clock test is reported by name
  with the measured number; the known intermittent
  `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency`
  baseline flake (also seen on this development box) is recorded context, not a
  regression — one recorded re-run is permitted.

---

# Hardware Testing

Hardware tests require an ESP32 and diffuser prototype.

Verify:

- Device discovery
- Handshake
- Serial communication
- ACK responses
- Retry behavior
- Automatic reconnect

These tests should be excluded from normal CI runs.

---

# AI Testing

The AI Engine should be tested with a curated image dataset.

Example scenes:

```
Forest

Ocean

Rain

Snow

Fire

Desert

City
```

Each image should have an expected label.

Measure:

- Accuracy
- Confidence
- Inference time

---

# Scene Stabilizer Testing

Test scenarios:

```
Forest
Forest
Forest
Forest
Forest
```

↓

Stable Forest

---

```
Forest
Ocean
Forest
Ocean
Forest
```

↓

No Stable Scene

---

```
Rain
Rain
Rain
Forest
Rain
```

↓

Stable Rain

---

# Decision Engine Testing

Verify:

- Duplicate suppression
- Cooldown enforcement
- Transition detection
- Unknown scene handling
- Event generation

Example:

```
Forest

↓

Forest
```

Expected:

```
No scent request
```

---

# Event Bus Testing

Verify:

- Event publication
- Multiple subscribers
- Subscriber isolation
- Queue ordering
- Thread safety

---

# Device Controller Testing

Test:

- Successful connection
- Timeout
- Retry
- Disconnect
- Reconnect
- Invalid response

Mock serial communication whenever possible.

---

# Configuration Testing

Verify:

- Missing files
- Invalid YAML
- Invalid values
- Environment overrides
- Default values

Startup should fail only for unrecoverable configuration errors.

---

# Error Recovery Testing

Inject failures into every module.

Examples:

```
Serial Timeout

↓

Reconnect
```

```
Capture Failure

↓

Restart Capture
```

```
Unknown Scene

↓

Ignore
```

Recovery behavior should be deterministic.

---

# Manual Testing

Manual verification checklist:

| Test | Expected Result |
|--------|-----------------|
| Start application | Launch successfully |
| Connect ESP32 | Device detected |
| Disconnect ESP32 | Auto reconnect |
| Display forest image | Pine command sent |
| Display ocean image | Sea Breeze command sent |
| Invalid configuration | Startup error |
| Unknown scene | No scent |

---

# Regression Testing

Every bug should result in a new automated test.

Regression tests prevent previously fixed issues from returning.

---

# Test Data

Store reusable assets under:

```
tests/

test_data/

forest.jpg

ocean.jpg

rain.jpg

snow.jpg
```

Expected outputs should be documented.

---

# Mock Objects

Use mocks for:

- Screen capture
- AI inference
- Serial port
- Event bus
- Time functions

Mocking keeps unit tests fast and deterministic.

---

# Continuous Integration

CI pipeline:

```text
Checkout

↓

Install Dependencies

↓

Lint

↓

Static Analysis

↓

Unit Tests

↓

Integration Tests

↓

Coverage

↓

Build
```

Hardware tests should run separately.

---

# Coverage Goals

Recommended targets:

| Module | Coverage |
|----------|----------|
| Decision | 95% |
| Mapping | 95% |
| Event Bus | 90% |
| Configuration | 90% |
| Device Controller | 85% |
| AI | 75% |
| Capture | 80% |

Overall project target:

```
90%
```

---

# Coverage Gate (enforced in CI)

Issue #29 replaced the aspirational numbers above with one enforced number.

| Setting | Value | Where |
|---------|-------|-------|
| Tool | `pytest-cov` (line coverage only) | `requirements.txt`, CI test subset |
| Measured packages | `app`, `config` | `.coveragerc` → `[run] source` |
| Excluded | `app/main.py`, `app/ui/**` | `.coveragerc` → `[run] omit` |
| Threshold | 87% | `--cov-fail-under=87` in `.github/workflows/ci.yml` |
| Baseline when the gate landed | 90.71% (1572 statements, 146 missed) | measured 2026-12-14 |

Why those exclusions: `app/main.py` is an entry point whose module-level wiring is
exercised by running the app, not by the suite; `app/ui/**` needs PySide6, which is
deliberately absent from the CI test subset, so its tests are skipped there and the package
cannot be measured honestly in CI either. Excluding them keeps the local number and the CI
number identical — `tests/unit/ui/test_settings_window.py` is the only skip-gated test file
in the suite.

Why the threshold is a CI flag and not in `.coveragerc`: `fail_under` under `[report]` is
honoured, but it would also fail every partial local run (`pytest tests/unit --cov` is red
by definition). Do not add it to the config file.

Run it locally (full suite, from the repository root):

```bash
.venv/Scripts/python -m pytest -q -p no:cacheprovider --cov --cov-report=term-missing
```

A subset run is not a valid check against 87 — it reports the same files at a far lower
total.

Ratchet rule: when coverage improves, raise `--cov-fail-under` in the same PR. Never lower
it to make a PR pass; if the job is red because of
`tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency`
(known intermittent — the coverage tracer roughly triples its runtime), that is a flake,
not a coverage regression: report it by name, one re-run is permitted and recorded.

---

# Metrics

Track:

| Metric | Description |
|---------|-------------|
| Tests Passed | Total successful tests |
| Tests Failed | Total failures |
| Code Coverage | Percentage covered |
| Test Duration | Total execution time |
| Performance Benchmarks | Latency metrics |

---

# Future Improvements

## Automated Hardware Lab

A dedicated hardware setup for unattended ESP32 testing.

---

## Visual Regression Testing

Compare AI predictions against expected outputs for known images.

---

## Stress Testing

Run the application continuously for extended periods (e.g., 24–72 hours) to detect memory leaks or stability issues.

---

## Load Testing

Simulate:

- High frame rates
- Frequent scene transitions
- Rapid scent requests

Verify system stability under load.

---

## Chaos Testing

Introduce random failures:

- Disconnect USB
- Kill AI worker
- Corrupt configuration
- Delay events

Ensure graceful recovery.

---

## User Acceptance Testing

Invite users to evaluate:

- Scent timing
- Accuracy
- Comfort
- Overall immersion

Collect qualitative feedback.

---

# Best Practices

✔ Keep unit tests isolated

✔ Avoid external dependencies

✔ Mock hardware

✔ Use deterministic inputs

✔ Test failure scenarios

✔ Measure performance

✔ Automate whenever possible

✔ Add regression tests for every bug

---

# Example End-to-End Test

```text
Load Forest Image

↓

Capture Frame

↓

AI Predicts Forest

↓

Stabilizer Accepts

↓

Decision Engine Selects Pine

↓

Scent Mapping Resolves Pine

↓

Device Controller Sends Command

↓

Mock ESP32 Returns ACK

↓

Test Passes
```

---

# Summary

Testing is a core part of SceneSense's architecture, not an afterthought.

```text
Unit

↓

Integration

↓

End-to-End

↓

Hardware

↓

Release
```

By combining comprehensive automated tests with targeted hardware validation, SceneSense can evolve confidently while maintaining reliability, performance, and a high-quality immersive experience. A disciplined testing strategy will enable rapid iteration as new AI models, scent profiles, and hardware capabilities are introduced.

---

# Appendix A – Recommended Python Testing Libraries

| Purpose | Library |
|----------|---------|
| Test Framework | `pytest` |
| Mocking | `unittest.mock` |
| Coverage | `pytest-cov` |
| Benchmarking | `pytest-benchmark` |
| Async Testing | `pytest-asyncio` |
| Property-Based Testing | `hypothesis` |

---

# Appendix B – Test Execution Commands

```bash
# Run all tests
pytest

# Run unit tests only
pytest tests/unit

# Run integration tests
pytest tests/integration

# Issue #29 gates: simulated device scenarios + performance budgets
pytest tests/integration/test_simulated_device_scenarios.py tests/integration/test_performance_budget.py

# Run end-to-end tests
pytest tests/e2e

# Run performance benchmarks
pytest tests/performance

# Coverage report (same measured packages/threshold as CI; see "Coverage Gate")
pytest -q --cov --cov-report=term-missing
```

These commands provide a consistent workflow for local development and CI/CD pipelines.