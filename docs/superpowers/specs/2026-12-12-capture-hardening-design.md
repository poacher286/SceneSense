# Capture Hardening Design (SS-010, issue #26)

Date: 2026-12-12
Branch: `feat/capture-hardening`
Issue: #26 — Phase 1 §4 remaining: resize pipeline, FPS limiter, frame queue, performance metrics

## Intent and why

Phase 1 §4 is the last 🟡 software pillar before the ESP32 milestone. The pipeline
works end-to-end (SS-005/SS-007/SS-009), but measured reality on a 4K display
disagrees with the design documents:

- The 2026-12-12 E2E run captured at ~3 fps, not the 5 fps deliverable / `capture_fps`
  default of 10 (issue #26 notes SS-008 moved the default to 10 for the <500 ms budget).
- Measured per-frame costs at 3840×2160: mss grab + NumPy copy p50 56 ms / p90 72 ms
  (`app/capture/capture.py:50-53`), CLIP inference p50 87 ms (`app/ai/ai_engine.py`).
- `Bootstrap._pipeline_loop` (`app/bootstrap.py:298-309`) runs grab → AI sequentially in
  ONE thread and then sleeps a flat `wait(0.1)` on top, so the real rate is
  1/(work + 0.1 s) ≈ 4 fps even when work fits the budget, and a slow AI frame
  delays the next grab with no drop policy.
- CLAUDE.md documents separate Capture/AI threads with a frame queue; the code has
  neither the split nor the queue.
- Three JSON log lines per frame (capture + inference + operation) ride in the loop.

Phase 1 success criteria include end-to-end latency <500 ms; at ~3 fps a 3-vote
stabilizer quorum alone costs ~1 s. Hardening is required for the criteria to mean
anything.

## Goals

- Capture runs at the configured `capture_fps` with a rate-correct deadline
  (sleep only the remaining time, never a flat interval on top of work).
- Capture and AI run on separate threads; capture never waits for AI.
- Under load, stale frames are dropped (freshness wins); drops are counted.
- Frames are resized at capture time so downstream stages handle small arrays.
- Performance metrics aggregate stage timings, loop fps and drops on a periodic
  log line instead of per-frame JSON.
- Clean shutdown: both threads stop on the existing stop event and are joined.

## Non-goals

- No DXGI/dxcam swap, no GPU inference, no dynamic FPS (Phase 2 / research items).
- No changes to stabilizer, decision engine, AI vocabulary or prompt template.
- No new third-party dependencies (stdlib + existing numpy/cv2/mss only).
- No UI surface for capture settings (config file keys only).
- Per-frame capture/inference logs are demoted to DEBUG, not removed.

## Constraints

- Windows + mss; primary monitor selection unchanged (`MonitorManager`).
- CI subset (pytest, numpy, opencv-python, mss, colorama, PyYAML) must stay green;
  no new CI deps.
- `ScreenCapture` constructor stays compatible (`logger=` kwarg); tests need a seam
  to fake grab without a display.
- `capture_fps` validation (1–60, `config/loader.py:80-82`) stays as-is.

## Approaches

- **A. Single-thread hardening** — rate-correct sleep + resize + metrics, keep
  capture→AI synchronous. Rejected: delivers none of the frame-queue subtask and
  still lags (rather than drops) when AI is slow.
- **B. Producer/consumer split (picked)** — capture thread (grab + resize, rate-correct
  deadline) publishes into a bounded drop-oldest slot; AI thread consumes the newest
  frame and calls `AIEngine.on_frame_captured`. Matches the CLAUDE.md threading model
  and all four #26 subtasks. Chosen by the user.
- **C. DXGI/GPU route** — dxcam and/or GPU inference. Rejected: new platform-risky
  dependency mid-Phase-1; that is Phase 2 scope.

## Decisions (made, correctable)

- **Resize at capture** to `capture_max_side` (default 1280, validated 256–3840),
  cv2 resize with INTER_AREA when the source exceeds it. AI keeps its own ≤512
  downscale; 1280 leaves headroom for a future UI/debug consumer.
- **Queue = one-slot latest-frame holder** (lock + condition), i.e. `maxlen=1`
  drop-oldest: a scene recognizer gains nothing from stale frames. Counter
  `drops` incremented per replaced frame.
- **Rate-correct deadline**: iteration starts at deadline `d`; next `d += interval`;
  sleep `max(0, d - now)`; if work overruns, skip missed deadlines (no catch-up burst).
- **Metrics line every 5 s at INFO**: capture p50/max ms, resize ms, AI inference
  p50/max ms, achieved loop fps, drops. Per-frame capture/inference lines → DEBUG.
- **Thread lifecycle**: both threads daemon; `Bootstrap.stop()` sets `_stop_event`
  and joins both (5 s timeout each, as today); slot wait is condition-wait on the
  stop event so shutdown never blocks on a missing frame.

## Left to the builder

- Exact slot primitive shape (plain `deque(maxlen=1)` + `Lock`, or `Condition` for
  blocking get) — pick whichever keeps the AI thread off a busy-poll.
- Where the 5 s metrics sampler lives (capture thread tick vs timer thread).
- Test seams: fake grab injection into `ScreenCapture`, fake AI for queue/fps tests.
- Whether `capture_max_side` goes in the root config block or a `capture:` sub-block.

## Success criteria

- Measured loop fps ≈ `capture_fps` at idle on the 4K dev display (was ~3).
- Under a simulated slow consumer, drops increment and the slot holds the newest
  frame; no unbounded growth, no lag accumulation.
- Scene change → stable event ≤ ~0.5 s at 10 fps with a 3-vote quorum.
- Full suite green; CI lint subset clean.