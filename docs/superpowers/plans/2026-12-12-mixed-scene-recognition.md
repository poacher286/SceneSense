# SS-011 Mixed-Scene Recognition Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace winner-take-all single-label recognition with a mixture-aware pipeline: per-label CLIP score vectors, an active-scene-set tracker with enter/exit hysteresis, and per-entered-scene scent firing.

**Architecture:** `_classify` keeps returning its full softmax probability vector (no extra forward passes); the stabilizer tracks per-label presence over a rolling window and publishes only on active-set change (`{primary, entered[], exited[], scores}`); the decision engine fires scent for each newly entered scene (primary first, secondaries by score) under the existing shared per-scent cooldown, and clears its current scene when the set empties.

**Tech Stack:** Python 3.12; existing deps only (numpy, PyYAML; torch/transformers stay inside the AI path). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-12-mixed-scene-recognition-design.md` (approved 2026-12-12)

**Branch:** `feat/mixed-scene-recognition` (already exists; doc commits `bf5cea5..7f70a59`). Do not work on main.

## Global Constraints

- Python 3.12; stdlib + existing numpy / opencv-python / mss / PyYAML; torch + transformers only inside the AI path — CI tests use fake bundles, never real images, and must never import torch.
- No additional encoder passes per frame: the score vector IS the existing `_softmax` output over the five prompts.
- Config drift guard (SS-008 D2): `config.yaml` and `DEFAULT_CONFIG` change in the same commit; `test_shipped_config_matches_defaults` must stay green.
- The stabilizer state machine stays single-threaded (AI thread); no new locks.
- Labels stay exactly Forest, Rain, Ocean, Snow, Fire (no vocabulary change).
- Copyrighted AC renders and calibration images are local-only — never committed.
- Every task ends with the full suite green: `.venv/Scripts/python -m pytest -p no:cacheprovider` and lint: `.venv/Scripts/python -m ruff check app tests`.
- Known parked flake: `tests/unit/stabilizer/test_scene_stabilizer.py::TestPerformance::test_process_latency` (<1 ms assertion, failed once under load in the SS-010 window, passed 3/3 isolated). If it fails in a loaded full-suite run, verify in isolation and report it by name — do not silently "fix" it.

## Review Focus

The five input classes the spec implies but no single test pins alone; each is pinned by the named test in the owning task:

1. **Confident alternating noise at 10 Hz** (Snow 0.90 / Fire 0.90 strobe — the exact shape of the shipped SS-010 tuning test): the tracker must stay silent. Pinned by T3 `test_alternating_confident_noise_emits_no_events`.
2. **Two-frame flash over a stable scene** (the PR #32 flash contract): no spurious event. Pinned by T3 `test_two_frame_flash_emits_only_startup_event`.
3. **Rank flip inside the active set** (rain overtaking forest while both are active): publishes nothing. Pinned by T3 `test_rank_flip_inside_set_emits_nothing`.
4. **Empty set → re-entry after a menu** (settled decision 2): fresh transition, scent fires once the cooldown has expired; the clear itself emits no `SceneChanged`. Pinned by T4 `test_empty_set_clears_current_scene_then_reentry_is_fresh`.
5. **Degraded inference mid-stream** (latched load failure or `None` scores): windows never advance, the set never empties. Pinned by T3 `test_none_scores_feed_nothing`.

## Rulings carried into this plan

Plan-phase rulings the executor must carry (each recorded again in the execution ledger if it bites):

- **Ruling 1 — enter/exit is UNANIMOUS ("all window frames"), not "majority".** The spec's Stabilization section says a label enters when its score clears the threshold "in a majority of window frames", but the spec's own anti-goal ("the SS-010 tuning tests' spirit … must carry over") and SC4 ("Alternating boundary noise: zero events") can only hold with unanimous windows: with majority-of-3 (= 2-in-a-row), confident alternating noise oscillates an event every tick (simulated: Snow enters t2, Fire enters t3 + Snow exits t3, repeat), and a 2-frame flash enters on its second frame — both violate the shipped SS-010 contract that PR #32 measured. Unanimous (buffer_size-in-a-row) reproduces the shipped tuning exactly: alternating noise → zero events, 2-frame flash → silent, immediate cut → event on the 3rd consecutive frame (tick 10, same as shipped). The hysteresis band (enter 0.35 > exit 0.20) still provides stickiness. **Cost if wrong:** enter/exit is one tick slower than majority would allow (0.3 s vs 0.2 s worst case at 10 fps) — still inside the 0.5 s SC2 budget.
- **Ruling 2 — empty-set clear emits no `SceneChangedEvent`.** The settled decision says the engine resets `_current_scene`; it does not say the clear publishes. Today `SceneChanged` fires only on accepted transitions to a scene; a clear is not one. The info log names the cleared scene. **Cost if wrong:** a future UI consumer must infer "no scene" from the stabilizer's `primary: None` events instead of a `SceneChangedEvent`; #28 can add it then.
- **Ruling 2b — `entered` containing the primary fires its scent exactly once** (the primary path owns it; secondaries exclude the primary). First detection (`entered=[Forest], primary=Forest`) must not double-fire Pine. **Cost if wrong:** a suppressed-by-cooldown duplicate scent, invisible to the user but noisy in logs.
- **Ruling 3 — `predict_scene` returns `dict[str, float] | None`** (the score vector; `None` on every guard/failure path). Top-label derivation moves to `on_frame_captured` and `scripts/ai_smoke.py`. Callers unpacking the old 2-tuple break loudly — there are only three (`on_frame_captured`, `ai_smoke`, tests), all migrated in T2. **Cost if wrong:** an unmigrated caller gets `dict | None` where it expects a tuple — caught immediately by the suite.
- **Ruling 4 — `enable_vote_weighting` is dropped** with the voting concept it belonged to (design left it a builder call). User overlays carrying it hit the existing unknown-key warning path. **Cost if wrong:** a user who set it re-learns via one warning line.
- **Ruling 5 — legacy `StableScene` dataclass stays** (unused dead code, out of SS-011 scope; deleting it is a separate cleanup). **Cost if wrong:** one stale dataclass remains; zero runtime effect.
- **Ruling 6 — `TestPerformance.test_process_latency` is migrated to the new input shape and kept** with its <1 ms assertion, plus a comment naming the parked flake. Removing it would hide the flake; the follow-up issue stays the user's call. **Cost if wrong:** the flake can still fail a loaded full-suite run; isolated passes are the accepted evidence.
- **Ruling 7 — window label universe = union of keys across window frames** (the stabilizer does not know the vocabulary; `f.get(label, 0.0)` treats a missing label as 0.0). **Cost if wrong:** a frame dict missing a label counts it below both thresholds — the conservative direction.
- **Tracker data structure (design left to builder): one vector window** — a single `deque(maxlen=buffer_size)` of score dicts, not five per-label deques. Simpler; 3 frames × 5 labels is trivial work per tick.

## Task 1: Config schema — enter/exit keys in, retired keys out

**Files:**
- Modify: `config/loader.py`, `config.yaml`, `tests/unit/config/test_loader.py`, `scripts/ai_smoke.py` (gate line only)

**Interfaces:**
- Consumes: nothing earlier.
- Produces: `DEFAULT_CONFIG["stabilizer"] == {"buffer_size": 3, "scene_enter_threshold": 0.35, "scene_exit_threshold": 0.20}`; validation errors naming `stabilizer.scene_enter_threshold` / `stabilizer.scene_exit_threshold`; `config.yaml` synced. T3 consumes these keys.

- [ ] **Step 1: RED — migrate `tests/unit/config/test_loader.py`**

  In the overlay test (currently asserts `minimum_votes` override at lines ~28–38), replace the override with the new key:

  ```python
  {"stabilizer": {"scene_enter_threshold": 0.40}},
  ```

  and assert: `scene_enter_threshold == 0.40`, `buffer_size == 3` (untouched default survives), `scene_exit_threshold == 0.20` (default survives).

  In the invalid-config table (currently lines ~79–83), delete the `minimum_votes` (×2), `confidence_threshold`, and `enable_vote_weighting` rows; add:

  ```python
  ({"stabilizer": {"scene_enter_threshold": 1.5}}, "scene_enter_threshold"),
  ({"stabilizer": {"scene_exit_threshold": -0.1}}, "scene_exit_threshold"),
  ({"stabilizer": {"scene_enter_threshold": 0.2}}, "scene_enter_threshold"),  # 0.2 <= default exit 0.20
  ```

  Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/config/test_loader.py -v`
  Expected: the overlay test and the three new rows FAIL (unknown keys are stripped without error today); the drift-guard test still passes (both files unchanged so far).

