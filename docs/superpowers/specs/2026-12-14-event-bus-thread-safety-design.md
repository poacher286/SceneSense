# Event Bus Thread Safety — Design (issue #27)

Date: 2026-12-14
Status: approved in conversation 2026-12-14 (user: "go ahead" to the approach-and-design message)

## Intent and why

The `EventBus` (`app/events/event_bus.py`) is shared by threads that all publish or read
metrics concurrently, but it has no locking — its own docstring says so ("Not lock-protected…
Real thread-safety (e.g., an RLock) is tracked as a follow-up"). Meanwhile
`docs/implementation/EVENT_PROCESSING.md:138` already claims the bus is "Thread-safe", and
:422 states the design "prevents slow modules from blocking the pipeline". Issue #27's
remaining subtask: protect the bus's shared state and add a concurrency test. This work
makes the documentation's claim true and removes the races below.

Races found in recon (all real against the current code):

- `publish` iterates the live subscriber list while `unsubscribe` pops from it: skipped or
  repeated callbacks, and `subscribe`'s `len()`-then-`append` can hand two threads the same
  subscriber_id.
- `get_metrics` / `get_metrics_snapshot` iterate the metrics dict while `subscribe` inserts
  into it: "dictionary changed size during iteration".
- `publish_count += 1` and the totals are non-atomic read-modify-write: lost updates.
- `clear_metrics` between `publish`'s `event_name in self._metrics` check and its fetch:
  KeyError window.

Thread map from call sites: AI thread publishes `SceneDetectedEvent` (ai_engine.py:198),
stabilizer publishes `StableSceneDetectedEvent` (:120), decision thread publishes
`SceneChangedEvent`/`ScentTriggered` (decision_engine.py:80/92/121), and the serial
callback runs inline on the decision thread (serial_controller.py:76 subscribes; dispatch
is synchronous). Subscribes happen at bootstrap on the main thread (bootstrap.py:153/206/216/252).

## Goals

- No exception or corrupted state when threads publish, subscribe, unsubscribe, or read
  metrics concurrently.
- Exact `publish_count` under concurrent publishes (no lost updates).
- A slow callback never blocks another thread's publish (the pipeline goal at
  EVENT_PROCESSING.md:422).
- Concurrency tests in the suite — the issue's explicit ask.

## Non-goals

- Async dispatch, queues, or per-event locks; the bus stays synchronous inline dispatch.
- Changes to callback semantics, the metrics schema, or any public signature.
- Locking the `get_event_bus` module singleton: recon found zero production callers
  (bootstrap.py:147 constructs `EventBus` directly; tests construct it directly). Dead
  code gets no lock; a future caller adds one then.

## Anti-goals

- Holding a lock while invoking subscriber callbacks — that serializes the pipeline
  behind whichever callback is slowest (a 1 s serial write would freeze the AI thread).
- New dependencies (stdlib `threading` only).

## Constraints

- Python stdlib only: `threading.RLock`.
- `EventBus` public API unchanged (names, signatures, return values).
- The existing 9 tests in `tests/unit/test_event_bus.py` stay green, unmodified.
- Repo ruff rules; suite green after the change (known intermittent:
  `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency`).

## Approaches

- **A — RLock for state, dispatch outside the lock (chosen).** One `RLock` guards
  `_subscribers`, `_metrics`, and history. `publish` copies the subscriber list under the
  lock, dispatches outside it, then updates metrics under the lock. Matches the doc's own
  goal: slow callbacks can't block other threads. Trade-off: a callback unsubscribed
  mid-publish can still run once (snapshot semantics) — documented, standard.
- **B — one lock held across dispatch too.** Smallest diff, but blocks every thread behind
  the slowest callback; contradicts EVENT_PROCESSING.md:422. Rejected.
- **C — copy-on-write immutable tables.** Lock-free reads, but metrics still need
  protection and it is more machinery than a 10-fps app needs. Rejected.

## Design decisions (mine, per the approval)

- `EventBus.__init__` creates `self._lock = threading.RLock()`; every public method holds
  it for the whole body except callback dispatch.
- `publish`: under lock, check subscribers and `list(...)`-copy them; outside lock, run the
  existing per-subscriber try/except dispatch; under lock, re-check
  `event_name in self._metrics` and update the four metrics fields in one hold so counts
  and totals stay consistent.
- Snapshot semantics documented on `publish`: subscribers present at publish time receive
  the event even if unsubscribed during dispatch.
- Class docstring rewritten: state is RLock-protected; dispatch is on a snapshot, outside
  the lock.
- `docs/implementation/EVENT_PROCESSING.md` Threading Model section gains one line
  describing the lock and snapshot dispatch, so doc and code agree.

## Left to the builder

- Exact test names/assertions and their placement in `tests/unit/test_event_bus.py`
  (plan: six new tests, one task).
- Which stress-loop sizes make the contention tests bite reliably on this machine.