"""Config loading: code defaults <- optional repo-root config.yaml <- optional
machine-local config.local.yaml overlay (SS-008, issue #28)."""

import copy
import logging
import math
import os
import platform
import re
from pathlib import Path

import yaml
from dotenv import dotenv_values

_REPO_ROOT = Path(__file__).resolve().parent.parent
_CONFIG_FILENAME = "config.yaml"
_LOCAL_FILENAME = "config.local.yaml"

DEFAULT_CONFIG = {
    "capture_fps": 10,
    "capture_max_side": 1280,
    "capture_backend": "mss",  # Capture backend: mss (default) | dxcam (Windows-only opt-in, issue #74)
    "monitor_index": None,  # 0-based physical monitor index; None = primary (Auto)
    "serial_port": None,  # USB port for ESP32; None = device control disabled
    "simulation": False,  # True = simulated device transport (no hardware)
    "protocol": {  # PROTOCOL.md v1.0 wire settings (issue #19)
        "timeout_ms": 1000,  # Per-attempt response wait
        "retries": 3,  # Same-id resends after the initial send
        "heartbeat_seconds": 5,  # Idle heartbeat interval
    },
    "ai_model": "clip",
    # Warm-rejection sink prompts (D-010/#79): compete in the AI softmax,
    # never published. Wording is gate-measured — any edit invalidates the
    # D-010 record; re-run the #79 gate after changing it.
    "sink_labels": ["a flat illustration or user interface"],
    # Logging configuration — only the keys the boot path actually reads
    # (app/bootstrap.py); rotation size/count and the filename are hardcoded
    # in app/logger/logger.py. Decorative keys that pretended otherwise were
    # stripped (owner ruling 2026-12-24, #96).
    "logging_config": {
        "level": "INFO",  # DEBUG | INFO | WARNING | ERROR | CRITICAL
        "file_output": "logs/scenesense/",  # CWD-relative; absolute breaks non-Windows (CI: /logs denied)
    },
    "stabilizer": {  # Per-label presence tracking (SS-011)
        "buffer_size": 3,  # Rolling window length (per-label quorum)
        "scene_enter_threshold": 0.35,  # ALL window frames >= this -> label enters (calibration-tentative)
        "scene_exit_threshold": 0.20,  # ALL window frames < this -> label exits; < enter = hysteresis band
        "dominance_margin": 0.10,  # Dominance-drift band δ (SS-012; calibration-tentative)
    },
    "decision": {  # Scent trigger rules (SS-007; DECISION_ENGINE.md + SCENT_MAPING.md)
        "cooldown_seconds": 15,  # Per-scent re-trigger cooldown
        "ignore_duplicates": True,  # Skip re-triggers for same scene
        "default_intensity": 0.40,  # Fallback if a mapping entry omits intensity
        "default_duration": 2.5,  # Fallback if a mapping entry omits duration
        "intensity_floor": 0.6,  # Presence-scale floor (SS-012; calibration-tentative)
        "intensity_saturation": 0.75,  # Presence scale reaches 1.0 here (SS-012; calibration-tentative; must exceed scene_enter_threshold)
        "scene_mappings": {  # SCENT_MAPING.md table
            "Forest": {"scent": "Pine", "intensity": 0.35, "duration": 2.0},
            "Rain": {"scent": "Petrichor", "intensity": 0.45, "duration": 3.0},
            "Ocean": {"scent": "SeaBreeze", "intensity": 0.30, "duration": 2.0},
            "Snow": {"scent": "ColdMint", "intensity": 0.25, "duration": 2.0},
            "Fire": {"scent": "Smoke", "intensity": 0.50, "duration": 2.0},
            # Beach/Cave: owner ruling 2026-12-23 (D-012; D-009 condition 3);
            # scents shared with Ocean/Rain — accepted cost, see D-012.
            "Beach": {"scent": "SeaBreeze", "intensity": 0.30, "duration": 2.0},
            "Cave": {"scent": "Petrichor", "intensity": 0.25, "duration": 2.0},
        },
    },
    # Scent Experience Manager (issue #135, Phase A). ALL timing values are
    # development defaults only — pending physical validation
    # (docs/implementation/SCENT_EXPERIENCE_MANAGER.md); the SEM module
    # mirrors these defaults so a partially configured SEM still runs.
    "scent_experience": {
        "enabled": True,
        "scene": {
            "entry_confirmation_seconds": 2.5,  # target must stay in the active set this long
            "exit_confirmation_seconds": 3.0,  # debounce before an unknown-scene stop
            "minimum_confidence": 0.70,  # refresh confidence gate (sampled at scene events — QA-3a)
        },
        "entry": {
            "enabled": True,  # false suppresses the IDLE entry burst only (DEV-11)
        },
        "adaptive_refresh": {
            "enabled": True,
            "interval_seconds": 300,  # since the last completed release
            "duration_seconds": 1.0,  # must stay <= the firmware cap (QA-6)
            "max_consecutive_refreshes": 3,  # bounds unattended repeats (QA-11)
            "require_scene_stability": True,
        },
        "transition": {
            "strategy": "purge",  # the only Phase A value
            "purge_duration_seconds": 8,  # host-side window, anchored at the stop ACK (QA-9)
            "minimum_transition_interval_seconds": 10,  # SEM-007; anchor moves on acceptance only (QA-8)
            "cancel_pending_transition_on_target_change": True,  # latest-wins (SEM-006/018)
        },
        "safety": {
            "disable_on_unknown_scene": True,
            "disable_on_pause": True,  # validated no-op until a game-state feed exists (Phase C)
            "disable_on_loading": True,  # validated no-op until a game-state feed exists (Phase C)
            "disable_on_device_error": True,
            "enforce_global_exposure_limits": True,
            "session_exposure_budget_seconds": 120.0,  # gates refreshes only (D-018/DEV-9)
            "action_timeout_seconds": 15.0,  # above the controller worst-case cycle ~9 s (DEV-2)
            "excluded_scenes": [],  # the only excluded-state signal Phase A has (QA: SEM-009/010)
        },
    },
}