- [ ] **Step 2: GREEN — `config/loader.py`**

  `DEFAULT_CONFIG` stabilizer section becomes:

  ```python
  "stabilizer": {                         # Per-label presence tracking (SS-011)
      "buffer_size": 3,                   # Rolling window length (per-label quorum)
      "scene_enter_threshold": 0.35,      # ALL window frames >= this -> label enters (calibration-tentative)
      "scene_exit_threshold": 0.20,       # ALL window frames < this -> label exits; < enter = hysteresis band
  },
  ```

  In `_validate`, delete the `minimum_votes`, `confidence_threshold`, and `enable_vote_weighting` checks; add (after the `buffer_size` check):

  ```python
  enter = stabilizer["scene_enter_threshold"]
  if not _is_number(enter) or not 0 <= enter <= 1:
      raise ConfigError(
          f"stabilizer.scene_enter_threshold: must be a number 0..1 (got {enter!r})"
      )
  exit_ = stabilizer["scene_exit_threshold"]
  if not _is_number(exit_) or not 0 <= exit_ <= 1:
      raise ConfigError(
          f"stabilizer.scene_exit_threshold: must be a number 0..1 (got {exit_!r})"
      )
  if enter <= exit_:
      raise ConfigError(
          f"stabilizer.scene_enter_threshold: must be greater than "
          f"scene_exit_threshold (got {enter!r} <= {exit_!r})"
      )
  ```

- [ ] **Step 3: `config.yaml` stabilizer section (drift-synced, same commit)**

  ```yaml
  stabilizer:
    buffer_size: 3                 # Rolling window length (per-label quorum)
    scene_enter_threshold: 0.35    # Score >= this in ALL window frames -> label enters
    scene_exit_threshold: 0.20     # Score < this in ALL window frames -> label exits
  ```

- [ ] **Step 4: `scripts/ai_smoke.py` gate line**

  `gate = cfg["stabilizer"]["confidence_threshold"]` → `gate = cfg["stabilizer"]["scene_enter_threshold"]`

