SPEC: APPROVED (2026-12-23, round-1 QA+Dev review closed; ledger
`docs/agent-workflow/gpu-cpu-fallback/discussions.md`)

# GPU→CPU one-shot fallback at the AI inference seam (owner ruling 2026-12-23)

> **Date:** 2026-12-23
> **Module:** `ai`
> **Origin:** owner ruling via decision dialog (option B of the verified decision
> brief). Closes `docs/development/PHASE2-SCOPE.md` §4.3 scope item (ii); amends
> D-006 item 3. No issue exists — the PR is the tracking artifact (PR #94 approach).

## Objective

A GPU-class failure — at model load, or at first inference while the model is on
`cuda` — no longer ends scene recognition for the run. The engine logs the
failure once (naming the device and the exception class), crash-reports it once,
reloads the model on CPU **once**, and continues recognizing for the rest of the
run. If the CPU attempt also fails, the existing D4 load latch stands
(recognition off for the run). The device is never revisited after a switch.

## Problem statement

Today (D-006 item 3, D4 latches): a load failure turns recognition off for the
whole run, and the load-failure ERROR is device-blind ("Check network /
HuggingFace cache"). The likeliest real-user GPU failure is a broken driver that
still reports `is_available() == True` — measured on this stack:
`CUDA_VISIBLE_DEVICES` masking is broken, torch 2.13.0+cu130/Windows reports
availability with zero visible devices (`docs/hardware/GPU_LATENCY.md:15-19`).
That scenario, an OOM, or a mid-load `.to(device)` failure currently kills
recognition permanently even though CPU inference works fine and fits the
200 ms budget with ~2.3x headroom (CPU p50 85.8 ms vs GPU 35.1 ms — GPU is
the ~2.4x-faster device, `GPU_LATENCY.md`). PHASE2-SCOPE §4.3 item (ii) scoped exactly this: "a defined
failure behavior beyond the one-shot latch". The owner ruled 2026-12-23:
one-shot CPU fallback (option B of the decision brief).

A mid-run device switch is score-safe: GPU↔CPU score drift is ≤ 0.0009 across
46 vectors (D-004/D-006 evidence) — below even the tightest documented margin
(`sh_1` Forest +0.0032 under sinks, D-010), so the stabilizer's enter 0.35 is
unreachable by device-switch noise alone.

## User scenarios

1. **Broken-driver / OOM install:** `is_available()` True, weights cached; load
   fails on `cuda`. One ERROR (names `cuda` + exception class) + one crash
   report; model reloads on CPU (~10 s steady state); recognition continues.
2. **GPU dies mid-run** (driver crash, OOM on a heavy frame): first failing
   inference triggers the same one-shot fallback; that frame degrades to None
   (not published); later frames run on CPU.
3. **Pure CPU failure** (no GPU, or GPU already fell back): load failure latches
   as today — recognition off for the run — but the ERROR now names the device
   (`cpu`) and the exception class.
4. **Both devices fail at load:** one ERROR (names `cuda` then `cpu`, with both
   exception classes) + one crash report; the existing latch stands.
5. **Odd frame shape** (2-D grayscale etc.): unchanged — a frame-class failure,
   never GPU-class; per-frame None degradation with one log + one report (D4
   anti-spam), on any device.

## Functional requirements

- FR1 — Load path: if the load attempt targeted `cuda` and raised, retry
  `_load_clip_model` exactly once with a forced `cpu` device. Success →
  recognition continues on CPU; failure → existing load latch (`_load_failed`,
  recognition off for the run).
- FR2 — Inference path: an exception from the classify/inference step while
  `self._device == "cuda"` triggers the same one-shot CPU reload; the failing
  frame returns None; later frames run on CPU. A failed reload engages the load
  latch (FR1's fall-through).
- FR3 — Failure classification is **path-based, not exception-type-based** (the
  spec-time judgment call — see Approaches): `_preprocess` failures are
  frame-class (device-independent by construction: pure numpy/cv2, never
  touches the GPU) and keep today's per-frame degradation on every device;
  load/inference failures while the attempted or current device is `cuda` are
  GPU-class. No CUDA exception heuristics. Ruling bullet-4 reading recorded
  (round 1): "non-CUDA predict failures" means failures NOT attributable to
  the GPU class — odd-frame degradation holds on every device, including a
  cuda-selected engine.
- FR4 — D4 anti-spam observability, exactly once per failure class per run:
  ONE ERROR naming the device + exception class, ONE crash report. The error is
  emitted after the CPU attempt's outcome is known, so a both-fail run logs
  exactly one load ERROR (the ruling's test spec pins one error + one report).
  The ONE crash report carries the GPU-class exception (the ruling anchors the
  observability to the GPU failure; the CPU attempt's class + text ride in the
  ERROR line).
- FR5 — The device-aware load-failure message replaces today's device-blind
  text; it names the device(s) attempted and the exception class(ies), and keeps
  the actionable "Check network / HuggingFace cache, then restart" guidance for
  the latch cases.
- FR6 — Never revisit the device after a switch (no flip-flop): structurally
  guaranteed — the load attempt runs at most once per run (`_load_attempted`),
  the CPU retry is forced, and the inference fallback only fires while
  `_device == "cuda"`, which no code path restores after a switch.

## Non-functional requirements

- NFR1 — CI never imports torch: the fallback logic adds no module-level
  imports; tests use the existing fake-bundle pattern.
- NFR2 — No new config keys, no dependency change, no event-contract change.
- NFR3 — Capture thread never blocks: the reload runs inline on the AI/decision
  thread (where inference runs today); capture keeps dropping into
  `LatestFrameSlot`. The ~10 s CPU reload means ~10 s of missed predictions —
  tolerable per the ruling (inferred from the per-frame None degradation; see
  Risks).

## Acceptance criteria (test-mapped)

- AC1 — cuda load fails → CPU retry succeeds → recognition continues: publish
  works after fallback; loader called twice (second forced `cpu`); one error +
  one report; error names `cuda`.
- AC2 — both fail → existing latch stands: zero publishes, loader called twice,
  one error + one report, recognition off.
- AC3 — cuda predict fails on first frame → exactly one CPU reload → subsequent
  frames work on CPU; the failing frame publishes nothing.
- AC4 — the error message names the device (cuda fallback case; cpu latch case).
- AC5 (bonus pin) — no frame publishes during/after the failed frame: the
  failing frame is skipped, the next frame publishes (pins the reload-window
  mechanism; the wall-clock gap itself stays an inference — Risks).
- AC6 — inference-path fall-through (round-1 QA/Dev convergence): a cuda
  inference failure whose forced CPU reload ALSO fails engages the existing
  load latch — zero publishes on later frames, loader called exactly twice,
  one ERROR naming `cuda` then `cpu` with both exception classes, one report
  carrying the GPU-class exception.
- AC7 — frame-class exclusion on cuda (the judgment call's core pin): a 2-D
  frame on a cuda-device engine degrades per-frame (one error + one report),
  the loader is called exactly once (no reload), and a subsequent good frame
  still publishes — the fallback was never consumed.
- Existing pins unchanged: `test_load_failure_latches_and_skips_publish`,
  `test_predict_failure_latches_logging`, device-selection and no_grad tests
  stay green without edits (the fake-bundle loader never sets the attempted
  device, so it never triggers the fallback — the latch FLOW is byte-for-byte
  today's behavior for them; only the message text upgrades per FR5).

## Error handling

- Load failure on cuda → FR1 retry; retry failure → latch (FR4 message names
  both devices, both exception classes; the crash report carries the
  GPU-class exception, the CPU class + text ride in the message).
- Load failure on cpu (auto-selected) → latch directly, device-aware message
  (FR5). This is today's behavior plus the device name.
- Inference failure on cuda → FR2; inference failure on cpu → today's per-frame
  None degradation (`_predict_failed` one-shot).
- Frame-class failure (`_preprocess`) on any device → today's per-frame None
  degradation, unchanged.

## Edge cases

- **Network/cache failure on a cuda-selected machine:** the CPU retry fails the
  same way → latch. Cost: one extra fast-fail attempt; a first-run download
  failure could stall the pipeline thread twice (HF retry backoff) before
  latching. Accepted: exception-type classification (the rejected alternative)
  is the only way to distinguish, and it is fragile.
- **Model-code bug in `_classify` (not GPU-class):** treated as GPU-class while
  on cuda → one wasted CPU reload (~10 s), then the deterministic failure
  degrades per-frame on CPU. Self-limiting; accepted.
- **`torch.cuda.is_available()` itself raises:** attempted device never
  recorded → no fallback → latch with device `'unknown'` in the message.
  Defensive formatting only; no special path.
- **Fallback consumes the shared predict one-shot?** No: the GPU-class branch
  has its own once-per-run observability (structural — it cannot re-fire after
  the switch); `_predict_failed` stays dedicated to frame-class/non-cuda
  degradation, so a later CPU-side deterministic failure still logs once.

## Privacy / security

None new. No new data collection; the crash report carries the exception
object as today (local file). Screen data handling is unchanged.

## Performance expectations

- Fallback cost: one CPU reload ~10 s steady state (GPU_LATENCY.md), once per
  run, inline on the inference thread; frames during the reload degrade to
  None (no publish).
- Steady state on CPU after fallback: p50 85.8 ms vs the 200 ms budget
  (GPU_LATENCY.md) — recognition continues at ~2.3x budget headroom.
- No GPU machines, no fallback users, and CI: zero behavioral change (the
  fallback only fires when the attempted/current device is `cuda`).

## Out of scope

- Retry counts beyond one; device pinning config (`device: cpu|cuda`);
  flip-flop recovery or cuda re-probing; exception-type classification;
  GPU-latency re-measurement; README GPU-section rewrite (its claims stay
  true — auto-detection is unchanged).

## Risks

- The "~10 s window is tolerable" claim is inferred from the designed per-frame
  None degradation, not measured across a ~100-frame publish gap (disclosed in
  the decision brief). The stabilizer is window-based; a gap starves windows
  rather than corrupting them. AC5 pins the mechanism, not the wall clock.
- The fallback could mask a driver regression operators would want as a hard
  failure — mitigated by the mandatory ERROR + crash report naming the device;
  recorded as a reopen condition on D-014.
- First-run + network-down double-stall (edge cases above) — accepted; the
  deferred ERROR also withholds the first log line until the CPU attempt
  completes there — minutes late versus today's immediate fire. Accepted: the
  deferral is what makes both-fail log exactly one ERROR (the ruling's pinned
  count).

## Approaches

1. **Any predict exception while `device == cuda` triggers fallback (brief
   option A-shape).** Simplest; no classification at all. Rejected as stated:
   an odd-frame failure would trigger a ~10 s reload and a misleading
   GPU-blaming error, contradicting the ruling's "non-CUDA predict failures
   (e.g., odd frame shape) keep today's per-frame None degradation".
2. **Classify CUDA-specific exception types/messages (brief option B-shape).**
   Rejected: fragile heuristics — torch/driver exceptions surface as assorted
   `RuntimeError`s, and the load path cannot distinguish a network failure
   from a driver failure by type at all.
3. **Path-based classification (chosen).** The exception's origin code path is
   the classifier: `_preprocess` is device-independent by construction (pure
   numpy/cv2), so its failures are frame-class on every device; load/inference
   failures while the device is `cuda` are GPU-class. Zero exception-type
   heuristics, honors every ruling bullet literally, and the misclassification
   cost (approach-1's downside) is bounded to one wasted reload. This is the
   judgment call recorded per the brief; it refines option A with the one
   structural exclusion the ruling's odd-frame example demands.

Within approach 3, one sub-call: the ERROR/crash-report fires **after** the CPU
attempt's outcome is known (not before), so the both-fail case logs exactly one
ERROR + one report — the count the ruling's test spec pins — while the message
still names every device attempted and both exception classes. Round-1 review
(QA + Dev, independent) confirmed both sub-calls; the two reviewers converged
on the same two coverage gaps — the inference-path both-fail fall-through and
the frame-class exclusion on a cuda engine — now closed as AC6/AC7 (ledger
QA-GPUF-01/02, DEV-GPUF-02). Dev additionally simulated the plan verbatim
(33/33 checks) before approval.