# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

### Development Workflow

**Run the application:**
```bash
python -m app.main
```

**Install dependencies:**
```bash
python -m pip install -r requirements.txt
```

**Run all tests:**
```bash
python -m pytest
```

**Run a specific test:**
```bash
python -m pytest tests/test_module.py::TestClass::test_method
```

**Lint code:**
```bash
python -m ruff check app tests
```

**Format code:**
```bash
python -m ruff format app tests
```

### Makefile Targets (optional)

```bash
make install    # Install dependencies
make run        # Run the application
make test       # Run all tests
make lint       # Lint code
make format     # Format code
```

## Architecture Overview

SceneSense is an AI-powered desktop application that observes game/video scenes and triggers immersion effects (currently scent diffusers) based on what it sees. It operates entirely locally for privacy.

### Core Pipeline

The application follows this data flow:

```
Game Window → Screen Capture → AI Recognition → Scene Stabilization 
→ Decision Engine → Event Bus → [Scent Experience Manager → Device Controller] [UI]
                              ↓
                          ESP32 Diffuser
```

### Module Structure (`app/`)

| Package | Responsibility | Key Files |
|---------|----------------|-----------|
| `bootstrap` | Initializes all modules (logger, config, event bus, AI, capture, SEM, device) | `bootstrap.py` |
| `config` | Loads configuration from YAML overlays + env overrides | `loader.py` |
| `capture` | Captures screen frames (MSS capture, OpenCV resize) | `capture.py`, `frame.py`, `monitor.py` |
| `ai` | Runs scene recognition models (CLIP, etc.) | `ai_engine.py` |
| `stabilizer` | Smooths AI predictions to reduce noise | `scene_stabilizer.py` |
| `decision` | Detects meaningful scene transitions | `decision_engine.py` |
| `sem` | Adaptive scent-release scheduling between decision and device (8-state machine) | `scent_experience_manager.py` |
| `device` | Manages hardware communication via USB serial | `serial_controller.py`, `protocol.py`, `transport.py` |
| `domain` | Shared scene types and pipeline events | `scene.py` |
| `events` | Event bus for module communication | `event_bus.py`, `events.py` |
| `ui` | Settings window + ops dashboard (PySide6) | `__main__.py`, `settings_window.py`, `ops_dashboard.py` |
| `logger` | Logging utilities | `logger.py` |

### Event System

The event bus enables loose coupling between modules:

- **Events defined in** `app/events/events.py`
- **Published via** `EventBus.publish(event, data)`
- **Subscribed via** `event_bus.subscribe(event, callback)`

Example event flow (bus strings — the dataclass names in `events.py` map to
these per D2; `StableSceneDetectedEvent` lives in `app/domain/scene.py`):
```
SceneDetectedEvent → StableSceneDetectedEvent → SceneChangedEvent + ScentTriggered
→ ScentExperienceManager → ScentAction → SerialController
```
Frames never ride the bus: the capture thread hands the newest frame to the
ai thread through a `LatestFrameSlot` (direct `AIEngine.on_frame_captured`
call). Device feedback rides the bus as `DeviceActionOutcome` (acked/failed,
exactly once per resolved action) and `DeviceStateChanged` (connection
episode transitions); there is no `CommandSent` event.

### Threading Model

`Bootstrap.start()` runs the capture and ai threads; the Scent Experience
Manager and the device controller each start their own daemon thread:

- **capture**: Captures frames at the configured FPS into a `LatestFrameSlot`
  (frames never ride the event bus)
- **ai**: Pulls the newest frame and runs inference; the stabilizer and the
  decision engine execute synchronously as EventBus subscribers on this
  thread — there is no separate decision thread
- **sem-tick**: SEM scheduling loop — drives the 8-state scent state machine
  and publishes `ScentAction` (a public `tick()` lets tests drive it
  deterministically)
- **device-serial**: All wire I/O — lazy connect + handshake, same-id
  retries, reconnect + fresh-id resend, idle heartbeat

There is no UI thread: the ops dashboard (`--dashboard`) runs its Qt event
loop on the main thread, and the settings window runs in a separate process
(`python -m app.ui`).

### Configuration Structure

Defaults live in `DEFAULT_CONFIG` (`config/loader.py`); the shipped `config.yaml`
mirrors it exactly (a test enforces the sync). Load order — each layer optional:

`DEFAULT_CONFIG` ← `config.yaml` (repo root) ← `config.local.yaml` (gitignored;
written by the settings UI, `python -m app.ui`) ← `SCENESENSE_*` env overrides
(e.g. `SCENESENSE_CAPTURE_FPS`; repo-root `.env` is read; `decision.scene_mappings`
and `sink_labels` are excluded) → validation (`ConfigError` names the key path and reason).

Files resolve relative to the repository root (never the CWD); missing files fall
back to code defaults. Sections: `capture_fps`, `capture_max_side`, `capture_backend`
(mss default; dxcam Windows-only opt-in, D-007), `monitor_index`,
`serial_port`, `simulation`, `protocol` (timeout_ms/retries/heartbeat_seconds),
`ai_model`, `sink_labels` (warm-rejection prompts, D-010), `logging_config`,
`stabilizer` (buffer_size, enter/exit thresholds),
`decision` (cooldown, intensity/duration defaults, `scene_mappings`),
`scent_experience` (SEM release scheduling — confirmation windows, adaptive
refresh, purge transitions, safety limits; development-default timing values
pending physical validation). Full
reference: `docs/implementation/CONFIGURATION.md`.

### Key Design Principles