- [ ] **Step 5: Run the named tests, then the full suite + lint**

  Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/config/test_loader.py tests/unit/test_config.py -v`
  Expected: PASS.

  Run: `.venv/Scripts/python -m pytest -p no:cacheprovider` and `.venv/Scripts/python -m ruff check app tests`
  Expected: suite green (the stabilizer's `config.get` fallbacks absorb the removed keys until T3; `TestShippedConfigNoiseRobustness` behavior is unchanged because buffer 3 / min-votes 3 / conf 0.80 fallbacks reproduce the shipped tuning). Lint clean.

- [ ] **Step 6: Commit**

  ```bash
  git add -- config/loader.py config.yaml tests/unit/config/test_loader.py scripts/ai_smoke.py
  git commit -m "feat(config): SS-011 stabilizer enter/exit thresholds; retire vote-era keys"
  ```

## Task 2: AI engine emits per-label score vectors

**Files:**
- Modify: `app/ai/ai_engine.py`, `app/events/events.py` (`SceneDetected` dataclass), `scripts/ai_smoke.py` (`record()`), `tests/unit/ai/test_ai_engine.py`

**Interfaces:**
- Consumes: nothing earlier (independent of T1).
- Produces: `AIEngine.predict_scene(frame_data) -> dict[str, float] | None`; `AIEngine._classify(image_rgb) -> dict[str, float]`; `SceneDetectedEvent` bus payload gains `"scores": {label: prob}` while keeping `"scene"`/`"confidence"` (top label) — T3 consumes the `scores` field.

- [ ] **Step 1: RED — migrate/add tests in `tests/unit/ai/test_ai_engine.py`**

  Rewrite these existing tests to the scores shape:

  - `test_uniform_logits_give_uniform_confidence`: `scores = ai.predict_scene(...)`; `assert set(scores) == set("abcde")` and every value ≈ 0.2 (`abs(v - 0.2) < 0.01`).
  - `test_scaled_logits_peak_above_gate` → rename `test_scaled_logits_winner_takes_most`: `scores["e"] > 0.99` (the 0.80-gate framing is gone; the scaled-softmax math pin stays).
  - The four failure-path assertions `assert ai.predict_scene(...) == (None, 0.0)` (lines ~183, ~211–212, ~250, ~257) become `... is None`.
  - `test_frame_reaches_model_and_publishes` stays as-is (payload keeps `scene`/`confidence`) — it must still pass unchanged.

  Add:

  ```python
  def test_publishes_scores_vector(monkeypatch):
      # SS-011: the event payload carries the full per-label vector; scene/confidence
      # stay for backward compat (design: Recognition).
      bus = EventBus(_StubLogger())
      received = []
      bus.subscribe("SceneDetectedEvent", lambda data: received.append(data))
      labels = ["Fire", "Forest", "Ocean", "Rain", "Snow"]
      ai = AIEngine(bus, config={"ai_model": "clip", "scene_labels": labels})
      _fake_bundle(monkeypatch, ai, [[0.0, 0.0, 9.0, 0.0, 0.0]])
      img = np.zeros((4, 4, 4), dtype=np.uint8)
      ai.on_frame_captured(Frame(image=img, width=4, height=4, timestamp=time.time()))
      assert len(received) == 1
      assert received[0]["scores"][labels[2]] > 0.99
      assert abs(sum(received[0]["scores"].values()) - 1.0) < 1e-6
      assert received[0]["scene"] == labels[2]          # backward-compat fields kept
      assert abs(received[0]["confidence"] - received[0]["scores"][labels[2]]) < 1e-9
  ```

  Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/ai/test_ai_engine.py -v`
  Expected: the rewritten/new tests FAIL (`predict_scene` still returns a 2-tuple); `test_frame_reaches_model_and_publishes` passes.

- [ ] **Step 2: GREEN — `app/ai/ai_engine.py`**

  `_classify` returns the dict (HF logit_scale comment stays):

  ```python
  def _classify(self, image_rgb) -> dict[str, float]:
      # HF applies the model's logit_scale (~100) inside logits_per_image —
      # that scaled softmax is D5. SS-011 reuses this exact vector as the
      # per-label score vector (no extra forward passes, design Constraints).
      inputs = self._processor(
          images=image_rgb, text=self._prompts, return_tensors="pt", padding=True
      )
      inputs = {k: v.to(self._device) for k, v in inputs.items()}
      logits = self._model(**inputs).logits_per_image[0]
      if hasattr(logits, "cpu"):  # seam: real torch tensor; fake bundles return numpy
          logits = logits.detach().cpu().numpy()
      probs = _softmax(np.asarray(logits, dtype=float))
      return dict(zip(self.scene_labels, (float(p) for p in probs)))
  ```

  `predict_scene` -> `dict[str, float] | None`: every guard/failure path returns `None` (empty labels, no frame, load latch, predict exception); the success path returns the `_classify` dict inside the existing `timeit` block. Docstring updated: score vector or `None`.

  `on_frame_captured`:

  ```python
  def on_frame_captured(self, frame):
      """Callback invoked when new frame captured."""
      scores = self.predict_scene(frame.image)
      if scores is None:
          # debug, not error: load/prediction failures were already logged
          # once at their source — per-frame error logging would spam at 10 fps (D4).
          self.logger.debug("No scene prediction for frame; skipping publish")
          return
      top = max(scores, key=scores.get)
      self.logger.debug(
          "AI prediction: scene=%s, confidence=%.2f",
          top, scores[top], method="on_frame_captured"
      )
      self.event_bus.publish("SceneDetectedEvent", {
          "scene": top,
          "confidence": scores[top],
          "scores": scores,
          "timestamp": datetime.now(tz=UTC),
      })
      return (top, scores[top])
  ```

- [ ] **Step 3: `app/events/events.py` + `scripts/ai_smoke.py`**

  `SceneDetected` dataclass gains `scores: dict | None = None` (defaulted — positional construction in `test_events.py` stays valid) and its docstring notes the bus payload dict: `{"scene", "confidence", "scores", "timestamp"}`.

  `ai_smoke.py` `record()`:

  ```python
  scores = engine.predict_scene(image)
  ms = (time.perf_counter() - t0) * 1000.0
  timings.append(ms)
  if scores is None:
      print(f"{tag}: no prediction (degraded — see the error above)  {ms:.1f} ms")
      return
  top = max(scores, key=scores.get)
  confidence = scores[top]
  scenes[top] = scenes.get(top, 0) + 1
  confidences.append(confidence)
  verdict = f"PASS (>={gate:.2f})" if confidence >= gate else "below gate"
  print(f"{tag}  scene={top}  conf={confidence:.3f}  {ms:.1f} ms  {verdict}")
  ```

