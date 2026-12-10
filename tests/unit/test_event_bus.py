"""Unit tests for EventBus repairs (SS-005 T2/FR2)."""

import logging

from app.events.event_bus import EventBus


class _StubLogger:
    """Silences Logger side effects; EventBus calls debug/info/warning/error."""

    level = logging.INFO

    def debug(self, *args, **kwargs): pass
    def info(self, *args, **kwargs): pass
    def warning(self, *args, **kwargs): pass
    def error(self, *args, **kwargs): pass


def _bus():
    return EventBus(logger=_StubLogger())


def test_subscribe_works_without_metrics_error():
    # A5: __init__ never created _metrics; line 63 raised AttributeError on first subscribe.
    bus = _bus()
    bus.subscribe("E", lambda d: None)  # must not raise
    assert bus.metrics  # non-empty after subscribe


def test_publish_delivers_to_subscribers_in_order():
    bus = _bus()
    calls = []
    bus.subscribe("E", lambda d: calls.append("first"))
    bus.subscribe("E", lambda d: calls.append("second"))
    bus.publish("E", {"x": 1})
    assert calls == ["first", "second"]


def test_subscriber_exception_does_not_block_others():
    # Review Focus #1: one raising subscriber must not stop the rest.
    bus = _bus()
    calls = []

    def bad(data):
        raise ValueError("blew up")

    bus.subscribe("E", bad)
    bus.subscribe("E", lambda d: calls.append(d))
    bus.publish("E", {"x": 1})
    assert calls == [{"x": 1}]


def test_publish_without_subscribers_returns_error_string():
    bus = _bus()
    result = bus.publish("Nobody", {})
    assert result == "Event 'Nobody' has no subscribers"


def test_publish_at_debug_level_does_not_raise():
    # A6: line 130 referenced logging.DEBUG but event_bus.py never imported logging.
    class _DebugLogger(_StubLogger):
        level = logging.DEBUG

    bus = EventBus(logger=_DebugLogger())
    bus.subscribe("E", lambda d: None)
    bus.publish("E", {})  # must not raise NameError


def test_metrics_accumulate_across_publishes():
    bus = _bus()
    bus.subscribe("E", lambda d: None)
    bus.publish("E", {"n": 1})
    bus.publish("E", {"n": 2})
    metrics = bus.get_metrics("E")
    assert metrics["publish_count"] == 2
    # line 194 called .isoformat() on a perf_counter float -> AttributeError
    assert isinstance(metrics["last_publish_time"], float)


def test_snapshot_reports_totals_and_highest():
    # line 158 called get_max_publish_count(), a method defined nowhere.
    bus = _bus()
    bus.subscribe("A", lambda d: None)
    bus.subscribe("B", lambda d: None)
    bus.publish("A", {})
    bus.publish("A", {})
    bus.publish("B", {})
    snap = bus.get_metrics_snapshot()
    assert snap.total_events_published == 3
    assert snap.highest_publish_count_event == "A"
    assert set(snap.events) == {"A", "B"}


def test_unsubscribe_removes_subscriber():
    bus = _bus()
    calls = []
    first_id = bus.subscribe("E", lambda d: calls.append("first"))
    bus.subscribe("E", lambda d: calls.append("second"))
    assert bus.unsubscribe("E", first_id) is True
    bus.publish("E", {})
    assert calls == ["second"]


def test_clear_metrics_resets():
    bus = _bus()
    bus.subscribe("E", lambda d: None)
    bus.publish("E", {})
    bus.clear_metrics()
    assert bus.metrics == {}