1. **Modularity**: Each subsystem has a single responsibility and is independently replaceable.
2. **Event-Driven**: Modules communicate via events, not direct method calls.
3. **Local First**: No data leaves the user's machine.
4. **AI Before Game Integration**: Understands scenes visually, not via game APIs.
5. **Output Agnostic**: AI produces context; devices react independently.

### Typical Development Flow

1. Extend an existing module (e.g., add a new device driver in `device/`)
2. Publish events for cross-module communication (`events/events.py`)
3. Subscribe to relevant events in other modules
4. Test each component independently via the event bus
5. Integrate through the bootstrap pattern

### Bootstrapping Pattern

All modules are initialized in `Bootstrap.start()`:
1. Initialize logger
2. Load configuration
3. Set up event bus
4. Initialize AI engine
5. Initialize Scent Experience Manager (subscribes to decision-engine
   events before any thread starts)
6. Initialize capture module
7. Run capture diagnostics
8. Initialize device controller

This centralized initialization ensures all dependencies are wired correctly before execution.

## Common Tasks

### Adding a New Event

1. Create an event dataclass in `app/events/events.py`
2. Publish it via the event bus when needed
3. Subscribe to it in modules that should react

### Adding a New Device Driver

1. Extend `SerialController` or create a new subclass
2. Subscribe to `ScentAction` events (SEM-derived)
3. Convert events to device-specific commands
4. Handle connection management and retries

### Switching AI Models

1. Modify `AIEngine` in `app/ai/ai_engine.py` to load the new model
2. Update configuration (`ai_model` setting in `config/loader.py`)
3. Ensure output format matches expected scene predictions (e.g., CLIP returns textual embeddings)
4. Update scent mappings in decision engine if needed

### Adding a New Device Controller

1. Extend `SerialController` in `app/device/serial_controller.py` or create new subclass
2. Subscribe to `ScentAction` events via EventBus (the SEM is the only
   publisher path to device scent output)
3. Implement protocol encoding (see `docs/hardware/PROTOCOL.md`)
4. Handle connection management, timeouts, and retries
5. Register device in bootstrap initialization

### Working with Events

1. Define new event type in `app/events/events.py` using dataclass decorator
2. Publish via `event_bus.publish(EventType, data)` from any module
3. Subscribe via `event_bus.subscribe(EventType, callback)` in listening modules
4. Common event flow (bus strings): `SceneDetectedEvent → StableSceneDetectedEvent → SceneChangedEvent + ScentTriggered → ScentExperienceManager → ScentAction`; frames bypass the bus via `LatestFrameSlot`
5. Never pass large image buffers in events (use references or shared frame pool)

### Threading & Concurrency

- **capture**: Runs `ScreenCapture.capture_once()` in loop at configured FPS,
  putting frames into a `LatestFrameSlot`
- **ai**: Consumes the newest frame from the slot; stabilizer/decision-engine
  subscribers run synchronously on this thread
- **sem-tick**: Runs the SEM scheduling loop; all mutable SEM state is
  guarded by one RLock (handlers run on the ai, port, and tick threads)
- **device-serial**: Handles USB communication with retry logic
- All threads share immutable events via EventBus; avoid shared mutable state
- Use `queue.Queue` for frame buffering if needed
- Protect shared resources with `threading.Lock`

### Testing Guidelines

- Run all tests: `python -m pytest`
- Run specific test: `python -m pytest tests/test_module.py::TestClass::test_method`
- Unit tests live in `tests/unit/` mirroring source structure
- Integration tests in `tests/integration/` for pipeline validation
- Use fixtures in `tests/fixtures/` for test data

### Common Pitfalls to Avoid

1. **Circular imports**: Keep module dependencies unidirectional (Capture → AI → Decision → SEM → Device)
2. **Hardcoded config**: Always use `ConfigLoader()` from bootstrap
3. **Blocking main thread**: AI inference and capture must run asynchronously
4. **Large events**: Never embed raw image data in events; use Frame references only
5. **Silent failures**: Log all exceptions, implement retry logic for serial comms
6. **Thread safety**: Protect shared state with locks or immutable data structures

### Project Status & Phases

- **Phase 1 software complete** (2026-12-15 closeout). **Phase 2 scope dispositioned and
  closed** 2026-12-23 (D-008) — the opt-in GPU path shipped, the remaining items were
  deferred or parked by owner decision, each with a recorded reopen condition.
- The full pipeline is implemented and wired end-to-end: screen capture (mss default,
  opt-in dxcam) → CLIP ViT-B/32 zero-shot (`openai/clip-vit-base-patch32`, sink-label
  warm rejection) → scene stabilizer (per-label enter/exit thresholds + hysteresis) →
  decision engine (cooldown, per-scent mappings, SS-012 mixture semantics:
  presence-scaled intensity, priority ordering, defer-don't-drop pending) → event bus →
  Scent Experience Manager (release scheduling, adaptive refresh, purge
  transitions) → serial device controller (`SerialTransport` / `SimulatedTransport`).
  PySide6 settings UI via `python -m app.ui`.
- **SEM Phase A merged** 2026-12-30 (PR #136, issue #135 closed): `app/sem/` +
  `scent_experience` config section + SIM-013 Wokwi scenario; D-018 rulings.
  Full reference: `docs/implementation/SCENT_EXPERIENCE_MANAGER.md`.
- **Pending:** #20 — ESP32 firmware + hardware validation (the only open
  issue); SEM Phase B physical calibration (purge effectiveness, residual
  scent, airflow, release duration, exposure limits) is tracked under it.
- Event bus enables loose coupling; future devices can subscribe without code changes