- [ ] **Step 4: Run the named tests, then the full suite + lint**

  Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/ai/test_ai_engine.py tests/unit/test_events.py -v`
  Expected: PASS (including `test_frame_reaches_model_and_publishes` unchanged, and all `test_events.py` dataclass tests).

  Run: `.venv/Scripts/python -m pytest -p no:cacheprovider` and `.venv/Scripts/python -m ruff check app tests`
  Expected: suite green (stabilizer + bootstrap still consume `scene`/`confidence`, which the payload keeps). Lint clean.

- [ ] **Step 5: Commit**

  ```bash
  git add -- app/ai/ai_engine.py app/events/events.py scripts/ai_smoke.py tests/unit/ai/test_ai_engine.py
  git commit -m "feat(ai): per-label score vector — _classify/predict_scene return dict|None, event carries scores"
  ```

## Task 3: Stabilizer active-set tracker (the switch)

**Files:**
- Modify: `app/stabilizer/scene_stabilizer.py`, `app/domain/scene.py`, `app/bootstrap.py` (three spots: fallback dict, `_handle_scene_detected`, `_log_stable_scene`), `tests/unit/stabilizer/test_scene_stabilizer.py` (rewrite), `tests/unit/stabilizer/test_stabilizer_logging.py`, `tests/unit/test_bootstrap_boot.py` (two tests), `tests/unit/test_pipeline_integration.py` (one test)
- Delete: `app/stabilizer/prediction_buffer.py`, `tests/unit/stabilizer/test_prediction_buffer.py`

**Interfaces:**
- Consumes: T1's config keys (`buffer_size`, `scene_enter_threshold`, `scene_exit_threshold`); T2's `scores` field on `SceneDetectedEvent` payloads.
- Produces: `SceneStabilizer.process(scores: dict[str, float] | None) -> Optional[StableSceneDetectedEvent]`; the bus payload `{"primary", "entered", "exited", "scores", "scene", "confidence", "timestamp"}` (`scene`/`confidence` mirror `primary` for backward compat); `StableSceneDetectedEvent(primary, entered, exited, scores, timestamp)` with `scene`/`confidence` properties. T4 consumes this payload.

**Ruling 1 applies here:** enter/exit require the condition in ALL window frames (buffer_size-in-a-row), not majority. The migrated noise-robustness tests below reproduce the shipped SS-010 tick numbers exactly.

- [ ] **Step 1: RED — rewrite `tests/unit/stabilizer/test_scene_stabilizer.py`**

  Keep the `MockEventBus` pattern and the `__main__` suite runner. New module-level helpers:

  ```python
  CONFIG = {"buffer_size": 3, "scene_enter_threshold": 0.35, "scene_exit_threshold": 0.20}
  LABELS = ("Fire", "Forest", "Ocean", "Rain", "Snow")

  def _vec(**over):
      """A full 5-label score vector; unspecified labels sit at 0.02 (below exit)."""
      return {"Fire": 0.02, "Forest": 0.02, "Ocean": 0.02, "Rain": 0.02, "Snow": 0.02, **over}

  def _st(config=None):
      return SceneStabilizer(event_bus=MockEventBus(), config=config or dict(CONFIG),
                             on_stable_change=None)

  def _events(st, frames):
      """(tick, primary) for every published event."""
      return [(i, e.primary) for i, f in enumerate(frames)
              if (e := st.process(f)) is not None]
  ```

  Test classes and their exact assertions (old classes that tested the voting mechanism are replaced, not migrated — the mechanism is gone):

  - `TestWarmup`:
    - `test_window_not_full_returns_none`: one `_vec(Forest=0.9)` → `process` returns `None`.
    - `test_first_entry_publishes`: 3× `_vec(Forest=0.9)` → event on tick 2; `event.primary == "Forest"`; `event.entered == ("Forest",)`; `event.scene == "Forest"` (property); `event.confidence == pytest.approx(0.9)`.
  - `TestHysteresis`:
    - `test_enter_needs_all_window_frames`: stream `[_vec(Forest=0.9), _vec(Forest=0.9), _vec(Forest=0.1)]` repeated 3× → `[]` (never 3-in-a-row ≥ 0.35).
      *(Note: with 9 frames the windows are [0.9,0.9,0.1], [0.9,0.1,0.9], [0.1,0.9,0.9], ... — no window is all-high.)*
    - `test_active_label_survives_band_frames`: Snow enters (3× `_vec(Snow=0.95)`); then 2 frames `_vec(Snow=0.25)` (inside the band: ≥ exit 0.20, < enter 0.35) interleaved with Snow 0.95 frames — construct: `[0.95]*3 + [0.25, 0.95, 0.25, 0.95]` → exactly one event total (the startup entry); no exit.
    - `test_exit_needs_all_frames_below_exit`: Snow 0.95 ×3 (enters t2); then `_vec(Snow=0.15)` ×3 → exit event on tick 5 with `primary is None`, `exited == ("Snow",)`.
  - `TestMixture`:
    - `test_two_labels_enter_together`: 3× `_vec(Forest=0.6, Rain=0.9)` → one event; `primary == "Rain"` (higher window avg); `entered == ("Forest", "Rain")` (sorted); `set(event.scores) == set(LABELS)` (the `_vec` helper fills all five keys, so the window union is the full vocabulary).
    - `test_rank_flip_inside_set_emits_nothing`: warm with 3× `_vec(Forest=0.6, Rain=0.9)` (one event), then 6 alternating-dominance frames `_vec(Forest=0.85, Rain=0.45)` / `_vec(Forest=0.45, Rain=0.85)` — both labels always ≥ 0.35 in every frame, so the set never changes → total events still 1.
    - `test_set_empties_publishes_primary_none`: Snow enters (3× 0.95); then 3× `_vec(Snow=0.02)` → event with `primary is None`, `exited == ("Snow",)`.
  - `TestNoiseRobustnessShippedConfig` (uses `dict(DEFAULT_CONFIG["stabilizer"])` — the shipped contract carried over; `from config.loader import DEFAULT_CONFIG`):
    - `test_alternating_confident_noise_emits_no_events`: 14 frames alternating `_vec(Snow=0.90, Fire=0.05)` / `_vec(Fire=0.90, Snow=0.05)` → `[]`.
    - `test_two_frame_flash_emits_only_startup_event`: `[Snow 0.95]×10 + [Fire 0.90]×2 + [Snow 0.95]×10` (as `_vec` dicts) → `[(2, "Snow")]` — same tick as the shipped test.
    - `test_immediate_cut_switches_on_third_prediction`: `[Snow 0.95]×8 + [Fire 0.90]×12` → assert the FULL event list (tick, primary, entered, exited):
      `[(2, "Snow", ("Snow",), ()), (10, "Fire", ("Fire",), ()), (11, "Fire", (), ("Snow",))]`
      Fire is recognized on its 3rd consecutive frame (tick 10 — the same cut latency the shipped tuning had); Snow's exit follows one tick later as its own set-change event (hysteresis needs all 3 frames below exit). The shipped test's single Fire event had no exit follow-up because the old mechanism keyed on dominant scene only.
  - `TestCrossfade` (SC3 mechanism, synthetic score stream — no images, no torch):
    ```python
    forest = [0.90]*4 + [0.60, 0.50, 0.45, 0.40, 0.30, 0.25, 0.15, 0.10, 0.05]
    rain   = [0.05]*4 + [0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70]
    frames = [{**_vec(), "Forest": f, "Rain": r} for f, r in zip(forest, rain)]
    ```
    Expected event sequence — assert the full list of `(tick, primary, tuple(entered), tuple(exited))`:
    `[(2, "Forest", ("Forest",), ()), (7, "Forest", ("Rain",), ()), (12, "Rain", (), ("Forest",))]`
    *(Verification: Forest enters t2 (3× 0.90 ≥ 0.35). Rain enters t7 (frames 5,6,7 = 0.35/0.40/0.45, all ≥ 0.35; window t6 has 0.30 → no). Forest exits t12 (frames 10,11,12 = 0.15/0.10/0.05, all < 0.20; window t11 has 0.25 → no). At t7 the primary is still Forest (window avg 0.45 vs Rain 0.40). Exactly one enter + one exit per transitioning label, zero oscillation.)*
  - `TestDegraded`:
    - `test_none_scores_feed_nothing`: `process(None)` ×5, `process({})` ×2, `process("Forest")` ×1 → all return `None`, no exception; then 3 valid `_vec(Forest=0.9)` frames → event on the 3rd valid frame (windows never saw the invalid feeds).
  - `TestLatencyBudget` (migrated): pure arithmetic `interval = 1.0/10; assert 3 * interval + interval <= 0.5` plus the shipped-config cut simulation already covered by `test_immediate_cut_switches_on_third_prediction` (no duplicate simulation).
  - `TestCallback`:
    - `test_callback_invoked_once_per_set_change`: `on_stable_change=calls.append`; 4× `_vec(Forest=0.9)` → `len(calls) == 1`.
  - `TestPerformance`:
    - `test_process_latency`: migrated to `_vec(...)` inputs; keep the `< 0.001` assertion with the comment `# parked flake: failed once under load in the SS-010 window; passed 3/3 isolated (follow-up issue)`.
  - Update the `__main__` suite list to the new class names.

