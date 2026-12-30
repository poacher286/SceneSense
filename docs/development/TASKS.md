# SceneSense Development Tasks

> **Version:** 1.0  
> **Status:** Living Document  
> **Module:** `development`

---

# Table of Contents

1. Purpose
2. Task Management Philosophy
3. Project Status
4. Milestones
5. Phase 1 Tasks
6. Phase 2 Tasks
7. Phase 3 Tasks
8. Phase 4 Tasks
9. Technical Debt
10. Nice-to-Have Features
11. Future Ideas
12. Completed Tasks
13. Development Workflow

---

# Purpose

This document serves as the master engineering task list for SceneSense.

It tracks:

- Current work
- Upcoming features
- Long-term roadmap
- Technical debt
- Research items
- Stretch goals

Unlike the roadmap, this document focuses on actionable engineering tasks.

---

# Task Status

| Status | Meaning |
|---------|----------|
| 🔴 Not Started | Work has not begun |
| 🟡 In Progress | Currently being developed |
| 🟢 Complete | Finished |
| ⚪ Future | Planned for a later phase |
| ⚠️ Blocked | Waiting on another task |

---

# Priority Levels

| Priority | Meaning |
|----------|----------|
| P0 | Critical |
| P1 | High |
| P2 | Medium |
| P3 | Low |

---

# Current Project Status

```text
Project Name

SceneSense

Current Phase

Phase 2 scope dispositioned and closed (2026-12-23, D-008); Phase 3 not started

Overall Progress

Phase 1 software complete (2026-12-15 closeout); Phase 2 closed by owner disposition —
the GPU path shipped, the rest deferred or parked, each with a recorded reopen condition

Software

Pipeline wired end-to-end: capture → AI → stabilizer → decision engine → bus → device
controller (SS-007; SS-010 capture hardening; SS-011 active-scene set; SS-012 mixture
semantics)

In Progress

#135 Scent Experience Manager Phase A (branch feat/scent-experience-manager): SEM module +
state machine, ScentAction/DeviceActionOutcome/DeviceStateChanged bus contracts, controller
stop/status commands, safety config — software-only; timing values pending physical
validation (D-018)

Hardware

Prototype designs documented; host-side serial merged (PR #37) and simulation-verified.
Firmware delivered + compile-verified; Wokwi simulation + CI scenario gate shipped
(PRs #126/#127, D-016); Velxio full-scale board-level simulation committed
(PR #130, D-017); hardware validation pending (#20 — the only open issue)

AI

Real CLIP recognition shipped (SS-009); warm-rejection sink labels shipped (D-010/#79);
vocabulary at seven — Beach and Cave adopted by owner ruling (D-012, 2026-12-23;
D-009 gate re-run is the adopted-state evidence, accepted costs in D-012)

Documentation

Implementation docs current through SS-012 (2026-12-23); Phase-1 vision sections remain
aspirational by design
```

---

# Project Milestones

