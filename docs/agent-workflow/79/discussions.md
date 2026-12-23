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
| F-5 | Dev | Minor | Plan left the whitespace question undecided ("after no stripping?"). House pattern (`scene_mappings.*.scent`) is `isinstance(v, str) and v` — no whitespace rule. | Accept — decide now: match the house pattern exactly; `"  "` passes validation (it is a valid CLIP prompt string); pin with a test. | Plan updated: reject non-str and `""` only. | Resolved (plan) |
| F-6 | Dev | Minor (nit) | `self._n_scene` duplicates derivable state; slice by `len(self.scene_labels)` is identical with no stale-counter risk. | Accept. | Plan updated. | Resolved (plan) |

Dev question-by-question confirmations (executed): `_classify` slicing is
fake-bundle-safe (numpy-only after `_softmax`; `_FakeProcessor.last["text"]`
is the verbatim-prompt assertion seam); dilution-without-renormalization
simulated with fake logits (`sum 0.9991 < 1`); sinks-alone → None before any
torch import; `_deep_merge`/`_strip_unknown_keys`/drift test all clean for a
flow-list line; no-new-event-types is consistent with the events constraint
(strip point precedes every payload); code-revert size claim accurate.

### QA (scenesense-test), 2026-12-23

_(pending — reviewer running)_