- [ ] **Step 2: Run the rewritten file to RED**

  Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/stabilizer/test_scene_stabilizer.py -v`
  Expected: FAIL — `process()` still takes `(scene, confidence)`; events have no `.primary`/`.entered`/`.exited`.

- [ ] **Step 3: GREEN — `app/domain/scene.py`**

  ```python
  @dataclass(slots=True, frozen=True)
  class StableSceneDetectedEvent:
      """Published when the ACTIVE SCENE SET changes (SS-011).

      Emission rule: set-change only — a primary-only (rank) flip publishes
      nothing (design: Stabilization). `scene`/`confidence` mirror `primary`
      for backward compatibility.
      """

      primary: str | None
      entered: tuple[str, ...]
      exited: tuple[str, ...]
      scores: dict[str, float]
      timestamp: datetime = field(default_factory=lambda: datetime.now(tz=UTC))

      @property
      def scene(self) -> str | None:
          return self.primary

      @property
      def confidence(self) -> float | None:
          return self.scores.get(self.primary) if self.primary else None
  ```

  `StableScene` stays untouched (Ruling 5).

- [ ] **Step 4: GREEN — `app/stabilizer/scene_stabilizer.py` (full rewrite)**

  Keep the module docstring, `__init__` signature `(event_bus, config, on_stable_change=None, logger=None)`, the `on_stable_change` wiring, and the bus publish. New internals:

  ```python
  self.window_len = max(2, int(config.get("buffer_size", 3)))
  self.enter_threshold = float(config.get("scene_enter_threshold", 0.35))
  self.exit_threshold = float(config.get("scene_exit_threshold", 0.20))
  self._window: deque[dict[str, float]] = deque(maxlen=self.window_len)
  self._active: set[str] = set()
  # no _previous_scene / _initialized: emission is set-change-driven now
  ```

  Init log line: `"SceneStabilizer initialized: window=%d, enter>=%.2f, exit<%.2f"`.

  `process(self, scores: dict[str, float] | None) -> Optional[StableSceneDetectedEvent]`:

  ```python
  if not isinstance(scores, dict) or not scores:
      self.logger.warning("Skipping invalid scores: %r", scores)   # feeds nothing
      return None
  self._window.append(scores)
  if len(self._window) < self.window_len:
      return None                                    # warmup: window filling
  union = {l for frame in self._window for l in frame}   # Ruling 7
  entered, exited = set(), set()
  for label in union:
      frames = [f.get(label, 0.0) for f in self._window]
      if label in self._active:
          if all(s < self.exit_threshold for s in frames):
              exited.add(label)
      elif all(s >= self.enter_threshold for s in frames):
          entered.add(label)
  if not entered and not exited:
      return None                    # set-change-only: rank flips publish nothing
  self._active = (self._active - exited) | entered
  avg = {l: sum(f.get(l, 0.0) for f in self._window) / len(self._window) for l in union}
  primary = max(self._active, key=lambda l: (avg[l], l)) if self._active else None
  event = StableSceneDetectedEvent(
      primary=primary,
      entered=tuple(sorted(entered)),
      exited=tuple(sorted(exited)),
      scores=avg,
      timestamp=datetime.now(timezone.utc),
  )
  self.logger.info(
      "Stable scene set: primary=%s entered=%s exited=%s",
      primary, sorted(entered), sorted(exited),
  )
  payload = {
      "primary": primary,
      "entered": list(event.entered),
      "exited": list(event.exited),
      "scores": avg,
      "scene": primary,
      "confidence": avg.get(primary) if primary else None,
      "timestamp": event.timestamp,
  }
  self.event_bus.publish("StableSceneDetectedEvent", payload)
  self.on_stable_change(event)
  return event
  ```

  (Delete the `PredictionBuffer` import and all voting code. Keep `from collections import deque`; add `from datetime import datetime, timezone` as today.)

  Then delete `app/stabilizer/prediction_buffer.py` and `tests/unit/stabilizer/test_prediction_buffer.py`.

- [ ] **Step 5: GREEN — `app/bootstrap.py` wiring (three spots)**

  1. `initialize_stabilizer` fallback dict (lines ~205–209) becomes:
     ```python
     default_config = {
         "buffer_size": 3,
         "scene_enter_threshold": 0.35,
         "scene_exit_threshold": 0.20,
     }
     ```
  2. `_handle_scene_detected`:
     ```python
     def _handle_scene_detected(self, data: dict) -> None:
         """Feed raw AI detections into the stabilizer (no-op when degraded)."""
         scores = data.get("scores")
         if scores and self.stabilizer is not None:
             self.stabilizer.process(scores)
     ```
  3. `_log_stable_scene`:
     ```python
     def _log_stable_scene(self, data: dict) -> None:
         scene = data.get("scene")
         if scene is None:
             self.logger.info("Scene set emptied (menu/loading frame)")
             return
         self.logger.info(
             f"Stable scene: {scene} (confidence={data.get('confidence', 0.0):.2f}, "
             f"entered={data.get('entered') or []}, exited={data.get('exited') or []})"
         )
     ```

- [ ] **Step 6: GREEN — migrate the consumer tests**

  - `tests/unit/stabilizer/test_stabilizer_logging.py`: `CONFIG` → `{"buffer_size": 3, "scene_enter_threshold": 0.35, "scene_exit_threshold": 0.20}`; `test_injected_logger_receives_warning`: `stabilizer.process(None)` and assert `"Skipping invalid scores" in msg`.
  - `tests/unit/test_bootstrap_boot.py::test_scene_detected_event_feeds_stabilizer`: publish `{"scene": "Forest", "confidence": 0.9, "scores": {"Forest": 0.9}}`; the spy takes one arg: `def spy(scores): calls.append(scores); return original(scores)`; assert `{"Forest": 0.9} in calls`.
  - `tests/unit/test_bootstrap_boot.py::test_stable_scene_logged_on_bus`: publish the scores-shaped payload ×5; assertions unchanged (`stable[0]["scene"] == "Forest"` holds via the compat field; `"Stable scene: Forest"` log prefix holds).
  - `tests/unit/test_pipeline_integration.py::test_booted_app_stabilizes_scene_events`: publish `{"scene": "Forest", "confidence": 0.9, "scores": {"Forest": 0.9}}` ×5; assert `len(stable) == 1`, `stable[0]["primary"] == "Forest"`, `abs(stable[0]["confidence"] - 0.9) < 1e-9`; the `votes` assertion is deleted (votes are gone).

- [ ] **Step 7: Run the named tests, then the full suite + lint**

  Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/stabilizer/ tests/unit/test_bootstrap_boot.py tests/unit/test_pipeline_integration.py -v`
  Expected: PASS.

  Run: `.venv/Scripts/python -m pytest -p no:cacheprovider` and `.venv/Scripts/python -m ruff check app tests`
  Expected: suite green. The decision engine still reads `"scene"` (the payload keeps it), so decision tests pass untouched until T4. Lint clean.

