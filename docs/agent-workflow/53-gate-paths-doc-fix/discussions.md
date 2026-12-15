# Findings ledger — PR #53 CI gate paths + stale formatter docs

Feature ID: 53-gate-paths-doc-fix. Executed in the PM session with one independent QA review
round (scenesense-test). Trivial two-fix change (one CI workflow line + six doc references), so
the pipeline's compact treatment applies: no spec/plan docs; this ledger plus the PR description
are the record.

Scope approved by the user: (1) RG-05 — widen the CI ruff gate from `app tests` to `.`;
(2) fix the stale **Black** formatter references in the development docs. The tracked-but-ignored
`.claude/` coverage question raised inside RG-05 was **not** picked up by the user and stays out
of scope (see GPD-02).

Branch `chore/gate-paths-and-doc-fix`: base main @ 88554a7, head 8f76e76 — two commits
(`f67fb5c` ci(repo), `8f76e76` docs(development)). Diff: 3 files, 12 insertions / 12 deletions.

## Verification evidence (PM, then QA independently at the same head)

All commands at head with the pinned tool (`.venv/Scripts/python -m ruff --version` →
`ruff 0.17.5`, matching `ci.yml:21` and `requirements.txt:38`):

- `ruff check .` → **All checks passed!** (the new gate command).
- Probe experiment (load-bearing check): transient `import os` in `config/` + `import sys` in
  `scripts/` → `ruff check app tests` "All checks passed!" (old gate blind, the RG-05 gap),
  `ruff check .` → 2× F401, exit 1 (new gate catches both). Probes removed; tree clean.
  QA reproduced the same experiment with its own probes (`_qa_probe.py` / `_qa_probe2.py`).
- CI-fidelity check: `git clone --branch chore/gate-paths-and-doc-fix` into a temp dir outside
  the repo (tracked files only, real `.git` + `.gitignore` — what `actions/checkout` produces,
  the tracked-but-ignored `.claude/skills/test-runner/run.py` present on disk) → `ruff check .`
  clean. Temp clone deleted.
- Walk inventory: `ruff check . --show-files` → 67 files vs 68 tracked `.py` (`git ls-files`);
  the delta is exactly `.claude/skills/test-runner/run.py`. No root-level `.py`, no `.ipynb` /
  `.pyi` / `.pyx`. No `pyproject.toml` / `ruff.toml` / `setup.cfg` → default rule set (as RG-01).
- Doc sweep: case-insensitive `black` grep over living docs (`docs/` excluding `agent-workflow/`
  and `superpowers/`, CLAUDE.md, README.md, Makefile) → zero hits after the fix; six before.
- Full suite at head: QA's independent run → **343 passed** (26.10s). The PM's own run fired the
  known intermittent (GPD-05).
- `ci.yml` parses as YAML; job names (`lint`, `test`) and step names unchanged, so branch
  protection's required checks still match.

| ID | Raised by | Description | Severity | PM response | Resolution | Doc reference | Status |
|----|-----------|-------------|----------|-------------|------------|---------------|--------|
| GPD-01 | QA | The #52 ledger still records RG-05 as `Open (minor)` while this branch closes it — the tracker would contradict the merged state. | Minor | Accepted. The closure must be recorded, but the #52 ledger is a merged record: the finding text stays as written. | Annotated, not rewritten: RG-05's Status cell now points to a dated postscript appended to `docs/agent-workflow/52-ci-ruff-full-gate/discussions.md`, which records the closing PR and commit. RG-07's status untouched (still a note). | `docs/agent-workflow/52-ci-ruff-full-gate/discussions.md` (RG-05 + postscript) | Closed |
| GPD-02 | QA | `.claude/skills/test-runner/run.py` stays outside the widened gate: tracked, but `.gitignore:256` (`.claude/`) makes ruff skip it, so its 16 default-set findings remain invisible. `ruff check .claude/` → `Found 16 errors` reproduces RG-05's number; the walk (67 vs 68 files) proves the exclusion. The ci.yml comment "gitignored paths stay excluded" does not overclaim. | Informational | Agreed, and it is out of scope by the user's decision — they asked for the gate paths and the doc fix, not the `.claude/` question. `git check-ignore` exit 1 on `run.py` confirms git itself does not ignore tracked files; ruff's ignore handling is what excludes it, and the empirical walk is the operative proof. | None in this PR. The `.claude/` decision (untrack the files, or force-lint them) needs its own ticket. Stated plainly in the PR description so the coverage claim stays honest. | `.github/workflows/ci.yml:24-29`; RG-05 in the #52 ledger | Closed (out of scope, noted) |
| GPD-03 | QA | Local `ruff check .` also walks untracked, non-ignored scratch `.py` files that a CI checkout never contains — the two scopes can diverge. | Informational | Verified: today the only untracked file is the user's `report.html` (not Python), so local and CI agree. The divergence errs toward local being stricter. | None needed. | — | Closed |
| GPD-04 | QA | `compileall -q app tests` (`ci.yml:23`) was not widened along with ruff. | Informational | Checked: ruff's own syntax rules cover the new scope — a transient probe with `def broken(:` in `config/` produced `invalid-syntax` under `ruff check .`. Widening compileall would be redundant. | None needed. Left unchanged to keep this PR to the approved scope. | `.github/workflows/ci.yml:23` | Closed |
| GPD-05 | PM | The known intermittent `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency` fired in the PM's full-suite run (1 failed, 342 passed; measured ~3.0ms against the 1ms assertion). | Informational | Reported by name, never silently fixed. The one permitted recorded re-run was used: in isolation it also failed (0.72s runtime) while the QA agent's own suite ran concurrently, so machine load is the likely cause. The test's own comment already documents it as a "parked flake … failed once under load in the SS-010 window". This diff touches no Python (CI YAML + docs only), and QA's independent full-suite run at the same head was 343/343. | None — no threshold or test edited, no further re-run. CI's test job is the arbiter on this PR. | `tests/unit/stabilizer/test_scene_stabilizer.py:213-223` | Closed (environmental) |
| GPD-06 | PM | MyPy references survive in the edited docs (`CODING_GUIDELINES.md` Appendix A row, `SETUP.md` "Type Checking" section) although mypy is not a dependency, not in CI and not in the Makefile. | Informational | Out of the approved scope, which is formatter accuracy. Fixing toolchain rows nobody asked about would be a drive-by rewrite; it also needs a real decision (adopt mypy, or drop the claim). | None — recorded here so it is not lost. Candidate for a future docs-hygiene decision. | `docs/development/CODING_GUIDELINES.md` (Appendix A), `docs/development/SETUP.md` (Type Checking) | Open (note) |

## Verdict

No Critical or Important findings. The PM gate is satisfied: implementation matches the approved
scope exactly (3 files, no unrelated changes, no secrets, no debug code), the new gate command is
clean at head under the pinned version, the widening is proven load-bearing by probe, and QA gave
an independent merge-ready verdict with its own executed evidence (suite 343/343, gate clean,
probes reproduced, doc sweep clean). GPD-01 resolved inside this PR; GPD-06 and the `.claude/`
question (GPD-02) are recorded as residual gaps, not fixed silently.