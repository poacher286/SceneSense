"""Core logging implementation for SceneSense using Python's built-in logging module."""

import json
import logging
import logging.handlers  # Import before using handlers.RotatingFileHandler
import os
import sys
import time
import traceback
from datetime import UTC, datetime
from typing import ClassVar

import colorama

_RESERVED_RECORD_KEYS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "message",
        "module",
        "msecs",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
    }
)


class Logger:
    """SceneSense logger with console and file output support."""

    # Color codes for console output
    COLORS: ClassVar[dict[str, str]] = {
        "DEBUG": colorama.Fore.CYAN + colorama.Style.DIM,
        "INFO": colorama.Fore.GREEN,
        "WARNING": colorama.Fore.YELLOW,
        "ERROR": colorama.Fore.RED,
        "CRITICAL": colorama.Fore.MAGENTA + colorama.Style.BRIGHT,
    }
    RESET = colorama.Style.RESET_ALL

    def __init__(self, name: str = "scenesense", level: int = logging.INFO):
        """
        Initialize the logger.

        Args:
            name: Logger name (module path)
            level: Logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL)
        """
        # Store level and name BEFORE calling _setup_handlers
        self.name = name
        self.level = level

        self.logger = logging.getLogger(name)
        self.logger.setLevel(level)

        # Prevent duplicate handlers on re-initialization
        if not self.logger.handlers:
            self._setup_handlers()

    def _setup_handlers(self):
        """Console handler only — file logging is the single shared root
        handler installed by setup_file_logging (consolidation: the old
        per-logger file handlers all appended to one app.log and raced on
        rotation)."""
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(self.level)
        console_formatter = ConsoleFormatter()
        console_handler.setFormatter(console_formatter)
        self.logger.addHandler(console_handler)

    # Parameter named msg (stdlib convention), not message: callers may pass
    # message= as a flat extra, which _log drops as a reserved key (D1).
    def debug(self, msg: str, *args, **extra):
        """Log DEBUG level message."""
        self._log(logging.DEBUG, msg, *args, **extra)

    def info(self, msg: str, *args, **extra):
        """Log INFO level message."""
        self._log(logging.INFO, msg, *args, **extra)

    def warning(self, msg: str, *args, **extra):
        """Log WARNING level message."""
        self._log(logging.WARNING, msg, *args, **extra)

    def error(self, msg: str, *args, **extra):
        """Log ERROR level message."""
        self._log(logging.ERROR, msg, *args, **extra)

    def critical(self, message: str, **extra):
        """Log CRITICAL level message."""
        self._log(logging.CRITICAL, message, **extra)

    def _log(self, level_num: int, msg: str, *args, **extra):
        """Internal log method with timing and formatting."""
        exc_info = extra.pop("exc_info", False)
        stack_info = extra.pop("stack_info", False)
        # D1: keys colliding with LogRecord attributes are rejected (dropped) rather
        # than renamed; stdlib would raise KeyError on message/asctime overwrites.
        # Params are named msg/level_num (not message) so flat extras like
        # message= land in **extra and get dropped below instead of colliding.
        record_extra = {
            k: v for k, v in extra.items() if k not in _RESERVED_RECORD_KEYS
        }
        self.logger.log(
            level_num,
            msg,
            *args,
            exc_info=exc_info,
            stack_info=stack_info,
            extra=record_extra or None,
        )

    def exception(self, message: str, **extra):
        """Log exception with full stack trace."""
        self.logger.exception(message, **extra)

    def timeit(self, operation_name: str, level: int = logging.INFO):
        """Context manager for timing operations.

        level: where the success line goes — per-frame operations (e.g. AI
        inference) pass DEBUG so INFO stays an aggregate-only surface.
        """
        start = time.perf_counter()
        ok_func = self.debug if level <= logging.DEBUG else self.info

        class TimingHandler:
            def __init__(self, name, ok_func, error_func):
                self.name = name
                self.ok_func = ok_func
                self.error_func = error_func

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc_val, exc_tb):
                duration_ms = (time.perf_counter() - start) * 1000
                if exc_type is None:
                    self.ok_func(
                        f"Operation completed: {self.name} in {duration_ms:.2f} ms",
                        method=operation_name,
                    )
                else:
                    self.error_func(
                        f"Operation failed: {self.name} after {duration_ms:.2f} ms",
                        method=operation_name,
                        # exc_info reaches JsonFormatter's stack_trace; the
                        # old exc_type extra was read by no formatter (T3).
                        exc_info=(exc_type, exc_val, exc_tb),
                    )
                return False

        return TimingHandler(self.name, ok_func, self.error)


