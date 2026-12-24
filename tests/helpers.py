"""Shared test helpers: the console-quiet pattern and the mss fakes, deduped
from the six test files that copy-pasted them.

Import as ``from tests.helpers import ...``: the suite runs via
``python -m pytest`` from the repo root, which puts the root on sys.path, and
tests/ resolves as a namespace package (no __init__.py needed) — the same
mechanism every ``from app...`` import in the tests relies on.

The perf-budget and simulated-scenario suites deliberately keep their own
4x4 fake — small frames are the point there; don't fold them into the
1920x1080 pair below.
"""

import logging
import os
from typing import ClassVar

import numpy as np

# Session-wide null sink for console handlers (see _quiet_console_handlers).
_NULL_STREAM = open(os.devnull, "w")  # noqa: SIM115 — session-lifetime sink; closing it would break handler parking


def _quiet_console_handlers():
    """Park every app console handler on the null sink.

    Logger caches one stdlib logger + console handler per name forever, each
    built against the sys.stdout snapshot taken at its creation; pytest's
    capture swaps sys.stdout per test and closes the old stream, so a
    pipeline thread logging through the dead stream makes the logging module
    dump tracebacks on stderr. The shared rotating file handler
    (setup_file_logging) lives on the root logger, which is not in
    loggerDict — it is never parked."""
    for stdlib_logger in list(logging.Logger.manager.loggerDict.values()):
        if not isinstance(stdlib_logger, logging.Logger):
            continue
        for handler in stdlib_logger.handlers:
            if isinstance(handler, logging.StreamHandler):
                try:
                    # setStream flushes the OLD stream first; a cached handler
                    # whose stdout was already closed by pytest raises.
                    handler.setStream(_NULL_STREAM)
                except ValueError:
                    pass


class _FakeShot:
    """Mimics mss ScreenShot: numpy-convertible with .width/.height."""

    width = 1920
    height = 1080

    def __array__(self, dtype=None, *args, **kwargs):
        return np.zeros((1080, 1920, 4), dtype=np.uint8)


class _FakeMss:
    monitors: ClassVar[list[dict[str, int]]] = [
        {"left": 0, "top": 0, "width": 3840, "height": 2160},  # [0] = all monitors
        {"left": 0, "top": 0, "width": 1920, "height": 1080},  # [1] = primary
    ]

    def grab(self, monitor):
        return _FakeShot()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False
