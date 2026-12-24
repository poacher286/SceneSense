import sys

from app.bootstrap import Bootstrap
from config.loader import ConfigError

# Mirrors initialize_logger's level_map keys (bootstrap.py); a level added
# there but missing here would warn "unknown" and drop the CLI override.
_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})


def _parse_log_level(argv: list[str]) -> str | None:
    """-l/--level value, or None to let initialize_logger fall back to
    logging_config.level (CLI > config > default). enumerate, not index():
    index() finds the FIRST occurrence. A flag-shaped value ("-l
    --dashboard") is not a level — warn and defer. Unknown levels warn too:
    initialize_logger would silently default them to INFO."""
    level = None
    for i, arg in enumerate(argv):
        if arg not in ("-l", "--level"):
            continue
        value = argv[i + 1] if i + 1 < len(argv) else None
        if value is None or value.startswith("-"):
            print(f"warning: {arg} requires a level value", file=sys.stderr)
        elif value.upper() not in _LEVELS:
            print(f"warning: unknown log level {value!r}; ignoring", file=sys.stderr)
        else:
            level = value
    return level


def main():
    log_level = _parse_log_level(sys.argv[1:])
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
