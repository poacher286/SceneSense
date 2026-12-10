"""Unit tests for Logger public API (SS-005 T3/FR3)."""

import json
import logging

from app.logger.logger import ConsoleFormatter, JsonFormatter, Logger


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
        logger.error("failed", exc_info=True)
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
        logger.error("failed", exc_info=True)
    record = capture.records[-1]
    payload = json.loads(JsonFormatter("test.jsonexc").format(record))
    assert "ValueError: boom" in payload["stack_trace"]