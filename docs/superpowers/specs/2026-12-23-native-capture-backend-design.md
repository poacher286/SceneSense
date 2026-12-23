STATUS: APPROVED

# Native capture backend: dxcam DXGI opt-in at the capture seam (#74)

> **Date:** 2026-12-23
> **Module:** `capture`, `config`
> **Origin:** issue #74 (Part A promotion of #64; owner decision 2026-12-23, D-006
> opt-in pattern). Grounding: the slice-A spike record on #64 (2026-12-23) and
> `docs/development/ISSUE-64-SCOPE.md` §2.2/§2.3/§4/§5.

## Objective

Add a Windows-only, opt-in DXGI capture backend (dxcam) behind the existing
capture seam, with mss as the unchanged default and graceful fallback to mss on
failure. The default install, CI, and pacing semantics must behave exactly as
today.

## Problem statement

The shipped mss/GDI grab is the largest single pipeline stage on GPU installs:
measured p50 **60.6 ms at 4K** (ISSUE-64-SCOPE §1, reproduced 2026-12-23),
missing the <50 ms stage target in `SCREEN_CAPTURE.md`. The 2026-12-23 spike
measured dxcam 0.3.0 **dxgi-sync at p50 17.21 ms** (3.5x wall-clock, ~14%
margin under the <=20 ms promotion gate) with a passing correctness matrix
(pixel-equality vs mss at the noise floor, channel order, no DDA flip, physical-
pixel coordinate agreement at 150% DPI). The owner accepted the Windows-scoped
opt-in shape (§5.2). What is missing is the implementation: backend seam, config
key, fallback, tests, and the D-007 decision record.

## User scenarios

1. **Default user (unchanged):** installs `requirements.txt`, runs the app. No
   `capture_backend` key anywhere → mss backend, byte-identical behavior to
   today. CI (Linux) likewise never sees dxcam.
2. **Opt-in Windows user:** runs `pip install -r requirements-native.txt`, sets
   `capture_backend: dxcam` in `config.yaml`/`config.local.yaml` (or
   `SCENESENSE_CAPTURE_BACKEND=dxcam`). Grabs drop from ~60 ms to ~17 ms at 4K.
3. **Opt-in user without the dependency (or on a machine where DDA fails):**
   requests `dxcam`, import/creation fails → one WARNING, mss serves the run.
   A hard mid-run failure or a persistently None-returning backend → one
   ERROR, latched fallback to mss for the run. The pipeline never dies because
   of the backend (CLAUDE.md pitfall #5: no silent failures — every fallback
   is logged, and the boot INFO line names the backend that actually serves).
4. **Linux/macOS user who sets `capture_backend: dxcam`:** boot fails fast with
   a `ConfigError` naming the key and the reason (dxcam is Windows-only) — a
   clear message, not a runtime mystery.

## Functional requirements

- FR1: `requirements-native.txt` exists (D-006 pattern: `-r requirements.txt`
  header comment + pins); pins `dxcam==0.3.0`. `requirements.txt` untouched.
  CI installs neither.
- FR2: New top-level config key `capture_backend`, default `"mss"`, allowed
  values `{"mss", "dxcam"}`. `DEFAULT_CONFIG` and `config.yaml` stay in sync
  (QA-08 test). Env override `SCENESENSE_CAPTURE_BACKEND` works via the
  existing mechanical leaf rule (string default → verbatim coercion, then
  validation).
- FR3: Validation: any value outside the allowed set raises `ConfigError`
  naming the key path, the allowed values, and the got value. Platform guard,
  predicate pinned (QA CQ-4): `capture_backend == "dxcam" and
  platform.system() != "Windows"` → `ConfigError` naming the key and the
  reason; it never fires for `"mss"`, and it runs on both validation passes
  (YAML merge and post-env-overlay), so an env-set `dxcam` on non-Windows is
  caught too (QA CQ-5).
