STATUS: DRAFT

# Plan — warm-rejection mechanism: sink labels (#79)

Spec: `docs/superpowers/specs/2026-12-23-warm-rejection-mechanism-design.md`
(measurement gate already executed 2026-12-23; numbers in the spec and in the
decision-record draft below are the evidence of record).

## Technical solution

A **sink label** is a CLIP prompt that competes in the `AIEngine` softmax but
never appears in any published event. It is vocabulary-adjacent config: a new
top-level `sink_labels` list. Scene vocabulary, prompts template, stabilizer,
decision engine, cooldown and Goal-4 secondary firing are untouched.

## Affected modules

| File | Change |
|---|---|
| `config/loader.py` | `DEFAULT_CONFIG["sink_labels"] = ["a flat illustration or user interface"]`; `_validate` checks list-of-non-empty-strings (house pattern: reject non-str and `""`; whitespace-only passes) + no duplicates; `_env_leaves` adds `"sink_labels"` to the existing explicit path skip (env-excluded like `decision.scene_mappings`) |
| `config.yaml` | add `sink_labels:` line mirroring the default (drift test) |
| `app/ai/ai_engine.py` | `__init__` reads `config.get("sink_labels")`; `self._prompts` = scene prompts + sink prompts (verbatim); remember sink prompt count; `_classify` drops the trailing sink entries from the returned dict (softmax denominator unchanged — no renormalization); module comment cites D-010/#79 |
| `app/bootstrap.py` | `initialize_ai` passes `"sink_labels": self.config.get("sink_labels", [])` in `ai_config` |
| `docs/implementation/AI_ENGINE.md`, `docs/implementation/CONFIGURATION.md` | document the seam, the verbatim-prompt rule, the no-renormalization dilution semantics, and the owner-tunable escape hatch |
| `docs/DECISIONS.md` | new **D-010** entry: decision, gate evidence (baseline 14/16 → 11/16, Fire FP 2/16 → 1/16, GT identical, control delta 0.000000), rejected alternatives with numbers, overfit caveat, reopen conditions |
| `docs/development/TASKS.md` | #79 status update |
| `docs/development/PHASE2-SCOPE.md` | §4.5 seam note: mark the `ai.scene_labels`-style seam as landed (as `sink_labels`) |
| `tests/unit/config/test_loader.py` (or sibling) | FR5 validation cases + drift + env-exclusion |
| `tests/unit/ai/test_ai_engine.py` | FR2/FR3/NFR3 fake-bundle cases |
| `tests/unit/test_bootstrap_boot.py` | sink_labels pass-through |
| `tests/integration/` | sink-dominant frame → no `ScentTriggered`; true-scene frame → firing incl. secondary + cooldown unchanged |

New modules: none.

## Code and data-flow changes

`AIEngine.__init__`:

```python
self.sink_labels = list(config.get("sink_labels") or [])
self.scene_labels = list(config.get("scene_labels") or [])
self._prompts = [PROMPT_TEMPLATE.format(l) for l in self.scene_labels] + self.sink_labels
```

(No `str()` coercion — the loader validates; no `_n_scene` counter — slice by
`len(self.scene_labels)` directly. Dev review F-3/F-6.)

`_classify` tail (only change):

```python
probs = _softmax(np.asarray(logits, dtype=float))
# Sink prompts compete in the softmax but never publish (D-010/#79):
# dilution, not renormalization — scene scores keep their diluted values.
n = len(self.scene_labels)
return dict(zip(self.scene_labels, (float(p) for p in probs[:n])))
```

Edge semantics pinned by tests: sink count 0 → identical behavior to today
(NFR3 regression test); sinks alone (no scene labels) → `predict_scene`
returns None via the existing guard (order in `predict_scene` is unchanged:
the guard tests `scene_labels`, which is unaffected by sinks).

Config validation (loader `_validate`, top-level, next to `ai_model`):