- [ ] **Step 8: Commit**

  ```bash
  git add -- app/stabilizer/ app/domain/scene.py app/bootstrap.py tests/unit/stabilizer/ tests/unit/test_bootstrap_boot.py tests/unit/test_pipeline_integration.py
  git commit -m "feat(stabilizer): active-set tracker with enter/exit hysteresis; publish on set change only"
  ```

  (Deletions: `git add -A app/stabilizer/ tests/unit/stabilizer/` picks up the two deleted files — or `git rm` them in Step 4.)

## Task 4: Decision engine — entered-scene scent + empty-set clear

**Files:**
- Modify: `app/decision/decision_engine.py`, `tests/unit/decision/test_decision_engine.py`, `tests/unit/test_bootstrap_boot.py` (three `StableSceneDetectedEvent` payload spots, lines ~398, ~428, ~452), `tests/unit/test_decision_integration.py` (payload spot ~line 54)

**Interfaces:**
- Consumes: T3's payload `{primary, entered, exited, scores, scene, confidence, timestamp}`.
- Produces: `on_stable_scene(data)` semantics: primary path = SS-007 rules unchanged; each entered secondary fires its own `ScentTriggered` (score-descending order, shared cooldown); empty set clears `_current_scene` (no `SceneChanged`, Ruling 2).

- [ ] **Step 1: RED — migrate `_stable()` and add the new tests**

  In `tests/unit/decision/test_decision_engine.py`:

  ```python
  def _stable(primary, entered=(), exited=(), scores=None, confidence=0.9):
      scores = scores if scores is not None else ({primary: confidence} if primary else {})
      return {
          "primary": primary, "entered": list(entered), "exited": list(exited),
          "scores": scores, "scene": primary, "confidence": confidence,
          "timestamp": datetime.now(timezone.utc),
      }
  ```

  Existing tests keep their assertions (primary-only events behave exactly as today). Migrate the invalid-payload list in `test_invalid_payload_warns_and_never_raises` to:

  ```python
  for bad in ({}, {"primary": 42}, {"primary": ""}, "Forest",
              {"primary": "Forest", "entered": "Rain"}):
  ```

  Add the new tests (exact assertions):

  ```python
  def test_entered_secondary_fires_its_own_scent(make_engine):
      # Goal 4 (user-confirmed): rain starting in a forest smells like rain.
      e = make_engine()
      e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest"]))
      e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Rain"]))
      assert [c["current_scene"] for c in e.changes] == ["Forest"]   # primary unchanged
      assert [s["scent"] for s in e.scents] == ["Pine", "Petrichor"]

  def test_secondaries_fire_primary_first_then_by_score_descending(make_engine):
      e = make_engine()
      e.bus.publish("StableSceneDetectedEvent",
                    _stable("Forest", entered=["Forest"], scores={"Forest": 0.9}))
      e.bus.publish("StableSceneDetectedEvent", _stable(
          "Forest", entered=["Rain", "Ocean"],
          scores={"Forest": 0.5, "Rain": 0.4, "Ocean": 0.7}))
      assert [s["scent"] for s in e.scents] == ["Pine", "SeaBreeze", "Petrichor"]
      # Ocean (0.7) before Rain (0.4); both after the primary's Pine.

  def test_shared_cooldown_spans_primary_and_secondaries(make_engine):
      e = make_engine()
      e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest"]))
      e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Rain"]))  # Petrichor t=1000
      e.clock.advance(10)
      e.bus.publish("StableSceneDetectedEvent", _stable("Rain", entered=["Rain"]))
      # Transition Forest->Rain stands (SceneChanged), but Petrichor re-fire is
      # suppressed: 10 < 15 since the secondary fire at t=1000.
      assert [c["current_scene"] for c in e.changes] == ["Forest", "Rain"]
      assert [s["scent"] for s in e.scents] == ["Pine", "Petrichor"]

  ```python
  def test_empty_set_clears_current_scene_then_reentry_is_fresh(make_engine):
      e = make_engine()
      e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest"]))
      e.bus.publish("StableSceneDetectedEvent", _stable(None))
      assert e.changes == []            # Ruling 2: the clear emits no SceneChanged
      assert [s["scent"] for s in e.scents] == ["Pine"]
      e.clock.advance(15.1)
      e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest"]))
      assert [c["current_scene"] for c in e.changes] == ["Forest", "Forest"]
      assert [s["scent"] for s in e.scents] == ["Pine", "Pine"]   # fresh transition fires again

  def test_entered_containing_primary_fires_scent_once(make_engine):
      e = make_engine()
      e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest"]))
      assert len(e.scents) == 1

  def test_exited_scene_takes_no_action(make_engine):
      e = make_engine()
      e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest"]))
      e.bus.publish("StableSceneDetectedEvent", _stable("Rain", entered=["Rain"], exited=["Forest"]))
      assert [s["scent"] for s in e.scents] == ["Pine", "Petrichor"]
      assert [c["current_scene"] for c in e.changes] == ["Forest", "Rain"]

  def test_unknown_secondary_warns_and_is_skipped(make_engine):
      e = make_engine()
      e.bus.publish("StableSceneDetectedEvent", _stable("Forest", entered=["Forest", "Desert"]))
      assert [s["scent"] for s in e.scents] == ["Pine"]
      assert any("Desert" in w for w in e.spy.warnings)
  ```

  Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/decision/test_decision_engine.py -v`
  Expected: the new tests FAIL (engine reads `"scene"`, ignores `entered`); migrated existing tests pass.

