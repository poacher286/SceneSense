# Discussion ledger — GPU→CPU one-shot fallback (owner ruling 2026-12-23)

Round 1: QA (scenesense-test) + Dev (scenesense-dev) reviewed the DRAFT spec and
plan independently. One round; reviewers re-read the changed text plus the code
anchors they cite. Findings below carry executed evidence where a mechanism
claim was checked.

## QA findings (scenesense-test, 2026-12-23)

### QA-GPUF-01 — Important — inference-path CPU-reload failure has no AC and no test
- **Description:** The ruling's "if the CPU attempt also fails: fall through to
  the existing load latch" applies to BOTH trigger points, but AC1-AC5 and the
  plan's tests 1-4 only pinned the load-path both-fail.
- **PM response:** Accepted. The ruling text covers both trigger points; the
  inference-path fall-through is a distinct branch and must be pinned.
- **Resolution:** New AC6 + plan test 5: GPU predict fails AND the forced CPU
  reload fails → `_load_failed`, zero publishes on later frames, exactly one
  ERROR naming cuda then cpu with both exception classes, one report.
- **Doc reference:** spec Acceptance criteria (AC6); plan Test strategy (test 5).
- **Status:** Resolved in spec/plan revision.

### QA-GPUF-02 — Important — the judgment call's core exclusion is untested
- **Description:** Nothing pins that a frame-class failure (odd frame shape)
  while `_device == "cuda"` does NOT trigger the fallback — the only odd-frame
  pin runs on a cpu-device bundle. A refactor merging the two try blocks would
  silently convert odd frames into ~10 s GPU-blaming reloads.
- **PM response:** Accepted. This exclusion is the entire point of the
  path-based classification call; it must have a pin.
- **Resolution:** New AC7 + plan test 6: cuda-device bundle + 2-D frame → None,
  loader called exactly once (no reload), one error + one report, a subsequent
  good frame still publishes (fallback not consumed). Also recorded: the
  ruling's bullet-4 reading is (b) "failures not attributable to the GPU" —
  odd-frame degradation holds on every device.
- **Doc reference:** spec Acceptance criteria (AC7) + Edge cases; plan Test
  strategy (test 6).
- **Status:** Resolved in spec/plan revision.

### QA-GPUF-03 — Minor — both-fail crash-report payload unspecified
- **Description:** The plan left the single both-fail crash report's payload
  unspecified (GPU traceback vs CPU traceback); the ruling pins only the count.
- **PM response:** Accepted. Decision: the ONE crash report carries the
  GPU-class exception (`e`) on both both-fail paths — the ruling anchors the
  observability to the GPU-class failure, and the GPU traceback is the
  motivating broken-driver evidence. The CPU exception's class + text are
  named in the ERROR line, so nothing is lost from the logs.
- **Resolution:** Recorded in spec FR4 and will be recorded in D-014.
- **Doc reference:** spec FR4; DECISIONS.md D-014.
- **Status:** Resolved in spec/plan revision.

### QA-GPUF-04 — Minor — deferred ERROR emission needs a timing acknowledgment
- **Description:** Withholding the GPU-failure ERROR until the CPU attempt's
  outcome is known delays the first log line in the accepted double-stall
  scenario (network-down + HF backoff) — potentially minutes vs today's
  immediate fire.
- **PM response:** Accepted. The deferral is forced by the ruling's own
  one-error-both-fail count; the delay is a real cost of it.
- **Resolution:** One sentence added to spec Risks.
- **Doc reference:** spec Risks.
- **Status:** Resolved in spec/plan revision.

### QA-GPUF-05 — Minor — plan should surface the test-stub coupling
- **Description:** The retry seam requires stubs with signature
  `def _stub(device=None)`; load-path stubs must replicate the `_load_device`
  recording before raising; and the handler must capture the attempted device
  name and first exception BEFORE the retry overwrites `_load_device`.
  (Verified: `lambda: (...)` stubs cannot serve the seam — TypeError on the
  `device=` kwarg; and cannot set `_load_device`, which is exactly why the
  existing pins stay green.)
