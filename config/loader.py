class ConfigLoader:

    def load(self):

        return {
            "capture_fps": 5,
            "serial_port": "/dev/tty.usbserial",
            "ai_model": "clip",
            # Logging configuration
            "logging_config": {
                "level": "INFO",                    # DEBUG | INFO | WARNING | ERROR
                "console_format": True,             # Enable colorized console output
                "file_output": "logs/scenesense/",  # CWD-relative; absolute breaks non-Windows (CI: /logs denied)
                "file_name": "app.log",             # Base log filename
                "max_file_size_mb": 10,             # Rotate at this size (MB)
                "keep_last_files": 5,               # Keep N rotated files
                "performance_profiling": True       # Enable timing hooks for critical operations
            },

            "stabilizer": {                         # AI prediction smoothing config
                "buffer_size": 5,                   # Rolling buffer window (N predictions)
                "minimum_votes": 3,                 # Min votes to consider scene stable
                "confidence_threshold": 0.80,      # Avg confidence required for event
                "enable_vote_weighting": False,     # Weight votes by confidence (future)
            },

            "decision": {                         # Scent trigger rules (SS-007; DECISION_ENGINE.md + SCENT_MAPING.md)
                "cooldown_seconds": 15,           # Per-scent re-trigger cooldown
                "ignore_duplicates": True,        # Skip re-triggers for same scene
                "default_intensity": 0.40,        # Fallback if a mapping entry omits intensity
                "default_duration": 2.5,          # Fallback if a mapping entry omits duration
                "scene_mappings": {               # SCENT_MAPING.md table (YAML deviation: dict here, spec D5)
                    "Forest": {"scent": "Pine", "intensity": 0.35, "duration": 2.0},
                    "Rain": {"scent": "Petrichor", "intensity": 0.45, "duration": 3.0},
                    "Ocean": {"scent": "SeaBreeze", "intensity": 0.30, "duration": 2.0},
                    "Snow": {"scent": "ColdMint", "intensity": 0.25, "duration": 2.0},
                    "Fire": {"scent": "Smoke", "intensity": 0.50, "duration": 2.0},
                },
            },
        }