"""Unit tests for Logger public API (SS-005 T3/FR3)."""

import json
import logging
import os

from app.logger.logger import (
    ConsoleFormatter,
    JsonFormatter,
    Logger,
    _RotatingFileHandler,
)


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)


def _logger_with_capture(name):
    logger = Logger(name)
    capture = _Capture()
    logger.logger.addHandler(capture)
    return logger, capture


def test_printf_args_are_formatted():
    logger, capture = _logger_with_capture("test.logger.printf")
    logger.info("level %s", "INFO")
    assert capture.records[-1].getMessage() == "level INFO"


def test_flat_kwargs_become_record_attributes():
    logger, capture = _logger_with_capture("test.logger.kwargs")
    logger.info("frame done", duration_ms=1.5, method="capture_once")
    record = capture.records[-1]
    assert record.duration_ms == 1.5
    assert record.method == "capture_once"


def test_exc_info_is_forwarded():
    logger, capture = _logger_with_capture("test.logger.excinfo")
    try:
        raise ValueError("boom")
    except ValueError:
        logger.error("failed", exc_info=True)  # noqa: G201 — pins the .error exc_info passthrough (_log path); .exception delegates to stdlib and would not pin it
    assert capture.records[-1].exc_info is not None


def test_reserved_key_collisions_are_dropped():
    # D1: extras colliding with LogRecord attributes are rejected (dropped),
    # not passed to stdlib (which raises KeyError on message/asctime overwrites).
    logger, capture = _logger_with_capture("test.logger.reserved")
    logger.info("fmt %s", "v", module="shadow", asctime="shadow", message="shadow")
    assert capture.records[-1].getMessage() == "fmt v"


def test_legacy_extra_dict_lands_on_record():
    # Locked D1 interpretation: a caller-supplied extra= dict becomes record.extra
    # (event_bus.py:133-140 relies on this shape and stays unchanged).
    logger, capture = _logger_with_capture("test.logger.legacy")
    logger.info("msg", extra={"k": "v"})
    assert capture.records[-1].extra == {"k": "v"}


def test_formatters_render_method_and_duration():
    logger, capture = _logger_with_capture("test.logger.render")
    logger.info("frame done", duration_ms=12.5, method="capture_once")
    record = capture.records[-1]
    assert "capture_once" in ConsoleFormatter().format(record)
    payload = json.loads(JsonFormatter("test.render").format(record))
    assert payload["method"] == "capture_once"
    assert payload["duration_ms"] == 12.5


def test_json_formatter_renders_exc_info():
    # FR3(d): JsonFormatter did "".join(traceback_object) -> TypeError on every
    # exc_info record (e.g. bootstrap.py:206 degraded-stabilizer error).
    logger, capture = _logger_with_capture("test.logger.jsonexc")
    try:
        raise ValueError("boom")
    except ValueError:
        logger.error("failed", exc_info=True)  # noqa: G201 — pins the .error exc_info passthrough (_log path); .exception delegates to stdlib and would not pin it
    record = capture.records[-1]
    payload = json.loads(JsonFormatter("test.jsonexc").format(record))
    assert "ValueError: boom" in payload["stack_trace"]


class TestFileHandlerSetup:
    def test_file_handler_installed_with_correct_params(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        logger = Logger("test.handler.params")
        file_handlers = [
            h for h in logger.logger.handlers if isinstance(h, _RotatingFileHandler)
        ]
        assert len(file_handlers) == 1
        handler = file_handlers[0]
        assert handler.baseFilename.endswith(
            os.path.join("logs", "scenesense", "app.log")
        )
        assert handler.encoding == "utf-8"
        assert handler.mode == "a"
        assert handler.maxBytes == 10 * 1024 * 1024
        assert handler.backupCount == 5

    def test_int_level_accepted(self, tmp_path, monkeypatch):
        # B2: line 62 did getattr(logging, self.level.upper()) on an int level.
        monkeypatch.chdir(tmp_path)
        logger = Logger("test.handler.intlevel", level=logging.DEBUG)
        file_handlers = [
            h for h in logger.logger.handlers if isinstance(h, _RotatingFileHandler)
        ]
        assert file_handlers[0].level == logging.DEBUG

    def test_message_reaches_file(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        logger = Logger("test.handler.reaches")
        logger.info("probe-message-42")
        for h in logger.logger.handlers:
            h.flush()
        log_file = tmp_path / "logs" / "scenesense" / "app.log"
        assert "probe-message-42" in log_file.read_text(encoding="utf-8")

    def test_handler_failure_does_not_raise(self, tmp_path, monkeypatch):
        # B3: the OSError fallback referenced undefined log_dir -> NameError.
        monkeypatch.chdir(tmp_path)

        def broken(*args, **kwargs):
            raise OSError("disk unavailable")

        monkeypatch.setattr("app.logger.logger._RotatingFileHandler", broken)
        logger = Logger("test.handler.broken")  # must not raise
        assert len(logger.logger.handlers) == 1  # console only

    def test_file_handler_failure_logs_error(self, tmp_path, monkeypatch, caplog):
        # NFR2: boot-path handler failure must surface at ERROR, not warning.
        monkeypatch.chdir(tmp_path)

        def broken(*args, **kwargs):
            raise OSError("disk unavailable")

        monkeypatch.setattr("app.logger.logger._RotatingFileHandler", broken)
        with caplog.at_level(logging.ERROR):
            Logger("test.handler.errorlevel")
        assert any(
            r.levelno >= logging.ERROR and "Cannot create log" in r.getMessage()
            for r in caplog.records
        )