- **PM response:** Accepted. Implementation guidance for the test author.
- **Resolution:** Added to the plan's Test strategy.
- **Doc reference:** plan Test strategy.
- **Status:** Resolved in spec/plan revision.

### QA-GPUF-06 — Minor — flag-free guard rests on an unstated single-threaded-predict assumption
- **Description:** "No consumed-flag needed" (FR6) holds because `predict_scene`
  has a single caller on one AI thread (verified: `bootstrap.py:377`, capture
  and AI are separate threads). Concurrent callers could double-reload.
- **PM response:** Accepted. One-line assumption comment at the implementation
  site.
- **Resolution:** Comment added in `predict_scene`'s inference except (plan).
- **Doc reference:** plan Affected modules / implementation sequence.
- **Status:** Resolved in spec/plan revision.

### QA-GPUF-07 — Minor — headroom figure inconsistency + stale AI_ENGINE.md shape
- **Description:** Spec Problem statement says "~2.4x headroom" against the
  200 ms budget; 2.4x is the GPU/CPU speed ratio (85.8/35.1), budget headroom
  is 200/85.8 ≈ 2.3x. Also AI_ENGINE.md:15 still says failures degrade to
  `(None, 0.0)` — a stale pre-SS-011 return shape in the very bullet being
  amended.
- **PM response:** Accepted both.
- **Resolution:** Spec wording fixed (2.3x budget headroom; 2.4x device ratio);
  AI_ENGINE.md bullet amended to the current None-shape in passing.
- **Doc reference:** spec Problem statement; AI_ENGINE.md Current State.
- **Status:** Resolved in spec/plan revision.

## QA counter-questions — answered by PM
1. Ruling bullet-4 reading: **(b)** — "non-CUDA predict failures" means
   failures not attributable to the GPU class; odd-frame degradation holds on
   every device. The brief's own option-A parenthetical ("a frame-shape
   failure would just fail on CPU too") confirms the author treated the
   frame-shape fallback path as the downside to avoid. Recorded in the spec.
2. Ruling test-spec item (2) "both fail": applies to **both trigger points** —
   closed by AC6 (QA-GPUF-01).
3. Both-fail crash-report payload: the **GPU-class exception** (QA-GPUF-03).

## Dev findings (scenesense-dev, 2026-12-23)

Dev verdict: technically feasible and correct; all five mechanism claims
confirmed via a simulation harness implementing the plan verbatim
(33/33 checks, scratch-dir runs outside the repo); no Critical findings.

### DEV-GPUF-01 — Important — test-strategy faithfulness requirement unstated
- **Description:** The plan's fake loaders must faithfully replicate the real
  loader's `_load_device` recording (set `"cuda"` on the auto attempt before
  raising/returning). Dev's first harness (fake raising without recording)
  silently never fell back — AC1 failed for the wrong reason. The same trap
  awaits the implementer.
- **PM response:** Accepted; converges with QA-GPUF-05.
- **Resolution:** Plan Test strategy now states the stub coupling explicitly
  (signature `def _stub(device=None)`; replicate the recording; capture the
  attempted device + first exception before the retry overwrites
  `_load_device`).
- **Doc reference:** plan Test strategy.
- **Status:** Resolved in spec/plan revision.

### DEV-GPUF-02 — Important — missing pins for the judgment-call exclusion and the inference both-fail path
- **Description:** No planned test covers (a) frame-class failure while
  `_device == "cuda"` NOT reloading, or (b) cuda inference failure + failed
  CPU reload → latch. Dev verified both behaviors work in simulation
  (1 error, 1 report, `_load_failed` set, zero publishes) — coverage, not
  feasibility.
- **PM response:** Accepted; independently converges with QA-GPUF-01/02 —
  two reviewers landing the same gaps is the round doing its job.
- **Resolution:** Closed by AC6 + AC7 and plan tests 5-6 (same dispositions
  as QA-GPUF-01/02).
- **Doc reference:** spec Acceptance criteria (AC6/AC7); plan Test strategy.
- **Status:** Resolved in spec/plan revision.

