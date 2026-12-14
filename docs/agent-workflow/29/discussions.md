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