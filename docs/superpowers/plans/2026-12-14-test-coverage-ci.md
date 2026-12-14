STATUS: APPROVED  (PLAN: APPROVED, 2026-12-14 — PM final approval; see docs/agent-workflow/29/discussions.md)

# Plan: Test Coverage Gate (issue #29)

Spec: `docs/superpowers/specs/2026-12-14-test-coverage-ci-design.md`
Branch: `feat/test-coverage-ci`
Findings ledger: `docs/agent-workflow/29/discussions.md`

## Technical solution

Add `pytest-cov` as a declared test dependency, commit a minimal `.coveragerc`, and make
the CI `test` job measure and enforce total line coverage of the production packages
(`app/`, `config/`) with `--cov-fail-under=87`. No application code changes; no test edits;
no new local workflow cost.

## Affected modules / files

| File | Change |
|------|--------|
| `.coveragerc` (new) | `[run] source = app, config`; `omit = app/main.py`, `app/ui/**` |
| `.github/workflows/ci.yml` | add `pytest-cov==7.1.0 coverage==7.18.0` to the test subset; rename the step to "Unit tests + coverage"; run pytest with `--cov --cov-report=term-missing --cov-fail-under=87`; extend the subset comment |
| `requirements.txt` | add `pytest-cov==7.1.0` and the missing `pytest==9.2.0` |
| `docs/implementation/TESTING.md` | new coverage-gate section (threshold, scope, exclusions, command, ratchet rule); correct Appendix B's `--cov=src --cov-report=html` line |
| `docs/development/TASKS.md` | §12 status line: coverage built |

No changes under `app/` or `tests/`. No `.gitignore` change (coverage artifacts already
ignored at lines 50-61; `.coveragerc` is not matched by any pattern — verified).

## Code and data-flow changes

None. The pipeline is untouched; coverage is an observer on the test run.

## Configuration changes

New `.coveragerc`:

```ini
[run]
source = app, config
omit =
    app/main.py
    app/ui/**
```

`config/` is measured because `config/loader.py` is production code outside `app/`
(review finding QA-03); `app/ui/**` rather than `app/ui/*` because coverage's `*` does not
cross a path separator, so a future nested UI package would silently re-enter the measured
set (finding F-02).

The threshold lives on the CI command line, not in the config. `[report] fail_under` **is**
honoured (pytest-cov reads it when `--cov-fail-under` is absent), so a config-file
threshold would work — but it would also fire on every partial local run
(`pytest tests/unit --cov` is red by definition). `--cov-fail-under`
in `.github/workflows/ci.yml` is the single source of truth; do not add `fail_under` to
`[report]` later.

Dependency versions: `pytest-cov==7.1.0` (repo convention: exact pins), and
`coverage==7.18.0` pinned in the CI subset because that subset pins every package it
installs and `coverage` is the transitive dependency that does the measuring
(`pytest-cov` requires `coverage[toml]>=7.10.6`). `requirements.txt` is a full
freeze (it pins transitive packages too — finding QA-04 corrected this), so it gets both
`pytest-cov==7.1.0` and the `pytest==9.2.0` it was missing: a freeze that declares a plugin
but not the framework it plugs into is not truthful. CI is unaffected — it installs its own
pinned subset.

## Test strategy

This is tooling, so the "test" is the gate itself plus verification runs:

1. Local: `.venv/Scripts/python -m pytest -q -p no:cacheprovider --cov --cov-report=term-missing`
   from the repo root reproduces the CI table; total >= 87% (measured 90.71% with the
   final scope).
2. Negative check: `--cov-fail-under=99` must exit non-zero with `FAIL Required test
   coverage of 99% not reached` (proves the flag is wired, not decorative).
3. Regression: `python -m pytest -q -p no:cacheprovider` (no coverage) still green.
4. CI: the real `test` job on the PR is the authoritative local/CI equivalence check. Read
   the coverage line out of the log (`Required test coverage of 87% reached. Total
   coverage: NN.NN%`). If
   `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency`
   fails, that is the known intermittent (coverage roughly triples its isolated runtime, so
   it trips far more often under `--cov`): report it by name, do not retry until green and
   do not edit it (finding QA-01/F-03).
5. Ruff: no Python files change, so zero-new-findings holds trivially; `ruff check app
   tests` re-run to confirm the baseline.

## Implementation sequence

1. `requirements.txt` + CI subset dependency lines.
2. `.coveragerc`.
3. CI pytest step: flags, step rename, comment update.
4. Verification runs 1-3 above.
5. Docs (`TESTING.md`, `TASKS.md`).
6. Commit, push, open PR, read the coverage number off the CI run.

## Rollback

Single revert of the PR removes the gate completely: delete `.coveragerc`, revert the CI
step and `requirements.txt`. Nothing in `app/` or `tests/` depends on it, and no state is
created outside the ignored `.coverage` file.

## Documentation changes

- `docs/implementation/TESTING.md`: "Coverage gate" section — threshold 87, baseline
  90.71%, measured scope (`app` + `config`) and exclusions with reasons, the exact local
  command, and the ratchet rule (raise the number when coverage improves; never lower it to
  make a PR pass). Appendix B's `pytest --cov=src --cov-report=html` replaced by the real
  command.
- `docs/development/TASKS.md` §12: status line updated; hardware simulation and performance
  tests still open.

## Definition of done

- All acceptance criteria AC1-AC7 of the spec verified with executed commands.
- The CI `test` job on the PR reports the coverage total, at or above 87%; any red is
  diagnosed per Test strategy 4 rather than retried away.
- Dev and QA gates passed; independent QA approval recorded in the ledger.
- No unrelated changes, no secrets, no debug code.