class ConfigError(ValueError):
    """Raised when config.yaml is unreadable or holds an invalid value (SS-008 D4)."""


_ENV_PREFIX = "SCENESENSE_"
_INT_RE = re.compile(r"[+-]?[0-9]+")
_FLOAT_RE = re.compile(r"[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?")
_BOOL_TRUE = {"true", "1"}
_BOOL_FALSE = {"false", "0"}


def _env_file() -> Path:
    """Repo-root .env, resolved at call time (hermeticity seam — never a
    module constant, or monkeypatching _REPO_ROOT would miss it)."""
    return _REPO_ROOT / ".env"


def _env_leaves():
    """Env var name -> (dotted path, default) for every scalar leaf of
    DEFAULT_CONFIG, excluding decision.scene_mappings (open scene vocabulary —
    env names cannot be derived safely; mappings stay a YAML/UI concern),
    sink_labels (list of prompts, same treatment — D-010/#79) and
    scent_experience.safety.excluded_scenes (list, same treatment — #135)."""
    leaves = {}

    def walk(prefix, data):
        for key, value in data.items():
            path = prefix + key
            if path in (
                "decision.scene_mappings",
                "sink_labels",
                "scent_experience.safety.excluded_scenes",
            ):
                continue
            if isinstance(value, dict):
                walk(path + ".", value)
            else:
                leaves[_ENV_PREFIX + path.upper().replace(".", "_")] = (path, value)

    walk("", DEFAULT_CONFIG)
    return leaves