### DEV-GPUF-03 — Minor — "byte-for-byte" overstates the existing-pin claim
- **Description:** FR5's device-aware message upgrade changes the log TEXT even
  on the fake-bundle path (simulated: `"device=unknown"` vs today's
  device-blind text). No test pins message text (grep verified by both
  reviewers), so pins stay green unedited — but the flow, not the bytes.
- **PM response:** Accepted.
- **Resolution:** Spec AC-list wording corrected: the latch FLOW is
  byte-for-byte; the message text upgrades per FR5.
- **Doc reference:** spec Acceptance criteria.
- **Status:** Resolved in spec/plan revision.

### DEV-GPUF-04 — Minor — recording point vs imports unstated
- **Description:** `_load_device` is recorded after the torch/transformers
  imports; an import failure leaves it None → "unknown" latch, no retry.
  Correct (a CPU retry would re-fail the same import) but should be explicit.
- **PM response:** Accepted.
- **Resolution:** Plan Technical solution states the ordering and the
  import-failure consequence.
- **Doc reference:** plan Technical solution (item 1).
- **Status:** Resolved in spec/plan revision.

### DEV-GPUF-05 — Minor — crash-report payload in both-fail cases
- **Description:** The plan as drafted had the report carry the CPU attempt's
  exception; the cuda traceback survives as log text only.
- **PM response:** Accepted — resolved by the QA-GPUF-03 decision: the ONE
  report carries the GPU-class exception (the ruling anchors the observability
  to the GPU failure; the CPU class + text ride in the ERROR line).
- **Resolution:** Plan step 3 and spec Error handling updated.
- **Doc reference:** plan Technical solution (item 3); spec Error handling.
- **Status:** Resolved in spec/plan revision.

### DEV-GPUF-06 — Minor — metrics-line spike from the reload
- **Description:** The ~10 s CPU reload registers as one inference sample in
  `_ai_loop` → one 5 s metrics line shows inference max ≈ 10 s. Cosmetic.
- **PM response:** Accepted.
- **Resolution:** Noted in the AI_ENGINE.md companion edit.
- **Doc reference:** plan Affected modules (AI_ENGINE.md row).
- **Status:** Resolved in doc pass.

### DEV-GPUF-07 — Minor — D-014 numbering vs parallel in-flight tracks
- **Description:** DECISIONS.md tops out at D-011 in this tree; confirm D-014
  isn't claimed by a parallel track.
- **PM response:** Confirmed by the dispatching brief: D-012 is claimed by
  open PR #88 and D-013 by open PR #91 (neither merged); D-014 is the
  brief-mandated number for this track, placed at the top, with a pre-authorized
  newest-first rebase (D-014 above D-013 above D-012) if the PR shows
  CONFLICTING after those merge.
- **Doc reference:** DECISIONS.md D-014 placement.
- **Status:** Resolved — no action beyond the brief's rebase instruction.

### DEV-GPUF-08 — Minor — anchors verified; hunk-disjointness deferred to merge time
- **Description:** All cited line anchors verified correct in this tree
  (ai_engine 156-171/173-191/145-154/67-80; tests 72/180/214/273/314/386;
  DECISIONS D-011 top; AI_ENGINE 13-15; TASKS 444-452; GPU_LATENCY 15-19).
  TASKS.md hunk-disjointness with PR #88/#94 not verifiable from this tree.
- **PM response:** Accepted. Additionally, Dev's call-site sweep found two
  zero-arg fake-bundle replacements the plan did not list
  (`tests/unit/test_pipeline_integration.py:110-118`,
  `tests/integration/test_sink_labels_pipeline.py:104`) — safe under the same
  None-device logic; added to the plan for completeness.
- **Resolution:** Plan notes the extra fakes; disjointness confirmed at merge
  time (rebase check).
- **Doc reference:** plan Test strategy / Affected modules.
- **Status:** Resolved in spec/plan revision.

## Round-1 disposition summary

