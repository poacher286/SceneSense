# Findings ledger — issue #29 coverage subtask (test coverage gate)

Feature ID: 29
Round 1: QA (`scenesense-test`) and Dev (`scenesense-dev`) reviewed the DRAFT spec and plan
independently, in parallel.

## Round 1

| ID | Raised by | Description | Severity | PM response | Resolution | Doc reference | Status |
|----|-----------|-------------|----------|-------------|------------|---------------|--------|
| QA-01 / F-03 | QA + Dev | The known intermittent `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency` fails far more often under coverage (QA measured 2/2 with `--cov` vs 0/2 without; Dev saw it once; PM saw it 2 of 3 runs), because the coverage tracer is active during a sub-millisecond assertion. A red CI run on this PR may therefore be unrelated to coverage. | Important (blocking) | Accepted. The rule "never silently fix the intermittent" stands, so the change is a documented disposition, not a fix. | Spec gains an explicit disposition: a failure of that test on the coverage-enabled CI run is a known flake, not a coverage regression; read the coverage line from the log, do not retry-until-green, do not touch the test. Plan DoD updated to "coverage number read from the run". Test left untouched. | spec: Edge cases + Risks; plan: Test strategy 4, Definition of done | Resolved (doc) |
| QA-02 / F-01 | QA + Dev | The rationale for putting the threshold on the CLI was factually wrong: pytest-cov does **not** strip `fail_under` from config (`plugin.py:270-271` reads it when `--cov-fail-under` is absent). My warning came from placing `fail_under` under `[run]`; under `[report]` it is honoured and enforced. The false claim was already written into `.coveragerc`, spec and plan. | Important (blocking) | Accepted — verified independently and reproduced (temp rc with `[report] fail_under = 99` fails the run; `[run] fail_under = 99` warns and passes). The CLI choice stands, but for the real reason. | Rationale rewritten in spec (Approaches A), plan (Configuration changes) and `.coveragerc` header: `[report] fail_under` would fire on every local partial run, which FR6/NFR2 forbid. Corollary recorded: do not add `fail_under` to `[report]` later. | spec: Approaches A; plan: Configuration changes; `.coveragerc` header | Resolved |
| QA-03 | QA | `source = app` silently excludes the root-level `config/` package (231 stmts, 97% covered) while the docs would present the number as project coverage: 1341 of ~1572 production statements measured. | Important | Accepted. `config/loader.py` is production code changed as recently as PR #44 and it is 97% covered; leaving it out would understate and under-protect. | `source = app, config`. Re-measured: 1572 stmts / 146 missed / **90.71%** — still clears the chosen threshold with more headroom. | spec: FR2, Approaches A, Problem statement; plan: `.coveragerc` block; `.coveragerc` | Resolved |
| QA-04 | QA | `coverage` pinned in CI but not in `requirements.txt` — the two declarations disagree in kind. | Minor | Accepted. | One line added to the plan stating why: `requirements.txt` follows the repo's existing convention of pinning direct deps only; CI pins the transitive `coverage` too because that subset pins everything it installs. | plan: Dependency versions | Resolved (doc) |
| QA-05 | QA | NFR3 says "no new runtime dependency" but `requirements.txt` is the app install file per CLAUDE.md. | Minor | Accepted as a wording fix. | NFR3 reworded: test-only package, never imported by `app/`; precedent `ruff==0.17.5` already in the file. | spec: NFR3 | Resolved |
| QA-06 | QA | The ci.yml subset comment (lines 39-44) and the step name "Unit tests" go stale. | Minor | Accepted. | Plan updated: comment names `pytest-cov`/`coverage`; step renamed "Unit tests + coverage". | plan: Affected files, sequence 3 | Resolved (doc) |
| QA-07 / F-04 | QA + Dev | `docs/implementation/TESTING.md:773` documents `pytest --cov=src --cov-report=html`; there is no `src/`, and the `html` report contradicts the out-of-scope list. | Minor | Accepted (Dev verified it fails loudly, not inertly). | AC7 explicitly includes correcting that line to the real command. | spec: AC7; plan: Documentation changes | Resolved (doc) |
| QA-08 | QA | AC5 should say "full-suite run from the repo root"; a subset run reads as a false negative. | Minor | Accepted. | AC5 reworded. | spec: AC5 | Resolved |
| F-02 | Dev | `app/ui/*` matches only one directory level (`*` does not cross separators); a future `app/ui/widgets/` would silently re-enter the measured set with tests skipped in CI. | Minor | Accepted. | `app/ui/**`. | `.coveragerc` | Resolved |
| F-05 | Dev | Pinning `pytest-cov` only in `requirements.txt` matches existing convention. | Informational | Noted; see QA-04. | — | plan | Closed |
| F-06 | Dev | Local/CI equivalence verified: `--ignore=tests/unit/ui` gives identical 1341/140/89.56%; `tests/unit/ui/test_settings_window.py` is the only `importorskip` in the suite. | Informational | Noted; supports threshold headroom. | — | spec: Risks R2 | Closed |
| F-07 | Dev | Gate is live and fails closed (`--cov-fail-under=99` → exit 1; report failure → total 0). `.coveragerc` is not gitignored. | Informational | Noted; used as the negative check in the plan. | — | plan: Test strategy 2 | Closed |