def _apply_env_overrides(config, env, logger):
    """Apply SCENESENSE_* overrides (issue #25). Coercion follows the
    default's type; anything uncoercible raises ConfigError naming the env var.
    An empty (or dotenv-None) value means unset, never ""."""
    leaves = _env_leaves()
    for name, raw in sorted(env.items()):
        if name not in leaves:
            logger.warning("Unknown environment variable '%s' ignored", name)
            continue
        if raw is None or raw == "":
            logger.debug("Env '%s' is empty — treated as unset", name)
            continue
        path, default = leaves[name]
        if isinstance(default, bool):
            lowered = raw.lower()
            if lowered in _BOOL_TRUE:
                value = True
            elif lowered in _BOOL_FALSE:
                value = False
            else:
                raise ConfigError(
                    f"{name}: must be true/false/1/0 for '{path}' (got {raw!r})"
                )
        elif isinstance(default, int) or (default is None and path == "monitor_index"):
            # shortcut: None-defaulted int coercion is hardcoded to
            # monitor_index (serial_port is None-defaulted but string-typed —
            # verbatim); add a per-key type map when a second None-defaulted
            # int-typed key appears.
            if not _INT_RE.fullmatch(raw):
                raise ConfigError(
                    f"{name}: must be an integer for '{path}' (got {raw!r})"
                )
            value = int(raw)
        elif isinstance(default, float):
            if not _FLOAT_RE.fullmatch(raw):
                raise ConfigError(
                    f"{name}: must be a number for '{path}' (got {raw!r})"
                )
            value = float(raw)
            if not math.isfinite(value):
                raise ConfigError(f"{name}: must be finite for '{path}' (got {raw!r})")
        else:
            value = raw
        parts = path.split(".")
        target = config
        for part in parts[:-1]:
            target = target[part]
        target[parts[-1]] = value
        logger.debug("Environment override %s -> %r", name, value)
    return config


def _deep_merge(base: dict, overlay: dict) -> dict:
    """Recursive merge; overlay wins per key. Dicts merge key-by-key; scalars and
    lists replace wholesale. Returns a new dict; never mutates base."""
    merged = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}

# Mirrors app/device/protocol.py FIRMWARE_MAX_DURATION_S (firmware config.h
# MAX_DURATION_S): a configured duration above the cap would be NACKed
# invalid_duration on the wire and fault-loop the SEM (QA-6). Layering:
# config/ imports nothing from app/ (SS-008), so the value is mirrored here.
_FIRMWARE_MAX_DURATION_S = 10


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _sem_bool(path: str, value) -> None:
    if not isinstance(value, bool):
        raise ConfigError(f"{path}: must be a bool (got {value!r})")


def _sem_seconds(
    path: str, value, *, allow_zero: bool = False, cap: int | None = None
) -> None:
    """scent_experience seconds validation (SEM-017): durations must be
    numbers > 0 (confirmation windows may be 0); `cap` rejects values above
    the firmware duration cap, which the wire would NACK invalid_duration
    and fault-loop the SEM for (QA-6)."""
    if not _is_number(value) or value < 0 or (value == 0 and not allow_zero):
        bound = ">= 0" if allow_zero else "> 0"
        raise ConfigError(f"{path}: must be a number {bound} (got {value!r})")
    if cap is not None and value > cap:
        raise ConfigError(
            f"{path}: must be <= {cap} (the firmware duration cap; got {value!r})"
        )


