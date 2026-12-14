# Event Bus Thread Safety Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `EventBus` safe under the app's concurrent threads (one `RLock` over all bus state, dispatch on a snapshot outside the lock) and pin it with concurrency tests.

**Architecture:** A single `threading.RLock` guards `_subscribers`, `_metrics`, and `_metrics_history`. `publish` copies the subscriber list under the lock, dispatches callbacks outside it (so a slow callback never blocks another thread), then updates metrics under the lock with a re-check so `clear_metrics` racing dispatch cannot KeyError. Public API and dispatch semantics (inline, synchronous, per-subscriber error isolation) are unchanged except for documented snapshot semantics.

**Tech Stack:** Python stdlib (`threading.RLock`, `threading.Thread`), pytest.

**Spec:** docs/superpowers/specs/2026-12-14-event-bus-thread-safety-design.md

## Global Constraints

- Stdlib only: `threading` (`RLock`, `Thread`); no new dependencies.
- `EventBus` public API unchanged: same method names, signatures, return values (`publish` still returns `None` or an error string; `subscribe` still returns an int id).
- The 9 existing tests in `tests/unit/test_event_bus.py` stay green, unmodified.
- Ruff clean on every changed file (repo config; house noqa style `# noqa: RULE — reason`).
- Full suite green after the task. Known intermittent: `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency` — if it fires, verify in isolation and report by name; never silently fix.
- The `get_event_bus` module singleton gets NO lock: recon found zero production callers (bootstrap.py:147 constructs `EventBus` directly). Out of scope by decision in the spec.
- Contention tests set `sys.setswitchinterval(1e-6)` inside a try/finally helper to force thread switches; restore the old interval afterwards.

## Review Focus

Input classes / failure modes the spec implies; each is pinned by the named test in Task 1:

1. A callback unsubscribed during dispatch still receives the in-flight event (snapshot semantics, spec "Design decisions") → `test_publish_delivers_to_subscriber_unsubscribed_mid_dispatch`.
2. Concurrent publishes must not lose metrics updates (`publish_count += 1` is read-modify-write) → `test_concurrent_publishers_keep_metrics_exact`.
3. Metrics-dict mutation (`subscribe` inserting a new event) during a reader's iteration must not raise "dictionary changed size" → `test_metrics_reads_during_concurrent_publish_do_not_raise`.
4. A callback that publishes or subscribes on its own thread during dispatch must not deadlock or corrupt state (RLock re-entrancy; dispatch holds no lock) → `test_callback_publishing_and_subscribing_mid_dispatch_works`.
5. `clear_metrics` racing dispatch must not KeyError inside `publish` → `test_subscriber_clearing_metrics_mid_publish_does_not_raise`.

---

### Task 1: Lock bus state; snapshot dispatch; concurrency tests; doc sync

**Files:**
- Modify: `app/events/event_bus.py`
- Modify: `tests/unit/test_event_bus.py`
- Modify: `docs/implementation/EVENT_PROCESSING.md`

**Interfaces:**
- Consumes: nothing from other tasks (single-task plan).
- Produces: `EventBus` with an internal `threading.RLock` (no new public names); `publish` dispatches on a snapshot copy taken under the lock; tests import only `EventBus` plus stdlib `contextlib`, `sys`, `threading`.

- [ ] **Step 1: Write the failing tests**

In `tests/unit/test_event_bus.py`, add imports `contextlib`, `sys`, `threading` at the top (keep the existing `logging` import), add this helper after `_bus()`, and append the six tests. Reuse `_bus()` for construction.

```python
@contextlib.contextmanager
def _tight_switch():
    """Force frequent GIL switches so contention tests actually race."""
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        yield
    finally:
        sys.setswitchinterval(old)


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
    assert log == ["a", "b"]  # b is gone for the next publish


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
                assert result is None or result.startswith("Event 'RaceEvent' has no subscribers")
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
```

- [ ] **Step 2: Run the tests to verify RED**