## Round 2

Round 2 was dispatched to both reviewers after the rationale rewrite, the `config` scope
change and the flake disposition. Scope: confirm the three resolutions and the new
numbers; no fresh scope. Both independently re-measured 1572 stmts / 146 missed / 90.71%
and re-verified CI equivalence under the new scope.

| ID | Raised by | Description | Severity | PM response | Resolution | Doc reference | Status |
|----|-----------|-------------|----------|-------------|------------|---------------|--------|
| QA-09 | QA | Merge-path gap: FR3 says branch protection requires `test`, the disposition forbade retry-until-green, and nothing said how the PR merges when the flake reddens the job. | Important | Accepted. | Exactly one workflow re-run is permitted, recorded in the PR conversation, coverage number read from the run that passed; no threshold or test edits, no second re-run. | spec: Edge cases (latency disposition) | Resolved |
| QA-10 | QA | "which FR6 and NFR2 forbid" is a non-sequitur — neither clause is about a `[report] fail_under`. | Minor | Accepted. | Citation dropped from spec Approach A and the plan; the partial-local-run reason stands on its own. | spec: Approaches A; plan: Configuration changes | Resolved |
| QA-11 / F-08 | QA + Dev | Stale text contradicting the final config: spec AC3 and Objective still said `source = app` / coverage "of `app/`". | Minor | Accepted. | Both now say `app, config` / "production packages (`app/`, `config/`)". | spec: Objective, AC3 | Resolved |
| QA-12 | QA | Plan rationale for `requirements.txt` was false: the file is a full freeze (pins transitive packages), and `pytest` itself was missing from it. | Minor | Accepted; verified (`pytest` absent, ~25 transitive pins present). | Rationale corrected. Decision: add `pytest-cov==7.1.0` **and** the missing `pytest==9.2.0` — a freeze declaring a plugin but not its framework is not truthful. CI is unaffected (it installs its own pinned subset). | plan: Dependency versions, Affected files; `requirements.txt` | Resolved |
| QA-13 | QA | Coverage compares with zero decimal precision (`coverage/results.py`), so the effective floor is ~86.5%, and "never lower the threshold" has no enforcement beyond review. | Minor | Accepted as documentation only. | Precision note added to spec R5; the review requirement stays the enforcement (R1). No machinery added — out of scope for a tooling change. | spec: R1, R5 | Closed |
| F-09 | Dev | Round-2 verdict: `.coveragerc` verified against coverage 7.18 source (`prep_patterns`, `G2RX_TOKENS`): `app/ui/**` matches any depth and Windows separators; `GlobMatcher` checks confirmed. Gate fails closed. No inert-gate or local/CI divergence flaw found. | Informational | Noted. | — | plan: Configuration changes | Closed |

Round 2 verdicts: QA — "confirm testability, approve", conditional on QA-09..QA-12 (all
mechanical doc edits, applied and re-read). Dev — "technically feasible and safe to
implement as written", conditional on the same doc corrections.

## Gates