class ConsoleFormatter(logging.Formatter):
    """Console formatter with color support."""

    COLORS: ClassVar[dict[str, str]] = {
        "DEBUG": colorama.Fore.CYAN + colorama.Style.DIM,
        "INFO": colorama.Fore.GREEN,
        "WARNING": colorama.Fore.YELLOW,
        "ERROR": colorama.Fore.RED,
        "CRITICAL": colorama.Fore.MAGENTA + colorama.Style.BRIGHT,
    }
    RESET = colorama.Style.RESET_ALL

    def format(self, record: logging.LogRecord) -> str:
        level_color = self.COLORS.get(record.levelname, "")
        reset = self.RESET

        timestamp = getattr(
            record, "timestamp", datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        )
        module = getattr(
            record,
            "module",
            record.name.split(".")[-1] if record.name else "scenesense",
        )

        formatted_message = f"{level_color}{timestamp}{reset} [{level_color}{record.levelname:.<8}{reset}] [{module:<30}{reset}] {record.getMessage()}"

        # Add method if present
        if hasattr(record, "method"):
            formatted_message += f" - {record.method}"

        # Add duration if present
        if hasattr(record, "duration_ms"):
            formatted_message += f" (Duration: {record.duration_ms:.2f}ms)"

        return formatted_message


class JsonFormatter(logging.Formatter):
    """JSON formatter for file output."""

    def __init__(self, default_module: str = "scenesense"):
        self.default_module = default_module

    def format(self, record: logging.LogRecord) -> str:
        log_data = {
            "time": getattr(record, "timestamp", datetime.now(UTC).isoformat()),
            "level": record.levelname,
            "module": getattr(record, "module", record.name),
            "message": record.getMessage(),
        }

        if hasattr(record, "method"):
            log_data["method"] = record.method

        if hasattr(record, "duration_ms"):
            log_data["duration_ms"] = record.duration_ms

        # Safely access exc_info with default value
        exc_info_val = getattr(record, "exc_info", None)
        if exc_info_val:
            exc_type = exc_info_val[1].__class__.__name__ if exc_info_val[1] else ""
            log_data["exception_type"] = exc_type
            log_data["stack_trace"] = "".join(traceback.format_exception(*exc_info_val))

        return json.dumps(log_data, default=str)


class _RotatingFileHandler(logging.handlers.RotatingFileHandler):
    """Internal rotating file handler (avoid name conflict)."""

    def __init__(
        self, filename: str, maxBytes=10 * 1024 * 1024, backupCount=5, **kwargs
    ):
        super().__init__(
            filename, mode="a", maxBytes=maxBytes, backupCount=backupCount, **kwargs
        )


# The single shared rotating file handler, owned by setup_file_logging
_file_handler: _RotatingFileHandler | None = None


def setup_file_logging(file_output: str) -> _RotatingFileHandler | None:
    """Attach the one shared rotating file handler to the ROOT logger.

    Every logger's records reach it by propagation, so exactly one
    RotatingFileHandler ever writes <file_output>/app.log — consolidation of
    the old per-logger file handlers, which all appended to the same file
    and raced on rotation. Called by Bootstrap.initialize_logger with
    logging_config.file_output. Re-pointing replaces the previous handler
    (never silently keeps the old directory). Returns the handler, or None
    when the directory could not be set up — console logging continues.
    """
    global _file_handler
    root = logging.getLogger()
    if _file_handler is not None:
        root.removeHandler(_file_handler)
        _file_handler.close()
        _file_handler = None
    log_file = os.path.join(file_output, "app.log")
    try:
        os.makedirs(os.path.dirname(log_file), exist_ok=True)
        handler = _RotatingFileHandler(
            log_file, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
        handler.setFormatter(JsonFormatter("scenesense"))
        # No handler level: each logger's own level already gated the record;
        # a level here would silently drop records the source logger passed.
        root.addHandler(handler)
        _file_handler = handler
        return handler
    except OSError as e:
        # Same fallback as the old per-logger setup: boot continues console-only
        logging.getLogger("scenesense").error(
            f"Cannot create log directory {log_file}: {e}"
        )
    except Exception as e:  # noqa: BLE001 — best-effort setup: console-only fallback; boot must not die
        logging.getLogger("scenesense").error(
            f"Unexpected error in setup_file_logging: {e}"
        )
    return None
