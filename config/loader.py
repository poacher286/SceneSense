"""Config loading: code defaults <- optional repo-root config.yaml overlay (SS-008)."""

import copy
import logging
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parent.parent
_CONFIG_FILENAME = "config.yaml"

DEFAULT_CONFIG = {
    "capture_fps": 10,
    "serial_port": "/dev/tty.usbserial",
    "ai_model": "clip",
    # Logging configuration
    "logging_config": {
        "level": "INFO",                    # DEBUG | INFO | WARNING | ERROR | CRITICAL
        "console_format": True,             # Enable colorized console output
        "file_output": "logs/scenesense/",  # CWD-relative; absolute breaks non-Windows (CI: /logs denied)
        "file_name": "app.log",             # Base log filename
        "max_file_size_mb": 10,             # Rotate at this size (MB)
        "keep_last_files": 5,               # Keep N rotated files
        "performance_profiling": True       # Enable timing hooks for critical operations
    },

    "stabilizer": {                         # AI prediction smoothing config
        "buffer_size": 5,                   # Rolling buffer window (N predictions)
        "minimum_votes": 3,                 # Min votes to consider scene stable (enforced, SS-008 D6)
        "confidence_threshold": 0.80,      # Avg confidence required for event
        "enable_vote_weighting": False,     # Weight votes by confidence (future)
    },

    "decision": {                         # Scent trigger rules (SS-007; DECISION_ENGINE.md + SCENT_MAPING.md)
        "cooldown_seconds": 15,           # Per-scent re-trigger cooldown
        "ignore_duplicates": True,        # Skip re-triggers for same scene
        "default_intensity": 0.40,        # Fallback if a mapping entry omits intensity
        "default_duration": 2.5,          # Fallback if a mapping entry omits duration
        "scene_mappings": {               # SCENT_MAPING.md table
            "Forest": {"scent": "Pine", "intensity": 0.35, "duration": 2.0},
            "Rain": {"scent": "Petrichor", "intensity": 0.45, "duration": 3.0},
            "Ocean": {"scent": "SeaBreeze", "intensity": 0.30, "duration": 2.0},
            "Snow": {"scent": "ColdMint", "intensity": 0.25, "duration": 2.0},
            "Fire": {"scent": "Smoke", "intensity": 0.50, "duration": 2.0},
        },
    },
}


class ConfigError(ValueError):
    """Raised when config.yaml is unreadable or holds an invalid value (SS-008 D4)."""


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


class ConfigLoader:
    def __init__(self, config_path=None, logger=None):
        self.config_path = (
            Path(config_path) if config_path is not None
            else _REPO_ROOT / _CONFIG_FILENAME
        )
        self.logger = logger if logger is not None else logging.getLogger("config.loader")

    def load(self) -> dict:
        config = copy.deepcopy(DEFAULT_CONFIG)
        if self.config_path.exists():
            data = self._read_yaml(self.config_path)
            data = self._strip_unknown_keys(data)
            config = _deep_merge(config, data)
        # Task 2 adds the _validate(config) call here, before the return.
        return config

    def _read_yaml(self, path: Path) -> dict:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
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