**Dev gate (passed).** No `app/` or `tests/` files changed (verified by `git status`); the
diff is one new config file, one CI step, one dependency file, three docs. `ruff check app
tests` still reports the 83-finding pre-existing baseline — zero new findings (no Python
source changed). No secrets, no debug code, no unrelated edits; `report.html` (the user's
untracked file) untouched and uncommitted. Executed: CI command locally
(`--cov --cov-report=term-missing --cov-fail-under=87`) → `Required test coverage of 87%
reached. Total coverage: 90.71%`; negative check `--cov-fail-under=99` → exit 1;
`python -m pytest -q -p no:cacheprovider` (no coverage) → 322 passed, matching the suite
baseline; `.github/workflows/ci.yml` re-parsed with PyYAML after editing.

**QA gate (passed).** Required scenario (coverage measured, enforced, wired into CI,
reproducible locally) implemented and executed; full-suite regression green (322 passed);
local/CI equivalence evaluated (QA-11/F-06 re-verified under the final scope: identical
1572/146 with and without `tests/unit/ui`); coverage "meaningful" — the number is real
because `source` is committed and the gate fails closed (F-07). Critical findings: none
raised; QA-01/QA-09 (the flake disposition) resolved in the spec. Execution evidence is in
the Dev gate line above and in the PR.

**Delegation note (deviation, recorded).** The pipeline delegates implementation to
`scenesense-dev` (owns `app/` + docs) and `scenesense-test` (owns `tests/`). This change
touches neither `app/` nor `tests/` — it is a config file, a CI step, a dependency line and
docs — so the PM applied the approved plan directly rather than paying a round trip for a
~15-line diff. Both reviewers had already read and approved the exact text being applied.

**PM gate (passed).** Implementation matches the approved spec AC1-AC7; the only deviation
from the original draft (measuring `config/` as well as `app/`) came from review and is
recorded above and in the spec; knowledge/docs updated (`docs/implementation/TESTING.md`
Coverage Gate section, `docs/development/TASKS.md` §12); QA approval is independent of the
implementation; no unresolved criticals.

## Whole-branch review (step 7)

One fresh reviewer on the whole branch diff (`git diff main...feat/test-coverage-ci`,
single commit 4eac662), dispatched before the PR was opened. Verdict: **approve**, no
Critical and no Important findings. Verified independently: both `>-` YAML blocks fold to
the intended commands; the gate fails closed (`--cov-fail-under=99` on a subset exits 1);
the real CI run (49341979079, ubuntu-latest) reports `316 passed, 1 skipped`,
`TOTAL 1572 143 91%`, `Required test coverage of 87% reached. Total coverage: 90.90%` with
no `app/ui` or `app/main.py` rows and `config/loader.py` measured; local reproduction
90.71%; ruff baseline unchanged at 83; `report.html` untracked and uncommitted; the diff
touches nothing under `app/` or `tests/`.

Minors recorded, none actioned:

- M-1: missing trailing newline in `.coveragerc` and the three new docs files. Cosmetic;
  fixing it would need a second commit (history rewrite is off the table), so it is left.
- M-2: commit trailer follows the repo convention (`Co-Authored-By: Claude Code`) rather
  than the newer model-specific line. Deliberate.
- M-3: stale `zz_probe*.pyc` files in `tests/unit/ui/__pycache__/` from earlier sessions
  predate this branch, are untracked and inert. Left alone — not this PR's scope.

No TDD fix pass was needed: there were no Critical or Important findings.

PR: https://github.com/poacher286/SceneSense/pull/45 (opened as draft to collect CI
evidence, marked ready once the CI run was green and the review returned clean).
---

# Findings ledger — issue #29 REMAINING subtasks (hardware simulation + performance tests)

