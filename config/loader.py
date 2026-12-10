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
            }
        }