- not a list → `ConfigError("sink_labels: must be a list ...")`
- entry not a string, or `""` → ConfigError naming the index (house pattern
  `isinstance(v, str) and v`; whitespace-only entries pass — they are valid
  prompt strings; pinned by a test)
- duplicate entry → ConfigError naming the value

Env exclusion: add `"sink_labels"` to the existing explicit path skip in
`_env_leaves.walk` (docstring updated), matching the
`decision.scene_mappings` convention — not a type-based list skip (Dev
review F-2: no list defaults exist today; one explicit path is the house
shape).

## Config changes

New key `sink_labels` (top-level, list of strings). Default
`["a flat illustration or user interface"]` — the measured wording (spec
AC). Empty list restores pre-#79 behavior exactly. Not env-settable.
Settings UI: no change (key simply not exposed; `config.local.yaml` writers
unchanged).

## Test strategy

- **Unit (config)**: default sync (`config.yaml == DEFAULT_CONFIG` still
  green); valid custom list loads; non-list / empty string / duplicate →
  `ConfigError` with the key named; `SCENESENSE_SINK_LABELS=x` ignored with
  the existing unknown-env warning path.
- **Unit (ai_engine, fake bundle — CI never imports torch)**: prompts include
  sink strings verbatim after the scene prompts; `predict_scene`/
  `on_frame_captured` publish scene-only dicts (no sink key); diluted values
  asserted against the fake bundle's fixed logits (no renormalization);
  `sink_labels: []` byte-identical to today; sinks-alone → None.
- **Unit (bootstrap)**: `ai_config["sink_labels"]` equals the loaded config.
- **Integration (synthetic)**: fake-bundle AIEngine with sink labels wired
  through stabilizer → decision engine: sink-dominant score vectors produce
  no `SceneChangedEvent`/`ScentTriggered`; a true-scene sequence fires
  primary + entered secondary under the per-scent cooldown exactly as before
  (Goal-4 semantics guard, SS-011).
- **Local-only gate** (already executed; re-run recorded in the PR body):
  harness scripts under `C:/Users/poach/scenesense-calibration/harness/`
  (`warm_rejection_spike*.py`, `gate79_report.py`), run with `python -I`,
  paths as arguments. Nothing from the calibration directory is committed.

## Implementation sequence

Bootstrap: `"sink_labels": self.config["sink_labels"]` — direct access;
`load()` guarantees the key (Dev review F-4; the `or []` defense for partial
dicts lives in the AIEngine line, where direct constructors need it).

1. Dev: config loader + config.yaml + drift (tests for these are QA's).
2. Dev: `AIEngine` seam + bootstrap pass-through.
3. QA: unit + integration tests from the approved AC (may proceed in
   parallel; owns `tests/` only).
4. Dev: docs (AI_ENGINE.md, CONFIGURATION.md, DECISIONS.md D-010, TASKS.md,
   PHASE2-SCOPE note).
5. Full suite + ruff baseline comparison on changed files.

## Rollback considerations

Empty `sink_labels` in `config.local.yaml` disables the mechanism without a
revert (behavior identical to pre-change) — caveat: a settings-UI save
whole-file-replaces `config.local.yaml` and drops hand-edited keys the UI
does not manage (pre-existing `save_overlay` behavior, same as
`scene_mappings`; spec scenario 4 carries the same caveat). A code revert is
a small diff:
one loader key + validation, one AIEngine block, one bootstrap line, one
config.yaml line. No migration, no persisted state.

## Doc changes

As per the affected-modules table. D-010 records the gate evidence and the
rejected alternatives (numbers in the spec's Approaches section).

## Definition of done

- FR1–FR6 implemented; spec AC 1–4 hold on the recorded local gate run.
- Full suite green (baseline 376 + new tests), ruff: zero new findings on
  changed files.
- Docs updated; TASKS.md #79 marked; D-010 written.
- QA independent approval; whole-branch review passed; PR opened (never
  merged by the agent).