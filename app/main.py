import sys

from app.bootstrap import Bootstrap
from config.loader import ConfigError


def main():
    # Parse log level from command line if provided; None lets
    # initialize_logger fall back to logging_config.level (CLI > config > default).
    log_level = None
    for arg in sys.argv[1:]:
        if arg in ("-l", "--level"):
            idx = sys.argv.index(arg) + 1
            if idx < len(sys.argv):
                log_level = sys.argv[idx]

    app = Bootstrap(log_level=log_level)
    try:
        app.start()
    except (ConfigError, ValueError) as e:
        # SS-008 NFR: one actionable message naming key + reason, not a traceback.
        # SS-009: ValueError added — AIEngine rejects an unsupported ai_model at
        # construction with the same one-clear-message treatment.
        print(f"Configuration error: {e}", file=sys.stderr)
        sys.exit(1)
    if "--dashboard" in sys.argv[1:]:
        # Lazy import: plain runs never load PySide6.
        from app.ui.ops_dashboard import run_dashboard

        run_dashboard(app)
        return
    try:
        app.run_forever()
    except KeyboardInterrupt:
        app.stop()


if __name__ == "__main__":
    main()