All findings accepted (2 Important test-plan gaps from QA + 2 Important notes
from Dev — the Dev pair converging with the QA pair; 9 Minors). No finding
required a design change: the implementation design stood as drafted. Spec and
plan revised in one batch, then approved.

## Whole-branch review (scenesense-test, fresh, opus, 2026-12-23)

Verdict: **MERGE-READY** — no Critical; one Important (F-01) + three Minors.
Ruling compliance traced bullet-by-bullet (one-shot-ness, flip-flop via
exhaustive assignment trace, both-fail latch, frame-class exclusion, report
payload, mixed-run error counting); 7-mutation discrimination matrix run in a
scratch copy outside the repo (6/7 caught); all D-014 factual claims verified
against the repo; threading claim verified (single AI-thread caller,
non-blocking capture slot); D-014 placement, D-006 postscript, hunk regions,
and spec/plan/doc consistency all confirmed.

### F-01 — Important — the D-014 trigger recording is unpinned
- **Description:** Moving `self._load_device = device` below the failure-prone
  load (mutation M6) kept the suite green 4x/438 — every fallback test
  replicates the recording inside its stub, so a refactor silently disabling
  the feature would ship with CI green.
- **PM response:** Accepted — a real discrimination gap; closed in one
  TDD-verified fix pass per the review protocol.
- **Resolution:** New test
  `test_real_loader_records_device_before_failure_prone_load` drives the REAL
  `_load_clip_model` with fake torch/transformers (`.to(device)` raises) and
  asserts `_load_device == "cuda"`. TDD-verified: green on the shipped order;
  **RED under mutation M6** (executed in-repo, mutation reverted immediately);
  the recording comment now names the pin. Suite 439 passed; lint/format
  clean.
- **Doc reference:** tests/unit/ai/test_ai_engine.py; ai_engine.py comment.
- **Status:** Resolved — fix commit on this branch.

### F-02 — Minor — CPU retry also fires for device-independent load failures on a cuda host
- **Description:** An offline/no-cache failure on a cuda machine is classified
  GPU-class and buys one wasted CPU retry; the import-failure guard's rationale
  reads inconsistent beside it.
- **PM response:** Accepted as documented-cost, not a defect (spec Edge cases
  + Approaches already record the accepted cost: distinguishing needs fragile
  heuristics). Reviewer offered "comment or leave as-is".
- **Resolution:** Comment extended at the recording site acknowledging the
  wasted-retry acceptance.
- **Doc reference:** ai_engine.py `_load_clip_model` comment.
- **Status:** Resolved — fix commit on this branch.

### F-03 — Minor — D-014 ships a PR-number placeholder
- **Description:** "PR number: appended at creation" must be filled with this
  branch's actual PR number before merge.
- **PM response:** Accepted — already the planned post-creation step.
- **Resolution:** PR opened, number appended to the D-014 status line in a
  follow-up commit on the same branch.
- **Doc reference:** docs/DECISIONS.md D-014.
- **Status:** Resolved at PR creation (follow-up commit).

### F-04 — Minor (comment only) — stale scope wording on the first except
- **Description:** The first block's noqa comment still said "any inference
  failure" although `_classify` moved to the second try.
- **PM response:** Accepted.
- **Resolution:** Comment reworded to "guard/load/preprocess failures".
- **Doc reference:** ai_engine.py predict_scene first except.
- **Status:** Resolved — fix commit on this branch.

### Reviewer limitations carried to the final report
- One full-suite run inside the reviewer's mutation batch reported
  `1 failed, 437 passed` under M6; not reproducible in four identical runs;
  the reviewer's named candidate is the recorded intermittent
  `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency`.
  Reported by name per protocol; nothing weakened. The PM's own clean runs
  (438/439) did not fire it.
- No real torch/cuda failure was injected — the "~10 s reload" and
  "recognition survives a broken driver" claims rest on the recorded
  GPU_LATENCY.md numbers and the code trace, not a live reproduction.
- Hunk-disjointness with open PRs #88-#94 unverified from this tree (per
  instruction); deferred to merge time (DEV-GPUF-08).