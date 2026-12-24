"""Unit tests for EventBus repairs (SS-005 T2/FR2)."""

import contextlib
import logging
import sys
import threading

from app.events.event_bus import EventBus


class _StubLogger:
    """Silences Logger side effects; EventBus calls debug/info/warning/error."""

    level = logging.INFO

    def debug(self, *args, **kwargs):
        pass

    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass


def _bus():
    return EventBus(logger=_StubLogger())


@contextlib.contextmanager
def _tight_switch():
    """Force frequent GIL switches so contention tests actually race."""
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        yield
    finally:
        sys.setswitchinterval(old)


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


def test_snapshot_history_entries_do_not_alias_live_metrics():
    # get_metrics_snapshot stored the live EventMetrics objects, so every
    # history entry aliased current values and "history" could never show a
    # trend. Entries must freeze at snapshot time.
    bus = _bus()
    bus.subscribe("A", lambda d: None)
    bus.publish("A", {})
    first = bus.get_metrics_snapshot()
    bus.publish("A", {})
    assert first.events["A"].publish_count == 1
    assert bus.get_metrics_snapshot().events["A"].publish_count == 2


def test_unsubscribe_removes_subscriber():
    bus = _bus()
    calls = []
    first_id = bus.subscribe("E", lambda d: calls.append("first"))
    bus.subscribe("E", lambda d: calls.append("second"))
    assert bus.unsubscribe("E", first_id) is True
    bus.publish("E", {})
    assert calls == ["second"]


def test_unsubscribe_decrements_subscribers_count():
    # Tier 3 item 12: subscribers_count only ever went UP — metrics and the
    # boot log must report current subscribers, not lifetime subscribes.
    bus = _bus()
    first_id = bus.subscribe("E", lambda d: None)
    bus.subscribe("E", lambda d: None)
    assert bus.get_metrics("E")["subscribers_count"] == 2
    assert bus.unsubscribe("E", first_id) is True
    assert bus.get_metrics("E")["subscribers_count"] == 1
    assert bus.unsubscribe("E", first_id) is False  # stale id
    assert bus.get_metrics("E")["subscribers_count"] == 1  # no double-decrement


def test_clear_metrics_resets():
    bus = _bus()
    bus.subscribe("E", lambda d: None)
    bus.publish("E", {})
    bus.clear_metrics()
    assert bus.metrics == {}


def test_publish_delivers_to_subscriber_unsubscribed_mid_dispatch():
    bus = _bus()
    log = []

    def a(_data):
        log.append("a")
        bus.unsubscribe("Evt", b_id)

    def b(_data):
        log.append("b")

    bus.subscribe("Evt", a)
    b_id = bus.subscribe("Evt", b)
    bus.publish("Evt", {})
    assert log == ["a", "b"]  # snapshot: b was subscribed when publish started
    bus.publish("Evt", {})
    assert log == ["a", "b", "a"]  # b is gone for the next publish; a still subscribed


def test_concurrent_publishers_keep_metrics_exact():
    bus = _bus()
    deliveries = []
    bus.subscribe("StressEvent", deliveries.append)
    errors = []

    def worker():
        try:
            for _ in range(250):
                bus.publish("StressEvent", {})
        except Exception as exc:  # noqa: BLE001 — test collects thread failures
            errors.append(exc)

    with _tight_switch():
        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    assert not errors
    assert len(deliveries) == 2000
    assert bus.get_metrics("StressEvent")["publish_count"] == 2000


def test_concurrent_subscribe_unsubscribe_does_not_raise():
    bus = _bus()
    bus.subscribe("RaceEvent", lambda _d: None)
    errors = []

    def racer():
        try:
            for _ in range(300):
                sid = bus.subscribe("RaceEvent", lambda _d: None)
                bus.unsubscribe("RaceEvent", sid)
        except Exception as exc:  # noqa: BLE001 — test collects thread failures
            errors.append(exc)

    def publisher():
        try:
            for _ in range(300):
                result = bus.publish("RaceEvent", {})
                assert result is None or result.startswith(
                    "Event 'RaceEvent' has no subscribers"
                )
        except Exception as exc:  # noqa: BLE001 — test collects thread failures
            errors.append(exc)

    with _tight_switch():
        threads = [threading.Thread(target=racer), threading.Thread(target=publisher)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    assert not errors


def test_subscriber_clearing_metrics_mid_publish_does_not_raise():
    bus = _bus()
    bus.subscribe("Evt", lambda _d: bus.clear_metrics())
    result = bus.publish("Evt", {})
    assert result is None
    assert "error" in bus.get_metrics("Evt")


def test_callback_publishing_and_subscribing_mid_dispatch_works():
    bus = _bus()
    other = []
    bus.subscribe("OtherEvent", other.append)

    def a(_data):
        bus.publish("OtherEvent", {"n": 1})
        bus.subscribe("RaceEvent", lambda _d: None)

    bus.subscribe("Evt", a)
    with _tight_switch():
        bus.publish("Evt", {})
    assert other == [{"n": 1}]
    assert bus.get_metrics("RaceEvent")["subscribers_count"] == 1


def test_metrics_reads_during_concurrent_publish_do_not_raise():
    bus = _bus()
    bus.subscribe("Hot", lambda _d: None)
    errors = []

    def reader():
        try:
            for _ in range(300):
                bus.get_metrics()
                bus.get_metrics_snapshot()
        except Exception as exc:  # noqa: BLE001 — test collects thread failures
            errors.append(exc)

    def racer():
        try:
            for i in range(300):
                bus.subscribe(f"Race{i}", lambda _d: None)
        except Exception as exc:  # noqa: BLE001 — test collects thread failures
            errors.append(exc)

    with _tight_switch():
        threads = [threading.Thread(target=reader), threading.Thread(target=racer)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    assert not errors


def test_stale_subscriber_id_never_removes_another_callback():
    bus = _bus()
    a_id = bus.subscribe("E", lambda _d: None)
    bus.subscribe("E", lambda _d: None)
    assert bus.unsubscribe("E", a_id) is True
    assert (
        bus.unsubscribe("E", a_id) is False
    )  # positional ids would pop the live second callback
