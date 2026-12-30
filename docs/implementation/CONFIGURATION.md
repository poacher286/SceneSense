# SceneSense Configuration

> **Version:** 1.0  
> **Status:** Phase 1 Design  
> **Module:** `config`

---

# Current State (SS-008, 2026-12-10)

What actually ships today:

- **Two optional files:** `config.yaml` at the repo root (shipped; mirrors the
  code defaults) and `config.local.yaml` (machine-local, gitignored, written by
  the settings UI — `python -m app.ui`). Both resolve relative to the repository
  (never the working directory); missing files → pure code defaults.
- **Loader:** `config/loader.py` — `DEFAULT_CONFIG` (code) ← `config.yaml` overlay
  ← `config.local.yaml` overlay (recursive merge; unknown keys warn) ←
  `SCENESENSE_*` environment overrides (issue #25) ← validation.
  Invalid values raise `ConfigError` at boot naming the key path and reason.
- **Environment overrides:** `SCENESENSE_*` variables override YAML values; a
  gitignored `.env` at the repo root can carry them. See "Environment Variables"
  below — that section describes shipped behaviour, not the vision.
- **Synced:** the shipped `config.yaml` mirrors `DEFAULT_CONFIG` exactly; a test
  enforces it.
- **Defaults worth knowing:** `capture_fps: 10` (SS-008 D5 — the <500 ms vote-phase
  budget), `monitor_index: null` (0-based physical monitor; null = primary),
  `stabilizer.buffer_size: 3` with `scene_enter_threshold: 0.35` /
  `scene_exit_threshold: 0.20` (SS-011 per-label quorum + hysteresis; the SS-008 D6
  `minimum_votes` gate was retired by that redesign; validated `> 0` — a 0 exit
  threshold would make scenes un-exitable, since exit compares with strict `<`).
- **Sink labels (#79, D-010):** `sink_labels` (top-level, list of strings,
  default `["a flat illustration or user interface"]`) — warm-rejection CLIP
  prompts that compete in the AI softmax but never appear in a published
  event. Validation: must be a list of non-empty strings — a non-string or
  `""` entry (whitespace-only included: CLIP normalizes whitespace, making
  `"   "` a degenerate no-op prompt, QA79-09) raises `ConfigError` naming the
  index; duplicates are rejected naming the value. Not env-settable (same
  explicit path-skip treatment as `decision.scene_mappings`). `[]` restores
  pre-#79 behavior exactly. Dilution is global and uncapped — every added
  entry dilutes every scene score on every frame, with no runtime warning.
  Measured sensitivity (QA79-02): one unrelated prompt ("a photo of a rock")
  regressed the Forest GT borderline (`sh_1` below enter). **Re-run the #79
  gate after any `sink_labels` edit.** The durable place to edit is
  repo-level `config.yaml`: a settings-UI save whole-file-replaces
  `config.local.yaml` and drops hand-edited keys the UI does not manage
  (same exposure as `scene_mappings`).
- **Capture backend (#74, D-007):** `capture_backend: "mss"` is the default;
  `"dxcam"` (Windows-only, opt-in via `requirements-native.txt`) is validated
  against the allowed set and a platform guard — `dxcam` outside Windows is a
  boot-time `ConfigError`. dxcam captures the primary monitor only, so
  `monitor_index` requires mss.
- **Mixture semantics (SS-012, 2026-12-23):** three tuning keys —
  `stabilizer.dominance_margin` (δ band for dominance-drift emission; default
  `0.10`; number 0..1), `decision.intensity_floor` (presence-scale floor;
  default `0.6`; number 0..1), and `decision.intensity_saturation` (presence
  scale reaches 1.0 here; default `0.75`; number 0..1; must be greater than
  `stabilizer.scene_enter_threshold` — cross-checked at validation). All three are
  calibration-tentative — confirmed unchanged by the 2026-12-23 calibration run
  (zero wobble leaks, bounded genuine crossings, AI scores byte-identical).
  `decision.scene_mappings[scene].priority` is an optional integer — arbitration
  rank among competing secondaries (higher fires first; absent or non-int → 0;
  validation rejects non-integers). New payload keys: `StableSceneDetectedEvent`
  gains `dominance_shift` (bool) and `enter_threshold` (float); `ScentTriggered`
  gains an optional `presence` (float 0..1). The three keys are env-overridable
  by the mechanical `SCENESENSE_*` rule (scalar leaves); `priority` is not —
  it lives under the excluded `decision.scene_mappings` path.
- **Scent Experience Manager (#135, Phase A, 2026-12-30):** new
  `scent_experience` section (enabled flag, scene confirmation windows,
  adaptive refresh, purge transition, safety limits incl.
  `session_exposure_budget_seconds` / `action_timeout_seconds` /
  `excluded_scenes`). Full table + validation rules:
  `docs/implementation/SCENT_EXPERIENCE_MANAGER.md` and D-018. Every timing
  value is a development-only default pending physical validation.
  `safety.excluded_scenes` is env-override excluded (list, same treatment as
  `sink_labels`); `adaptive_refresh.duration_seconds` is validated against
  the firmware cap (10) — an over-cap value would NACK `invalid_duration` on
  the wire and fault-loop the SEM (QA-6).

**Everything below describes the Phase-1 vision** — multi-file layout, config
manager, hot reloading, cloud sync. None of it is implemented; examples may show
aspirational values. (Exception: "Environment Variables" below is implemented.)

---

# Table of Contents

1. Purpose
2. Design Goals
3. Configuration Architecture
4. Configuration Files
5. Configuration Loading
6. Configuration Validation
7. Runtime Access
8. Environment Variables
9. Hot Reloading
10. Default Values
11. Configuration Reference
12. Error Handling
13. Testing
14. Future Improvements

---

# Purpose

The Configuration module centralizes every configurable aspect of SceneSense.

Rather than hardcoding values throughout the application, all settings should be loaded from configuration files.

This enables:

- Easy customization
- Environment-specific configuration
- Safer deployments
- Future UI settings
- User profiles

Configuration should control behavior—not code.

---

# Design Goals

The configuration system should be:

- Human-readable
- Version controlled
- Easy to modify
- Validated at startup
- Type-safe
- Extensible
- Reloadable (future)

---

# High-Level Architecture

```text
config/

application.yaml

capture.yaml

ai.yaml

decision.yaml

scents.yaml

device.yaml

logging.yaml
```

Each module owns its own configuration file.

---

# Folder Structure

```
config/

application.yaml

capture.yaml

ai.yaml

decision.yaml

scents.yaml

device.yaml

logging.yaml
```

```
src/scenesense/config/

config_loader.py

config_manager.py

validators.py

models.py
```

---

# Configuration Loading

Startup sequence:

```text
Application Starts

↓

Read YAML Files

↓

Merge Configuration

↓

Validate

↓

Create Config Objects

↓

Inject Into Modules
```

Modules never read YAML files directly.

---

# Configuration Manager

The `ConfigurationManager` is responsible for:

- Loading files
- Validation
- Caching
- Providing typed access

Example:

```python
config.capture.fps

config.ai.model

config.device.timeout
```

No module should access raw dictionaries.

---

# Configuration Flow

```text
YAML Files

↓

Config Loader

↓

Validation

↓

Configuration Objects

↓

Application Modules
```

---

# File Overview

| File | Purpose |
|--------|----------|
| application.yaml | Global settings |
| capture.yaml | Screen capture |
| ai.yaml | AI model |
| decision.yaml | Business rules |
| scents.yaml | Scene → scent mapping |
| device.yaml | ESP32 communication |
| logging.yaml | Logging configuration |

---

# application.yaml

Contains global application settings.

Example:

```yaml
application:

  name: SceneSense

  version: 1.0.0

  debug: false

  language: en

  theme: dark
```

---

# capture.yaml

Example:

```yaml
capture:

  fps: 5

  monitor: primary

  width: 512

  height: 512

  queue_size: 3
```

---

# ai.yaml

Example:

```yaml
ai:

  model: clip

  image_size: 512

  device: auto

  confidence_threshold: 0.80

  batch_size: 1
```

---

# decision.yaml

Example:

```yaml
decision:

  cooldown_seconds: 15

  ignore_duplicates: true

  default_duration: 2.5

  default_intensity: 0.40
```

---

# scents.yaml

Example:

```yaml
Forest:

  scent: Pine

  intensity: 0.35

  duration: 2

Rain:

  scent: Petrichor

  intensity: 0.45

  duration: 3

Ocean:

  scent: SeaBreeze

  intensity: 0.30

  duration: 2
```

Integer durations are valid: the decision engine accepts any number > 0 (int or float).

---

# device.yaml

Example:

```yaml
device:

  auto_connect: true

  baud_rate: 115200

  timeout_ms: 1000

  retries: 3

  heartbeat_seconds: 5
```

---

# logging.yaml

Example:

```yaml
logging:

  level: INFO

  console: true

  file: true

  directory: logs

  rotation: daily
```

---

# Configuration Models

Every configuration should have a strongly typed model.

Example:

```python
@dataclass(frozen=True)
class CaptureConfig:
    fps: int
    width: int
    height: int
```

Avoid using raw dictionaries throughout the codebase.

---

# Validation

Validation occurs immediately after loading.

Checks include:

- Missing files
- Missing required fields
- Invalid types
- Invalid ranges
- Duplicate values
- Unknown keys (optional)

---

## Example Validation

Valid:

```yaml
fps: 5
```

Invalid:

```yaml
fps: -2
```

↓

Validation Error

---

# Default Values

Reasonable defaults should exist.

Example:

```text
Capture FPS

↓

Missing

↓

Default = 5
```

Defaults should be documented.

---

# Runtime Access

Modules receive configuration via dependency injection.

Example:

```python
capture = CaptureService(config.capture)

ai = AIEngine(config.ai)

device = DeviceController(config.device)
```

Avoid global configuration lookups.

---

# Environment Variables

Implemented (issue #25). Environment variables override YAML values at load time.

## Naming

`SCENESENSE_` + the config key path, uppercased with dots as underscores. There
are no aliases — every scalar leaf of `DEFAULT_CONFIG` is overridable by this
mechanical rule:

```
SCENESENSE_CAPTURE_FPS=20
SCENESENSE_CAPTURE_BACKEND=dxcam
SCENESENSE_SIMULATION=true
SCENESENSE_SERIAL_PORT=COM9
SCENESENSE_PROTOCOL_TIMEOUT_MS=1500
SCENESENSE_STABILIZER_BUFFER_SIZE=5
SCENESENSE_LOGGING_CONFIG_LEVEL=DEBUG
SCENESENSE_DECISION_COOLDOWN_SECONDS=30
```

`decision.scene_mappings` is not overridable from the environment (scene names
are an open vocabulary); mappings stay a YAML / settings-UI concern. Unknown
`SCENESENSE_*` variables are warned and ignored.

## Priority

```text
SCENESENSE_* environment variables

↓

config.local.yaml

↓

config.yaml

↓

DEFAULT_CONFIG (code)
```

## `.env` file

A gitignored `.env` at the repo root may carry `SCENESENSE_*` keys (names must
be uppercase). It is read with `dotenv_values` — values are verbatim (no
`${...}` interpolation), quoting, `export` prefixes, comments, CRLF, and a UTF-8
BOM are handled. The real process environment always wins over `.env`; `.env`
never modifies the process environment. An unreadable `.env` raises
`ConfigError` naming the path.

## Coercion rules

Values are strings; the loader coerces them using the type of the default value:

- **bool** → `true`/`1` vs `false`/`0` (case-insensitive). `yes`/`on` are
  rejected — the environment vocabulary is exactly this set.
- **int** → strict ASCII decimal (`20`, `-1`, `+3`). `1_0`, hex, full-width
  digits, and surrounding whitespace are rejected. Int-defaulted keys
  (`protocol.timeout_ms`, `stabilizer.buffer_size`, …) are int-only
  from the environment; fractional values remain a YAML-only surface.
- **float** → strict ASCII decimal, finite only (`nan`/`inf` rejected).
- **str** → verbatim.
- **None-defaulted leaves** follow the key, not the null: `monitor_index` is
  int-only from the environment (null is a YAML-only surface), `serial_port`
  is verbatim string — verbatim means plain `COM3`-style paths and pyserial
  URL forms alike (`socket://host:port`, `rfc2217://host:port`; see
  `simulation/e2e/README.md` for the Wokwi bridge runbook).
- **Empty value means unset** — `SCENESENSE_X=` (or a bare `SCENESENSE_X` line
  in `.env`) is skipped, never applied as `""`. To return `monitor_index` to
  Auto (null), unset the variable.

Anything uncoercible raises `ConfigError` naming the variable, the key path,
and the reason; out-of-range values fail the usual validation with the key path
and value.

---

# Hot Reloading (Future)

Future versions may reload configuration without restarting.

Example:

```
User Saves YAML

↓

Detect Change

↓

Validate

↓

Apply New Settings
```

Not required for Phase 1.

---

# Configuration Versioning

Example:

```yaml
config:

  version: 1
```

Allows migration logic in future releases.

---

# Error Handling

Possible failures:

- Missing file
- Invalid YAML
- Invalid value
- Unsupported option

Recovery:

```text
Log

↓

Use Default

↓

Continue
```

Critical failures should stop startup with a clear message.

---

# Logging

Configuration loading should log:

```
Configuration Loaded

Validation Passed

Using Default Value

Environment Override Applied

Configuration Error
```

---

# Performance

Configuration files are loaded once during startup.

Expected load time:

```
< 100 ms
```

Configuration access should be in-memory after initialization.

---

# Testing

## Unit Tests

- YAML parsing
- Validation
- Default values
- Environment overrides
- Typed models

---

## Integration Tests

- Full application startup
- Invalid configuration
- Missing configuration
- Multiple configuration files

---

# Metrics

Expose:

| Metric | Description |
|---------|-------------|
| Files Loaded | Total configuration files |
| Validation Errors | Configuration issues |
| Defaults Used | Default values applied |
| Environment Overrides | Override count |
| Load Time | Startup configuration duration |

---

# Future Improvements

## User Profiles

Support multiple configuration profiles.

Example:

```
Default

Gaming

Streaming

Developer
```

---

## Configuration UI

Future desktop settings page.

```
Settings

↓

Modify

↓

Save YAML
```

---

## Cloud Sync

Users may synchronize preferences.

---

## Plugin Configuration

Plugins can register additional configuration sections.

---

## Encrypted Secrets

Sensitive values (future cloud integrations) should be encrypted or stored outside YAML.

---

# Best Practices

✔ Keep one concern per file

✔ Use typed configuration objects

✔ Validate everything

✔ Fail fast for critical errors

✔ Use sensible defaults

✔ Keep YAML human-readable

✔ Document every field

---

# Example Startup Sequence

```text
Start Application

↓

Load YAML Files

↓

Merge Values

↓

Apply Environment Variables

↓

Validate

↓

Create Config Objects

↓

Inject Into Modules

↓

Application Ready
```

---

# Summary

The Configuration module provides a centralized, type-safe, and extensible mechanism for managing all SceneSense settings.

```text
YAML

↓

Load

↓

Validate

↓

Typed Objects

↓

Application
```

By isolating configuration from implementation, SceneSense becomes easier to deploy, test, maintain, and customize. This foundation will support future capabilities such as user profiles, configuration UIs, plugin settings, and cloud synchronization while keeping the core application clean and maintainable.

---

# Appendix A – Complete Configuration Example

```yaml
application:
  name: SceneSense
  version: 1.0.0
  debug: false

capture:
  fps: 5
  monitor: primary
  width: 512
  height: 512
  queue_size: 3

ai:
  model: clip
  device: auto
  image_size: 512
  confidence_threshold: 0.80

stabilizer:
  buffer_size: 3
  minimum_votes: 3
  confidence_threshold: 0.80

decision:
  cooldown_seconds: 15
  ignore_duplicates: true

device:
  auto_connect: true
  baud_rate: 115200
  timeout_ms: 1000
  retries: 3
  heartbeat_seconds: 5

logging:
  level: INFO
  console: true
  file: true
```

---

# Appendix B – Recommended Libraries

| Purpose | Library |
|----------|---------|
| YAML Parsing | PyYAML |
| Validation | Pydantic v2 |
| Environment Variables | python-dotenv |
| File Watching (Future) | watchdog |

Using **Pydantic** for configuration models is strongly recommended. It provides automatic validation, type conversion, default values, and excellent error messages, making configuration management both robust and developer-friendly.