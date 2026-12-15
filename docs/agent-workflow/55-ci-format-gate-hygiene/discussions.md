# Findings ledger — PR #55 CI format gate + .claude/ stragglers + stale mypy docs

Feature ID: 55-ci-format-gate-hygiene. Executed in the PM session. Three-item hygiene bundle
(the #53/#54 open items) driven per the user's directive "PM agent drive items 1-3 in 1 pr".
Trivial change (one CI workflow step, four untracks, three doc fixes), so the pipeline's
compact treatment applies: no spec/plan docs; this ledger plus the PR description are the record.

Branch `chore/ci-format-gate-and-hygiene`: base main @ 8222185, single code commit 6704fea.

## Item 1 — CI format gate (unambiguous)

Decision: add a `Ruff format check` step to the `lint` job running
`python -m ruff format --check --exclude docs .`, after the existing `Ruff check` step.
Job names (`lint`, `test`) and the existing step name unchanged; the new step is additive,
so branch protection's required checks still match.

Facts re-derived locally at the pinned tool (`.venv/Scripts/python -m ruff --version` →
`ruff 0.17.5`, matching `ci.yml:21` and `requirements.txt:38`) rather than trusted from the
#54 record:

- `ruff format --check .` → "25 files would be reformatted, 125 files already formatted";
  grouping the reported paths by prefix shows all 25 under `docs/` — confirming bare `.` is
  NOT a scope mirror of `ruff check .` (format also walks markdown code fences).
- `ruff format --check --exclude docs .` → "69 files already formatted", zero drift, clean
  gate on the current tree.
- `--glob` remains unsupported for `ruff format` in 0.17.5 (per #54; not re-probed).
- `ruff check .` → All checks passed! (unchanged).

## Item 2 — `.claude/` stragglers (fork: untrack, conservative reading)

Investigation: `git ls-files .claude` listed exactly four files, all under
`.claude/skills/test-runner/` (README.md, SKILL.md, config/settings.json, run.py), added in
81c1362 before `.gitignore:256` (`.claude/`) covered them — tracked files override ignore
rules, which is how they became stragglers. Content inspection confirms they are agent/skill
artifacts (a Claude Code skill definition + helper script + its settings), with no
non-agent project content. They match the user's standing rule that agent files are
gitignored and never pushed, and were never deliberately published (nothing outside the
skill references them; `requirements.txt`, Makefile, CI and docs never invoke `run.py`).

Decision: `git rm --cached -r .claude` — files remain on local disk (verified: directory
still present; `git ls-files .claude` empty afterward). This supersedes the standing
"never stage .claude/" hygiene rule for this task only; no other `.claude/` content was
added, modified or committed. Consequence: the 16 default-set ruff findings in `run.py`
(two F821) become fully moot for CI — ruff respects `.gitignore`, so those files were
already invisible to the whole-repo gate; untracking removes the tracked-but-ignored
inconsistency, not a live gate failure.

## Item 3 — stale MyPy references (fork: drop, do not adopt)

Investigation: case-insensitive `mypy` grep over the repo found references in
`docs/development/CODING_GUIDELINES.md` (Appendix A toolchain table),
`docs/development/SETUP.md` ("Type Checking" section) and — beyond the two the #53 ledger
named — `docs/implementation/TESTING.md` (Testing Environment table). mypy is absent from
`requirements.txt`, the Makefile, CI, and every tool config (no pyproject.toml/ruff.toml/
setup.cfg); nothing invokes it. The references are simply wrong, not load-bearing.

Decision: DROP all three references (table rows deleted; the SETUP.md section deleted —
type-hint guidance remains in CODING_GUIDELINES). Adopting mypy would mean a new
dependency + CI step + fixing whatever it flags: unrequested scope, and an adopt-or-drop
decision the user's hygiene directive resolves as drop. Historical ledgers
(`docs/agent-workflow/53-gate-paths-doc-fix/discussions.md`) and the `.gitignore`
`.mypy_cache/` entries were left untouched — the former is a historical record, the latter
harmless if mypy is ever genuinely adopted.

## Verification evidence (all at head, pinned toolchain)

- `ruff check .` → **All checks passed!**
- `ruff format --check --exclude docs .` → **69 files already formatted** (clean gate).
- `python -m compileall -q app tests` → clean (matches CI lint job).
- Full suite `.venv/Scripts/python -m pytest -q -p no:cacheprovider` →
  **343 passed**, 1 warning, 25.2s. The known intermittent
  (`tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency`)
  did not fire; no re-run taken.
- `git ls-files .claude` → empty; the four files still on disk.
- CI fidelity note: a fresh `actions/checkout` no longer materializes `.claude/` at all
  (nothing under it is tracked), so lint-job behavior is unchanged apart from the new
  additive step.
- `ci.yml` parses as YAML; job names (`lint`, `test`) unchanged.

| ID | Raised by | Description | Severity | PM response | Resolution | Doc reference | Status |
|----|-----------|-------------|----------|-------------|------------|---------------|--------|
| HY-01 | PM | Format drift can re-accumulate after the PR #54 sweep; no gate exists | Low | Add additive `Ruff format check` step scoped with `--exclude docs` | Step added to `lint` job | `.github/workflows/ci.yml` | Closed |
| HY-02 | PM (#53 RG-05) | Four tracked-but-gitignored `.claude/` files; run.py carries 16 ruff findings incl. F821 | Low | Verified agent/skill artifacts → `git rm --cached`, keep on disk | Untracked; findings moot for gates | this ledger | Closed |
| HY-03 | #53 GPD-06 | Stale MyPy references in dev docs; adopt-or-drop unresolved | Low | Dropped all three references (incl. TESTING.md, found by grep); mypy not adopted | Docs corrected | CODING_GUIDELINES.md, SETUP.md, TESTING.md | Closed |
| HY-04 | PM | `docs/implementation/TESTING.md:116` is a third mypy site beyond the two named in #53 | Low | Included in HY-03 per the "grep every site" directive | Fixed | TESTING.md | Closed |