| Milestone | Target |
|-----------|--------|
| Documentation Complete | 🟡 — implementation docs current through SS-012; diagrams, API / firmware reference and user-manual items remain (Documentation Tasks; Release Checklist item still open) |
| Initial Application Skeleton | 🟢 — app boots & runs (SS-005) |
| Screen Capture Working | 🟢 — real display verified 2026-12-10 |
| AI Scene Recognition | 🟢 — real CLIP zero-shot (SS-009, 2026-12-12) |
| ESP32 Communication | 🟡 — host side merged (PR #37), simulation-verified; firmware compile-verified + Wokwi CI scenario (D-016) + Velxio board-level sim (D-017); hardware validation pending (#20) |
| First Working Diffuser | ⚪ |
| Public Alpha | ⚪ |
| Open Source Release | ⚪ |

---

# Phase 1 — Foundation

## Goal

Build a desktop application capable of understanding the screen and triggering scents through an ESP32.

---

# 1. Repository Setup

Priority:

```
P0
```

Status:

```
🟢 — repo, env, lint/format (ruff), tests, CI (GitHub Actions PR gate)
```

Tasks:

- Create repository
- Configure Git
- Create folder structure
- Configure Python environment
- Configure linting
- Configure formatting
- Configure testing
- Configure CI (future)

---

# 2. Configuration System

Priority:

P0

Status:

🟢 — YAML config + loader + validation shipped (SS-008); environment overrides shipped (issue #25): `SCENESENSE_*` env vars over YAML values, `.env` support via python-dotenv

Tasks:

- YAML configuration
- Configuration loader
- Validation
- Default configuration
- Environment overrides

---

# 3. Logging Framework

Priority:

P0

Status:

🟢 — Console + rotating JSON file + timing verified by SS-005 T3/T4 tests.

Tasks:

- Console logger
- File logger
- Debug mode
- Performance logging

---

# 4. Screen Capture

Priority:

P0

Status:

🟢 — SS-010 (2026-12-12): resize pipeline (capture_max_side), rate-correct FPS limiter, drop-oldest frame slot, capture/AI thread split, aggregate metrics; real-display verified 2026-12-10 (smoke). Issue #74 (D-007): opt-in Windows DXGI backend (`capture_backend: dxcam` via `requirements-native.txt`) — spike grab p50 17.21 ms vs mss 60.61 ms at 4K; mss stays the default with latched fallback.

Tasks:

- MSS integration
- Monitor selection
- Capture loop
- Resize pipeline
- FPS limiter
- Frame queue
- Performance metrics

Deliverable:

```
Capture frames at 5 FPS.
```

---

# 5. AI Engine

Priority:

P0

Status:

🟢 — real CLIP zero-shot shipped (SS-009): lazy ViT-B/32 load, config-derived vocabulary, latched degradation, smoke-calibrated prompts

🟢 — Issue #79 (D-010): warm rejection via sink labels shipped — top-level `sink_labels` config prompts compete in the AI softmax but never publish; gate: warm any-label FP 14/16 → 11/16, Fire FP 2/16 → 1/16, GT identical. Measured bound: illustration-class photographs killed; menu/UI-class imagery largely still fires (stronger wording regresses Forest GT — D-010)

⚠️ — activation calibration: every known lever measured and ruled out on the 37-asset library — threshold, prompt, Fire-wording, vocabulary (D-001, D-002) and the GPU checkpoint swap (D-002 postscript: L/14-336 and L/14-224 calibrated on an RTX 5070 Ti; neither beats the shipped trade, Forest's miss is checkpoint-independent). Forest gap persists as a documented, accepted limitation — tracking issues #34/#41 closed 2026-12-15; the `sh_2` brazier-class Fire miss (0.007 — no shelf model detects a small or distant flame source) is recorded on the same footing (owner ruling 2026-12-23, D-004 postscript); the D-002 template is the best measured option, and further progress needs a new approach beyond this frontier (different model family, fine-tuning, or re-grounded truth — Phase 2 research territory; no open Phase 1 work)

Tasks:

- Load CLIP
- Tokenize labels
- Image preprocessing
- Scene classification
- Confidence scoring

Deliverable:

```
Recognize environments.
```

---

# 6. Scene Stabilizer

Priority:

P0

Status:

🟢 — Merged, tested, wired via T6/T8.

Tasks:

- Sliding window
- Majority voting
- Confidence filtering
- Cooldown timer

Deliverable:

Stable scene transitions.

---

# 7. Decision Engine

Priority:

P0

Status:

🟢 — implemented (SS-007): rule pipeline, per-scent cooldown, mapping table, bus outputs; SS-011 (2026-12-12): active-scene-set pipeline + Goal 4 secondary fires; SS-012 (2026-12-23, PR #84, D-011): presence-scaled intensity, priority-ordered deferral, dominance-drift consumption

Tasks:

- Rule engine
- Duplicate prevention
- Trigger generation
- Cooldown support

Deliverable:

Generate scent events.

---

# 8. Event Bus

Priority:

P1

Status:

🟢 — Pub/sub + metrics fixed via T2; thread safety shipped (PR #42, issue #27): RLock over bus state, snapshot dispatch outside the lock, monotonic subscriber ids; concurrency tests in tests/unit/test_event_bus.py.

Tasks:

- Event queue
- Publish/subscribe
- Thread safety
- Logging

---

# 9. Device Controller

Priority:

P1

Status:

🟢 — app-side controller implemented (PR #37, issue #19): protocol layer, serial + simulated transports, handshake gate, retries, reconnect, heartbeat; verifiable without hardware via simulation mode. Firmware (#20) pending.

Tasks:

- Serial connection
- Command encoding
- Retry logic
- ACK handling

---

# 10. ESP32 Firmware

Priority:

P1

Status:

🟡 — firmware implementation delivered on `feat/esp32-firmware` (issue #20
remains open: hardware validation is owner-gated — no board in the dev
environment; firmware compile-verified 2026-12-26 locally, zero source
fixes). Wokwi simulation delivered 2026-12-29 (PRs #126/#127): the real
sketch runs unmodified in `simulation/wokwi/`; the SIM-001..012 scenario
gate + compile-only firmware gate ran on every PR (first executions green;
token-gated) until 2026-12-30, when both became manual-only (D-019 —
workflow_dispatch). Velxio full-scale board-level simulation
committed 2026-12-29 (PR #130): the real firmware plus the complete driver
stage in `simulation/velxio/` — on-demand validation, no CI; D-017.
Checklist: `firmware/README.md`; simulations: `simulation/wokwi/README.md`
+ `test-plan.md`, `simulation/velxio/README.md`; decisions: D-013, D-016,
D-017.

Tasks:

- [x] Serial parser (firmware `protocol.cpp`; host parity test guards constants)
- [x] Fan control (LEDC PWM, duty = intensity)
- [x] Cartridge activation (valve per cartridge, replace semantics)
- [x] Timer management (non-blocking deadline, 10 s cap)
- [x] Status reporting (hello/status/heartbeat responses)
- [x] Wokwi simulation + CI scenario gate (SIM-001..012 verified 2026-12-29;
      logic-level only — proves nothing electrical; D-016)
- [x] Velxio full-scale board-level simulation (committed PR #130; real
      firmware + driver stage + circuit physics; on-demand validation,
      no CI; D-017)
- [ ] Hardware validation (owner-gated; checklist in `firmware/README.md`;
      acceptance sequence: shopping-list §7 Gates 0–4)

---

# 11. Configuration UI (Minimal)

Priority:

P2

Status:

🟢 — standalone settings window shipped (PR #39, issue #28): `python -m app.ui` (serial port, monitor, FPS, simulation mode) writing a gitignored `config.local.yaml` overlay; capture monitor selection via `monitor_index` (0-based physical monitors; null = primary).

Tasks:

- Select serial port
- Select monitor
- FPS settings
- Enable simulation mode

---

# 12. Testing

Priority:

P1

Status:

🟢 — 340 tests green; CI gate live (lint + test on every PR); coverage enforced since the
issue #29 coverage subtask (`pytest-cov`, 87% floor on `app` + `config`, current total ~91%;
see `docs/implementation/TESTING.md` → Coverage Gate). Hardware simulation (14 end-to-end
device scenarios via `SimulatedTransport`) and performance budget tests (capture pacing,
SS-010 no-burst, <500 ms end-to-end; see `docs/implementation/PERFORMANCE.md`) shipped with
the issue #29 remainder (PR #49).

Tasks:

- Unit tests
- Integration tests
- Hardware simulation
- Performance tests

---

# Phase 1 Success Criteria

Status as of the 2026-12-15 closeout: met except the firmware/hardware-gated criteria (#20).

- Screen captured successfully — ✅ met (real display verified 2026-12-10)
- AI recognizes environments — ✅ met (SS-009; the Forest activation gap stands as a documented, accepted limitation — D-002)
- Stable scene detection — ✅ met (stabilizer + decision engine, §6–§7; simulation-verified)
- ESP32 receives commands — 🟡 host side merged and simulation-verified (PR #37); firmware + hardware pending (#20)
- Diffuser activates correctly — ⚪ pending firmware + hardware (#20)
- End-to-end latency <500 ms — ✅ met in simulation (performance budget tests, `docs/implementation/PERFORMANCE.md`); real-hardware measurement pending #20

---

# Phase 2 — Smarter Recognition

## Goal

Improve and broaden how well SceneSense understands the scene, beyond the exhausted
ViT-B/32 frontier (D-001/D-002), while preserving the pipeline, the latency budget, and
local-first privacy.

> **Authoritative scope:** `docs/development/PHASE2-SCOPE.md` (approved 2026-12-15,
> PR #58). The list below is the scoped set. The first slice (scope doc §6) ran
> 2026-12-15: the model-family spike is measured NEGATIVE and the SigLIP2 half is
> blocked on a dependency decision, and the re-ground pass landed — verdict in
> `docs/DECISIONS.md` (D-004), tracking issues #59/#60. The §4.4 fine-tuning study also ran
> (2026-12-16): NO-GO for now, verdict in D-005, issue #62. **Owner dispositions
> 2026-12-23 (D-008): model ceiling accepted; library expansion deferred; #62 deferral
> ratified; #64 Part B parked.**

Scoped tasks (priority · one-line rationale — full detail in the scope doc):

- **P1 — Model-family recognition spike** (SigLIP2 / OpenCLIP vs the D-002 trade). D-002's
  #1 named direction; the only untested lever after the CLIP-family frontier was exhausted.
  Recommended first slice. **Ran 2026-12-15 — D-004: OpenCLIP laion2b NEGATIVE; SigLIP2
  unmeasurable in the pinned stack — owner decision 2026-12-15 closed #59 (family lever
  unmeasurable under the current pinned stack; reopen path: a fresh issue on a dependency
  change — exercised and declined 2026-12-23: ceiling accepted, D-008).**
- **P1 — Re-ground + modestly expand the local calibration library** (local-only). The measurement
  foundation; D-001 flags n=6 Fire renders as overfitting-prone. **Re-ground ran 2026-12-15
  (D-004); the expansion half is blocked — no new renders exist locally, and the honest
  Fire denominator is now 4, not 6. Expansion **deferred by owner 2026-12-23 (D-008):**
  reopen when game-footage renders exist; #60 closed on this disposition.**
- **P1 — GPU inference as a supported, tested path** (+ torch dependency decision). Enabler for
  heavier models; CUDA already auto-detected in `ai_engine.py`; dependency needs owner sign-off.
  **Signed off 2026-12-18 — D-006 option C (opt-in `requirements-gpu.txt`); implemented:
  no_grad forward wrap, device-selection + gradient-suppression tests, README GPU section.
  Fresh-install smoke verified 2026-12-23: the file installs clean in a fresh venv;
  torch 2.13.0+cu130 with CUDA matmul verified on an RTX 5070 Ti
  (scratch-venv run; output not retained in-repo). End-to-end latency benchmarked
  2026-12-23: p50 35.1 ms/frame GPU vs 85.8 ms CPU — scripts/gpu_benchmark.py,
  docs/hardware/GPU_LATENCY.md. Failure behavior hardened 2026-12-23 (D-014):
  a GPU-class load/inference failure gets exactly one CPU retry per run (one
  device-aware ERROR + crash report) — recognition self-heals on CPU or the
  existing latch stands.**
- **P2 — Fine-tuning / prompt-tuning feasibility study** (go/no-go). D-002's #2 direction;
  evaluate only after the model-family spike and re-ground. **Studied 2026-12-16 — D-005:
  NO-GO for now (deferred, not rejected). §4.1 is unanswered rather than closed, and the
  library has Fire 4 / Rain 2 with no held-out split, so no trial would be falsifiable.
  If it reopens: CoOp-class prompt learning first (MIT reference, ~8K params, isolated venv,
  no `requirements.txt` change); a classifier head would need code outside the config-driven
  label vocabulary. Owner ratified the deferral 2026-12-23 (D-008); #62 closed —
  reopen only if the library supports a falsifiable trial and a gap worth training on
  remains.**
- **P2 — Vocabulary / label expansion** beyond the 5 core scenes (more environments, weather,
  time-of-day). Config-driven, but quality-gated on the model verdict (D-001 softmax mechanism).
  **Model-family decision landed — ceiling accepted, ViT-B/32 stays (D-008; the family
  lever itself stays unmeasured — D-004). Expansion gate executed 2026-12-23 (D-009):
  Beach and Cave both fail the no-regression criterion — Beach adds SeaBreeze to
  `bf_1`'s burning fort (Fire still fires as an entered secondary), Cave never fires
  and cannot be validated without renders — vocabulary stays at five; #63 closed on
  the disposition. The owner's scent-assignment decision for new labels
  (cartridge-cooldown constraint) is moot at five labels and revives with any
  gate-passing candidate; reopen when beach/cave renders exist, the multi-label
  decision redesign lands, or the owner overrides with the regression accepted.
  (2026-12-23 updates: the redesign condition landed via SS-012/PR #84 — D-011;
  the owner then exercised the re-run discretion the same day on the current
  shipped path — both candidates still fail, verdict unchanged (D-009 re-run
  result). Condition 3 exercised 2026-12-23 — the owner ruling adopts
  Beach→SeaBreeze and Cave→Petrichor into the shipped vocabulary (seven
  labels; D-012); accepted costs and the config-only revert path in D-012.)**
- **P3 — Native capture APIs + dynamic capture FPS** (evaluate only). Capture is not the
  bottleneck; AI inference is. **Scoped 2026-12-18 — post-SS-010 4K baseline measured
  (mss grab+copy p50 60.6 ms vs the <50 ms stage target; post-#61 capture is the largest
  single stage on GPU installs); evaluation plan, promotion gates, and owner decision
  points in `docs/development/ISSUE-64-SCOPE.md`.** Part A (native backend) shipped as
  #74 (D-007): opt-in dxcam DXGI capture; Part B (dynamic FPS) **parked by owner
  2026-12-23 (D-008) — reopen on demonstrated wall-clock pressure; #64 closed.**

Moved out of Phase 2 (see scope doc §3): user profiles and custom-scent-mapping UI → Phase 3
(productization); transient event detection (explosion, vehicle, etc.) → Phase 3 (Gameplay
Awareness); scene blending → shipped via SS-011 + SS-012 (software: decision-layer
mixture semantics, D-011) / #20 + Phase 4 (hardware).

---

# Phase 3 — Gameplay Awareness

## Goal

Recognize gameplay events in addition to environments.

Tasks:

- Explosion detection
- Fire detection
- Vehicle detection
- Ocean detection
- Weapon detection
- Snow detection
- Rain detection
- Character state recognition
- Motion analysis
- Event prediction

---

# Phase 4 — Hardware Evolution

## Goal

Develop production-ready hardware.

Tasks:

- Custom PCB
- Multiple diffuser heads
- Silent fan system
- Wireless communication
- Replaceable cartridges
- Battery-powered unit
- Automatic calibration
- LED status indicators

---

# Phase 5 — Console & TV Support

## Goal

Support gaming beyond PCs.

Tasks:

- HDMI capture integration
- PlayStation compatibility
- Xbox compatibility
- Nintendo Switch compatibility
- Smart TV compatibility
- Streaming device support

---

# Technical Debt

Known future improvements:

- Improve dependency injection
- Replace polling with events
- Optimize image preprocessing
- Reduce memory allocations
- Improve configuration validation
- Better exception hierarchy
- Native platform APIs
- GPU acceleration

---

# Research Tasks

- Evaluate Florence-2
- Evaluate SigLIP
- Compare CLIP variants
- Benchmark ONNX Runtime
- Test OpenVINO
- Evaluate Metal acceleration
- Investigate scent blending algorithms

---

# Nice-to-Have Features

- Dark mode UI
- Live diagnostics dashboard
- FPS graph
- AI confidence visualization
- Device firmware updater
- Auto-update mechanism
- Plugin system
- REST API
- Web dashboard

---

# Stretch Goals

- Voice control
- VR headset support
- Haptic integration
- Ambient lighting integration
- Smart home automation
- Multi-room scent systems
- Adaptive AI personalization

---

# Documentation Tasks

Remaining documentation work:

- Architecture diagrams
- Sequence diagrams
- UML diagrams
- API reference
- Firmware reference
- Plugin development guide
- User manual
- Hardware assembly guide

---

# Release Checklist

Before Phase 1 release:

- [x] Application launches (2026-12-10 smoke: boot <1 s, Ctrl+C exit 0)
- [x] Screen capture functional (real display, ~5 fps)
- [x] AI model loads (CLIP ViT-B/32, lazy, SS-009)
- [x] Scene recognition working (SS-009 smoke-calibrated)
- [ ] ESP32 communication verified
- [ ] Diffuser prototype operational
- [x] Unit tests passing (197)
- [x] Integration tests passing (pipeline integration suite)
- [ ] Documentation complete

---

# Completed Tasks

## Vision

🟢 Product vision defined

🟢 Goals documented

🟢 Non-goals documented

🟢 Roadmap created

---

## Architecture

🟢 Software architecture documented

🟢 Module architecture documented

🟢 AI pipeline documented

🟢 Event bus documented

🟢 Decision engine documented

---

## Implementation

🟢 Phase 1 design documented

🟢 Screen capture design

🟢 AI engine design

🟢 Serial protocol

🟢 Testing strategy

🟢 Deployment strategy

🟢 SS-005 Boot repair & pipeline wiring (2026-12-10) — boot, capture → AI → stabilizer → bus pipeline, clean Ctrl+C shutdown, CI gate

🟢 SS-007 Decision engine (2026-12-10) — rule pipeline, per-scent cooldown, mapping table, SceneChangedEvent + ScentTriggered outputs (bus-only)

🟢 SS-008 Config YAML + latency quick-win (2026-12-10) — config.yaml overlay + fail-fast validation, enforced minimum_votes, capture_fps default 10 (<500 ms vote-phase budget), SS-007 parked closures

🟢 SS-009 Real AI engine (2026-12-12) — CLIP ViT-B/32 zero-shot scene recognition, scene_mappings-derived vocabulary, lazy-load + latched degradation, smoke script + calibration (mean conf 0.96, ≤200 ms/frame on CPU)

🟢 SS-010 Capture hardening (2026-12-12) — resize pipeline + capture_max_side, drop-oldest frame slot, rate-correct capture loop + AI consumer thread, aggregate metrics line; per-frame logs to DEBUG

---

## Hardware

🟢 ESP32 design

🟢 Diffuser design

🟢 Cartridge design

🟢 Hardware protocol

---

## Research

🟢 AI model research

🟢 Screen capture research

🟢 Latency analysis

🟢 Performance research

🟢 Technology references

---

# Development Workflow

```text
Choose Task

↓

Create Branch

↓

Implement

↓

Run Tests

↓

Code Review

↓

Merge

↓

Update Documentation

↓

Close Task
```

---

# Best Practices

✔ Work on one feature at a time

✔ Keep pull requests small

✔ Update documentation alongside code

✔ Write tests before marking tasks complete

✔ Measure performance after major changes

✔ Refactor when necessary, not prematurely

✔ Keep technical debt visible

---

# Summary

The SceneSense task list transforms the long-term vision into manageable engineering work.

```text
Vision

↓

Roadmap

↓

Milestones

↓

Tasks

↓

Implementation

↓

Testing

↓

Release
```

By organizing work into clearly defined phases with priorities, success criteria, and measurable deliverables, SceneSense can evolve from a documented concept into a robust, production-ready platform for immersive scent-enhanced gaming.

---

# Appendix A – Phase Overview

| Phase | Focus | Status |
|--------|-------|--------|
| Phase 1 | Desktop MVP | 🟡 — software complete except ESP32 firmware (#20) |
| Phase 2 | Smarter AI | 🟢 — scope closed 2026-12-23 by owner disposition (D-008), not by delivery: GPU path shipped (D-006/#61), model family + library expansion + fine-tuning deferred (D-004/D-005/D-008), dynamic capture FPS parked (D-008), vocabulary gate executed and Beach/Cave adopted by owner ruling (D-009 → D-012) |
| Phase 3 | Gameplay Events | ⚪ Planned |
| Phase 4 | Production Hardware | ⚪ Planned |
| Phase 5 | Console & TV Support | ⚪ Planned |

---

# Appendix B – MVP Definition

The Phase 1 MVP is considered complete when all of the following are true:

- Screen capture runs continuously
- Semantic AI correctly identifies major environments
- Scene stabilization prevents rapid scent switching
- Decision engine emits correct scent events
- ESP32 reliably receives commands
- Diffuser activates the correct cartridge
- Average end-to-end latency remains below 500 ms
- Documentation and automated tests are complete

This milestone establishes the technical foundation upon which all future SceneSense features and hardware generations will be built.