- FR4: Backend seam inside `ScreenCapture`: when the backend is `dxcam` **and
  `monitor_index is None`** (primary monitor), create one dxcam camera at
  construction — `dxcam.create(region=(left, top, left+width, top+height),
  output_color="BGRA")` from the selected mss monitor dict (physical pixels;
  coordinate agreement verified in the spike at 150% DPI; both libraries
  request the same process DPI awareness, so the dicts share a coordinate
  space — mss is constructed first, as today). **Primary-only rule:** dxcam
  cannot address a non-primary output (its region validation is bounded by the
  primary output's resolution and the mss dict carries no DXGI devicename to
  map), so a non-`None` `monitor_index` with `capture_backend: dxcam` → one
  WARNING ("dxcam captures the primary monitor only; monitor_index requires
  mss") + mss for the run. Per tick, `grab(new_frame_only=False)` (one-shot
  dxgi-sync shape — no `start()`, no ring buffer, no extra thread). On
  successful construction, one INFO line names the active backend so a run log
  always shows which backend served it (acceptance depends on this; Dev
  review DEV-02).
- FR5: Color contract: the Frame image stays **4-channel BGRA** for both
  backends. dxcam's DXGI staging texture is natively BGRA
  (`DXGI_FORMAT_B8G8R8A8_UNORM`) and its processor passes BGRA through with no
  conversion (verified in the dxcam 0.3.0 wheel source: `color_mode = None`
  for BGRA; the BGRA path does not even need opencv). BGR channels 0–2 match
  `np.array(mss screenshot)`; the alpha channel is **not guaranteed** by DXGI
  (dxcam never writes it; mss yields uniform 255 here) and is unused
  downstream (`AIEngine._preprocess` drops it, `_save_debug_image` BGRA2BGR
  ignores it) — verified by grep that `AIEngine` is the only `Frame.image`
  consumer. This ruling replaces the issue's open "RGB-vs-BGRA mapping"
  question.
- FR6: `CaptureMetrics` parity, stated precisely: the capture timer fires
  **exactly once per tick around the backend grab** (whatever backend served
  that tick), and the resize bucket is untouched. Fallback ticks (None or
  failure) are still timed and recorded — a broken dxcam must not make the
  metrics look *cleaner* than a healthy one. Parity is in timer placement and
  once-per-tick firing, not in identical measured work.
