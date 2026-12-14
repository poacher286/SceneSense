STATUS: APPROVED  (SPEC: APPROVED, 2026-12-14 — PM final approval after QA round 2 + Dev round 2; see docs/agent-workflow/29/discussions.md)

# Test Coverage Gate (pytest-cov + threshold, wired into CI) — Design (issue #29)

Date: 2026-12-14
Spec: `docs/superpowers/specs/2026-12-14-test-coverage-ci-design.md`

## Objective

Make test coverage a measured, enforced number on every pull request: `pytest-cov` is
installed, a coverage configuration exists, and the CI `test` job fails when total line
coverage of the production packages (`app/`, `config/`) drops below a threshold that the suite actually meets today.

## Problem statement

Issue #29 lists "Coverage (pytest-cov + threshold, wire into CI)" as an unbuilt Phase 1
subtask. Verified facts (not assumed):

- `pytest-cov` is not in `requirements.txt` and not in the CI test dependency subset
  (`.github/workflows/ci.yml`).
- There is no coverage configuration anywhere: no `pyproject.toml`, `pytest.ini`,
  `setup.cfg`, `tox.ini`, or `.coveragerc`.
- `.gitignore` already ignores `.coverage`, `.coverage.*`, `htmlcov/`, `coverage.xml`
  (lines 50-61), so no ignore changes are needed.
- `docs/implementation/TESTING.md` names `pytest-cov` as the coverage tool and suggests an
  aspirational 90% overall target with per-module targets; nothing measures it.
- Measured baseline on `main` (local, Windows, Python 3.12.10, pytest 9.2.0,
  pytest-cov 7.1.0, coverage 7.18.0), full suite, `source = app` with no exclusions:
  **1436 statements, 157 missed, 89%** (89.05%). With the exclusions proposed below:
  **1341 statements, 140 missed, 90%** (89.56%).
- The suite also contains one known intermittent timing test
  (`tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency`,
  sub-millisecond budget; passes in 0.14 s in isolation, failed under coverage load twice
  during measurement). It is reported by name, never silently fixed.
- Measured with the exclusions and scope proposed below (`source = app, config`):
  **1572 statements, 146 missed, 90.71%**.

Note on scope: `config/loader.py` (231 statements, 97% covered) is production code at the
repository root, outside `app/`. Review round 1 (QA-03) found that measuring `app/` alone
would have covered 1341 of ~1572 production statements while the docs presented the number
as project coverage; it is therefore measured too.

Without a measured number, coverage can only regress silently.

## User scenarios

1. A contributor opens a PR; CI prints the coverage table and fails the build if coverage
   fell below the threshold, pointing at the uncovered lines (`term-missing`).
2. A maintainer wants to know "where are we" and runs one documented command locally to
   get the same table; a plain `python -m pytest` stays fast and unchanged.
3. A maintainer ratchets the threshold up after a testing push by editing one number in
   the CI step.

## Functional requirements

- FR1: `pytest-cov` is a declared dependency (`requirements.txt`, pinned like every other
  entry) and is installed by the CI `test` job's curated subset.
- FR2: Coverage configuration lives in a committed `.coveragerc`: measured source is the
  production packages `app/` and `config/`, with the exclusions justified in the
  Approaches section.
- FR3: The CI `test` job runs the suite with coverage reporting and `--cov-fail-under`;
  a coverage drop fails the job (branch protection already requires `test`).
- FR4: The threshold is set just below the measured baseline so CI is green on day one,
  and the ratchet policy is documented.
- FR5: One documented local command reproduces the CI coverage table.
- FR6: Existing test behaviour is unchanged: plain `pytest` invocations do not pay for
  coverage and no test is edited by this work.

## Non-functional requirements

- NFR1: Zero new ruff findings on changed files (no Python source changes are expected).
- NFR2: CI wall time increases only by the coverage plugin cost (~seconds on a 17 s suite).
- NFR3: No new runtime behaviour: `pytest-cov` is a test-only package (declared in
  `requirements.txt` alongside the existing test/lint tooling such as `ruff`, which is not
  a runtime import either) and must never be imported by `app/`.
- NFR4: Local-first privacy unchanged: no coverage data is uploaded to any external
  service.

## Acceptance criteria

- AC1: `requirements.txt` contains a pinned `pytest-cov`.
- AC2: CI `test` step installs `pytest-cov` (plus its pinned transitive `coverage`).
- AC3: `.coveragerc` exists, is committed, and encodes `source = app, config` plus the exclusions.
- AC4: CI runs pytest with `--cov`, `--cov-report=term-missing` and
  `--cov-fail-under=<threshold>`; the threshold equals the documented value.
- AC5: A full-suite run from the repository root with the documented local coverage
  command yields total coverage at or above the threshold, over the same file set CI
  measures. (A subset run — `pytest tests/unit --cov` — is not a valid check: it reports
  the same files at a far lower total.)
- AC6: `python -m pytest -q` (no coverage flags) still passes and does not start
  coverage.
- AC7: Docs updated: `docs/implementation/TESTING.md` records the real threshold, the
  measured scope, the exclusions, the command, and the ratchet policy; its Appendix B line
  `pytest --cov=src --cov-report=html` (a path that does not exist, and an HTML report this
  design rules out) is corrected; `docs/development/TASKS.md` §12 status line no longer
  says "coverage not built".

## Error handling