- [ ] **Step 2: GREEN implementation — `app/decision/decision_engine.py`**

  Rewrite `on_stable_scene` (helpers `_is_known`, `_is_duplicate`, `_resolve_scent`, `_cooldown_active`, `_validate_mappings` unchanged):

  ```python
  def on_stable_scene(self, data: dict) -> None:
      if not isinstance(data, dict) or "primary" not in data:
          self.logger.warning(f"Ignoring stable scene with invalid payload: {data!r}")
          return                                              # rule 1a
      primary = data["primary"]
      entered = data.get("entered") or []
      scores = data.get("scores") or {}
      if not isinstance(entered, list):
          self.logger.warning(f"Ignoring stable scene with invalid payload: {data!r}")
          return
      if primary is None:
          # SS-011 settled decision: an empty active set clears the current scene
          # (menu/loading return = fresh transition). Ruling 2: no SceneChanged.
          if self._current_scene is not None:
              self.logger.info(
                  f"Scene cleared: empty active set (was {self._current_scene})"
              )
              self._current_scene = None
          return
      if not isinstance(primary, str) or not primary:
          self.logger.warning(f"Ignoring stable scene with invalid payload: {data!r}")
          return
      # --- primary path: SS-007 rules, unchanged semantics ---
      fires = True
      if not self._is_known(primary):
          self.logger.warning(f"Ignoring unknown scene (no mapping): {primary}")
          fires = False
      if fires and self._is_duplicate(primary) and self.config["ignore_duplicates"]:
          self.logger.debug(f"Duplicate scene suppressed: {primary}")
          fires = False
      if fires:
          resolved = self._resolve_scent(primary)                    # rule 4
          if primary != self._current_scene:                         # rule 3
              previous = self._current_scene
              self._current_scene = primary
              self.event_bus.publish("SceneChangedEvent", {
                  "previous_scene": previous,
                  "current_scene": primary,
                  "timestamp": datetime.now(timezone.utc),
              })
              self.logger.info(f"Scene changed: {previous} -> {primary}")
          scent = resolved["scent"]
          now = self.now_fn()
          if self._cooldown_active(scent, now):
              self.logger.debug(f"Scent suppressed by cooldown: {scent}")
          else:
              self._last_scent_emit[scent] = now                     # emission anchor (D4)
              self.event_bus.publish("ScentTriggered", {
                  "scene": primary,
                  "scent": scent,
                  "intensity": resolved["intensity"],
                  "duration": resolved["duration"],
                  "timestamp": datetime.now(timezone.utc),
              })
              self.logger.info(
                  f"Scent triggered: {scent} for {primary} "
                  f"(intensity={resolved['intensity']}, duration={resolved['duration']}s)"
              )
      # --- entered secondaries: SS-011 Goal 4 (user-confirmed). Primary first is
      # owned by the path above (Ruling 2b); secondaries by score desc, alphabetical
      # tie-break. Cooldown suppression skips ONLY this scene's scent.
      secondaries = sorted(
          (s for s in entered if s != primary),
          key=lambda s: (-scores.get(s, 0.0), s),
      )
      for scene in secondaries:
          if not self._is_known(scene):
              self.logger.warning(f"Ignoring unknown scene (no mapping): {scene}")
              continue
          resolved = self._resolve_scent(scene)
          scent = resolved["scent"]
          now = self.now_fn()
          if self._cooldown_active(scent, now):
              self.logger.debug(f"Scent suppressed by cooldown: {scent}")
              continue
          self._last_scent_emit[scent] = now
          self.event_bus.publish("ScentTriggered", {
              "scene": scene,
              "scent": scent,
              "intensity": resolved["intensity"],
              "duration": resolved["duration"],
              "timestamp": datetime.now(timezone.utc),
          })
          self.logger.info(
              f"Scent triggered: {scent} for {scene} (entered) "
              f"(intensity={resolved['intensity']}, duration={resolved['duration']}s)"
          )
  ```

  Update the module docstring: consumes `{primary, entered[], exited[], scores}`; exited scenes take no action; empty set clears.

- [ ] **Step 3: migrate the remaining payload spots**

  - `tests/unit/test_bootstrap_boot.py` (~398, ~428, ~452): each `{"scene": "Forest", "confidence": 0.9, "votes": 5, "timestamp": ...}` becomes `{"primary": "Forest", "entered": ["Forest"], "exited": [], "scores": {"Forest": 0.9}, "scene": "Forest", "confidence": 0.9, "timestamp": ...}`.
  - `tests/unit/test_decision_integration.py` (~54): same replacement in the Forest→Ocean→Forest loop.