- FR7: Fallback (latched, per run), with the catch scope pinned: an
  `except Exception` wrapping **only** the `self._dxcam.grab(...)` call (frame
  construction and resize stay outside it).
  - dxcam import or camera-creation failure → one WARNING + mss for the run.
  - `grab()` raising mid-run → one ERROR + latch to mss for the run.
  - `grab()` returning `None`: a **consecutive-None counter** — up to 3
    consecutive None ticks serve mss with a DEBUG log (boot grace; dxcam's
    one-shot grab is non-blocking and legitimately returns the cached frame or
    None before the first success); a successful frame resets the counter;
    **more than 3 consecutive Nones → one ERROR + latch to mss for the run.**
    This covers both the permanently-`None` backend and post-recovery None
    (dxcam's `_recover_output` clears its cache and may rewrite the region),
    without latching on a single transient (QA CQ-1).
  - Transient DXGI errors are handled inside dxcam (`core/dxgi_errors.py`,
    progressive-wait retries mirroring Microsoft's DDA sample — spike code
    review); the seam does not re-implement them.
- FR11: The `dxcam` import is **function-level only** (inside the construction
  path, never module level — dxcam enumerates DXGI adapters and mutates
  logging config at import). A default (`mss`) `ScreenCapture` must never put
  `"dxcam"` in `sys.modules`; pinned by a regression test.
- FR8: Pacing is unchanged: `capture_once()` keeps its current shape and the
  SS-010 deadline loop in `bootstrap.py` is untouched. FR7–FR10 in
  `tests/integration/test_performance_budget.py` stay green and untouched.
- FR9: Tests (CI/Linux, dxcam never installed or imported): fake dxcam module
  via `sys.modules` (D-006 fake-torch precedent) — **a fresh fake per test,
  recording `create()` kwargs and returning a new stub each call** (dxcam's
  real `create()` dedupes by (device, output, backend) ignoring region/color;
  a cached fake would test the wrong object — QA E-1). Coverage: dxcam path
  returns BGRA frames + `create()` called with the monitor-derived region and
  `output_color="BGRA"`; metrics parity (timer fires once per tick for both
  backends, fallback ticks included); creation-failure fallback (WARNING +
  mss, ImportError branch forced hermetically); mid-run raise (ERROR once,
  latch, no spam over subsequent ticks); consecutive-None escalation (3-tick
  grace then ERROR + latch; success resets the counter); non-primary
  `monitor_index` → WARNING + mss. Config tests: default value, invalid value,
  non-Windows guard (monkeypatched platform), env override, env-path guard,
  `sys.modules` regression (default capture never imports dxcam — FR11).
- FR10: Docs: `CONFIGURATION.md` (Current State + Environment Variables
  example), `SCREEN_CAPTURE.md` and `PERFORMANCE.md` latency notes with the
  promoted numbers, **D-007** in `docs/DECISIONS.md` (spike verdict + opt-in
  acceptance, styled after D-006/D-004 records), README install section beside
  the `requirements-gpu.txt` block.

## Non-functional requirements

- Opt-in run on the 4K dev machine reproduces grab p50 <= 20 ms (acceptance
  re-measurement, recorded in the D-007 entry / PR).
- Default install behavior bit-identical: no new module-level imports in
  `app/` (dxcam imported function-level only), no config-default change beyond
  the new key, no CI dependency change.
- Fallback paths log once (no error spam at 10 fps).
- Full suite + repo-wide ruff green (current baseline: 346 passed, ruff clean).

## Acceptance criteria

1. `capture_backend: dxcam` + `requirements-native.txt` installed on the 4K dev
   machine → opt-in run shows grab p50 <= 20 ms, **and the run log proves the
   dxcam path was exercised** (backend INFO line present, zero fallback
   WARNING/ERROR lines) — a silent latch to mss would otherwise masquerade as
   a perf regression (Dev DEV-02). Same-session mss control recorded
   alongside.
2. Default config (`mss`) → existing capture tests pass unchanged; full suite
   green; lint clean.
3. Requesting `dxcam` where the import fails falls back with a logged warning —
   unit-tested by forcing the ImportError branch hermetically (e.g.
   `sys.modules` injection), **not** by relying on dxcam's absence: the dev
   machine has it installed after the acceptance step (QA R-1).
4. `dxcam` + non-Windows platform → `ConfigError` at boot naming key and
   reason (unit-tested via platform monkeypatch).
5. D-007 lands in `docs/DECISIONS.md`; FR7–FR10 file untouched.

## Error handling

See FR7. Additional: `dxcam.create()` may return an existing camera instance
with a WARNING if one already exists for the device/output (upstream singleton
behavior) — accepted as-is, not our concern to manage (one ScreenCapture per
run). No teardown path is added: `ScreenCapture` has none today, mss's `sct` is
never closed either, and dxcam 0.3.0 installs its own SIGTERM cleanup; process
exit reclaims the DXGI objects. Recorded as a known limitation, not a defect.

## Edge cases

- `None` ticks: bounded by the FR7 consecutive-None rule (3-tick grace, then
  ERROR + latch) — never DEBUG-forever.
- Monitor selection: dxcam is attempted **only** when `monitor_index is None`
  (primary). dxcam cannot address a non-primary output — its region validation
  is bounded by the primary output's resolution, and the mss monitor dict
  carries no DXGI devicename to map (QA E-2 / Dev DEV-01). With an int
  `monitor_index` and `capture_backend: dxcam`: one WARNING + mss for the run.
  Multi-GPU/multi-output dxcam mapping stays out of scope.
- Resolution change / hot-plug / ACCESS_LOST mid-run: dxcam's internal
  recovery handles the transient classes (cited, spike code review); anything
  that still raises hits the FR7 latch.
- HDR: not verified in the spike environment; same caveat as mss path. No new
  promise.
- eFSE guidance unchanged (ISSUE-64-SCOPE §2.1): DDA is blind to true
  exclusive-fullscreen exactly as GDI is. No doc touched by this PR may imply
  otherwise.

## Privacy / security

No new data collection: the backend changes how pixels are read from the
already-observed display; nothing new leaves the machine, nothing new is
stored. dxcam/comtypes are PyPI-pinned like every other dependency.

## Performance expectations

- Grab p50 at 4K: ~17 ms (spike, dxgi-sync RGB/BGR rows) vs 60.6 ms mss. The
  BGRA pass-through mode skips dxcam's internal cvtColor entirely, so it should
  land at or below the measured rows — to be confirmed by the acceptance run,
  not assumed.
- CPU trade-off recorded, not blocking (spike): ~0.052 vs ~0.024 CPU-s/frame
  (GPU→CPU conversion, partly multithreaded via OpenCV); ~0.5 vs ~0.24 core at
  10 fps. ISSUE-64-SCOPE §5.3 (owner) remains open; this PR makes no CPU
  promise.
- Opt-in boot costs ~0.1–0.5 s extra (dxcam's `create()` sleeps 100 ms by
  design + adapter enumeration); the default path pays nothing.
- Static-screen caveat (Dev DEV-06): dxcam's cached-frame path copies the
  frame (~33 MB at 4K) per tick when the screen is unchanged — the acceptance
  numbers may shift slightly with screen activity vs the spike.

## Out of scope

- #64 Part B (dynamic capture FPS) — pending owner.
- winrt/WGC backend, D3DShot, rustcam (measured-rejected or archived).
- True-eFSE capture paths; macOS/Linux native capture.
- The `mss.mss()` deprecation tidy at `capture.py:7` (separate future minor).
- dxcam threaded/ring-buffer capture mode (`start()`), HDR support, multi-GPU
  device selection.
- Settings-UI surface for the new key (YAML/env only, like `ai_model`).

## Risks

- dxcam 0.3.0 is a new-generation API vs the candidate-table figures; mitigated
  by pinning the validated version and by the fallback (worst case: opt-in run
  behaves like today's mss).
- BGRA mode unmeasured in the spike (RGB/BGR measured): acceptance run on the
  dev machine is the gate; if BGRA somehow regresses past 20 ms, the fallback
  to `output_color="BGR"` + seam conversion is the recorded alternative.
- DXGI acquisition can block longer than mss under unusual display states; the
  SS-010 loop already absorbs overruns by skipping (pacing unchanged).

## Approaches considered

1. **Chosen — dxcam one-shot `grab(new_frame_only=False)`, `output_color="BGRA"`,
   latched mss fallback.** Zero downstream change (Frame contract stays BGRA;
   dxcam's BGRA mode is cvtColor-free pass-through per the 0.3.0 wheel source),
   pacing untouched (grab stays synchronous inside `capture_once`), and the
   measured dxgi-sync shape is exactly what cleared the promotion gate.
2. **dxcam threaded mode (`start(target_fps=...)` + ring buffer).** Rejected:
   adds a background capture thread and a second timing domain; the issue
   pins "one call per poll tick", pacing semantics are frozen (FR7–FR10), and
   the spike measured the one-shot shape, not this one.
3. **BGR output + seam conversion to BGRA (or redefining the Frame contract to
   3-channel).** Rejected: BGR needs a per-frame cvtColor at the seam (the
   spike showed conversion cost is nonzero even if "cost-neutral" between RGB
   and BGR requests), and changing the Frame contract would touch
   `AIEngine._preprocess` and the debug-save path — more code, more risk, for
   zero benefit over pass-through BGRA.
4. **mss default + dxcam auto-probe (no config key).** Rejected: hides the
   capability behind magic, violates the D-006 opt-in precedent (explicit,
   documented install + explicit choice), and makes the non-Windows guard a
   runtime surprise instead of a boot-time ConfigError.

## Open questions

None blocking. (§5.3 CPU-coexistence priority stays the owner's; not needed
for this scope.)