def _validate(config: dict) -> None:
    """Fail fast on the first invalid value (SS-008 D4); fixed key order, message
    names the dotted path and the reason."""
    fps = config["capture_fps"]
    if not _is_int(fps) or not 1 <= fps <= 60:
        raise ConfigError(f"capture_fps: must be an integer 1-60 (got {fps!r})")

    side = config["capture_max_side"]
    if not _is_int(side) or not 256 <= side <= 3840:
        raise ConfigError(
            f"capture_max_side: must be an integer 256-3840 (got {side!r})"
        )

    backend = config["capture_backend"]
    if backend not in ("mss", "dxcam"):
        raise ConfigError(
            f"capture_backend: must be one of {sorted(('mss', 'dxcam'))} (got {backend!r})"
        )
    if backend == "dxcam" and platform.system() != "Windows":
        raise ConfigError(
            f"capture_backend: dxcam requires Windows (got 'dxcam' on {platform.system()})"
        )

    index = config["monitor_index"]
    if index is not None and (not _is_int(index) or index < 0):
        raise ConfigError(
            f"monitor_index: must be null or an integer >= 0 (got {index!r})"
        )

    port = config["serial_port"]
    if port is not None and (not isinstance(port, str) or not port.strip()):
        raise ConfigError(
            f"serial_port: must be a non-empty string or null (got {port!r})"
        )

    simulation = config["simulation"]
    if not isinstance(simulation, bool):
        raise ConfigError(f"simulation: must be a bool (got {simulation!r})")

    protocol = config["protocol"]
    if not isinstance(protocol, dict):
        raise ConfigError(
            f"protocol: must be a mapping (got {type(protocol).__name__})"
        )
    timeout_ms = protocol["timeout_ms"]
    if not _is_number(timeout_ms) or not timeout_ms > 0:
        raise ConfigError(
            f"protocol.timeout_ms: must be a number > 0 (got {timeout_ms!r})"
        )
    retries = protocol["retries"]
    if not _is_int(retries) or retries < 0:
        raise ConfigError(
            f"protocol.retries: must be an integer >= 0 (got {retries!r})"
        )
    heartbeat = protocol["heartbeat_seconds"]
    if not _is_number(heartbeat) or not heartbeat > 0:
        raise ConfigError(
            f"protocol.heartbeat_seconds: must be a number > 0 (got {heartbeat!r})"
        )

    model = config["ai_model"]
    if not isinstance(model, str) or not model:
        raise ConfigError(f"ai_model: must be a non-empty string (got {model!r})")

    sinks = config["sink_labels"]
    if not isinstance(sinks, list):
        raise ConfigError(f"sink_labels: must be a list of strings (got {sinks!r})")
    seen_sinks = set()
    for i, entry in enumerate(sinks):
        # Refines the decision.scene_mappings scent pattern deliberately
        # (QA79-09): CLIP normalizes whitespace, so "   " is a degenerate
        # no-op prompt — a config mistake, not a wording.
        if not isinstance(entry, str) or entry.strip() == "":
            raise ConfigError(
                f"sink_labels[{i}]: must be a non-empty string (got {entry!r})"
            )
        if entry in seen_sinks:
            raise ConfigError(f"sink_labels: duplicate entry {entry!r}")
        seen_sinks.add(entry)

    logging_config = config["logging_config"]
    if not isinstance(logging_config, dict):
        raise ConfigError(
            f"logging_config: must be a mapping (got {type(logging_config).__name__})"
        )
    level = logging_config["level"]
    if not isinstance(level, str) or level not in _LOG_LEVELS:
        raise ConfigError(
            f"logging_config.level: must be one of {sorted(_LOG_LEVELS)} (got {level!r})"
        )
    file_output = logging_config["file_output"]
    if not isinstance(file_output, str) or not file_output.strip():
        raise ConfigError(
            f"logging_config.file_output: must be a non-empty string (got {file_output!r})"
        )
    stabilizer = config["stabilizer"]
    if not isinstance(stabilizer, dict):
        raise ConfigError(
            f"stabilizer: must be a mapping (got {type(stabilizer).__name__})"
        )
    buffer_size = stabilizer["buffer_size"]
    if not _is_int(buffer_size) or buffer_size < 2:
        raise ConfigError(
            f"stabilizer.buffer_size: must be an integer >= 2 (got {buffer_size!r})"
        )
    enter = stabilizer["scene_enter_threshold"]
    if not _is_number(enter) or not 0 <= enter <= 1:
        raise ConfigError(
            f"stabilizer.scene_enter_threshold: must be a number 0..1 (got {enter!r})"
        )
    exit_ = stabilizer["scene_exit_threshold"]
    # exclusive of 0: exit compares with strict `<`, so 0.0 makes exit
    # impossible — a label that vanishes from the feed (scored 0.0) never
    # leaves the active set.
    if not _is_number(exit_) or not 0 < exit_ <= 1:
        raise ConfigError(
            f"stabilizer.scene_exit_threshold: must be a number > 0 and <= 1 "
            f"(got {exit_!r})"
        )
    if enter <= exit_:
        raise ConfigError(
            f"stabilizer.scene_enter_threshold: must be greater than "
            f"scene_exit_threshold (got {enter!r} <= {exit_!r})"
        )
    margin = stabilizer["dominance_margin"]
    if not _is_number(margin) or not 0 <= margin <= 1:
        raise ConfigError(
            f"stabilizer.dominance_margin: must be a number 0..1 (got {margin!r})"
        )

    decision = config["decision"]
    if not isinstance(decision, dict):
        raise ConfigError(
            f"decision: must be a mapping (got {type(decision).__name__})"
        )
    cooldown = decision["cooldown_seconds"]
    if not _is_number(cooldown) or cooldown < 0:
        raise ConfigError(
            f"decision.cooldown_seconds: must be a number >= 0 (got {cooldown!r})"
        )
    if not isinstance(decision["ignore_duplicates"], bool):
        raise ConfigError(
            f"decision.ignore_duplicates: must be a bool "
            f"(got {decision['ignore_duplicates']!r})"
        )
    default_intensity = decision["default_intensity"]
    if not _is_number(default_intensity) or not 0 <= default_intensity <= 1:
        raise ConfigError(
            f"decision.default_intensity: must be a number 0..1 (got {default_intensity!r})"
        )
    default_duration = decision["default_duration"]
    if not _is_number(default_duration) or not default_duration > 0:
        raise ConfigError(
            f"decision.default_duration: must be a number > 0 (got {default_duration!r})"
        )
    intensity_floor = decision["intensity_floor"]
    if not _is_number(intensity_floor) or not 0 <= intensity_floor <= 1:
        raise ConfigError(
            f"decision.intensity_floor: must be a number 0..1 (got {intensity_floor!r})"
        )
    intensity_saturation = decision["intensity_saturation"]
    if not _is_number(intensity_saturation) or not 0 <= intensity_saturation <= 1:
        raise ConfigError(
            f"decision.intensity_saturation: must be a number 0..1 "
            f"(got {intensity_saturation!r})"
        )
    if intensity_saturation <= enter:
        raise ConfigError(
            f"decision.intensity_saturation: must be greater than "
            f"stabilizer.scene_enter_threshold "
            f"(got {intensity_saturation!r} <= {enter!r})"
        )
    mappings = decision["scene_mappings"]
    if not isinstance(mappings, dict):
        raise ConfigError(
            f"decision.scene_mappings: must be a mapping (got {type(mappings).__name__})"
        )
    for scene, entry in mappings.items():
        path = f"decision.scene_mappings.{scene}"
        if not isinstance(entry, dict):
            raise ConfigError(f"{path}: must be a mapping (got {type(entry).__name__})")
        scent = entry.get("scent")
        if not isinstance(scent, str) or not scent:
            raise ConfigError(
                f"{path}.scent: must be a non-empty string (got {scent!r})"
            )
        intensity = entry.get("intensity")
        if intensity is not None and (
            not _is_number(intensity) or not 0 <= intensity <= 1
        ):
            raise ConfigError(
                f"{path}.intensity: must be a number 0..1 or null (got {intensity!r})"
            )
        duration = entry.get("duration")
        if duration is not None and (not _is_number(duration) or not duration > 0):
            raise ConfigError(
                f"{path}.duration: must be a number > 0 or null (got {duration!r})"
            )
        priority = entry.get("priority")
        if priority is not None and not _is_int(priority):
            raise ConfigError(
                f"{path}.priority: must be an integer or null (got {priority!r})"
            )

    # scent_experience (issue #135, SEM-017): every key checked with a
    # dotted-path ConfigError; all values are development-only defaults.
    sem = config["scent_experience"]
    if not isinstance(sem, dict):
        raise ConfigError(
            f"scent_experience: must be a mapping (got {type(sem).__name__})"
        )
    _sem_bool("scent_experience.enabled", sem["enabled"])

    scene = sem["scene"]
    if not isinstance(scene, dict):
        raise ConfigError(
            f"scent_experience.scene: must be a mapping (got {type(scene).__name__})"
        )
    _sem_seconds(
        "scent_experience.scene.entry_confirmation_seconds",
        scene["entry_confirmation_seconds"],
        allow_zero=True,
    )
    _sem_seconds(
        "scent_experience.scene.exit_confirmation_seconds",
        scene["exit_confirmation_seconds"],
        allow_zero=True,
    )
    minimum_confidence = scene["minimum_confidence"]
    if not _is_number(minimum_confidence) or not 0 <= minimum_confidence <= 1:
        raise ConfigError(
            "scent_experience.scene.minimum_confidence: must be a number "
            f"0..1 (got {minimum_confidence!r})"
        )

    entry = sem["entry"]
    if not isinstance(entry, dict):
        raise ConfigError(
            f"scent_experience.entry: must be a mapping (got {type(entry).__name__})"
        )
    _sem_bool("scent_experience.entry.enabled", entry["enabled"])

    refresh = sem["adaptive_refresh"]
    if not isinstance(refresh, dict):
        raise ConfigError(
            "scent_experience.adaptive_refresh: must be a mapping "
            f"(got {type(refresh).__name__})"
        )
    _sem_bool("scent_experience.adaptive_refresh.enabled", refresh["enabled"])
    _sem_seconds(
        "scent_experience.adaptive_refresh.interval_seconds",
        refresh["interval_seconds"],
    )
    _sem_seconds(
        "scent_experience.adaptive_refresh.duration_seconds",
        refresh["duration_seconds"],
        cap=_FIRMWARE_MAX_DURATION_S,
    )
    max_refreshes = refresh["max_consecutive_refreshes"]
    if not _is_int(max_refreshes) or max_refreshes < 0:
        raise ConfigError(
            "scent_experience.adaptive_refresh.max_consecutive_refreshes: "
            f"must be an integer >= 0 (got {max_refreshes!r})"
        )
    _sem_bool(
        "scent_experience.adaptive_refresh.require_scene_stability",
        refresh["require_scene_stability"],
    )

    transition = sem["transition"]
    if not isinstance(transition, dict):
        raise ConfigError(
            "scent_experience.transition: must be a mapping "
            f"(got {type(transition).__name__})"
        )
    strategy = transition["strategy"]
    if strategy != "purge":
        raise ConfigError(
            'scent_experience.transition.strategy: must be "purge" '
            f"(the only Phase A value; got {strategy!r})"
        )
    _sem_seconds(
        "scent_experience.transition.purge_duration_seconds",
        transition["purge_duration_seconds"],
    )
    _sem_seconds(
        "scent_experience.transition.minimum_transition_interval_seconds",
        transition["minimum_transition_interval_seconds"],
    )
    _sem_bool(
        "scent_experience.transition.cancel_pending_transition_on_target_change",
        transition["cancel_pending_transition_on_target_change"],
    )

    safety = sem["safety"]
    if not isinstance(safety, dict):
        raise ConfigError(
            f"scent_experience.safety: must be a mapping (got {type(safety).__name__})"
        )
    for key in (
        "disable_on_unknown_scene",
        "disable_on_pause",
        "disable_on_loading",
        "disable_on_device_error",
        "enforce_global_exposure_limits",
    ):
        _sem_bool(f"scent_experience.safety.{key}", safety[key])
    _sem_seconds(
        "scent_experience.safety.session_exposure_budget_seconds",
        safety["session_exposure_budget_seconds"],
    )
    _sem_seconds(
        "scent_experience.safety.action_timeout_seconds",
        safety["action_timeout_seconds"],
    )
    excluded = safety["excluded_scenes"]
    if not isinstance(excluded, list):
        raise ConfigError(
            "scent_experience.safety.excluded_scenes: must be a list of "
            f"strings (got {excluded!r})"
        )
    for i, scene_name in enumerate(excluded):
        if not isinstance(scene_name, str) or not scene_name.strip():
            raise ConfigError(
                "scent_experience.safety.excluded_scenes["
                f"{i}]: must be a non-empty string (got {scene_name!r})"
            )


