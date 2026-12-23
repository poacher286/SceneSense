PLAN: APPROVED (2026-12-23, round-1 QA+Dev review closed; ledger
`docs/agent-workflow/gpu-cpu-fallback/discussions.md`)

# Plan — GPU→CPU one-shot fallback at the AI inference seam

Spec: `docs/superpowers/specs/2026-12-23-gpu-cpu-fallback-design.md`
(owner ruling 2026-12-23; decision record D-014 lands in the same MR per the
D-011/SS-012 precedent).

## Technical solution

Three small changes in `app/ai/ai_engine.py`, no new modules, no config keys:

1. **`_load_clip_model(self, device=None)`** — optional forced-device parameter
   (the retry seam). Device resolution becomes `device = device or ("cuda" if
   torch.cuda.is_available() else "cpu")`; the resolved device is recorded on
   `self._load_device` AFTER the torch/transformers imports and BEFORE the
   failure-prone `from_pretrained`/`.to()` calls (the attempted-device signal
   the retry decision needs; an import failure leaves it None → the 'unknown'
   latch with no retry — a CPU retry would re-fail the same import,
   DEV-GPUF-04). Return shape unchanged; the no-arg call is unchanged
   (existing device-selection test and fake-bundle lambdas keep working).
2. **`__init__`** — one new latch-state field: `self._load_device = None`
   (None = the real loader never ran / never resolved a device: fake-bundle
   tests and `is_available()`-raises edge → no fallback, today's latch).
3. **`_ensure_model`** — on load failure with `_load_device == "cuda"`: one
   forced `_load_clip_model(device="cpu")` attempt (structurally once — the
   handler runs at most once per run behind `_load_attempted`). Success →
   one ERROR (names `cuda` + exception class) + one crash report → True.
   Failure → latch: one ERROR naming `cuda` then `cpu` with both exception
   classes + one crash report carrying the GPU-class exception (the CPU
   attempt's class + text ride in the ERROR line — QA-GPUF-03/DEV-GPUF-05) →
   `_load_failed`.
   Non-cuda failure → today's latch block, message upgraded to name the device
   (`self._load_device or "unknown"`).
4. **`predict_scene`** — split the single try/except into two:
   - try-1: guards + `_ensure_model` + `_preprocess` → frame-class except
     (today's `_predict_failed` one-shot log+report, byte-identical message).
   - try-2: `timeit("ai_inference")` + `_classify` → inference except:
     `self._device == "cuda"` → GPU-class: forced CPU reload; success → one
     ERROR (names `cuda` + exception class) + one report, frame returns None;
     failure → `_load_failed = True` + one ERROR naming both devices/exceptions
     + one report (latch fall-through). Non-cuda → today's `_predict_failed`
     one-shot degradation. The guard `self._device == "cuda"` cannot be true
     again after any switch → no flip-flop, no consumed-flag needed. A
     one-line comment records the single-threaded-predict assumption the
     flag-free guard rests on (QA-GPUF-06: sole caller `bootstrap._ai_loop`;
     capture and AI are separate threads).

Data-flow change: none downstream — the event contract, stabilizer, decision
engine and device layers are untouched; a failed frame simply publishes nothing
(existing None→skip path).

## Affected modules

| File | Change |
|---|---|
| `app/ai/ai_engine.py` | the four changes above (~25-35 changed lines) |
| `tests/unit/ai/test_ai_engine.py` | new fallback/latch cases near the existing pins (~314-354 region is the device-selection pin; new cases are separate functions — no overlap with PR #88's widened prompt-list equality hunk) |
| `docs/DECISIONS.md` | new **D-014** at the TOP of the log (above D-011, newest-first); one-line postscript on D-006 recording the item-3 amendment (D-005/D-009 postscript convention — original text untouched) |
| `docs/implementation/AI_ENGINE.md` | Current State "Model" bullet (~13-15): latch semantics amended with the one-shot CPU fallback; fixes the stale `(None, 0.0)` return shape in the same bullet (QA-GPUF-07); notes the metrics-line spike from the reload (DEV-GPUF-06: the ~10 s reload registers as one inference sample → one 5 s metrics line shows max ≈10 s) |
| `docs/development/TASKS.md` | one sentence in the "P1 — GPU inference as a supported, tested path" bullet (~444-452 in this tree): GPU failure now self-heals once (D-014). Hunk disjoint from PR #88's spots and PR #94's line |

Not touched: `config.yaml`/`loader.py` (no new keys — drift test untouched),
README (claims stay true), PHASE2-SCOPE.md (historical scope doc — closure is
recorded by D-014, per the brief), `scripts/ai_smoke.py` (uses the public
`predict_scene` path; fallback is transparent).

## Test strategy (TDD — tests first, red, then implement, green)

Fake-bundle pattern; CI never imports torch. New cases in
`tests/unit/ai/test_ai_engine.py`:

1. `test_gpu_load_failure_falls_back_to_cpu_once` (AC1): loader raises on the
   auto attempt, returns a working bundle when forced `cpu` → publish works;
   loader called twice; one error + one report; error names `cuda`;
   `_device == "cpu"`.
2. `test_gpu_and_cpu_load_failure_latches` (AC2/AC4): loader raises both
   times → zero publishes, loader called twice, one error + one report,
   message names `cuda` and `cpu`, recognition off (second frame still None).
3. `test_gpu_predict_failure_reloads_cpu_once_then_recovers` (AC3/AC5):
   first bundle's model raises in `__call__`; second (forced-cpu) bundle
   works → frame 1 publishes nothing, frame 2 publishes; exactly one reload
   (loader called twice, second forced `cpu`); one error + one report naming
   `cuda`; subsequent frames keep working (no second reload).
4. `test_cpu_load_failure_error_names_device` (AC4): fake loader raising
   without recording a device keeps today's latch (existing test's shape) but
   with `_load_device = "cpu"` set → message names `cpu`.
5. `test_gpu_predict_failure_with_failed_cpu_reload_latches` (AC6): cuda
   bundle whose model raises + forced-cpu reload raising → `_load_failed`,
   zero publishes on a later frame, loader called exactly twice, one error
   naming `cuda` and `cpu` with both exception classes, one report.
6. `test_frame_class_failure_on_cuda_never_triggers_fallback` (AC7): cuda
   bundle + 2-D frame → None, loader called exactly once (no reload), one
   error + one report, a subsequent good frame still publishes.

Stub coupling (QA-GPUF-05/DEV-GPUF-01 — the implementer's trap): the retry
seam calls the loader with `device="cpu"`, so new stubs need signature
`def _stub(device=None)`; zero-arg `lambda: (...)` stubs TypeError on the
kwarg (they never reach the retry path anyway — `_load_device` stays None for
them). Load-path stubs must FAITHFULLY replicate the real loader's recording
— set `ai._load_device = "cuda"` on the auto attempt before raising or
returning the cuda bundle — or AC1 fails for the wrong reason (Dev's first
harness hit exactly this). The handler must capture the attempted device name
and the first exception BEFORE the retry overwrites `_load_device` to "cpu"
(AC2's message assertions catch a capture-after-retry bug).

Existing pins stay green unedited: the fake-bundle `_fail`/lambda loaders never
set `_load_device` (stays None ≠ "cuda") → no fallback → latch FLOW
byte-identical (message text upgrades per FR5 — no test pins message text;
grep verified by both reviewers). `test_load_clip_model_picks_cuda_device`
keeps passing (no-arg call, same return shape). Dev's call-site sweep found
two more zero-arg fake replacements beyond the test file —
`tests/unit/test_pipeline_integration.py:110-118` and
`tests/integration/test_sink_labels_pipeline.py:104` — safe under the same
None-device logic.

Negative check (TDD discipline): tests 1-5 must fail against the pre-change
engine before the implementation lands. Test 6 is a regression guard for the
judgment-call exclusion and passes pre-change by design — it fails if a later
refactor moves `_preprocess` into the inference try block.

## Implementation sequence

1. Tests (1-5 red against the pre-change engine; 6 passes as a guard) → run →
   confirm the red/green split.
2. `app/ai/ai_engine.py` changes → run AI tests → green.
3. Full suite + `ruff check app tests` + `ruff format --check` (baseline at
   pick-up 2026-12-23: suite **432 passed**; repo-wide `ruff check .` and
   `ruff format --check --exclude docs .` clean — keep zero. The known
   intermittent `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::
   test_process_latency` fired once in the PM's first background run under
   concurrent reviewer load; reported by name, one isolated re-run recorded
   per protocol — never weakened, never edited).
4. Docs: D-014 + D-006 postscript + AI_ENGINE.md + TASKS.md.
5. Whole-branch independent review (QA), findings dispositioned, gates re-run.
6. Commit (feat + docs), push, PR, CI watch.

## Rollback

Single-commit revert of the feat commit restores today's behavior exactly (the
docs describe the shipped behavior and would be reverted with it or amended).
No config, dependency, or data migration involved.

## Definition of done

- AC1-AC5 green; full suite green; ruff check + format clean on changed files
  (zero new findings); existing latch/device pins unedited and green.
- D-014 in DECISIONS.md (top placement, D-006 amendment cited), AI_ENGINE.md
  and TASKS.md companions updated in the same MR.
- Independent whole-branch QA review passed; PR opened (never merged).