Feature ID: 29 (continuation; the coverage subtask above shipped in PR #45)
Spec: `docs/superpowers/specs/2026-12-15-issue29-sim-perf-tests-design.md`
Plan: `docs/superpowers/plans/2026-12-15-issue29-sim-perf-tests.md`
Branch: `feat/issue29-sim-perf-tests` (base main @ bab58dd)

Round 1: QA (`scenesense-test`) and Dev (`scenesense-dev`) reviewed the DRAFT spec and plan
independently, in parallel. Both were required to produce experiment evidence (command +
output) for every mechanism claim.

## Round 1 — Dev (`scenesense-dev`)

Verdict: conditionally feasible. Approach A (test-side `SimulatedTransport` subclasses, zero
`app/` changes) verified sound; FR9 measured end-to-end at ~0.24 s vs the 0.5 s budget
(~2.1× margin) under plain and coverage-traced runs; baseline suite confirmed `322 passed
in 16.13s`; estimated added wall time ~4-5 s (inside NFR4).

| ID | Raised by | Description | Severity | PM response | Resolution | Doc reference | Status |
|----|-----------|-------------|----------|-------------|------------|---------------|--------|
| F-01 | Dev | The "strict sim raises on unexpected message" fail-loud mechanism cannot fail a test: the controller's `_write` catches `ValueError` as a dead port and `_run` swallows the rest, so a raise becomes a silent disconnect (Dev experiment: strict raise produced warnings + disconnect, not a failure). Also an internal inconsistency: the plan's `_on_other` default acks unknown types while the spec said "raise on unexpected type". | Important (blocking) | Accepted — the experiment is conclusive. | Sims **record** violations in `strict_errors` (unparsable lines, non-str ids); every scenario asserts `strict_errors == []`. `_on_other` default = ack (canned behaviour), consistency restored. | spec: Error handling; plan: Task 1 pinned decisions | Resolved |
| F-02 | Dev | FR8 as pinned (uniform 0.5 s work, `<= 5` bound) cannot discriminate skip-vs-replay: with work > interval every pacing variant runs back-to-back, so the bound reddens for no realistic regression (Dev measured total=4 for the pinned stub). The burst signature only appears when work straddles the interval. | Important (blocking) | Accepted. PM ruling: take option (b) — the redesign proves the actual SS-010 rule instead of weakening the claim (option a). | FR8 redesigned: stub sleeps 0.3 s for the first 3 calls (slow phase accumulates ~0.6 s of missed deadlines), then instant; assert fast-phase iteration count `<= 8` (shipped skip ≈ 5 vs deadline-replay burst ≈ 11). Implementer must measure the separation before committing. | spec: FR8; plan: Task 2 pinned decisions + Step 1 | Resolved |
| F-03 | Dev | FR7/FR8 omit silencing `AIEngine.on_frame_captured`: unpatched, CI (no torch) hits the latched degradation which also writes `logs/crash_reports/` JSON during the run; local runs load real CLIP and distort the window. | Important (blocking) | Accepted — house pattern already exists (`tests/unit/test_bootstrap_boot.py` boots fixture). | Plan pins the no-op `on_frame_captured` patch + `_quiet_console_handlers` for both tests, before `start()`. | plan: Task 2 pinned decisions | Resolved |
| F-04 | Dev | FR4's permanently-silent sim never acks the resend; controller ends at "giving up after resend" (Dev ran both variants: silence-lifted completes in ~0.62 s with closes=1, fresh resend id ≠ original). | Minor | Accepted. | FR4's sim flips its silence knob in `close()` (device recovers across the reconnect). | plan: Task 1 pinned decisions | Resolved |
| F-05 | Dev | Inherited `SimulatedTransport._pending` survives a recorded close; `_handshake` matches by type only, so a stale queued `ready` could satisfy a post-reconnect handshake (traced, not reachable with pinned scenarios — hygiene for a class firmware #20 will copy). | Minor | Accepted. | `ScenarioSim.close()` clears `_pending` under `self._lock`. | plan: Task 1 pinned decisions | Resolved |
| F-06 | Dev | FR5 does not pin `timeout_ms`; the heartbeat-timeout wait length is config-derived. | Minor | Accepted. | FR5 config pinned explicitly: `heartbeat_seconds: 0.2`, `retries: 0`, `timeout_ms: 150`. | plan: Task 1 pinned decisions | Resolved |
| F-07 | Dev | FR1's "shipped decision defaults" must come from `config.loader.DEFAULT_CONFIG` (`decision_engine.DEFAULT_CONFIG` has empty `scene_mappings` → zero activates), and the wiring must be bootstrap-style (`stab.process(d["scores"])` + `decision.on_stable_scene` subscriptions — `process` is not bus-ready). | Minor | Accepted. | Both sources and the wiring pinned in the plan. | plan: Task 1 pinned decisions | Resolved |

Dev positive verifications recorded (no action): V1 Approach A suffices (no `transport_factory`
seam needed; `_respond` lock-safe; cross-thread `written` iteration is the shipped house
pattern); V2 the close()/is_open workaround is the right one; V3 all FR9 seams resolve and
the budget has ~2× headroom; V4 FR7/FR8 counts fit the windows (with F-03 patch); V5 no risk
to `test_process_latency` or the coverage gate.

All seven findings resolved by doc edits in commit `0b9176b` (spec: FR8, Error handling;
plan: Task 1 + Task 2 pinned decisions). No open Dev findings.

## Round 1 — QA (`scenesense-test`)

Verdict: conditionally approvable, no rework of the approach. All six mechanism claims
verified against real code with scratch experiments (kept at `C:\tmp\qa29\`): the
`ConfigLoader.load` and `SimulatedTransport` patch seams both work; FR5's reconnect-on-next-
command trace holds; FR4 completes through the close-keeps-open sim in ~0.62 s
(`ids=['cmd-2','cmd-2','cmd-2','cmd-4']`); FR9 measured 0.262–0.270 s (plain and
coverage-traced, ~1.9× margin); FR7 measured 8–9 iterations in the 1 s window; no thread
leaks; no measurable perturbation of `test_process_latency` (mixed-session failure rate
equals the isolated control rate — ambient noise). Baseline facts: 322 collected, coverage
91% vs 87 floor, ruff baseline exactly 83.

| ID | Raised by | Description | Severity | PM response | Resolution | Doc reference | Status |
|----|-----------|-------------|----------|-------------|------------|---------------|--------|
| QA-01 | QA | FR1's hand-wired "real stack" dead-ends: the stabilizer does not subscribe to `SceneDetectedEvent` itself — Bootstrap wires both legs; QA's scratch FR1 with the plan's component list produced zero activates, passes with the two subscriptions added. QA recommends booting through a hermetic `Bootstrap` instead. | Important (blocking) | Accepted, and the stronger form taken: **FR1 boots through a hermetic `Bootstrap`** with the recording-sim class patch. Rationale: tests the shipped wiring, cannot drift, and the seams are already proven (QA Q1/Q2). Supersedes the F-07 hand-wiring pin. | FR1 spec + plan pinned to the Bootstrap route (config patch, `_FakeMss`, AI silence, publish-3-events, payload + envelope asserts, `strict_errors == []`). | spec: FR1; plan: Task 1 pinned decisions + Step 1 | Resolved |
| QA-02 | QA | Independently reproduced F-01: a strict sim's `ValueError` is swallowed by `_write`/`_run` and becomes a silent disconnect (plus infinite "transport is closed" spam with an injected instance). | Important (blocking) | Accepted — matches F-01, already resolved the same way (record + assert `strict_errors == []`); QA adds the injected-instance spam observation, which the record-not-raise design also avoids. | Already in spec Error handling + plan Task 1 (commit 0b9176b). | spec: Error handling; plan: Task 1 | Resolved |
| QA-03 | QA | The local baseline is not green today: `test_process_latency` fails ~40% of isolated runs on this dev box with nothing loaded (measured max process latency 0.041 ms vs the 1 ms assertion — timer/scheduling noise). AC1/AC2/AC3's repetition bars as written are unattainable on this box. | Important (environmental) | Accepted. PM ruling on counter-question 3: AC1/AC2 bars apply to **isolated runs of the new files** (the new tests are deterministic); AC3 rewritten to "green except the known intermittent", with the AC7 disposition applied to baseline runs too (verify in isolation, record, one re-run, never edit the test or gate); **CI-Linux is the authoritative gate**. | spec: AC1/AC2/AC3 rewritten. | spec: Acceptance criteria | Resolved |
| QA-04 | QA | "Boot diagnostics contribute exactly 1 call" is wrong — measured 2 (diagnostics + one loop iteration racing in before `start()` returns). | Minor | Accepted. | Counting pinned to timestamps (`t >= t_boot_end`), never a fixed subtraction. | plan: Task 2 pinned decisions | Resolved |
| QA-05 | QA | The existing `boot` fixture is not config-hermetic (merges the untracked `config.local.yaml`); reusing it for FR9 would pass locally and fail on CI. | Minor | Accepted. | NFR1 + plan: build boot inline with the `ConfigLoader.load` patch; do not reuse the fixture; Tech Stack wording corrected. | spec: NFR1; plan: Task 2 | Resolved |
| QA-06 | QA | Cross-directory helper imports are fragile (`tests/`, `tests/unit/` lack `__init__.py`); house style is copying (`_quiet_console_handlers` already duplicated). | Minor | Accepted. | NFR1 + plan Interfaces: copy the small helpers into each new file. | spec: NFR1; plan: Task 2 Interfaces | Resolved |
| QA-07 | QA | FR7's upper bound 15 vs expected ~10 is 1.5×, below the plan's own ≥1.6× margin rule (measured 8–9 on the loaded box). | Minor | Accepted. | Bound raised to 16 (keeps ≥1.6× and the spin discriminator). | spec: FR7; plan: Task 2 | Resolved |
| QA-08 | QA | FR10 pins `DEFAULT_CONFIG`, not the runtime merge; a `config.yaml`-only drift could slip past. | Minor | Accepted as documentation: the shipped config-sync test enforces `config.yaml == DEFAULT_CONFIG`, so the gap is already closed by an existing gate; citing it is cheaper than a second source. | One sentence added to the plan pinning FR10. | plan: Task 2 pinned decisions | Resolved |

### Counter-question rulings (PM)

1. **FR1 routing:** hermetic-Bootstrap route (QA recommendation) — see QA-01.
2. **Task 1 transport wiring:** FR2–FR6 inject via `transport=` (unit-test precedent); FR1
   class-patches `SimulatedTransport` so bootstrap materializes the recorder. Pinned.
3. **"≥3 consecutive green" definition:** isolated runs of the new files (deterministic
   suites); full-suite runs gated as "green except the named known intermittent" with the
   one-recorded-re-run disposition; CI authoritative. Pinned in AC1–AC3.
4. **FR9 assertion value:** confirmed — exactly the SS-008 criterion (0.5 s), not a
   tightened number; measured ~0.24–0.27 s ⇒ ~1.9–2.1× margin, coverage-invariant.

All QA findings resolved by doc edits (this commit). No open QA or Dev findings; both
round-1 verdicts were conditional on mechanical doc corrections, all applied — approval
granted without a second round (recorded PM ruling: no genuinely new question remains;
the FR1 change implements QA's own recommendation and its seams were already executed by
QA).

## Approval (step 4)

- QA: testability confirmed — conditions were the QA-01/02 design corrections and the
  QA-03..08 wording fixes; all applied in the two commits above, and the FR1 reroute is
  QA's own recommendation with its seams already executed by QA.
- Dev: technical feasibility confirmed — conditions were the F-01..F-07 doc corrections;
  all applied (commit 0b9176b) and the F-02 redesign implements Dev's option (b).
- PM: approved. `SPEC: APPROVED`, `PLAN: APPROVED` set. No unresolved criticals; no
  second review round needed (no genuinely new question remained after the rulings above).

## Implementation (steps 5-6)

- QA (`scenesense-test`) executed the approved plan Tasks 1-2: 18 new tests across two
  files — `tests/integration/test_simulated_device_scenarios.py` (commit ca7e89c; 14
  tests, FR1-FR6) and `tests/integration/test_performance_budget.py` (commit ade99be;
  4 tests, FR7-FR10).
  All plan pins honored; five test-side deviations recorded and accepted (FR8 lower
  sanity bound; FR5(a) "answered" proven by warning-absence past the timeout window;
  ruff house-style noqa/ClassVar in the new files; FR1 `Bootstrap(log_level="INFO")` for
  deterministic caplog; scenario knobs as constructor kwargs).
- Dev (`scenesense-dev`) executed Task 3: `docs(implementation)` commit e9408cb —
  TESTING.md (simulated-scenario table + ScenarioSim rule; automated-budget table +
  margin/disposition rules; Appendix B command) and PERFORMANCE.md (Current State:
  automated budgets + measured numbers; what stays manual). Coverage Gate section
  untouched. Dev correctly left the concurrently-modified `docs/DECISIONS.md` alone.

## Gates (step 6)

**Dev gate (passed).** Diff touches only `tests/integration/` (two new files) and
`docs/implementation/` (two docs) — no `app/`, config, CI, or requirements changes
(`git show --stat` per commit). New files ruff-clean; repo-wide baseline unchanged at 83
(PM re-ran `ruff check app tests` at HEAD: "Found 83 errors"). No secrets, no debug code,
`report.html` untouched/unstaged throughout. Executed evidence (QA, at branch content):
repetition bars met (Task 1 file 14 passed x5 isolated + x4 under `--cov`; Task 2 file
4 passed x3 + x2 under `--cov`); full suite 340 passed; negative checks bit (same-id
resend reddens FR4; retry-on-nack reddens FR6 `assert 4 == 1`; FR9 budget-flip and FR10
fps=1 mutations redden as designed).

**QA gate (passed).** All required scenarios (FR1-FR10) implemented and executed with
evidence; regression green (340 passed = 322 baseline + 18 new, 0 failed — the known
intermittent did not fire); coverage meaningful (90.97% vs 87 floor, gate fails closed);
no known critical defects; regression risk evaluated (no `app/` change, no perturbation
of `test_process_latency` — QA round-1 mixed-session evidence); execution evidence
recorded above.

**PM gate (passed).** Implementation matches the approved spec AC1-AC6 (AC7/AC8 are PR
steps); the only deviations are QA's five recorded test-side choices, all within the
plan's latitude. Knowledge docs updated in this commit (`docs/DECISIONS.md` D-003;
implementation docs by Dev; TASKS.md §12 refresh deferred to post-merge per the
pipeline). QA approval is independent of the implementation. PM re-verified at HEAD:
`.venv/Scripts/python -m pytest -q -p no:cacheprovider --cov --cov-report=term-missing
--cov-fail-under=87` -> `340 passed ... Total coverage: 90.97%`; `ruff check app tests`
-> 83 (baseline). No unresolved criticals.

## Whole-branch review (step 7)

One fresh reviewer on the most capable model over the full range `bab58dd..f76d78e`
(eight commits), dispatched after the gates and before the PR. Verdict: **Ready to
merge — Yes**; no Critical, no Important. The reviewer re-executed the gates itself
(both new files 18 passed 3x isolated + 3x under `--cov`; full suite 340 passed;
coverage 90.97% vs 87; ruff baseline 83 unchanged; FR8 separation re-emulated 5 vs 12;
FR9 measured 0.261-0.269 s over 10 boots; `test_process_latency` flake reproduced in
isolation and shown unchanged from base — no shared state with the new tests).

Minors recorded per the pipeline (Minors go to the ledger and the final message; no
fix pass for Minors — no Critical/Important existed):

- W-1: FR5(a) proves heartbeat-on-wire but not "answered" (absence-of-warning inference;
  `heartbeat_response` is DEBUG-logged). Suggested: track responses in the sim and
  assert a `heartbeat_response` followed each heartbeat, or invert to the silent-sim
  timeout case. Test-strength improvement, low effect (variant (b) covers timeout
  detection; the pair covers send + timeout). Deferred to a follow-up.
- W-2: FR7's window counts stamps `>= t_window_start` but ignores `app.stop()`, so a
  spinning loop with coarse wake granularity could still land <= 16. Plan-pinned design
  (QA-04/07); suggested fix: close the window before `stop()`. Deferred.
- W-3: FR8's fast-phase window anchors on the first fast call only; an overslept start
  could push an instant 4th call outside the window (failure mode today: an overly
  strict assert with a clear message, not a false pass). Suggested: also filter
  `t >= t_first_fast`. Deferred (cosmetic hardening).
- W-4: FR10 docstring says "lowering fps or quorum" reddens the test, but `buffer_size`
  is not in the formula (the formula is the SS-008 first-entry measurement). One-line
  docstring fix. Deferred.
- W-5: ledger test-count sentence misread (implied 18 in one file). **Fixed inline in
  this commit** (the ledger is a PM-owned file).
- Nits (no action): caplog `getMessage()` without args; `_NULL_STREAM` never closed
  (house pattern); port-thread/test-thread `written` iteration is the GIL-safe house
  pattern (V1); FR9's `RecordingSim` subclasses the raw sim per the
  `test_device_pipeline.py` precedent.

No TDD fix pass was needed (no Critical or Important findings). PR: opened from
`feat/issue29-sim-perf-tests` with `Closes #29` (step 8).
