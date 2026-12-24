"""Unit tests for Logger public API (SS-005 T3/FR3)."""

import json
import logging
import os

import pytest

from app.logger.logger import (
    ConsoleFormatter,
    JsonFormatter,
    Logger,
    _RotatingFileHandler,
    setup_file_logging,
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
        logger.error("failed", exc_info=True)  # noqa: G201 — pins the .error exc_info passthrough (_log path)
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


def test_critical_follows_d1_convention():
    # Scan batch 2 #11: critical/exception named the parameter "message", so a
    # flat message= extra raised TypeError (duplicate argument) instead of
    # being dropped as a reserved key like every other level.
    logger, capture = _logger_with_capture("test.logger.critd1")
    logger.critical("fmt %s", "v", message="shadow")
    record = capture.records[-1]
    assert record.levelno == logging.CRITICAL
    assert record.getMessage() == "fmt v"


def test_exception_routes_through_log_with_exc_info():
    # exception() bypassed _log: reserved-key extras went straight to stdlib
    # and the parameter collided with flat message= extras.
    logger, capture = _logger_with_capture("test.logger.excd1")
    try:
        raise ValueError("boom")
    except ValueError:
        logger.exception("failed", message="shadow")
    record = capture.records[-1]
    assert record.levelno == logging.ERROR
    assert record.getMessage() == "failed"
    assert record.exc_info is not None


def test_formatters_render_method_and_duration():
    logger, capture = _logger_with_capture("test.logger.render")
    logger.info("frame done", duration_ms=12.5, method="capture_once")
    record = capture.records[-1]
    assert "capture_once" in ConsoleFormatter().format(record)
    payload = json.loads(JsonFormatter().format(record))
    assert payload["method"] == "capture_once"
    assert payload["duration_ms"] == 12.5


def test_json_formatter_renders_exc_info():
    # FR3(d): JsonFormatter did "".join(traceback_object) -> TypeError on every
    # exc_info record (e.g. bootstrap.py:206 degraded-stabilizer error).
    logger, capture = _logger_with_capture("test.logger.jsonexc")
    try:
        raise ValueError("boom")
    except ValueError:
        logger.error("failed", exc_info=True)  # noqa: G201 — pins the .error exc_info passthrough (_log path)
    record = capture.records[-1]
    payload = json.loads(JsonFormatter().format(record))
    assert "ValueError: boom" in payload["stack_trace"]


@pytest.fixture
def clean_root_file_handler():
    """setup_file_logging keeps module + root-logger state; detach whatever
    the test installed so later tests never inherit a stale tmp-path handler."""
    yield
    import app.logger.logger as ll

    root = logging.getLogger()
    if ll._file_handler is not None:
        root.removeHandler(ll._file_handler)
        ll._file_handler.close()
        ll._file_handler = None


class TestFileHandlerSetup:
    def test_file_handler_installed_with_correct_params(
        self, tmp_path, clean_root_file_handler
    ):
        # Consolidation: the ONE file handler lives on the root logger; a
        # module logger keeps console-only handlers of its own.
        handler = setup_file_logging(str(tmp_path))
        assert handler is not None
        assert handler.baseFilename == os.path.abspath(
            os.path.join(str(tmp_path), "app.log")
        )
        assert handler.encoding == "utf-8"
        assert handler.mode == "a"
        assert handler.maxBytes == 10 * 1024 * 1024
        assert handler.backupCount == 5
        assert handler in logging.getLogger().handlers
        module_logger = Logger("test.handler.params")
        assert not [
            h
            for h in module_logger.logger.handlers
            if isinstance(h, _RotatingFileHandler)
        ]

    def test_records_reach_shared_file_by_propagation(
        self, tmp_path, clean_root_file_handler
    ):
        # T2-1 lineage: a custom file_output directory receives records from
        # EVERY logger — module-style and bootstrap-style alike — by
        # propagation into the one shared handler. No default-dir leakage.
        handler = setup_file_logging(str(tmp_path / "custom"))
        Logger("test.handler.reaches").info("probe-module")
        Logger("scenesense").info("probe-bootstrap")
        handler.flush()
        written = (tmp_path / "custom" / "app.log").read_text(encoding="utf-8")
        assert "probe-module" in written
        assert "probe-bootstrap" in written

    def test_int_level_accepted(self, tmp_path, clean_root_file_handler):
        # B2: line 62 did getattr(logging, self.level.upper()) on an int level.
        handler = setup_file_logging(str(tmp_path))
        logger = Logger("test.handler.intlevel", level=logging.DEBUG)  # must not raise
        logger.debug("dbg-probe")
        handler.flush()
        assert "dbg-probe" in (tmp_path / "app.log").read_text(encoding="utf-8")

    def test_handler_failure_does_not_raise(
        self, tmp_path, monkeypatch, clean_root_file_handler
    ):
        # B3: the OSError fallback referenced undefined log_dir -> NameError.
        def broken(*args, **kwargs):
            raise OSError("disk unavailable")

        monkeypatch.setattr("app.logger.logger._RotatingFileHandler", broken)
        assert setup_file_logging(str(tmp_path)) is None  # must not raise
        logger = Logger("test.handler.broken")  # console-only logging still works
        assert all(
            not isinstance(h, _RotatingFileHandler) for h in logger.logger.handlers
        )

    def test_file_handler_failure_logs_error(
        self, tmp_path, monkeypatch, caplog, clean_root_file_handler
    ):
        # NFR2: boot-path handler failure must surface at ERROR, not warning.
        def broken(*args, **kwargs):
            raise OSError("disk unavailable")

        monkeypatch.setattr("app.logger.logger._RotatingFileHandler", broken)
        with caplog.at_level(logging.ERROR):
            setup_file_logging(str(tmp_path))
        assert any(
            r.levelno >= logging.ERROR and "Cannot create log" in r.getMessage()
            for r in caplog.records
        )

    def test_repoint_replaces_previous_handler(self, tmp_path, clean_root_file_handler):
        # Re-pointing must not silently keep the old directory: the previous
        # handler is detached and closed; the new one owns the root logger.
        dir_a, dir_b = tmp_path / "a", tmp_path / "b"
        first = setup_file_logging(str(dir_a))
        Logger("test.handler.repoint").info("probe-one")
        second = setup_file_logging(str(dir_b))
        assert second is not None and first is not second
        assert first.stream is None  # closed
        assert logging.getLogger().handlers.count(first) == 0
        Logger("test.handler.repoint").info("probe-two")
        second.flush()
        assert "probe-two" in (dir_b / "app.log").read_text(encoding="utf-8")
        a_content = (dir_a / "app.log").read_text(encoding="utf-8")
        assert "probe-one" in a_content
        assert "probe-two" not in a_content