- Coverage below threshold: pytest exits non-zero with `Required test coverage of N% not
  reached`; CI fails; the message names the measured percentage.
- Malformed `.coveragerc`: coverage warns and pytest exits with a config error — visible
  in CI, not silent.
- A missing `pytest-cov` install in CI: pip install step fails loudly before tests run.

## Edge cases

- PySide6-dependent tests (`tests/unit/ui/test_settings_window.py` uses
  `pytest.importorskip("PySide6")`) are skipped in CI. `app/ui/**` is excluded from
  measurement, so the skipped tests do not create a phantom 0% that differs between local
  and CI runs — the measured file set is identical in both environments.
- `app/main.py` is an entry point; importing it under coverage would execute module-level
  wiring. Excluded for the same honesty reason (it is not measured in CI either).
- The intermittent latency test can fail the job independently of coverage, and coverage
  makes it likelier: the coverage tracer runs during the sub-millisecond assertions QA
  measured (0.06 s → ~0.20 s isolated; 2/2 failures with `--cov` vs 0/2 without on the same
  machine). **Disposition:** a failure of
  `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency`
  on the coverage-enabled CI run is a known flake, not a coverage regression. Read the
  coverage line from the log, report the test by name, and do not edit the test. Merge
  path when that flake reddens the job (branch protection requires `test`): exactly one
  workflow re-run is permitted, and it is recorded in the PR conversation with the coverage
  line read from the run that passed. No threshold change, no test edit, no second re-run —
  if it fails again, the job stays red and is reported as such. Fixing the timing budget is
  separate work (issue #29's performance-tests subtask).

## Privacy / security

None: coverage is local, test-only tooling. No screen data, no network, no new secret.
The coverage report contains file paths and line numbers of our own source only.

## Performance expectations

CI `test` job: +~2-5 s (coverage measurement of a 17 s suite). Local: opt-in via flags,
so the default `pytest` run is unaffected.

## Out of scope

- Branch coverage, per-module `fail_under`, coverage-diff/patch-coverage tools.
- Uploading coverage to Codecov/Coveralls or any external service.
- HTML/XML coverage artifacts.
- Fixing the intermittent latency test, writing new tests to raise coverage, the other
  two issue #29 subtasks (hardware simulation, performance tests).
- Changing `addopts` so that every local `pytest` run measures coverage.

## Risks

- R1: Threshold drift — a number in a YAML file can be silently lowered. Mitigation: the
  value is documented next to the CI step and any change goes through review.
- R2: Local vs CI divergence (different platform, skipped UI tests) makes CI red on a
  number that looks fine locally. Mitigation: identical measured file set (exclusions —
  QA re-verified under the final scope that `--ignore=tests/unit/ui` — what CI effectively
  runs — gives the same 1572/146, and `tests/unit/ui/test_settings_window.py` is the only
  skip-gated test file), threshold set
  ~3.7 points under the 90.71% baseline, and the number read off a real CI run before the
  PR is marked ready.
- R4: Coverage raises the failure rate of the known flaky latency test, so a red CI run on
  this PR is plausible for a non-coverage reason. Mitigation: the disposition in Edge
  cases (report by name, no retry-until-green), so a red run is never "fixed" by weakening
  the gate.
- R3: Coverage becomes theatre — hitting 87% with weak tests. Accepted: the gate's job is
  to stop silent regressions, not to prove correctness; per-module targets stay a future
  concern.
- R5: The 87 threshold sits ~3.7 points under the 90.71% baseline (~58 statements; note
  coverage compares with zero decimal precision, so the effective floor is ~86.5%). That slack is
  deliberate (a gate should not be what breaks on a bad day) and the ratchet up costs one
  number; it is not headroom for shipping untested code.

## Approaches

### A — `.coveragerc` + threshold on the CI command line (chosen)

`.coveragerc` holds `source` (the production packages `app` and `config`) and `omit`
(coverage.py's own config file, read by every coverage consumer). The threshold is passed
as `--cov-fail-under=87` in the CI pytest step. Chosen because: it is the smallest diff
(one new short file, one CI step edit, one dependency line); it keeps local runs free of
coverage cost; and a config-file threshold would be wrong for contributors — `fail_under`
under `[report]` is honoured (pytest-cov reads it when `--cov-fail-under` is absent,
`plugin.py:270-271`), so it would fire on every *partial* local run
(`pytest tests/unit --cov` is red by definition). On the command
line the number is visible in the CI log and in the PR diff, in one place to ratchet.
Corollary, recorded so nobody re-litigates it: do not add `fail_under` to `[report]` later;
if a local enforcement is ever wanted, it belongs in an opt-in alias, not in the shared
config. (Under `[run]`, `fail_under` is not a valid option at all — coverage warns
`Unrecognized option` and ignores it, which is how this design was first mis-justified.)

### B — `pyproject.toml` with `[tool.coverage.*]` + `[tool.pytest.ini_options]`

One modern config file both tools read, and `addopts` could enforce coverage everywhere.
Rejected: the repo has no `pyproject.toml`, so this introduces a project-wide config
surface (rootdir, `testpaths`, packaging semantics) for a tooling-only change, and
`addopts --cov` would make every contributor's plain `pytest` run pay for coverage.

### C — No config file; everything as CI flags

`--cov=app --cov-omit=...` style flags in the YAML. Rejected: long flag lists in a YAML
step are unreadable and diverge from what a local run measures, which is exactly the
local/CI divergence risk R2.