- [ ] **Step 4: Run the named tests, then the full suite + lint**

  Run: `.venv/Scripts/python -m pytest -p no:cacheprovider tests/unit/decision/ tests/unit/test_decision_integration.py tests/unit/test_bootstrap_boot.py -v`
  Expected: PASS.

  Run: `.venv/Scripts/python -m pytest -p no:cacheprovider` and `.venv/Scripts/python -m ruff check app tests`
  Expected: suite green. Lint clean.

- [ ] **Step 5: Commit**

  ```bash
  git add -- app/decision/decision_engine.py tests/unit/decision/ tests/unit/test_bootstrap_boot.py tests/unit/test_decision_integration.py
  git commit -m "feat(decision): fire scent per entered scene; empty set clears current scene"
  ```

## Task 5: Calibration run (unattended; thresholds land)

Operational task — no production code until measurements say so. Harness is throwaway (lives in the calibration folder, never committed).

**Files:**
- Create (local, outside repo): `C:/Users/poach/scenesense-calibration/{royalty_free,ac_renders}/`, `labels.json`, harness script, results notes
- Modify (only if calibration moves the thresholds): `config/loader.py`, `config.yaml`

**Interfaces:**
- Consumes: T3's tracker (the harness imports the REAL `SceneStabilizer` from the repo — the mechanism under test is the shipped one).
- Produces: measured per-label activation rates + chosen enter/exit thresholds; config defaults updated only if the shipped pair misses a target.

- [ ] **Step 1: Assets first (settled decision 4)**

  Check `C:/Users/poach/.claude/jobs/20f201f0/tmp/calibration/` (7 royalty-free labeled photos: forest, forest2, forest3, ocean, rain, snow, fire) and `.../tmp/ac_shots/` (28 AC renders, prefixes bf_/ods_/rog_/sh_/syn_/uni_/val_). If either is missing, STOP and ask the user — re-acquisition is their call (design: assets may not persist).

  Copy both sets into `C:/Users/poach/scenesense-calibration/` (`royalty_free/`, `ac_renders/`). Never copy into the repo.

- [ ] **Step 2: Ground-truth labeling pass**

  Visually inspect each of the 28 AC renders (Read tool presents images); record which of the five labels are present — multi-label allowed (a rain+forest render gets `["Forest", "Rain"]`). Write `labels.json` in the calibration folder: `{"<filename>": ["Forest", "Rain"], ...}`. Never committed.

- [ ] **Step 3: Score every asset (unattended)**

  Throwaway harness in the calibration folder: load CLIP once (torch + cached weights are in the venv), run `AIEngine._classify`-equivalent scoring (or the engine's `predict_scene` with a fake bus) over every image; save the score matrices (`scores.json`: `{filename: {label: prob}}`) into the folder. ~35 images × ~100 ms CPU ≈ under a minute.

  Run: the harness.
  Expected: `scores.json` written; every image has a 5-label vector summing to ~1.0.

- [ ] **Step 4: Offline threshold sweep (no re-inference)**

  Harness part 2: for candidate pairs enter ∈ {0.25, 0.30, 0.35, 0.40, 0.45, 0.50}, exit ∈ {0.10, 0.15, 0.20, 0.25, 0.30} with exit < enter:
  - **Activation target (SC1/SC3):** for each label L, activation on a labeled render = `score[L] >= enter` (a held static image is 3 identical frames → unanimous enter). Count renders per label: target ≥ 80% of that label's renders.
  - **Crossfade target:** build `cv2.addWeighted` blends of representative labeled pairs (Forest+Rain, Forest+Snow, Forest+Fire — several mix ratios each), score the blends (this needs inference — do it in Step 3's pass instead: include blends in the scored set), replay each blend pair as a 3-frame-held stream through the REAL `SceneStabilizer` (import from the repo; buffer 3) → assert exactly one enter + one exit per transitioning label, zero oscillation.
  - **Alternating-noise target (SC4):** replay alternating real-render score vectors (e.g., Snow-render/Fire-render score vectors alternating) through the real stabilizer → zero events.

  Run: the sweep.
  Expected: a table of candidate pairs × targets. If (0.35, 0.20) meets all targets → keep it, no config change. Otherwise choose the pair that meets all targets with the widest hysteresis band (enter − exit), and update `DEFAULT_CONFIG` + `config.yaml` in ONE commit (drift guard), then re-run the suite.

- [ ] **Step 5: Record and report**

  Write results (per-label activation table, chosen thresholds, keep-vs-change decision) into the execution ledger and the final report. If NO pair meets ≥ 80% activation, STOP and report to the user — do not silently loosen the target (design: targets are the acceptance bar).

## Task 6: Display E2E verification (USER PRESENT)

Session task with the user — the harness is throwaway (job-tmp), not committed. Verifies SC2/SC3 on a real display; SS-009/SS-010 precedent.

- [ ] **Step 1: Prepare the throwaway player**

  In job-tmp, adapt the SS-009 `e2e_player.py` precedent: a fullscreen player showing (a) a hard-cut sequence between two scene clips/images and (b) a gradual crossfade. Fix the known 5 fps-hold artifact: drive the display update from a background thread with `time.sleep` intervals ≤ 0.1 s, or use a real video file if available.

- [ ] **Step 2: Run the app and observe**

  Start `python -m app.main` (real CLIP; first run may re-download — weights should be cached). Watch the log lines: `Stable scene: ... entered=... exited=...` and `Scent triggered: ...`.

  Check with the user:
  - SC2: hard cut → `Stable scene` event ≤ 0.5 s at 10 fps.
  - SC3: crossfade → exactly one enter + one exit per transitioning label in the log stream, no oscillation.
  - Settled decision 2: hold a menu/loading screen → `Scene set emptied` line; return to gameplay → fresh `Stable scene` + scent (after cooldown).
  - Goal 4: a rain-accent scene inside forest → `Petrichor` fires while `Forest` stays primary.

- [ ] **Step 3: Report**

  Record observations in the ledger; any miss is a finding to fix TDD before the branch is finished.

## Closing checks (run after Task 6, before finishing the branch)

- Full suite: `.venv/Scripts/python -m pytest -p no:cacheprovider` — green (report the parked flake by name if it fails under load; verify isolated).
- Lint: `.venv/Scripts/python -m ruff check app tests` — clean.
- Drift guard green (`test_shipped_config_matches_defaults`).
- Spec coverage sweep: every Goals/SC item maps to a committed test or a recorded measurement (T5/T6 output).