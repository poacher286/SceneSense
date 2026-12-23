STATUS: APPROVED

# Plan: native capture backend (dxcam DXGI opt-in) (#74)

Spec: `docs/superpowers/specs/2026-12-23-native-capture-backend-design.md`.
Ledger: `docs/agent-workflow/74-native-capture-backend/discussions.md`.

## Technical solution

One new config key, one seam method, one fallback latch, one new requirements
file, docs + D-007. No new modules, no new threads, no changes to the capture
loop or the Frame contract.

### Affected modules

| File | Change | Owner |
|---|---|---|
| `requirements-native.txt` | new: `-r requirements.txt` + `dxcam==0.3.0`, comment header styled after `requirements-gpu.txt` (install line, **Windows x64 + Python 3.10–3.14** note — the wheel is `cp310`–`cp314 win_amd64` only, Dev DEV-09; primary-monitor-only note; CI note) | dev |
| `config/loader.py` | `DEFAULT_CONFIG`: `"capture_backend": "mss"` top-level (next to `capture_max_side`); `_validate`: allowed-set check + non-Windows guard (`platform.system()`, new stdlib import) | dev |
| `config.yaml` | `capture_backend: "mss"` with sync comment (QA-08 test enforces) | dev |
| `app/capture/capture.py` | seam: `backend="mss"` ctor param; dxcam creation + region mapping in `__init__`; `_grab_image()` helper replacing lines 55–58; latched fallback per spec FR7 | dev |
| `app/bootstrap.py` | `initialize_capture()` passes `backend=self.config.get("capture_backend", "mss")` | dev |
| `tests/unit/config/*`, `tests/unit/test_capture.py` (or new `tests/unit/capture/test_native_backend.py` — QA's call, tests/ is QA-owned) | FR9 test matrix | QA |
| Docs: `CONFIGURATION.md`, `SCREEN_CAPTURE.md`, `PERFORMANCE.md`, `DECISIONS.md` (D-007), `README.md`, `docs/development/TASKS.md` | FR10 | dev |

Untouched: `requirements.txt`, `.github/workflows/ci.yml`,
`tests/integration/test_performance_budget.py`, `app/ai/ai_engine.py`,
`app/bootstrap.py::_capture_loop`, calibration directory.

### Data flow (dxcam path)

`ScreenCapture.__init__(backend="dxcam")` → (primary-monitor check:
`monitor_index is None`, else WARNING + no dxcam) → function-level
`import dxcam` → `dxcam.create(region=(left, top, left+width, top+height),
output_color="BGRA")` from the already-selected mss monitor dict → stored as
`self._dxcam` (grabbed only on the capture thread; created on the main thread
before it starts — safe, Dev DEV-07: one writer at a time, plain attribute
assignment; the unmeasured create-main/grab-capture-thread COM shape is
covered by the acceptance check, DEV-02) → one INFO line naming the active
backend. Per tick `capture_once()` → `self._dxcam.grab(new_frame_only=False)`
→ BGRA NumPy array (4ch; BGR channels match `np.array(screenshot)`, alpha
unused downstream) → same `record_capture` timing, same resize, same `Frame`.
Failure classes per spec FR7: creation/import failure → WARNING +
`self._dxcam = None` (mss for the run); mid-run raise → ERROR once + latch
`self._dxcam = None` (catch scope: only the `grab()` call); consecutive-None
counter — ≤3 None ticks → mss + DEBUG (counter resets on success), >3 →
ERROR once + latch. Implementation notes: mss `self.sct` is constructed
unconditionally as today, **before** any `dxcam.create()` (both libraries
request the same DPI awareness level; mss-first keeps the monitor dict and
the dxcam region in one coordinate space — Dev DEV-04); latch by attribute
assignment needs no lock; dxcam's `create()` singleton key excludes region —
one `ScreenCapture` per run is the contract (Dev DEV-05).

### Config changes

`capture_backend` is a top-level string leaf: env override
`SCENESENSE_CAPTURE_BACKEND` comes free from the existing mechanical rule
(string default → verbatim, then `_validate`). Validation order: allowed set
first, then platform guard — both raise `ConfigError` naming
`capture_backend`. The platform check reads `platform.system()` at validation
time so tests can monkeypatch it.

### Test strategy (QA-owned)

- Fake dxcam module injected via `sys.modules["dxcam"]` (D-006 fake-torch
  precedent) — **fresh per test**, recording `create()` kwargs and returning a
  new stub camera each call (QA E-1: the real `create()` dedupes by
  (device, output, backend) ignoring region/color). Assert: BGRA 4ch frames,
  `create()` called with the monitor-derived region and `output_color="BGRA"`,
  `record_capture` fires once per tick for both backends **including fallback
  ticks** (QA CQ-3/E-4), creation-failure fallback (WARNING, mss frames),
  mid-run raise (ERROR once — no spam over several ticks — then mss),
  consecutive-None escalation (≤3 grace ticks serve mss without latch; 4th
  consecutive None → ERROR + latch; a success resets the counter), and
  non-primary `monitor_index` + dxcam → WARNING + mss (FR4).
- ImportError branch forced hermetically (QA R-1 — never rely on dxcam's
  absence; the dev machine has it after the acceptance install): e.g.
  `monkeypatch.setitem(sys.modules, "dxcam", None)` or a fake whose import
  path raises — QA picks the route; the assertion is WARNING + mss frames.
- `sys.modules` regression (FR11): after a default (`mss`) `ScreenCapture` +
  `capture_once`, `"dxcam" not in sys.modules`.
- Config: default is `"mss"`; `"dxcam"` accepted on Windows (monkeypatched);
  invalid value → ConfigError naming key + allowed values; `dxcam` on
  non-Windows → ConfigError naming key + reason (predicate pinned, QA CQ-4);
  `SCENESENSE_CAPTURE_BACKEND` env override; **env-path guard tests** (QA
  CQ-5: env `dxcam` on monkeypatched non-Windows → ConfigError via the
  post-env re-validation; env invalid value → ConfigError); config.yaml sync
  test stays green.
- Regression: FR7–FR10 untouched and green; full suite (346 + new) green;
  repo-wide ruff clean (current baseline is clean — zero new findings).

### Implementation sequence

1. dev: `requirements-native.txt` + config key + validation (+ sync yaml).
2. dev: capture seam + fallback + bootstrap wiring.
3. QA: test matrix (may start from the approved spec; final run after dev).
4. Both: full suite + ruff; PM runs the 4K acceptance measurement
   (`capture_backend: dxcam` via env override against the repo venv with
   `requirements-native.txt` installed) and records numbers in D-007. The run
   must prove the dxcam path was exercised: backend INFO line present, zero
   fallback WARNING/ERROR lines, grab p50 recorded (Dev DEV-02 — a silent
   latch would show ~60 ms and read as a perf regression); mss control in the
   same session alongside.
5. dev: docs + D-007 + TASKS.md.

### Rollback

Reverting the PR fully restores today's behavior: the key is additive (default
`mss`), `requirements.txt` is untouched, and no shipped code path changes for
`capture_backend: mss` (the seam's mss branch is the current lines 55–58 moved
behind one branch). No data migration, no state.

### Definition of done

Spec acceptance criteria 1–5 met; suite + lint green; D-007 and docs updated;
FR7–FR10 file byte-identical to main.

## Verification facts (checked at plan time, not from memory)

- dxcam 0.3.0 wheel (cp312, win_amd64) source: `ColorMode` includes `"BGRA"`;
  cv2 processor sets `color_mode = None` for BGRA (pass-through — DXGI staging
  is natively BGRA); `grab(region=None, new_frame_only=False)` one-shot returns
  the cached frame when no new one exists, `None` before the first success;
  `create()` dedupes instances per (device, output, backend); core deps are
  `comtypes` + `numpy` (extras not needed).
- Repo venv: Python 3.12.10 (cp312 wheel applies), numpy 2.2.6 pinned.
- Baselines on main @ e0c5de0: 346 tests pass; `ruff check .` clean.