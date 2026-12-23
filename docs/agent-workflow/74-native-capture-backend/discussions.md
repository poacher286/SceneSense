# Discussion ledger — #74 native capture backend

Round 1: QA (scenesense-test) + Dev (scenesense-dev) reviewed the DRAFT spec
and plan independently, with executed evidence (dxcam 0.3.0 wheel source at
`/tmp/dxcam-inspect/extracted/dxcam`, repo greps, platform experiments). Both
returned: QA — "feasible, spec not yet fully testable, 3 blocking items";
Dev — "technically feasible, 2 amendments needed". One round was sufficient;
all blocking items were wording/seam-semantics fixes answerable without new
questions.

| Finding ID | Raised by | Description | Severity | PM response | Resolution | Doc reference | Status |
|---|---|---|---|---|---|---|---|
| QA CQ-1 | QA | `None` from `grab(new_frame_only=False)` is not confined to the first tick: dxcam `_recover_output` clears the cache (and may rewrite the region) on ACCESS_LOST/output change, so `None` can recur. "mss for that tick, DEBUG, no latch" would let a permanently-broken dxcam run forever unescalated — the silent-failure pitfall the spec itself cites. | Important | Accepted. Bounded escalation instead of first-None latch (avoids latching on a legitimate boot-grace None) and instead of DEBUG-forever. | FR7 rewritten: consecutive-None counter, ≤3 ticks → mss + DEBUG (counter resets on any success), >3 consecutive → ERROR once + latch to mss for the run. | spec FR7, edge cases | Resolved |
| QA CQ-2 / E-4 | QA | Catch scope for the mid-run latch unstated; fallback ticks must still `record_capture` or a broken dxcam looks *cleaner* in metrics. | Important | Accepted. | FR7 pins the catch scope to `except Exception` around only the `grab()` call (frame build/resize outside); FR6 restated: timer fires once per tick around whatever backend served, fallback ticks included; parity test covers fallback ticks. | spec FR6/FR7, plan test strategy | Resolved |
| QA CQ-3 | QA | "Identical metrics recording" imprecise — the two backends' measured work differs (mss: grab + np.array; dxcam: AcquireNextFrame + stage copy + process). | Minor | Accepted. | FR6 reworded: parity is timer placement + once-per-tick firing, not identical work. | spec FR6 | Resolved |
| QA CQ-4 | QA | Platform-guard predicate and ordering load-bearing but unstated (allowed-set first, then guard; guard must not fire for mss). | Important | Accepted. | FR3 pins the predicate `capture_backend == "dxcam" and platform.system() != "Windows"`; test matrix pins positive + negative cases. | spec FR3, plan tests | Resolved |
| QA CQ-5 | QA | Env-overlay path through the guard untested: `load()` re-validates after env, so env-set `dxcam` on non-Windows must raise; no planned test exercised it. | Important | Accepted. | Plan test matrix adds env-path guard tests (env `dxcam` on monkeypatched non-Windows → ConfigError; env invalid value → ConfigError). | plan test strategy | Resolved |
| QA E-1 | QA | Real `dxcam.create()` dedupes instances by (device, output, backend) ignoring region/color — a cached fake module would make the region assertion test the wrong object. | Minor | Accepted. | Plan requires a fresh fake per test recording `create()` kwargs. | plan test strategy | Resolved |
| QA E-2 / DEV-01 | QA + Dev | `monitor_index` semantics are NOT unchanged for dxcam: create() selects the primary output; region validation is bounded by the primary resolution; the mss dict has no DXGI devicename to map. Spec overclaimed. | Important | Accepted (both reviewers converge). Ruled the simple honest scope: dxcam attempted only when `monitor_index is None`; int index + dxcam → one WARNING + mss for the run. Mapping monitor_index→DXGI output rejected: unverifiable ordering assumption without a multi-monitor measurement environment (spike was single-monitor). | FR4 primary-only rule + WARNING; edge cases corrected; WARNING test added. Multi-monitor dxcam mapping stays out of scope. | spec FR4, edge cases | Resolved |
| QA R-1 | QA | Acceptance criterion 3 ("real ImportError path") not hermetically verifiable: dxcam is absent today but the plan's own acceptance step installs it into the dev venv, so an absence-dependent test flips green→red. | Important | Accepted. | Criterion 3 reworded: the ImportError branch forced hermetically (`sys.modules` injection or equivalent; QA picks the route). | spec acceptance 3, plan tests | Resolved |
| QA R-2 | QA | dxcam has import-time side effects (DXGI adapter enumeration, logging mutation) — the function-level-import rule must be an explicit FR with a regression test, not an NFR. | Important | Accepted. | New FR11 + `sys.modules` regression test in the matrix. | spec FR11, plan tests | Resolved |
| QA R-3 | QA | FR7–FR10 tests inherit the new DEFAULT_CONFIG key via deepcopy; must stay byte-identical and green. | Minor | Noted — no spec change. | Diff review verifies `test_performance_budget.py` byte-identity; adding a string key cannot move FR10's arithmetic (Dev DEV-08 confirmed). | plan DoD | Resolved |
| QA R-4 | QA | requirements-native.txt header should match the requirements-gpu.txt style. | Minor | Verified directly by PM (file read at plan time): `-r requirements.txt` + comment header pattern confirmed. | n/a | requirements-native.txt | Resolved |
| QA R-5 | QA | D-007 should mirror D-006 structure; honest BGRA caveat + PM re-measurement gate is right. | Minor | Agreed. | D-007 drafted after the acceptance run with measured numbers. | DECISIONS.md | Resolved |
| DEV-01 | Dev | (merged with QA E-2 above.) | Important | — | — | — | Resolved |
| DEV-02 | Dev | create() on the main thread / grab on the capture thread is an unmeasured COM shape (the spike ran one-shot from a standalone script); a threading surprise would latch silently to mss and read as a perf regression. dxgi's `_multithread_guard` is a no-op (winrt-only), so probably fine — but must be proven, not assumed. | Important | Accepted. | Plan step 4 + acceptance criterion 1: the run must prove the dxcam path was exercised — boot INFO line names the active backend (new FR4 requirement), zero fallback WARNING/ERROR lines, p50 recorded. | spec FR4, acceptance 1, plan step 4 | Resolved |
| DEV-03 | Dev | FR5 overclaims: BGRA pass-through verified (`color_mode = None`, no cvtColor, BGRA path doesn't even need opencv), but alpha is never written by dxcam and not guaranteed by DXGI; mss alpha is uniformly 255 here. Downstream unaffected (AI drops alpha; BGRA2BGR ignores it; AIEngine is the only Frame.image consumer — grepped). | Minor | Accepted. | FR5 softened: BGR channels 0–2 match; alpha unused downstream, not guaranteed. | spec FR5 | Resolved |
| DEV-04 | Dev | DPI: both mss and dxcam request `SetProcessDpiAwareness(2)`; mss runs first today, so dicts and regions share a coordinate space; dxcam's second call fails harmlessly (E_ACCESSDENIED, discarded). | Minor | Accepted. | Plan seam notes: mss constructed before any `dxcam.create()`; one-line comment in the seam. | plan data flow | Resolved |
| DEV-05 | Dev | `create()` cost (~0.1 s sleep + enumeration) and singleton behavior confirmed acceptable; SIGTERM cleanup verified in source. | Minor | Noted. | Boot-cost note added to spec performance expectations; D-007 mentions it. | spec perf | Resolved |
| DEV-06 | Dev | Static screen: `AcquireNextFrame(0)` never blocks; cached path copies ~33 MB/tick at 4K — acceptance numbers may shift vs the spike. | Minor | Accepted as a caveat. | Spec performance expectations note added; no design change. | spec perf | Resolved |
| DEV-07 | Dev | Latch race check: diagnostics run before the capture thread starts; one writer at a time; attribute assignment atomic — `self._dxcam = None` latch needs no lock. | — (no finding) | Noted. | Plan records the rationale. | plan data flow | Resolved |
| DEV-08 | Dev | Config guard cannot fire on Linux CI (default `mss`); env override works mechanically; 346-test baseline confirmed. | — (no finding) | Noted. | — | — | Resolved |
| DEV-09 | Dev | requirements-native.txt header + README should state the platform constraint (wheel is win_amd64). | Minor | Accepted, with a correction: PyPI hosts cp310–cp314 win_amd64 wheels (+sdist), so the note is "Windows x64, Python 3.10–3.14", not 3.12-only. | Plan row for requirements-native.txt updated. | plan | Resolved |

**Approval.** All Important findings resolved in the docs (no behavior left
ambiguous); no Criticals. QA confirms testability (criteria 1–5 all have a
stated verification route), Dev confirms feasibility. `SPEC: APPROVED` and
`PLAN: APPROVED` set 2026-12-23. Implementation may begin.

---

Round 2 (implementation-phase flags, ruled by the PM):

| Finding ID | Raised by | Description | Severity | PM response | Resolution | Doc reference | Status |
|---|---|---|---|---|---|---|---|
| DEV-10 | Dev (impl handback) | A dxcam `create()` that *returns* `None` (without raising) would leave `_dxcam = None` while the INFO line claimed "dxcam active" — a silent misreport. Dev flagged rather than improvised. | Minor | Accepted: a None return is a creation failure within FR7's stated intent ("import or camera-creation failure → WARNING + mss"). | One-line guard in `_init_dxcam` (commit e367526): None return → same WARNING + mss. QA test matrix includes the create()-returns-None shape. | capture.py `_init_dxcam` | Resolved |

**Acceptance run (PM, 2026-12-23, 4K dev machine, repo venv +
requirements-native.txt, throwaway harness `grab_latency.py`, 10 fps pacing,
20 warmup + 180 samples):** mss control grab p50 66.9 ms; dxcam BGRA grab p50
13.3 ms and 10.0 ms (two runs) — gate ≤20 ms cleared with margin; backend
INFO line present, zero fallback WARNING/ERROR lines in both dxcam runs.
Numbers recorded in D-007. No design defect found; QA test round in progress.

---

Round 3 (whole-branch review, fresh reviewer on the full diff e0c5de0..6bad50a;
verdict: **ready for PR** — zero Critical, zero Important, four Minor). PM
gate runs at HEAD: full suite 376 passed (the known intermittent
`tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency`
fired once in-suite and once in isolation, passed on the one recorded re-run —
reported by name, not touched); ruff check + format clean; FR7–FR10 file and
requirements.txt byte-identical.

| Finding ID | Raised by | Description | Severity | PM response | Resolution | Doc reference | Status |
|---|---|---|---|---|---|---|---|
| REV-M1 | Reviewer | Test module docstring asserted the dev machine's dxcam install state (and the reviewer's `pip show` evidence ran outside the repo venv, where dxcam is in fact installed — premise partly wrong, wording advice right). | Minor | Fixed: docstring now describes the injection route (R-1: `sys.modules["dxcam"]=None` forces the ImportError branch; fake for the happy path) without asserting machine state. | this commit | tests/unit/capture/test_native_backend.py | Resolved |
| REV-M2 | Reviewer | README cited only the spike figure (~17.2 ms); the acceptance run measured better (13.3/10.0). | Minor | Fixed: README sentence now cites ~13–17 ms with spike vs acceptance attribution. | this commit | README.md | Resolved |
| REV-M3 | Reviewer | requirements-native.txt missing trailing newline. | Minor | Fixed. | this commit | requirements-native.txt | Resolved |
| REV-M4 | Reviewer | `_init_dxcam(monitor_index)` re-passes a value available as ctor context. | Minor | Declined: passing it explicitly keeps `_init_dxcam` self-contained and mirrors how `get_monitor(monitor_index)` takes the value; no effect. | n/a | app/capture/capture.py | Closed (no change) |