class ConfigLoader:
    def __init__(self, config_path=None, logger=None):
        self.config_path = (
            Path(config_path)
            if config_path is not None
            else _REPO_ROOT / _CONFIG_FILENAME
        )
        self.local_path = self.config_path.parent / _LOCAL_FILENAME
        self.logger = (
            logger if logger is not None else logging.getLogger("config.loader")
        )

    def load(self) -> dict:
        config = copy.deepcopy(DEFAULT_CONFIG)
        for path in (self.config_path, self.local_path):
            if path.exists():
                data = self._read_yaml(path)
                data = self._strip_unknown_keys(data)
                config = _deep_merge(config, data)
        # Validate the YAML merge before the env overlay: a malformed section
        # shape (e.g. "protocol: 5") must raise its ConfigError, not a bare
        # TypeError from the env walk. Env values are validated after.
        _validate(config)
        _apply_env_overrides(config, self._collect_env(), self.logger)
        _validate(config)
        return config

    def _collect_env(self) -> dict:
        """SCENESENSE_* from the process environment plus the repo-root .env
        (dotenv_values into a local dict — os.environ is never mutated); the
        real environment wins over .env."""
        env = {k: v for k, v in os.environ.items() if k.startswith(_ENV_PREFIX)}
        path = _env_file()
        if path.exists():
            try:
                values = dotenv_values(path, interpolate=False, encoding="utf-8-sig")
            except (OSError, UnicodeDecodeError) as e:
                raise ConfigError(f"{path}: unreadable ({e})") from e
            for key, value in (values or {}).items():
                if key.startswith(_ENV_PREFIX) and key not in env:
                    env[key] = value
        return env

    def save_overlay(self, updates: dict) -> None:
        """Write the machine-local overlay (settings UI is the sole writer):
        validate DEFAULT ← config.yaml ← updates ← env — the current local
        file is replaced wholesale, so its contents must not be able to
        block a save — then atomically whole-file replace it with `updates`
        (never append — stale keys must not linger)."""
        base = copy.deepcopy(DEFAULT_CONFIG)
        if self.config_path.exists():
            data = self._strip_unknown_keys(self._read_yaml(self.config_path))
            base = _deep_merge(base, data)
        merged = _deep_merge(base, updates)
        _validate(merged)
        _apply_env_overrides(merged, self._collect_env(), self.logger)
        _validate(merged)
        tmp = self.local_path.with_name(f"{self.local_path.name}.tmp")
        tmp.write_text(yaml.safe_dump(updates), encoding="utf-8")
        try:
            os.replace(tmp, self.local_path)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise

    def _read_yaml(self, path: Path) -> dict:
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as e:
            raise ConfigError(f"{path}: unreadable ({e})") from e
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as e:
            raise ConfigError(f"{path}: invalid YAML ({e})") from e
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise ConfigError(
                f"{path}: expected a mapping at the top level, got {type(data).__name__}"
            )
        return data

    def _strip_unknown_keys(self, overlay: dict) -> dict:
        """Warn about and remove unknown keys (FR2: warned and ignored).

        Top level plus known config sections only. Scene names inside
        scene_mappings are an open vocabulary (AI labels) and mapping entry
        keys are Task 2's scope — never warned, never stripped here. A
        section value that is not a dict is left untouched: validation owns
        that ConfigError and this method must not crash on it.
        """
        cleaned = {}
        for key, value in overlay.items():
            if key not in DEFAULT_CONFIG:
                self.logger.warning("Unknown config key '%s' ignored", key)
                continue
            if isinstance(value, dict) and isinstance(DEFAULT_CONFIG[key], dict):
                cleaned[key] = self._strip_section_keys(key, value)
            else:
                cleaned[key] = value
        return cleaned

    def _strip_section_keys(self, section: str, values: dict) -> dict:
        known = DEFAULT_CONFIG[section]
        cleaned = {}
        for key, value in values.items():
            if key not in known:
                self.logger.warning("Unknown config key '%s.%s' ignored", section, key)
                continue
            cleaned[key] = value
        return cleaned
