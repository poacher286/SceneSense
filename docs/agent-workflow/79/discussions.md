# Discussion ledger — issue #79 (warm-rejection mechanism)

Spec: `docs/superpowers/specs/2026-12-23-warm-rejection-mechanism-design.md`
Plan: `docs/superpowers/plans/2026-12-23-warm-rejection-mechanism.md`

Findings are recorded with: Finding ID, Raised by, Description, Severity, PM
response, Resolution, doc reference, Status.

## Round 1 — spec + plan draft review (QA + Dev, independent)

### Dev (scenesense-dev), 2026-12-23 — no Critical findings

Baseline evidence executed by the reviewer: `tests/unit/config tests/unit/ai`
133 passed; `tests/unit/test_bootstrap_boot.py` 30 passed; suite collects 376
tests (plan's baseline claim verified). Local gate re-run not independently
reproduced (recorded evidence taken as-is).

| ID | Raised by | Severity | Description | PM response | Resolution | Status |
|----|-----------|----------|-------------|-------------|------------|--------|
| F-1 | Dev | Important | Spec scenario 4 / plan rollback market `sink_labels` in `config.local.yaml` as a durable escape hatch, but `save_overlay` whole-file-replaces the local file and the settings UI writes only its own fields — a hand-edited `sink_labels` is silently dropped on the next UI save (pre-existing behavior, same exposure as `scene_mappings`). | Accept. Wording fix only; making `save_overlay` merge is a separate design decision, out of #79 scope. | Spec scenario 4 + plan rollback + CONFIGURATION.md line carry the caveat. | Resolved (docs) |
| F-2 | Dev | Minor | Plan's type-based "skip lists in `_env_leaves.walk`" changes shared-helper semantics for hypothetical future lists; no list defaults exist today and the house convention is an explicit path skip (`decision.scene_mappings`). Reviewer executed: without any skip, `SCENESENSE_SINK_LABELS` coerces to a string via the `else: value = raw` branch. | Accept. | Plan updated: `if path in ("decision.scene_mappings", "sink_labels"): continue`, docstring updated. | Resolved (plan) |
| F-3 | Dev | Minor | `str()` coercion in the planned `AIEngine.__init__` is dead defensive code; house line for `scene_labels` does no per-element coercion and would launder `123` silently. | Accept. | Plan updated: `list(config.get("sink_labels") or [])`. | Resolved (plan) |
| F-4 | Dev | Minor | Bootstrap `.get("sink_labels", [])` fallback is dead code — `load()` guarantees the key (DEFAULT_CONFIG + double `_validate`); neighbor uses direct access. | Accept. | Plan updated: `self.config["sink_labels"]`. | Resolved (plan) |
| F-5 | Dev | Minor | Plan left the whitespace question undecided ("after no stripping?"). House pattern (`scene_mappings.*.scent`) is `isinstance(v, str) and v` — no whitespace rule. | Accept — decide now: match the house pattern exactly; `"  "` passes validation (it is a valid CLIP prompt string); pin with a test. | Plan updated: reject non-str and `""` only — **superseded by QA79-09** (whitespace-only entries are rejected; the shipped rule is `entry.strip() == ""`). | Resolved (plan; superseded) |
| F-6 | Dev | Minor (nit) | `self._n_scene` duplicates derivable state; slice by `len(self.scene_labels)` is identical with no stale-counter risk. | Accept. | Plan updated. | Resolved (plan) |

Dev question-by-question confirmations (executed): `_classify` slicing is
fake-bundle-safe (numpy-only after `_softmax`; `_FakeProcessor.last["text"]`
is the verbatim-prompt assertion seam); dilution-without-renormalization
simulated with fake logits (`sum 0.9991 < 1`); sinks-alone → None before any
torch import; `_deep_merge`/`_strip_unknown_keys`/drift test all clean for a
flow-list line; no-new-event-types is consistent with the events constraint
(strip point precedes every payload); code-revert size claim accurate.

### QA (scenesense-test), 2026-12-23 — no Critical findings

QA independently re-ran the harness validity control (max |delta| 0.000000),
recomputed the gate numbers (14/16 → 11/16, Fire FP 2/16 → 1/16, GT
identical, AC4 empty), verified the baseline suite (376 passed, coverage 92%
vs 87 floor), measured NFR2 latency, and ran dilution/whitespace controls.
Probe scripts: `%TEMP%\qa79_review\` (outside repo and calibration dir).

| ID | Severity | Description (abridged) | PM response / Resolution | Status |
|----|----------|------------------------|--------------------------|--------|
| QA79-01 | Important | Objective/scenario 1 overstate the delivered effect — menu/UI-class imagery still fires; only `forest.jpg`/`syn_3`/`val_3` removals delivered | Accept. Objective + scenario 1 rewritten to the measured claim with the bound (stronger sink costs Forest GT); bound carried to D-010. Issue #79's own gate (strict decrease, no regression) is met — no issue rescope needed. | Resolved (spec) |
| QA79-02 | Important | Escape hatch is a silent-regression path: any extra prompt dilutes; one unrelated prompt regresses Forest GT; no cap on sink count; no operator signal | Accept. CONFIGURATION.md carries the measured sensitivity + re-run-the-gate rule; D-010 reopen condition on any `sink_labels` edit; boot INFO line gains the sink count. No runtime guards (document, don't build). | Resolved (spec/plan) |
| QA79-03 | Important | Published `scores` no longer sums to 1 with sinks; contract change undocumented; existing sum-to-1 test pins the opposite invariant for the no-sink path | Accept. FR2 states the contract change; `events.py` docstring + AI_ENGINE.md updated; tests pin `sum < 1` with sinks and `== 1` without; wording-drift pin on `DEFAULT_CONFIG["sink_labels"]`. | Resolved (spec/plan) |
| QA79-04 | Important | `gate79_report.py` cannot read variant-shaped spike files — the 11/16 figure was not reproducible with the documented command | Accept. Script extended (`--variant`, `--baseline`, AC4 spurious check); gate command of record now in the spec AC section, the plan, and the PR body. Verified: one command reproduces 14/16 → 11/16 + GT + AC4. | Resolved (tooling + docs) |
| QA79-05 | Important | "Inside the ~0.03 harness noise floor" mis-frames `sh_1`: 0.03 is D-004's *cross-implementation* drift; same-harness reproducibility is ≤0.001, so −0.003 is a real deterministic move leaving +0.0032 margin | Accept — same reasoning error shape D-005's review round caught. Noise-floor appeal dropped; margin stated numerically in the spec; "any change moving `sh_1` below 0.35 regresses Forest GT" is an explicit D-010 reopen condition. | Resolved (spec) |
| QA79-06 | Important | Settings-UI save whole-file-replaces `config.local.yaml`, destroying a hand-edited `sink_labels` (same as Dev F-1, with executed proof) | Accept (converges with F-1). Spec scenario 4 + plan rollback now name `config.yaml` as the durable place and state the UI-replace caveat. `save_overlay` redesign recommended against as out of scope. | Resolved (spec/plan) |
| QA79-07 | Minor | `scripts/ai_smoke.py` re-implements the ai_config wiring and would silently diverge (no sink) | Accept. Added to the plan's table: one-line pass-through. | Resolved (plan) |
| QA79-08 | Minor | `str()` coercion launders bad input (string → per-character prompts) | Accept — converges with Dev F-3; coercion dropped from the plan. | Resolved (plan) |
| QA79-09 | Minor | `"   "` passes the obvious `isinstance(v,str) and v` check; CLIP normalizes whitespace so it is a degenerate no-op prompt | Accept, over Dev F-5's "house pattern passes" reading: a whitespace-only sink is a config mistake, not a wording. Loader rejects `entry.strip() == ""` naming the index; comment notes the deliberate refinement; test pins it. | Resolved (spec/plan) |
| QA79-10 | Minor | Fake-bundle dilution test is vacuous unless the fixture's logits length tracks the prompt count | Accept. QA-side pin in the plan: logits length == prompt count, assert `len(proc.last["text"]) == len(logits)`. No production defensive code (coverage headroom). | Resolved (plan) |
| QA79-11 | Minor | Problem statement mixed GPU figures (0.789/0.422) with the CPU baseline file | Accept. Spec quotes the CPU reground consistently. | Resolved (spec) |
| QA79-12 | Minor | D-009's 11/16 must not be cited as corroboration (different removed set; generic dilution does not reproduce it) | Accept. D-010 cites spike numbers only; the one genuine cross-check (QA's `ctrl_neutral2` reproducing D-009's `sh_1` 0.338) is noted instead. | Resolved (D-010 directive) |
| QA79-13 | Minor | NFR2 "negligible" was unmeasured | Accept. Measured pair (text-encode 4.65 ms both ways; full call 79.4 → 85.9 ms median, n=20) now in NFR2 and directed into D-010. | Resolved (spec) |
| QA79-14 | Minor | "Strongest wording that holds `sh_1`" imprecise — c3/c4 also hold it, removing fewer FPs | Accept. Approach 4 reworded: "best warm-FP reduction among wordings that hold `sh_1`". | Resolved (spec) |

QA counter-questions 1–8 dispositioned by the resolutions above (1: spec
rewritten to the measured claim; 2: the issue's owner-approved gate is the
authorization for a gate-passing mechanism — the wording choice and its
bound are recorded in D-010 and the PR body for the owner's merge decision,
not a new owner ruling; 3: boot count line; 4: document, don't build; 5:
FR4/edge-cases now state the trajectory change + integration test; 6:
verbatim kept, validation rejects whitespace-only; 7: trigger list in the
spec Risks + D-010; 8: `config.yaml` is the durable rollback place).

**Round close.** All 14 QA findings + 6 Dev findings accepted or modified
with reasoning; none silently ignored. No unresolved blocking concerns; no
second round needed (all resolutions are doc/plan-level or delegated as
implementation/test pins). PM approves: `SPEC: APPROVED`, `PLAN: APPROVED`.

## Round 2 — whole-branch review (fresh reviewer, opus) + fix pass

Reviewer verdict: NOT merge-ready on one blocking item; everything else
merge-ready. Reviewer executed independently: suite 398 passed, ruff check
clean, the format gate (found the blocker), and 6 isolated trajectory probes
through the real AIEngine->stabilizer->DecisionEngine wiring.

| ID | Raised by | Severity | Description | PM response / Resolution | Status |
|----|-----------|----------|-------------|--------------------------|--------|
| C-1 | Whole-branch reviewer | Critical | CI format gate fails: `ruff format --check` rejects `app/ai/ai_engine.py` (prompts block) and `app/bootstrap.py` (long line + trailing comment); on-record evidence covered `ruff check` only | Accept. `ruff format` applied; bootstrap comment moved above the line for readability; `ruff format --check --exclude docs .` clean (74 files), suite re-run 398 passed | Resolved (fix pass) |
| M-1 | Whole-branch reviewer | Minor | Ledger F-5 row reads as the live decision, contradicting the shipped whitespace rule (QA79-09); file lacked a trailing newline | Accept. F-5 resolution cell marked superseded by QA79-09; trailing newline added | Resolved |
| M-2 | Whole-branch reviewer | Minor | D-010 condition (5) / spec edge-case bullet overstate the secondary-order-flip mechanism: within one event dilution is uniform so order cannot flip from it alone; a flip needs per-frame sink-mass variation (reviewer probe: identical order with/without sinks) | Accept. Both reworded to the narrower mechanism; "document, don't build" disposition stands | Resolved |
| M-3 | Whole-branch reviewer | Minor | Pre-existing on main: CONFIGURATION.md claims a `stabilizer.minimum_votes` key that does not exist in code | Out of #79 scope (pre-existing, flagged only to prevent mis-attribution). Not fixed here; carried for a future docs-hygiene pass | Open (out of scope) |

Also fixed in the pass: a stray edit artifact in the spec's Approaches
section (an orphaned code-fence fragment plus a file-path line), and the
bootstrap formatting restructure above.
