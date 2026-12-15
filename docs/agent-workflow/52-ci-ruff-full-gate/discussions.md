# Findings ledger — PR #52 CI ruff full gate (post-implementation review)

Feature ID: 52-ci-ruff-full-gate. Executed natively in the orchestrator session (no PM
spec/plan pipeline — a 6-line, single-file CI change); this ledger records the independent
review and closes the open policy question left by the #51 ledger.

Branch under review: `chore/ci-ruff-full-gate` @ 52810e7, ONE commit off main @ 2ff8f76
(the PR #51 merge). Diff: `.github/workflows/ci.yml` only, 6 insertions / 6 deletions.

## Review round (independent, whole-branch)

All commands run at HEAD with the exact pinned tool (`.venv/Scripts/python -m ruff --version`
→ `ruff 0.17.5`, the same version `ci.yml:21` installs):

- `ruff check app tests` → **All checks passed!** (the new gate command).
- `ruff check --select E9,F63,F7,F82 app tests` → All checks passed! (the old gate).
- Pre-sweep tree (`git archive 829838a`, the commit before #51's hygiene sweep) → new gate
  **83 errors**, old gate clean. The raise is load-bearing, not cosmetic, and #51's cleanup
  was its prerequisite exactly as the comment claims.
- `gh run view 49500163449` → `headSha 52810e7…`, `conclusion: success` (lint + test).

| ID | Raised by | Description | Severity | PM response | Resolution | Doc reference | Status |
|----|-----------|-------------|----------|-------------|------------|---------------|--------|
| RG-01 | Review | Gate correctness. There is no `pyproject.toml`/`ruff.toml`/`setup.cfg` in the repo, so the command runs ruff's default rule set. `ruff check --show-settings` → 407 rules enabled under 0.17.5 (families incl. F, E4/E7/E9 subsets, B, S, BLE, SIM, RUF, G, YTT, ASYNC). A probe file (outside the repo) confirms the raise in effect: default → `F401`, `B006`, `E722`, `S110`; old `--select E9,F63,F7,F82` → "All checks passed!" on the same file. | Informational | Verified by experiment, not by reading the comment. The comment's phrase "default rule set" is the precise term; "full" is the PR's shorthand for "not the critical subset". | None needed. | `.github/workflows/ci.yml:28` | Closed |
| RG-02 | Review | noqa audit under the new gate. `BLE001`, `SIM115`, `RUF012`, `G201` — the families the 23 noqa directives in `app/`+`tests/` name (13 of them added by #51) — are all in the default set, so the noqas are live under this gate, not inert. `ruff check app tests --ignore-noqa` → exactly **23** findings, one per directive (1:1, no directive is redundant, none suppresses anything else). `RUF100` (unused-noqa) is also in the default set and the gate is clean, so no dead directive exists either. No bare `# noqa` anywhere: every directive names its rule. | Informational | Verified by the ignore-noqa diff plus the settings dump. Nothing escapes suppression and nothing is masked differently than under the old gate. | None needed. | `docs/agent-workflow/51-hygiene-sweep/discussions.md` HS-06 | Closed |
| RG-03 | Review | Comment accuracy, claim by claim: (a) "PR #51 cleared the ~96-finding style baseline documented in the SS-005 plan" — the plan records "~96 findings repo-wide"; the measured `app tests` baseline at `829838a` was 83 and is 0 now; (b) "the PM review gate re-verified it at the post-review head" — true, review at `0735fee`; (c) "pinned via ruff==0.17.5 above" — true, `ci.yml:21`; `requirements.txt:38` pins the same version, so local and CI agree. | Informational | Verified against the tree and the file. No overclaim found. | None needed. | `.github/workflows/ci.yml:24-27` | Closed |
| RG-04 | Review | Version drift / other invocation points. No pre-commit config exists. `Makefile` lint and `CLAUDE.md` already ran the full `ruff check app tests` — CI was the outlier, and this PR aligns it. `docs/development/SETUP.md` documents `ruff check .` (broader, dev-only; not a gate). No living doc still describes the gate as critical-rules-only. | Informational | Verified by grep across `docs/`, `CLAUDE.md`, `Makefile`. | None needed. | `Makefile:19`, `CLAUDE.md:31` | Closed |
| RG-05 | Review | Path coverage gap (pre-existing, unchanged by this PR). The gate scopes to `app tests`; the tracked Python outside it is `config/__init__.py`, `config/loader.py`, `scripts/ai_smoke.py` and `.claude/skills/test-runner/run.py`. `ruff check config scripts` → clean today, so nothing is broken now — but a new violation in `config/loader.py` (a core module) would not fail CI. Separately, `.claude/` is in `.gitignore:256` yet four of its files are tracked; `run.py` carries 16 default-set findings including two `F821` (which the *old* critical set would have caught), invisible to both this gate and `ruff check .` because ruff respects `.gitignore`. | Minor | Real gap, but on a different axis than this PR (which rules the gate enforces, not which paths it owns), currently costing zero, and the `.claude` question needs its own decision. Widening is a one-word change (`app tests` → `.`), verified clean today. | Deferred — recommend as a separate decision, not folded into this PR. | `.github/workflows/ci.yml:29` | Closed — see postscript |
| RG-06 | Review | Rule-set edge: `E741` (ambiguous name `l`) is NOT in ruff 0.17.5's default set — 4 pre-existing sites in `app/stabilizer/scene_stabilizer.py` and `tests/unit/ai/test_ai_engine.py` surface only under an explicit `--select E7`. They were equally invisible under the old gate. | Informational | Verified; no regression introduced. | None needed. | — | Closed |
| RG-07 | Review | Stale references to the old gate survive in completed work's records: `docs/superpowers/plans/2026-12-15-fire-warm-fp-levers.md:52`, `docs/superpowers/specs/2026-12-10-decision-engine-design.md:177`, `docs/agent-workflow/34-41/discussions.md:26`. These are point-in-time records of merged work (fire-warm shipped in #47 / `84802c8`), not living docs. | Informational | Accepted as historical; rewriting a completed plan's test strategy would falsify the record. | Deferred — no action. | — | Open (note) |

## Verdict

No Critical or Important findings — the recommendation from the #51 review was carried out
correctly and completely. Minors/notes RG-05 and RG-07 deferred per rule (minors are never
fixed silently). Branch is ready for merge as reviewed.

This resolves the open policy question in the #51 ledger (HS-11 / verdict section): the gate
is raised from critical-rules-only to the default rule set, as recommended, in its own PR.

---

## Postscript (2026-12-15)

RG-05 was picked up and closed by PR #53 (branch `chore/gate-paths-and-doc-fix`, commit f67fb5c):
the CI lint step now runs `ruff check .` instead of `ruff check app tests`, so the tracked Python
outside `app/`+`tests/` (`config/`, `scripts/`) is gated too. The finding text above is unchanged
— it records what the review saw at the time, and the deferral reasoning stood.

RG-07 is untouched and remains an open note. The `.claude/` half of RG-05 (tracked but
gitignored, so its 16 findings stay invisible to any path-based gate) was deliberately left out
of PR #53's scope; the residual gaps are recorded in
`docs/agent-workflow/53-gate-paths-doc-fix/discussions.md` (GPD-02, GPD-06).