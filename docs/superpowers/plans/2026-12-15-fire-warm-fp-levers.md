STATUS: APPROVED

# Plan — Fire-on-warm FP lever ruling and issue reconciliation (#34, #41)

Compact plan: documentation + issue hygiene only. No code, no config, no tests added.

## Technical solution

Record the 2026-12-15 measurement round in the repo, correct the stale issue bodies, and
open a follow-up issue for the one lever that is not ruled out (checkpoint swap).

## Affected files

| File | Change |
|---|---|
| `docs/DECISIONS.md` (new) | Decision record D-001: the ruling, the measured frontier table, the decision criterion, the deferred checkpoint question. Drafted alongside the spec and corrected after review round 1 — it is the deliverable under review, not pre-approved work product. |
| `docs/superpowers/specs/2026-12-15-fire-warm-fp-levers-design.md` (new) | This feature's spec. |
| `docs/superpowers/plans/2026-12-15-fire-warm-fp-levers.md` (new) | This plan. |
| `docs/agent-workflow/34-41/discussions.md` (new) | Findings ledger for the review rounds. |
| `docs/development/TASKS.md` | AI Engine status: activation calibration blocked, pointer to D-001. |
| GitHub | `gh issue edit 34`, `gh issue edit 41`, `gh issue create` (follow-up: checkpoint swap). |

Not touched: `app/**`, `config/**`, `tests/**`, `.github/**`, `requirements.txt`,
`config.yaml`, `scripts/**`, and the untracked `report.html` at the repo root (user's file,
not gitignored — never stage it).

## Data-flow / config changes

None. The runtime keeps the shipped configuration: 5-label vocabulary
(`sorted(decision.scene_mappings keys)`), template `"{} in a video game environment"`,
global enter/exit 0.35 / 0.20, cooldown 15 s.

## Implementation sequence

1. Draft spec + plan + decision record (done; the record is corrected after review).
2. Review round 1: `scenesense-test` (QA) and `scenesense-dev` review independently;
   findings go to `docs/agent-workflow/34-41/discussions.md`.
3. Resolve findings; set `STATUS: APPROVED` on spec and plan; record QA/Dev approvals.
4. GitHub hygiene: create the follow-up issue first (its number is cited by the others),
   then edit #34 and #41; link them from the decision record.
5. Gates (Dev / QA / PM) with executed evidence.
6. Whole-branch review, push, PR. Do not merge.

## Test strategy

No new tests — no production code changes. Regression guard instead:

1. Full suite from the repo root: `.venv/Scripts/python -m pytest -p no:cacheprovider`
   (baseline 322 tests).
2. Lint: `.venv/Scripts/python -m ruff check app tests` -> 83 pre-existing findings,
   unchanged vs main. CI's own gate is stricter and narrower
   (`ruff check --select E9,F63,F7,F82 app tests`), which passes.
3. Docs-only check (AC3): `git status --porcelain` after staging plus `git diff --stat
   origin/main...HEAD` after committing — the diff command alone cannot see untracked
   files, and `report.html` must stay out.
4. CI must stay green; a docs-only diff cannot move the coverage gate.

Known intermittent: `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency`.
Disposition unchanged: report by name, exactly one recorded re-run, never edit the test or
lower a gate.

## Rollback

Revert the commit; issues can be re-edited. Nothing user-visible depends on this change.

## Documentation changes

`docs/DECISIONS.md` is new; no existing implementation doc describes behaviour that
changed, so `docs/implementation/**` is untouched. `docs/development/TASKS.md` records the
block. The remaining project knowledge docs (PROJECT_CONTEXT / ARCHITECTURE / ROADMAP) stay
out of scope for this change.

## Definition of done

- Decision record committed and accurate against the harness outputs named in it.
- Spec and plan `STATUS: APPROVED`; findings ledger complete with dispositions.
- Follow-up issue created; #34 body reconciled; #41 ruling recorded; all linked.
- Suite green, ruff count unchanged at 83, diff is docs-only.
- PR open with green CI; branch not deleted; no merge.