Run: `.venv/Scripts/python -m pytest tests/unit/test_event_bus.py -p no:cacheprovider -v`
Expected: `test_publish_delivers_to_subscriber_unsubscribed_mid_dispatch` FAILS (current code iterates the live list, so `b` is popped before it runs → `log == ["a"]`). `test_concurrent_publishers_keep_metrics_exact` and `test_metrics_reads_during_concurrent_publish_do_not_raise` FAIL or pass depending on contention — with the 1 µs switch interval they usually lose updates / raise "dictionary changed size during iteration" pre-fix; if either passes pre-fix on this machine it still stands as a regression pin. The other three pass pre-fix and are pins documenting intent. RED evidence for the task is the snapshot test; ledger any pin that did not fail.

- [ ] **Step 3: Implement the lock and snapshot dispatch in `app/events/event_bus.py`**

Add `import threading` to the imports. In `__init__`, first line of the body: `self._lock = threading.RLock()`. Rewrite the class docstring to:

```python
"""Event bus with metrics collection.

All state is guarded by an RLock. publish() dispatches on a snapshot copy of
the subscriber list taken under the lock, with callbacks running outside it,
so a slow callback cannot block another thread's publish.
"""
```

- `subscribe`, `unsubscribe`, `clear_metrics`, `get_metrics_snapshot`, `get_metrics`, and the `metrics` property: wrap each whole body in `with self._lock:` (indent the existing statements; no logic changes).
- `publish`: under the lock, check subscribers and copy; dispatch outside; metrics under a second lock hold with the re-check:

```python
        start_time = time.perf_counter()

        with self._lock:
            if event_name not in self._subscribers:
                self.logger.warning(f"No subscribers for event '{event_name}'")
                return f"Event '{event_name}' has no subscribers"
            subscribers = list(self._subscribers[event_name])

        # ...existing dispatch loop unchanged (per-subscriber try/except)...

        end_time = time.perf_counter()
        publish_time_ms = (end_time - start_time) * 1000

        with self._lock:
            if metrics and event_name in self._metrics:
                # ...existing four metrics field updates unchanged...
```

- Add one line to the `publish` docstring: "Dispatch uses the subscriber snapshot taken at publish time; a subscriber unsubscribed mid-dispatch still receives this event."
- Leave the DEBUG log block and the `get_event_bus` singleton untouched.

- [ ] **Step 4: Run the task tests to verify GREEN**

Run: `.venv/Scripts/python -m pytest tests/unit/test_event_bus.py -p no:cacheprovider -v`
Expected: 15 passed (9 existing + 6 new), 0 failed.

- [ ] **Step 5: Run the full suite**

Run: `.venv/Scripts/python -m pytest -p no:cacheprovider`
Expected: all green (270 passed expected: 264 existing + 6 new). Any failure — including the known intermittent latency test — is reported by name before proceeding.

- [ ] **Step 6: Lint the changed files**

Run: `.venv/Scripts/python -m ruff check app/events/event_bus.py tests/unit/test_event_bus.py`
Expected: no findings (or only pre-existing ones, compared against `git show HEAD:<file> | .venv/Scripts/python -m ruff check --stdin-filename <file> -`).

- [ ] **Step 7: Sync the implementation doc**

In `docs/implementation/EVENT_PROCESSING.md`, in the "Threading Model" section, immediately after the line "This prevents slow modules from blocking the pipeline.", add:

```markdown
The event bus guards its internal state with an `RLock`; subscriber callbacks run outside the lock on a snapshot of the subscriber list, so a slow callback never blocks another thread's publish.
```

- [ ] **Step 8: Commit**

```bash
git add app/events/event_bus.py tests/unit/test_event_bus.py docs/implementation/EVENT_PROCESSING.md
git commit -m "fix(events): guard bus state with RLock; dispatch on snapshot outside lock (#27)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

## Verification and handoff

- Full suite green; ruff clean on changed files; issue #27's "Remaining" checkbox gets ticked in the PR description (user merges; main is protected).
- Then superpowers:finishing-a-development-branch → push + PR per the standing rule (never merge locally).