# SceneSense decision record

Living record of product and engineering rulings that are not obvious from the code.
Newest first. Each entry: the decision, the date, the evidence, and what would reopen it.

---

## D-020 — Memory-reduction spike: dynamic int8 and bf16 both fail the recognition and latency gates; the fp32 CLIP load path stands, ONNX stays deferred (#141)

**Date:** 2027-01-02. **Status:** decided — no integration; spike closed.

**Decision.** Neither measured memory-reduction variant ships. Dynamic int8
(`torch.ao.quantization.quantize_dynamic`, qint8 over the 146 Linear layers)
was 22% faster on CPU (p50 83.0 vs 106.2 ms) but (a) collapsed recognition —
top-1 agreement with fp32 on only 15/30 calibration renders with a systematic
bias toward Cave (8 of 15 flips), 2 correct→incorrect flips, max score drift
0.5016, 7 stabilizer-threshold crossings on ground-truth scores — and (b) did
not reduce RSS on this Windows host: the fp32→deepcopy→quantize churn leaves
~240 MB of allocator residue, landing steady-state *above* the fp32 baseline
(1342.6 vs 1100.4 MB) even though the quantized model's storage is 234 MB vs
605 MB fp32 (module introspection). bf16 weights saved 204 MB steady
(896.0 MB) but ran 5.0× slower on CPU (p50 528.1 ms vs the 200 ms budget —
no optimized bf16 kernels in this torch build) and still failed the drift
gate (max |Δ| 0.0528; 2 threshold crossings — the silent-behavior-change
pattern). No app code changed; the fp32 lazy-load path stands.

**Evidence.** Spike 2027-01-02: real `AIEngine` on the production config
(7 scene labels + 1 sink, D-002 template, D-010 dilution), 300-frame measure
runs + 30-render × 3-config accuracy run + 12-min leak window, harness in
the calibration workspace (never committed); full tables in
`docs/research/MEMORY_QUANTIZATION_EVAL.md`; run JSONs
(`mem_fp32_baseline/int8_run/bf16_run/acc_v1/leak_fp32.json`) in
`C:/Users/poach/scenesense-calibration/`. Baseline confirmed ~1.1 GB steady
RSS, p50 106.2 ms. Gates: int8 failed G1/G2/G3, bf16 failed G1/G3/G4 —
neither integration-eligible under the plan's decision rule (passing
G1–G4). Note: `torch.ao.quantization` is deprecated in torch 2.13
(migration target: torchao).

**Reopen if:** the ~1.1 GB footprint becomes a user-facing problem (then an
ONNX Runtime spike — new dependency + new inference path, its own decision);
the D-014 GPU path returns (device choice interacts with both memory and
latency); or new evidence that an int8 path preserves recognition on this
model — do not reopen on torchao alone; the accuracy wall, not the API, is
the blocker.

---

## D-019 — wokwi + firmware CI jobs go manual-only (workflow_dispatch); the PR gate stays lint + test

**Date:** 2026-12-30. **Status:** implemented (branch `chore/ci-manual-sim-jobs`).

**Decision.** The `firmware` (compile-only) and `wokwi` (simulation scenario)
jobs in `.github/workflows/ci.yml` stop running on pull requests and become
`workflow_dispatch`-only: trigger them from the Actions tab when `firmware/`
or `simulation/` changes. PR checks remain lint + test — the two
branch-protection required checks, unchanged. A manual dispatch also runs
lint + test (cheap); the simulation jobs are the point of the button.

**Evidence.** Owner directive after PR #136 (all four checks green,
2026-12-30): both jobs had run on every PR — wokwi ≈ 3.5 min of Actions time
plus WOKWI_CLI_TOKEN rolling quota per run, and it was the slowest check, so
PR feedback waited on it; the firmware compile adds ≈ 1 min. Firmware is
frozen (issue #20) and simulation changes are rare, so per-PR runs bought
little. Scenario verification stays available on demand: dispatch, or the
local runbook in `simulation/wokwi/README.md` ("Automated runs").

**Reopen if:** firmware/simulation work resumes at scale (issue #20 hardware
phase), the owner wants per-PR regression again, or a path-filtered variant
(only PRs touching `firmware/`/`simulation/`) is preferred over manual-only.

---

## D-018 — Scent Experience Manager Phase A: SEM owns release scheduling between engine and device; C1–C6 rulings and ratified deviations recorded (#135)

**Date:** 2026-12-30. **Status:** implemented (Phase A, branch
`feat/scent-experience-manager`); nothing physically verified — all timing
values are development-only defaults pending Phase B hardware validation.
(Plan/ledger reference this record as "D-013"; that ID is already taken by
the ESP32 firmware decision, so the SEM record takes the next free ID, D-018.)

**Decision.** The Scent Experience Manager (`app/sem/`, issue #135) ships as
the only publisher path to device scent output: `DecisionEngine` stays the
fire authority (untouched), `SerialController` is re-pointed from
`ScentTriggered` to `ScentAction`, and an 8-state machine with an injectable
clock sequences entry bursts, adaptive refreshes, purge transitions, exit
debounce and fault recovery. The round-1 rulings, ratified:

1. **C1 (resend conflict):** the controller's tested same-id retries +
   reconnect/fresh-id resend for the in-flight activate are KEPT (FR-3);
   spec §10 "no stale replay" is enforced one layer up (SEM cancels pending
   scheduling on fault, never re-enqueues pre-fault actions, and requires an
   acked `status_request` after `DeviceStateChanged connected=true`). A
   stale `stop` is never resent after link loss.
2. **C2 (purge expressibility):** Phase A purge = SEM-sequenced `stop` →
   stop-ack (output-off confirmation) → host-side purge window → target
   verification → activate. No fan-only/neutral-air wire primitive exists and
   the mechanical design is pending — purge effectiveness vs residual scent
   is explicitly PENDING PHYSICAL VALIDATION (spec §8 forbids claiming
   otherwise). No firmware change.
3. **C3 (contract naming):** no new scene event (reuse
   `StableSceneDetectedEvent`); no scent-profile table (durations live in
   `decision.scene_mappings`); scent/transition actions collapse into ONE
   `ScentAction` event with an `action_id` correlation field (`sem-N`, not
   wire `cmd-N`).
4. **C4 (scheduler):** NO separate ScentScheduler module — the SEM state
   machine + `tick()` IS the scheduler (single-pending-action rule).
5. **C5 (deterministic time):** `now_fn=time.monotonic` seam + public
   `tick()`; tests use FakeClock, zero sleeps; production runs a daemon
   `sem-tick` thread (the stabilizer publishes only on scene CHANGE, so a
   300 s refresh has no event to hang off).
6. **C6 (decision-engine layering):** DecisionEngine untouched; SEM adds
   only confirmation windows, refresh interval + max-consecutive, exposure
   budget, purge sequencing, fault/reconnect gating, exit debounce.
7. **Ratified deviations from spec §4:** `entry.duration_seconds` DROPPED —
   the entry burst carries the per-scene duration already resolved and
   validated by `decision.scene_mappings.*.duration` (single source of
   truth; a second global entry duration would duplicate it).
   `safety.session_exposure_budget_seconds` + `safety.action_timeout_seconds`
   ADDED (spec §7/§10 require them and need values); `safety.excluded_scenes`
   ADDED (env-override excluded as a list, like `sink_labels`).
8. **`enabled: false` → SEM inert, device silent** — subscribed but every
   handler no-ops (single code path; no "No subscribers" spam).
9. **Exposure budget gates REFRESHES only** — confirmed scene entries are
   user-driven and bounded by scene changes; refreshes are the only
   unattended repeat source.
10. **QA-12 startup safe state:** spec §10 bullet 1 (outputs OFF at startup)
    is satisfied without a startup status_request — the firmware boots its
    pins low (`controller.cpp:16-20`), the first activate only follows a
    successful handshake, and SEM starts IDLE publishing nothing until
    confirmation.
11. **QA-3a stale confidence (Phase A limitation):** the stabilizer publishes
    only on set-change/dominance-drift events, so the confidence SEM gates
    refreshes on is sampled at those events and can be arbitrarily old; true
    current-confidence gating needs an AI-side feed (Phase C candidate).
12. **DEV-9 lost-ack undercount (known limitation):** exposure tracks
    COMMANDED seconds, not device-side truth — a lost-ack resend can make the
    device fire twice; bounded by `protocol.retries` + one fresh-id resend;
    pending physical validation. An `acked` release outcome always counts
    toward exposure whatever state SEM is in (QA-1).
13. **QA-11 AI-failure stall (known limitation):** if recognition fails, no
    stable-scene events publish and confirmation/exit logic stalls on stale
    scene state; bounded by `adaptive_refresh.max_consecutive_refreshes` —
    unattended refreshes cannot continue indefinitely.
14. **Pause/loading flags are config-validated no-ops** until a game-state
    feed exists (Phase C); `safety.excluded_scenes` is the only
    excluded-state signal Phase A has.
15. **`ScentAction.reason` gains one value beyond the plan §3 vocabulary:**
    `safety_stop` — the exit-debounce stop and the fault best-effort stop are
    not described by the pinned three (confirmed_scene_entry,
    adaptive_refresh, transition_target). Stops otherwise reuse the pinned
    vocabulary (the transition's stop carries `transition_target`, per §3 —
    §7's "(reason: transition)" shorthand was read as prose, not a new
    vocabulary value; the two QA test files disagree on this point and the
    pinned §3 contract + SEM-005 settle it). PM ratified the
    `safety_stop` extension into the vocabulary (2026-12-30).
16. **PM rulings at integration time (2026-12-30):** (a) the FR9
    `test_end_to_end_vote_phase_within_500ms` re-point in
    `tests/integration/test_performance_budget.py` is RATIFIED — SEM's
    entry confirmation structurally supersedes FR9's pre-SEM endpoint
    (first prediction → activate on the wire ≤ 0.5 s), so the 0.5 s budget
    is now enforced on the perception chain (first prediction →
    `ScentTriggered`, which SEM does not touch) and the wire activate is
    asserted within the confirmation window; `docs/implementation/
    PERFORMANCE.md` amended accordingly. (b) QA interpretations
    (a)–(d) ratified: exit debounce anchors at the first qualifying tick;
    an in-flight refresh resolves before an exit stop (nothing can be
    un-sent); safe-state verification waits for a pending best-effort stop
    to resolve (single-pending rule); SEM deep-merges partial config dicts.
17. **Whole-branch review fix-pass rulings (2026-12-30):** the fresh
    whole-branch reviewer (92c638f..eef78a2) returned no Critical, two
    Important, five Minor findings. (REV-1, ACCEPT) `SerialController`
    `_send_stop` / `_send_status` link-loss return paths must call
    `_report_terminal_loss()`, restoring DEV-1's terminal-episode symmetry —
    a failed stop/status on a dead link ends the episode and
    `DeviceStateChanged` consumers must not silently miss it. (REV-2, ACCEPT
    with chosen behavior) spec §10 was silent on failures when
    `safety.disable_on_device_error: false`: a failed tracked action with
    gating off now soft-resets SEM scheduling and returns to IDLE (no wedge
    mid-release; a failed exit stop no longer re-fires without a fresh
    debounce window); the DEVICE_FAULT path with gating on is unchanged.
    Minors REV-3..REV-7 deferred with reasoning in
    `docs/agent-workflow/sem-phase-a/discussions.md`; REV-3 (Wokwi header
    honesty) lands in the same pass once SIM-013 goes green on the PR's CI.

**Evidence.** Plan `docs/superpowers/plans/2026-12-30-scent-experience-manager.md`
(APPROVED revision 1, after DEV-1..11 / QA-1..12 round-1 findings were ruled
in `docs/agent-workflow/sem-phase-a/discussions.md`); spec APPROVED. Software
verification only: deterministic FakeClock unit tests, simulated-transport
integration, Wokwi SIM-013 (stop/status round-trip, real firmware behaviour).
NOTHING is physically verified; simulation proves sequencing only.

**Reopen if.** (1) Phase B hardware measurement contradicts a timing default
— update config (all values are configurable) and this record; (2) a
neutral-air/purge-fan wire primitive lands in firmware — the C2 sequencing
can then express a real purge; (3) an AI-side confidence feed lands — retire
the QA-3a limitation; (4) a game-state feed lands — activate the
pause/loading gates.

**Related:** D-013 (firmware decisions — the ID this record was planned under),
D-011 (mixture semantics the engine layer keeps), D-012 (shared scents the
absorb rule depends on), D-017 (Wokwi/Velxio simulation roles), issue #135
(SEM Phase A), issue #20 (hardware validation — the Phase B gate),
`docs/implementation/SCENT_EXPERIENCE_MANAGER.md`.

---

## D-017 — Velxio full-scale simulation committed as the board-level complement; Wokwi CI stays the automated firmware gate; the `.vlx` firmware copy is a disclosed build artifact (#20)

**Date:** 2026-12-29. **Status:** implemented (PR #130, merged 866b96b);
hardware validation still owner-gated. Refines D-016 rulings 2–3; no Wokwi
change.

**Decision.** The full-scale Velxio simulation (`simulation/velxio/`, PR #130)
ships alongside the Wokwi simulation under three rulings:

1. **Two simulations, two roles — complement, not replacement.** Wokwi
   (`simulation/wokwi/`) remains the automated chip-level regression: it
   rebuilds the *current* firmware on every PR and asserts protocol/pin
   semantics (SIM-001..012). Velxio is the on-demand board-level validation:
   driver stage, gate networks, flybacks, coil/blower stand-ins and the 12 V
   rail — exactly what Wokwi cannot model — plus real component physics (its
   circuit-check engine caught two sizing errors during the build: a 0.25 W
   resistor burning out at 1.31 W, and a 47 Ω fan stand-in pushing 201.9 mA
   through a 2N7000). Retire condition for the Wokwi CI job: firmware declared
   bench-stable **and** a replacement gate re-running the protocol session —
   otherwise automated firmware coverage drops to zero.
2. **The `.vlx` embeds a firmware copy as a build artifact, with one disclosed
   deviation from D-016 ruling 2.** D-016's "real firmware unmodified" holds
   for Wokwi (its toolchain matches the repo pins). Velxio compiles
   arduino-esp32 core 3.x, which removed the channel-based LEDC API, so the
   embedded `controller.cpp` carries a version-conditional LEDC sim shim (the
   core 2.x branch is the original code path). The other five files are
   verbatim; `gen_fullscale.py` is the source of truth and reproduces the
   committed `.vlx` byte-for-byte; regenerate it after any firmware change.
   The repo firmware itself is untouched.
3. **Stand-ins are disclosed, not hidden; no CI for Velxio.** A 2N7000 stands
   in for the AO3400A-class driver FET (catalog gap), R+L parts stand in for
   solenoid/blower loads (wattages corrected after the circuit-check engine
   caught the first pass), the PSU's 1 A `currentLimit` plays the fuse role,
   and ArduinoJson 7.x compiles via the deprecated `DynamicJsonDocument`
   alias. Velxio has no verified headless run path, so this directory is an
   on-demand validation artifact — no CI job, by decision.

**Evidence.** Full protocol session replayed in the live sim 2026-12-29: boot
banner, hello, heartbeat, activate, same-id dedupe (ack, no re-fire), mid-run
replace, status `busy`, stop, all four nack paths, reset (ack → SW_CPU_RESET →
ready), post-reset activate. Circuit checks clean, SPICE 35 nets, sketch
259,840 bytes (8%). Byte-identical generator reproduction verified (`cmp`);
CI green on PR #130 (lint / test / wokwi / firmware). An earlier Circuits
Nerd prototype (not committed) covered the IRLZ44N 500 mA operating point.

**Reopen if.** (1) `firmware/scenesense_esp32/` changes — regenerate the
`.vlx` (one command) or the committed snapshot goes stale; (2) Velxio adds a
headless/CI run path — then weigh it as the firmware regression gate under
the Wokwi retire condition above; (3) the physical bench contradicts an
electrical claim the sim made — that is a firmware/hardware investigation,
and the disclosed stand-ins exist precisely to keep it interpretable; (4) the
Velxio catalog gains a suitable power FET or motor part — replace the
2N7000 / R+L stand-ins.

**Related:** D-016 (Wokwi sim + token-gated CI), D-013 (firmware decisions),
issue #20 (the only open issue — hardware validation),
`simulation/velxio/README.md` (disclosures + verification record),
`simulation/wokwi/README.md`, `docs/SceneSense_Hardware_Shopping_List.md`
§7 Gates 0–4 (the owner's acceptance sequence; both sims are pre-bench
evidence only).

---

## D-016 — Wokwi simulation shipped for the ESP32 firmware; `config.h` pin map stays canonical over the doc proposals; CI simulation gated on the owner token (#20)

**Date:** 2026-12-29. **Status:** implemented and CI-verified (PRs #126, #127);
hardware validation still owner-gated. Follow-up to D-013 (firmware delivered,
compile-verified, never run on hardware).

**Decision.** Three rulings from the Wokwi simulation work (brief:
`docs/SceneSense_Wokwi_Claude_Implementation_Brief.md`, owner-supplied via
ChatGPT plan):

1. **`firmware/scenesense_esp32/config.h` is the canonical pin map** (pine=18,
   cold_mint=5, petrichor=21, sea_breeze=19, smoke=22, fan PWM=23, LED=2),
   pinned by `tests/unit/device/test_firmware_protocol_parity.py`. The
   conflicting proposals — shopping-list §4 (valves 18/19/21/22/25, LED 26)
   and brief §3.1 — were **flagged, not applied**. The inconsistency is
   recorded in `simulation/wokwi/README.md` "Known issues"; whoever next edits
   `docs/SceneSense_Hardware_Shopping_List.md` must reconcile it with
   `config.h` (and re-run the parity test) before any pin change. The
   GPIO2/GPIO5 strapping-pin judgment call stays a Gate 0/1 hardware item.
2. **The simulation reuses the real firmware unmodified** — no
   simulator-specific adapter. LED indicators stand in for the MOSFET/coil
   loads (Wokwi has no scene-accurate solenoid/blower part); circuit notes
   (low-side driver, flyback orientation, supply separation, fuse placement)
   are documented in the sim README but are physical-build claims, not
   simulated ones. A lit simulated LED is not evidence of electrical safety.
3. **CI simulation is token-gated.** The `wokwi` job runs
   `simulation/wokwi/scenario.yaml` (SIM-001..SIM-012, 115 steps) on every
   PR using the `WOKWI_CLI_TOKEN` repo secret (owner-created 2026-12-29);
   it skips on fork PRs (no secrets there) and is additive to branch
   protection. The scenario API is alpha — a red `wokwi` job after a CLI
   upgrade is API drift first, firmware bug second.

**Evidence.** First scenario execution passed in CI on PR #127 (run
52546165060, wokwi-cli 0.29.1, "Scenario completed successfully"); re-run
green on the docs commit (run 52547100163). Firmware compile gate
(arduino-cli 1.6.1 / esp32 core 2.0.17 / ArduinoJson 6.21.5, checksum-verified)
green since PR #126. PM whole-branch review of #126: merge-ready-with-nits;
the one Important finding (SIM-012 dedupe-check timing could not
discriminate a re-fire) fixed in 6a3143e before merge.

**Reopen if.** (1) The owner rules the shopping-list §4 pin map correct —
then firmware, parity test, diagram, and docs change together; (2) the
physical bench contradicts anything the simulation asserted (that is a
firmware bug, not a simulation-scope question); (3) Wokwi drops/changes the
alpha scenario API — fall back to the documented manual mode (test-plan
mode B) or retire the CI job.

**Related:** D-013 (firmware decisions), issue #20 (the only open issue —
hardware validation), `simulation/wokwi/README.md` + `test-plan.md`,
`docs/SceneSense_Hardware_Shopping_List.md` §7 Gates 0–4 (the owner's
acceptance sequence; the simulation is a pre-bench smoke test only).

---

## D-015 — Settings-UI coverage is a deliberate 4-field subset; the rest of the config surface stays YAML/env-managed

**Date:** 2026-12-24. **Status:** owner ruling ("intentional") on the
settings-UI coverage question raised by the post-ship improvement scan; no
issue exists — this entry and its PR are the tracking record (D-014 approach).

**Decision.** The settings window (`python -m app.ui`) deliberately exposes
exactly four fields — serial port, monitor, capture FPS, simulation mode —
and `ConfigLoader.save_overlay` replaces the whole of `config.local.yaml`
with exactly those keys. This is the documented minimal surface (TASKS.md
#11 "Configuration UI (Minimal)"), **not** under-coverage to be fixed. The
remaining config surface (`capture_max_side`, `capture_backend`, `protocol`,
`ai_model`, `sink_labels`, `logging_config`, `stabilizer`, `decision`) is
managed through `config.yaml` / `config.local.yaml` / `SCENESENSE_*` env
overrides per CONFIGURATION.md.

**Why.** The UI serves the deploy-time hardware/setup toggles people change
per machine; everything else is a tuning or developer knob that already has
validation, docs, and an env-override path. Whole-file replace is deliberate
("never append — stale keys must not linger"; the UI is the local overlay's
sole writer — `save_overlay` docstring). Disclosed consequence: manual
`config.local.yaml` edits to non-UI keys are wiped on the next UI save —
such keys belong in `config.yaml` or the environment instead.

**Reopen if.** (1) The owner decides the UI should grow fields — the natural
next candidates (custom scent-mapping UI, user profiles) were already moved
to Phase 3 by the D-008 scope disposition; (2) whole-file replacement causes
real data-loss complaints, at which point merge-write semantics become the
question instead of coverage.

**Related:** TASKS.md #11 (the 4-field scope), CONFIGURATION.md (load order,
env overrides), `config/loader.py::save_overlay` (replace semantics), D-008
(Phase 2 scope dispositions).

---

## D-014 — GPU-path failure falls back to CPU once per run; recognition survives GPU glitches

**Date:** 2026-12-23. **Status:** owner ruling via decision dialog (option B
of the verified decision brief); delivered on branch `feat/gpu-cpu-fallback`,
tracking PR #95 — no issue exists for this ruling; the PR is the tracking
artifact (PR #94 approach).

**Decision.** A GPU-class failure no longer ends scene recognition for the
run. On a failure at model load, or at inference while the model is on
`cuda`, the engine keeps the D4 anti-spam observability — ONE ERROR naming
the device + exception class and ONE crash report (the report carries the
GPU-class exception; the CPU attempt's class + text ride in the ERROR line) —
then reloads the model on CPU exactly ONCE and continues recognizing for the
run. If the CPU attempt also fails, the existing D4 load latch stands
(recognition off for the run). The device is never revisited after a switch
(no flip-flop). Non-GPU-class predict failures — e.g., an odd frame shape —
keep today's per-frame None degradation on every device, and the load-failure
ERROR is now device-aware (it names the device(s) + exception class(s); the
old text gave device-blind network/cache guidance only).

**Failure classification (the implementation judgment call).** Path-based,
not exception-type-based: `_preprocess` is device-independent by construction
(pure numpy/cv2 — never touches the GPU), so its failures are frame-class on
every device and never trigger the fallback; load/inference failures while
the attempted or current device is `cuda` are GPU-class. Rejected: triggering
on ANY predict exception while on cuda (an odd frame would buy a misleading
~10 s GPU-blaming reload) and CUDA-exception-type heuristics (fragile — torch
surfaces assorted RuntimeErrors, and the load path cannot separate a network
failure from a driver failure by type at all). The ruling's "non-CUDA predict
failures" is read as "failures not attributable to the GPU class".
Misclassification is bounded: a true model-code bug on cuda costs one wasted
CPU reload, then degrades per-frame on CPU.

**Why.** The likeliest real-user GPU failure is a broken driver that still
reports `is_available() == True` — measured on this stack: CUDA_VISIBLE_DEVICES
masking is broken, torch 2.13.0+cu130/Windows reports availability with zero
visible devices (`docs/hardware/GPU_LATENCY.md:15-19`); an OOM or a mid-load
`.to(device)` failure looks the same from the engine's seat. Today that ends
recognition permanently even though CPU inference works: p50 85.8 ms vs the
200 ms budget (~2.3x headroom; the GPU's 35.1 ms is the ~2.4x-faster device —
GPU_LATENCY.md), and a mid-run device switch is score-safe: GPU↔CPU drift is
≤0.0009 across 46 vectors (D-004/D-006) — below even the tightest documented
margin (`sh_1` Forest +0.0032 under sinks, D-010), so the stabilizer's enter
0.35 is unreachable by device-switch noise alone. The CPU reload costs ~10 s
steady state (GPU_LATENCY.md) once per run, inline on the AI thread; the
failing frame degrades to None and capture never blocks (drop-oldest slot).
Disclosure: the "~10 s window is tolerable" claim is inferred from the
per-frame None degradation, not measured across a ~100-frame publish gap.

**Amends D-006 item 3.** "OOM/driver-failure behavior is unchanged and was
already defined by the D4 latches: a load failure turns recognition off for
the run..." — that clause is amended: a cuda load/inference failure now gets
exactly one CPU retry before the latch. The latch itself, the D4 anti-spam
counts, and the non-cuda degradation are unchanged.

**Closes PHASE2-SCOPE §4.3 scope item (ii)** — "a defined failure behavior
beyond the one-shot latch (a CUDA OOM, or a broken driver that still reports
`is_available()`, ends recognition for the run with no CPU retry — the
likeliest real-user failure)" (`docs/development/PHASE2-SCOPE.md` §4.3).
Item (i) (grad suppression) shipped with D-006; §4.3's other items were
dispositioned by D-006/D-008.

**Tests.** `tests/unit/ai/test_ai_engine.py`: cuda load failure → CPU retry
succeeds → recognition continues; both fail → latch stands (one error + one
report); cuda predict failure → exactly one CPU reload → later frames work on
CPU and the failing frame publishes nothing; the cpu-selected latch message
names the device; inference-path both-fail → latch; frame-class failure on a
cuda engine never triggers the fallback (regression guard for the
classification call). Fake-bundle pattern — CI never imports torch.

**Reopen if.** (1) Heavier models land and CPU-fallback latency leaves the
200 ms budget — the CPU path would no longer be a viable fallback and a
different ruling is needed; (2) the fallback measurably masks driver
regressions operators want as hard failures (the ERROR + crash report naming
the device is the mitigation; if operators need the hard stop, make the
fallback opt-out).

**Related:** D-006 (item 3 amended — the opt-in GPU path this hardens),
D-004 (the drift measurement that makes a mid-run switch score-safe),
`docs/development/PHASE2-SCOPE.md` §4.3 (scope item (ii) closed),
`app/ai/ai_engine.py`, `tests/unit/ai/test_ai_engine.py`,
`docs/hardware/GPU_LATENCY.md` (the measured facts).

---

## D-013 — ESP32 firmware: Arduino sketch at `firmware/scenesense_esp32/`, dedupe-by-id activate, hardware validation owner-gated (#20)

**Date:** 2026-12-23. **Status:** decided by the PM; delivered on
`feat/esp32-firmware`; compile-unverified and hardware-unvalidated (no ESP32
toolchain or board in the authoring environment — stated plainly, never to be
reported as tested).

**Decision.** Issue #20 (the last open Phase 1 issue) is dispositioned as:
firmware implementation now, hardware validation gated on the owner.

1. **Location:** `firmware/scenesense_esp32/`. The issue says it "establishes
   where firmware lives"; `docs/hardware/ESP32.md` sketches `firmware/` with
   `.cpp`/`.h` modules, which this follows (consolidated: one controller
   module covers the doc's fan/cartridge/heartbeat split). Deviates from the
   aspirational `firmware/esp32/src/include` sketch in
   `docs/architecture/PROJECT_STRUCTURE.md`: the Arduino sketch convention
   requires folder name == `.ino` name, and that doc's layout implies a
   non-Arduino toolchain.
2. **Framework: Arduino** (Arduino IDE / arduino-cli + esp32 core, ArduinoJson
   6.x). The record never names a framework; Arduino is the lowest-friction
   path for the owner to flash a DevKit-class board. ESP-IDF and PlatformIO
   were rejected on setup cost with no record support (ESP32.md itself
   sketches no framework or `.ino`).
   The wire contract is framework-independent.
3. **Activate semantics: dedupe by id, then replace.** A repeated activate id
   (host same-id retry after a lost ack) is acked WITHOUT re-firing, so one
   scene change never diffuses twice; a different-id activate while running
   replaces (one valve at a time). The `busy` error code exists in the
   vocabulary but is never emitted for activate.
4. **Pin map:** ESP32.md documents four valves for five cartridges;
   `cold_mint` gets GPIO5 (judgment call), and GPIO2 (status LED) is the
   doc's own choice despite being a strapping pin. Both flagged for board
   verification in `firmware/README.md`.
5. **Simplifications disclosed:** `hello` always answers `ready` (booting is
   not observable over serial); LED reduced to solid/blink (ESP32.md wants
   four patterns); `stop`/`status`/`reset` implemented per PROTOCOL.md even
   though the host does not send them in Phase 1.
6. **No host-side changes.** No parity gap found: `SimulatedTransport`
   already mirrors the response contract. Instead, a host-side parity test
   (`tests/unit/device/test_firmware_protocol_parity.py`) pins the firmware
   `config.h` constants (cartridge vocabulary, valve-pin table, error codes,
   protocol version) to `app/device/protocol.py` + `serial_controller.py`.

**Evidence.** Host suite green with the new parity test (435 passed; the
known intermittent `test_process_latency` fired in the full run and passed its
one permitted isolation re-run — unrelated to this change, which touches no
stabilizer code). No ESP32 toolchain exists on the authoring machine
(`arduino-cli`, `idf.py`, `pio` all absent from PATH), so the firmware is
compile-unverified; the PR says so explicitly.

**Reopen if.** The owner's hardware validation (checklist in
`firmware/README.md`) surfaces a protocol mismatch; the owner prefers a
different framework (the contract survives a port); D-003's reopen condition
fires (firmware needs sim-side busy/replace modeling in `app/`); or the
cartridge vocabulary changes (then update PROTOCOL.md, the host map, and
`config.h` together — the parity test enforces the link).

**Related:** issue #20, #19/PR #37 (host controller), D-003 (SimulatedTransport
as the behavioral reference).

---

## D-012 — Owner ruling adopts Beach and Cave into the shipped vocabulary: Beach→SeaBreeze (mirrors Ocean), Cave→Petrichor (quiet); D-009 condition 3 exercised; accepted costs disclosed (#63)

**Date:** 2026-12-23. **Status:** decided by the owner — D-009 reopen condition 3
exercised (owner override with the added SeaBreeze on `bf_1` accepted, plus the
scent-assignment ruling). Config-only: two `decision.scene_mappings` entries in
`config.yaml` / `DEFAULT_CONFIG`; no code change.

**Decision.** The owner adopted both gated candidates into the shipped
vocabulary (seven labels: the five shipped + Beach + Cave):

| Label | Scent | Intensity | Duration | Priority |
|-------|-------|-----------|----------|----------|
| Beach | SeaBreeze (shared with Ocean) | 0.30 | 2.0 | absent → 0 |
| Cave | Petrichor (shared with Rain) | 0.25 | 2.0 | absent → 0 |

- Beach's profile mirrors Ocean's exactly — same scent, same cartridge
  experience (the D-009 re-run's `ods_0`/`ods_3` switch is the same SeaBreeze).
- Cave is quiet — still space; quieter than Rain's 0.45/3.0. Petrichor is
  owner-named (shared with Rain).
- No `priority` on either entry (defaults to 0) — a disclosed choice: neither
  label arbitrates above the other secondaries.
- No new cartridges: both scents are existing (SeaBreeze, Petrichor); the
  shipped cartridge set is unchanged.
- The proposed profiles were shown to the owner with veto-at-review; applied
  as proposed.

**Accepted costs (owner-disclosed; measured in the D-009 re-run, B_7_sink
column — the adopted state: 7 scene prompts + 1 sink):**

1. `bf_1` (burning Caribbean fort, truth Fire) flips top-1 to Beach 0.420 over
   Fire 0.403 → SeaBreeze (~0.20 presence-scaled) AND Smoke (~0.33) dual-fire,
   neither suppressed — the scents differ, so the per-scent cooldown does not
   cross them. The owner explicitly accepts SeaBreeze over a burning fort.
2. `ocean.jpg`: Ocean collapses 0.976 → 0.127 (Beach 0.870 tops) — a
   label-level regression the owner accepts; the scent-level experience is
   unchanged because Beach and Ocean share SeaBreeze. Forest detection also
   drops 3/5 → 2/5 assets and Ocean 6/7 → 5/7 in the measured variant.
3. Cave is inert on the current library: max 0.337 (`sh_3`), never ≥ 0.35
   enter. The entry future-proofs the slot for cave renders (D-009 condition 1);
   it fires nothing today.

**Gate evidence.** The D-009 re-run (2026-12-23) is the adopted-state evidence:
its B_7_sink variant IS the shipped state after this change, and findings 2/3/5
of its result section carry the numbers above (harness `gate_replay_d009.py`,
calibration-local artifact — never committed).

**Reopen if.** (1) revert = remove the two `scene_mappings` entries — the
vocabulary is config-driven, no code change; (2) a future real-game run objects
to either cost — the same revert path; (3) condition-1 cave/beach renders enter
the library — the D-009 gate may be re-run as behavior confirmation, not as an
adoption decision.

**Related:** D-009 (the gate, its re-run, and condition 3 exercised here),
D-011 (SS-012 presence mechanics behind the ~0.20/~0.33 figures), D-010 (sink
dilution in the measured variant), D-004 (enter threshold, `sh_1` fragility).

---

## D-011 — Mixture decision semantics shipped (SS-012): presence-scaled intensity, priority + recoverable deferral, dominance drift; calibration-tentative constants stand; Target-1 reinterpretation recorded (#84)

**Date:** 2026-12-23. **Status:** shipped via PR #84 (merge commit 7685d2e);
spec and plan owner-approved 2026-12-23; Target-1 reinterpretation ratified by
the owner's merge (evidence trail below).

**Decision.** The decision layer above SS-011's active-scene set became
mixture-aware in its outputs (Approach A — amplitude enrichment, owner-chosen
from the brainstormed alternatives; spec:
`docs/superpowers/specs/2026-12-23-mixture-decision-semantics-design.md`):

1. **Intensity tracks presence.** Fired-scent intensity = mapping base ×
   (floor + (1−floor) × presence scale); the scale ramps from the enter
   threshold (payload-carried `enter_threshold`, module fallback 0.35) to
   `intensity_saturation`. Output bounded in [base×floor, base].
2. **Priority + recoverable deferral.** `scene_mappings[scene].priority`
   (optional int, absent/non-int → 0) orders competing secondaries (priority
   desc, score desc, name asc). Cooldown-suppressed fires pend in a bounded
   list (8 entries, one per scene), expire on scene exit, clear on empty set,
   and re-fire through the direct scent channel once the cooldown lifts and
   the scene is still active — no SceneChanged, no dedup gate.
3. **Dominance drift.** With the active set unchanged, a non-anchor label's
   window average crossing `avg[anchor] + dominance_margin` (δ) publishes a
   bounded drift event; the anchor ratchets to the new top. Set-change and
   drift are mutually exclusive per window update.

Untouched by design: AI engine, published scores, enter/exit thresholds
(0.35/0.20), SerialController, wire protocol. Additive event-contract keys:
`dominance_shift`, `enter_threshold`, optional `presence`.

**Calibration constants.** δ=0.10, floor=0.6, saturation=0.75 are
calibration-tentative and were confirmed unchanged by the 2026-12-23
unattended run on the 37-asset local library: zero wobble leaks across all
five same-label sequences; genuine crossfades fire at bounded depths
(0.159–0.172, max flip excess ≤ 0.099); the AI path is byte-identical
(888/888 values). No config commit was warranted. A headless display session
(real CLIP + real bus + simulated transport) observed the drift emission and
the full deferral lifecycle end-to-end; the owner-present on-screen variant
remains re-runnable from the harness.

**Target-1 reinterpretation (ratified).** The plan's literal Target 1 ("ZERO
drift publications per same-label multi-asset sequence") was contradicted by
the recorded library: Snow's sequence carries a genuine dominance crossing
(rog_3's vector surges Ocean 0.482 > Snow 0.477; fire depth 3.2×δ). The
calibration harness re-encoded the wobble criterion as "no drift fire below
2×δ" — wobble inside the band cannot fire at all — because raising δ above
~0.32 would suppress every genuine T2 crossing fire. The PR #84 body asked
for conscious owner ratification at merge; the owner merged PR #84
2026-12-23 with the request published on its face and approved the follow-up
docs pass naming this ratification entry — recorded as ratified by merge.
An explicit veto remains: the constants are config keys, and a literal-
criterion rerun is a harness change, not a code change.

**Follow-up bundle (same day).** Closing the SS-012 review's deferred minors:
the loader now cross-checks `intensity_saturation > scene_enter_threshold`
(the spec-stated relationship, previously guarded engine-side only — a
misconfig used to degrade silently to a stepped ramp), and `config.yaml`
carries a commented `priority` example at the mappings.

**Reopen if.** (1) real game-footage renders enter the library — recalibrate
δ / floor / saturation against them; (2) wobble leaks above 2×δ appear on
new assets — retune δ; (3) the owner rejects the Target-1 record — rerun the
harness with the literal criterion.

**Related:** D-009 (reopen condition 2 — the multi-label / gradual-scene
decision redesign — is met by this entry; see its postscript), D-010 (warm
rejection operates upstream of the enter threshold, untouched), D-004 (enter
threshold, baseline scores), D-002 (calibration-template precedent), D-008
(owner dispositions).

---

## D-010 — Warm rejection via sink labels: shipped as top-level `sink_labels`; warm any-label FP 14/16 → 11/16 with GT identical, menu/UI-class warm FPs largely still fire (#79)

**Date:** 2026-12-23. **Status:** shipped via issue #79 (gate executed under
the owner-approved process; this entry records the wording choice and its
measured bound for the owner's merge decision). Thresholds (0.35/0.20, D-004),
the dependency stack (D-008 ruling 1), and vocabulary-firing semantics are
untouched — the mechanism is vocabulary-adjacent config: a new top-level
`sink_labels` key, on by default.

**Decision.** A **sink label** is a CLIP prompt that competes in the
`AIEngine` softmax but never appears in any published event. The default
wording is `"a flat illustration or user interface"`; each entry is used
**verbatim** (not run through `PROMPT_TEMPLATE` — a sink describes non-scene
imagery). Sink entries are dropped from the published score vector **without
renormalization** — the sink absorbs the residual softmax mass that D-001
showed inflating whichever scene label is nearest, and scene scores keep
their diluted values. Contract change: with sinks present the published
`scores` vector no longer sums to 1 (measured: `forest.jpg` sums to ~0.19);
with `sink_labels: []` pre-#79 behavior is reproduced exactly, sum-to-1
included. Stabilizer, decision engine, cooldown, and Goal-4 secondary firing
are byte-identical in behavior — their inputs simply carry no sink keys.

**Gate evidence (2026-12-23, 37-asset local library, CPU, repo venv, shipped
preprocessing + softmax shape; local-only harness, never committed).**
Baseline (`scores_b32_cpu_reground.json`, recorded D-004/D-009 run): warm
any-label FP 14/16, warm Fire FP 2/16, GT activations Fire 2/4, Forest 3/5,
Ocean 6/7, Rain 2/2, Snow 6/7. Mechanism (`sink_c1` wording): warm any-label
FP **11/16**, Fire FP **1/16**, GT **identical**, no new spurious secondary
on any GT render. Removals: `forest.jpg` (Forest 0.640 → 0.124, sink 0.806),
`syn_3` (Rain 0.358 → 0.347), `val_3` (Fire 0.411 → 0.325). Reproducible
gate command:

```
.venv/Scripts/python -I harness/gate79_report.py . \
    scores_b32_cpu_reground.json scores_warmrej5_b32_warmrej5.json \
    --variant sink_c1 --baseline scores_b32_cpu_reground.json
```

Harness validity control: the shipped five-label set re-scored through the
spike machinery reproduces `scores_b32_cpu_reground.json` to max |delta|
**0.000000**; QA independently re-ran the same control (0.000000).

**Delivered bound (QA round 1, honest framing).** Issue #79's gate (strict
decrease, no GT regression) is met — but the illustration-class photograph is
the kill, plus the candle-lit `val_3` Fire FP; **menu/store/launcher-class
imagery (`rog_0`, `sh_3`, `sh_0`, `bf_4`, `uni_1`, …) largely still fires** —
the sink takes only 0.002–0.23 of their softmax, and every wording strong
enough to compete with UI imagery regresses the Forest GT borderline (below).
`sh_1` Forest moves 0.356 → 0.3532 under the mechanism — a real deterministic
move, not a noise floor (same-harness reproducibility ≤0.001; D-004's ~0.03
figure is *cross-implementation* drift, QA79-05) — leaving the GT Forest
activation at a **+0.0032 margin** over enter. The fragility is inherited
from D-004 (baseline margin +0.006, `sh_1` recorded as the fragile
borderline); the mechanism consumes most of it. Do **not** cite D-009's 11/16
as corroboration — same count, different removed-asset set, and QA's controls
show generic dilution does not reproduce it (QA79-12); the one genuine
cross-check is QA's `ctrl_neutral2` dilution control reproducing D-009's
`sh_1` drop (Forest 0.338, below enter).

**Rejected alternatives (measured, same session and gate shape).**

1. **Enter-margin rule (top-1 − top-2 ≥ margin) — dead offline.** Warm FPs
   carry large margins (`rog_0` 0.747, `sh_0` 0.680, `bf_4` 0.662) while GT
   activations sit at thin ones (`sh_1` Forest margin 0.073, `uni_2` 0.140,
   `rog_3` 0.005); no separating value exists.
2. **Stabilizer hysteresis / vote retuning — structurally inert.** The gate
   metric is static imagery: every window frame is identical, so no window or
   vote configuration changes any counted score. (It would address live
   oscillation, a different problem; Ruling-1 unanimity is a shipped
   contract.)
3. **Aggressive sink wordings — GT regression.** "game footage:
   None/No scene/Nothing/not a scene" all drop Forest to 2/5 (dilution kills
   `sh_1` 0.356); a UI-flavored "game footage: a menu, map or interface"
   fires on AC renders' HUD elements (`bf_1` sink 0.637, `sh_4` 0.893 —
   Ocean/Forest GT regress); the strongest non-template sink ("an
   illustration, poster, menu, map or interface screen", 7/16 warm FP) still
   kills `sh_1` (Forest 0.306/0.252). Sink strength trades directly against
   `sh_1` survival; among the four measured c-series wordings the chosen one
   is the **best warm-FP reduction among wordings that hold `sh_1`**
   (QA79-14). QA's dilution controls show the wording is load-bearing:
   generic dilution does not reproduce 11/16 with GT intact (`ctrl_neutral1/2`:
   13/16 with Forest 2/5; `ctrl_scene6`: 11/16 but Forest 2/5 + Ocean 5/7) —
   AC 1 alone cannot discriminate, AC 2 + AC 4 jointly can.
4. **Definitional per-label wordings (D-004's written truth rules).**
   `fire_def` raises warm Fire FP to 7/16; `rain_def` drops Rain to 1/2
   (`syn_2` 0.493 → 0.321); `forest_def` regresses Ocean 5/7 and Snow 5/7;
   `ocean_def` regresses Snow 5/7 and warm FP to 16/16; `snow_def` alone
   passes (13/16) but needs a second per-label-prompt seam, and combined with
   the sink it introduces a new spurious secondary — `bf_1` (true fire) gains
   Snow 0.511, i.e. ColdMint fires on a burning render. Rejected on the AC-4
   guard and seam cost.

**Performance (NFR2, measured, CPU, n=20, same image).** One extra text
prompt per inference (encoder batch 5→6): text-encode median unchanged at
4.65 ms; full inference call 79.4 → 85.9 ms median — inside run-to-run
spread, far under the 200 ms budget. No extra forward pass.

**Escape hatch.** An owner who disagrees with the wording can edit
`sink_labels`; the durable place is repo-level `config.yaml` — a
settings-UI save whole-file-replaces `config.local.yaml` and drops hand-edited
keys the UI does not manage (same exposure as `scene_mappings`). Sink
dilution is global and uncapped: every added entry dilutes every scene score
on every frame, with no runtime warning. Measured sensitivity (QA79-02): one
unrelated prompt ("a photo of a rock") regressed the Forest GT borderline.
**Re-run the gate after any `sink_labels` edit** (CONFIGURATION.md carries
the warning).

**Reopen if.** (1) Any change moves `sh_1` Forest below 0.35 (Forest GT
regression — the +0.0032 margin is the binding constraint; check `sh_1`
first). (2) `PROMPT_TEMPLATE`, `_preprocess`/`_MAX_SIDE`, `CLIP_MODEL_ID`,
the enter threshold, or library membership changes without a gate re-run.
(3) Any `sink_labels` edit without a gate re-run. (4) The owner rules
menu/UI imagery must stop firing (this record documents the bound: the
chosen wording does not deliver that). (5) Secondary-order flips under
shared-scent mappings prove costly live — the decision engine sorts entered
secondaries by diluted scores; within one event the dilution is uniform so
order cannot flip from it alone, but per-frame sink-mass variation can
change the window-average ratio of two labels entering together (whole-branch
review probe: order identical with and without sinks; same exposure class as
D-009's reopen condition 2).

**Postscript (2026-12-23, sink-wording exploration spike; owner ruling: keep
shipped).** Five single-entry wordings plus a two-entry stack, measured in one
CPU session through the shipped `AIEngine` path (37-asset library, 16-warm
denominator, enter 0.35; local-only harness `harness/sink_wording_spike.py`,
log `logs/sink_wording_spike.txt`, scores `scores_sinkword_b32.json` —
calibration dir, never committed). Baseline validity: the shipped wording
reproduced the recorded numbers bit-for-bit (max |delta| 0.000000 over 185
values against the D-009 replay's shipped-5+sink column), so the candidates
are comparable to this entry. Warm FP under both counting rules — identical
sets, because with the shipped five-label set the D-009 variant-set rule and
the tool of record's fixed-five rule coincide (sinks never publish): shipped
11/16; "a flat illustration, painting or user interface" 9/16; "a video game
menu or inventory screen" 2/16; "a video game store page or launcher screen"
3/16; "character key art or promotional artwork" 2/16; shipped + "a video
game menu or store screen" (two entries) 0/16. The four strong variants buy
their reductions with global dilution — mean sink mass over GT assets
0.18-0.50 vs the shipped 0.0086 — and kill the binding borderline: `sh_1`
Forest margins -0.1567 / -0.1671 / -0.3387 / -0.2996 with GT activations
regressing on every one (the menu/inventory wording: Fire 2/4 -> 1/4, Forest
3/5 -> 2/5, Ocean 6/7 -> 5/7). No new spurious secondaries on any GT render
under any variant. The one non-regressing improvement is the painting-token
generic: 9/16 (removes `ods_3` Ocean 0.359 -> 0.307 and `val_4` Snow
0.435 -> 0.343) with GT counts identical — but it drops the `sh_1` Forest
margin from +0.0032 to +0.0013, just outside the <=0.001 same-harness
reproducibility band and ~1/23 of D-004's ~0.03 cross-implementation drift,
i.e. the true Forest activation could flip on a different harness, and raises
mean GT sink mass 0.0086 -> 0.0282. Owner ruling (2026-12-23): keep shipped —
halving the binding margin for two borderline warm FPs is an asymmetric losing
trade, and the residual 11 warm FPs are 3D-render / atmosphere / promo-art
classes that no UI-or-illustration-family wording reaches without also
reaching GT renders. The wording space is closed with evidence; do not
re-explore it. Reopen only on a new gate class or a vocabulary change (D-009
area; D-012 once it merges) — every number above is conditioned on the
shipped five-label vocabulary.

**Related:** D-001 (residual softmax mass mechanism), D-002 (calibrated
template precedent on the same library), D-004 (enter threshold, `sh_1`
fragility, baseline scores), D-009 (vocabulary gate — the sink is not a
firing label and adds no scent), issue #79.

---

## D-009 — Vocabulary expansion gated and deferred: Beach and Cave both fail the no-regression criterion; vocabulary stays at five (#63)

**Date:** 2026-12-23. **Status:** decided by the owner (gate executed per the
owner-approved process; owner chose defer-and-record over adopting with the
regression accepted). Docs-only — no config change, no code change, no library mutation.

**Decision.** The #63 vocabulary expansion was run as a measurement, not a config
edit: the 37-asset local library was scored twice in one session through the shipped
`AIEngine` prompt path — the shipped five-label set vs a seven-label set (+Beach,
+Cave) — at the shipped enter threshold (0.35, D-004). Gate per the owner-approved
process: keep only labels that do not regress the current five. Both candidates
fail; the vocabulary stays at five and no `scene_mappings` entry was added.
D-008 ruling 1 left #63 open on the owner's scent-assignment product decision;
with the vocabulary staying at five that blocker is moot for now and is carried
into the reopen conditions (the cooldown keys on scent, not scene, so a shared
cartridge starves its labels).

1. **Beach fails.** Activation counts at enter: Forest 3/5 → 2/5, Ocean 6/7 →
   5/7 (Fire 2/4, Rain 2/2, Snow 6/7 unchanged). `ocean.jpg` Ocean 0.985 → 0.127
   with Beach 0.871 taking over — a label-level Ocean regression that is
   scent-neutral only at label level: the proposed Beach→SeaBreeze is Ocean's own
   scent, but the decision engine keys the cooldown on scent, not scene, so a
   sixth firing label sharing a cartridge carries the starvation the
   scent-assignment decision exists to price. The disqualifying finding is
   firing-level: `bf_1.jpg` — a burning Caribbean fort, truth-labeled Fire —
   flips top-1 to Beach 0.420 over Fire 0.403 (Fire itself falls 0.744 → 0.403).
   The engine fires the primary scene and each entered secondary (SS-011 Goal 4),
   so the effect is SeaBreeze added to a true-Fire render plus the primary
   change, not Smoke replaced — the scents differ, so the shared cooldown
   suppresses neither. `sh_1.jpg` Forest 0.357 → 0.338 (softmax dilution at
   D-004's documented fragile borderline); isolation passes in the same session
   show each candidate independently regresses Forest.
2. **Cave fails.** It never reaches enter on any asset (max 0.338 across all 37),
   and no cave renders exist in the library — expansion is deferred (D-008 ruling
   2) — so positive validation is impossible. Its only measurable effect is
   dilution — the isolation pass shows it independently regresses Forest
   (`sh_1`) — and it never fires, so no upside offsets it.
3. **What the expanded set would have improved is recorded, not banked.** Warm
   Fire-FP (D-004's metric) drops 2/16 → 1/16 (`val_3.jpg` Fire 0.412 → 0.325),
   warm any-label FP drops 14/16 → 11/16 (`sh_3`, `syn_3` stop firing),
   and no warm render newly fires: Beach on `ods_0`/`ods_3` switches from an
   already-firing Ocean to the same scent. These are dilution side-effects, not
   design wins, and they do not offset rulings 1–2.
4. **Harness validation.** Pass A reproduces the recorded D-004 baseline
   (`scores_b32_cpu_reground.json`) to max |delta| 0.0009 over 185 comparisons;
   the warm denominator is 16 with `fire.jpg` excluded per `out_of_domain.json`.

**Reopen if.** (1) Beach or cave game-footage renders enter the library — rerun
the gate and check `bf_1.jpg` explicitly, its flip is the binding constraint;
(2) the multi-label / gradual-scene decision redesign lands — today the engine
fires the primary plus each entered secondary under a scent-keyed cooldown,
which is what makes a top-1 flip plus an added secondary a scent-level change;
(3) the owner overrides with the added SeaBreeze on `bf_1` accepted and rules on
scent assignment (the cooldown keys on scent, not scene — a shared cartridge
starves its labels under the 15 s cooldown).

**Related:** D-004 (enter threshold, baseline scores, `sh_1` fragility), D-008
ruling 2 (library expansion deferred — the dependency Cave's validation needs),
issue #63.

**Postscript (2026-12-23).** Reopen condition 2 ("the multi-label / gradual-scene
decision redesign lands") is **met** by SS-012 (PR #84, merge 7685d2e — see
D-011): presence-scaled intensity, priority-ordered deferral, and bounded
dominance drift change what a top-1 flip plus an added secondary means at scent
level. The Beach/Cave gate is re-runnable at owner discretion — no re-run is
scheduled; conditions 1 (renders) and 3 (owner override + scent-assignment
ruling) are unchanged.

**Re-run result (2026-12-23, owner exercised the discretion).** Re-run after
D-010's sink shipped and SS-012 merged (D-011) — condition 2's re-run, taken.
Protocol: the #63 gate replayed through the CURRENT shipped path — the real
`AIEngine` driven directly (template, `sink_labels` from `config.yaml`, softmax
over all prompts, ≤512 preprocess), CPU, 37-asset library, four variants
(shipped-5+sink, 7+sink, shipped-5 no-sink, 7 no-sink), truth
`labels_reground.json`, enter 0.35. Harness `gate_replay_d009.py`, scores
`scores_d009_replay_b32.json`, log `logs/gate_replay_d009.txt`
(calibration-local); `gate79_report.py` (tool of record) cross-checks the
warm/GT tables.

1. **Validity: full.** The no-sink replay is bit-identical to the recorded
   D-004 baseline (`scores_b32_cpu_reground.json` — 185/185 values, max
   |delta| 0.000000) and reproduces the seven scores pinned in the replay's
   validity dict to within ±0.0006; the warm-FP pair 14/16 → 11/16 follows
   exactly under the gate's counting rule (any label of the variant set:
   `val_3` Fire 0.411 → 0.325 — finding 3 above's 0.412 is a misrounding of
   the baseline's 0.4113; D-010 records 0.411 — `sh_3`/`syn_3` stop,
   `ods_0`/`ods_3` switch to Beach, the same SeaBreeze scent). The
   shipped-5+sink variant independently reproduces D-010's shipped numbers
   (warm any-label 11/16, warm Fire 1/16, `sh_1` Forest margin +0.003).
   Post-review harness fix: the harness now writes the asset-first shape its
   docstring pins — a clean rerun reproduces `scores_d009_replay_b32.json`
   byte-for-byte (sha256-verified); run-1's log is kept as
   `logs/gate_replay_d009_run1.txt`, numbers identical.
2. **Beach still fails — the binding constraint is score-identical.** `bf_1`
   (truth Fire) still flips top-1 to Beach 0.420 over Fire 0.403 — finding 1
   above's numbers exactly. D-010's warm rejection does not cover it: `bf_1`
   is a true-Fire asset, not warm, and the shipped sink moves its Fire by
   under 0.002 (0.744 → 0.743 at three decimals; total sink mass 0.002). The
   GT regressions reproduce:
   Forest 3/5 → 2/5 (`sh_1` Forest 0.353 → 0.335, margin +0.003 → −0.015 —
   D-004's fragile borderline), Ocean 6/7 → 5/7 (`ocean.jpg` Ocean 0.976 →
   0.127, Beach 0.870 tops).
3. **Cave still fails — unchanged.** Never reaches enter (max 0.337 under
   7+sink), tops `sh_3` below enter only; no cave renders exist (condition 1
   unchanged) → positive validation remains impossible; the dilution-only
   effect persists.
4. **Side-effects recorded, not banked.** 7+sink drops warm any-label to 6/16
   under the shipped-five label rule the tool of record reports (vs 11/16
   shipped; under finding 1's variant-set rule it is 8/16 — a strict subset of
   A's set, so the conclusion holds under either rule), the same character as
   finding 3 above; warm Fire FP unchanged (`uni_1` fires under every
   variant); no warm render newly fires (Beach on `ods_0`/`ods_3` is Ocean's
   own scent). QA79-12's caution stands: this entry's 11/16 and D-010's 11/16
   are different removed sets — the replay pins both.
5. **SS-012 changes magnitudes, not the verdict** (analysis; static-frame ==
   all-frames convention). Under adoption `bf_1` fires Beach primary →
   SeaBreeze presence scale 0.175 → intensity ×0.670 (~0.20), plus Fire as
   entered secondary → Smoke ×0.653 (~0.33); the scents differ, so the
   scent-keyed cooldown suppresses neither — finding 1's disqualifier stands
   exactly. What SS-012 adds is persistence: a recent SeaBreeze fire (an Ocean
   scene moments earlier) now pends Beach's suppressed fire (bounded, expires
   on exit) and re-fires it through the direct channel when the cooldown
   lifts — the old engine dropped that fire, the new one defers it. Softer and
   longer-lived, not eliminated.
6. **Verdict: unchanged — defer again.** Vocabulary stays at five; no
   `scene_mappings` entry added. Condition 3 (owner override accepting
   SeaBreeze on `bf_1` + the scent-assignment ruling) remains the only
   adoption path; condition 1 unchanged; condition 2 met and exercised.

**Postscript (2026-12-23).** Condition 3 exercised — owner ruling adopted
Beach and Cave → D-012.

---

## D-008 — Owner dispositions: ceiling accepted, expansion deferred, Part B parked, #62 ratified (#60, #62, #63, #64)

**Date:** 2026-12-23. **Status:** decided by the owner (four dispositions in one session,
2026-12-23); docs-only — no dependency change, no code, no library mutation.

**Decision.** The remaining Phase 2 queue was dispositioned item by item; each ruling
carries its own reopen condition.

1. **Model family: the current ceiling is accepted.** ViT-B/32 (shipped) stays the
   Phase 2 model. No dependency change is authorized to measure a family swap — no
   transformers bump, no `sentencepiece`, no `open_clip_torch` in the shipped path.
   The family lever therefore remains **unmeasured, not answered-negative** (D-004's
   wording stands); what is decided is that buying the measurement is not worth a stack
   change now. This satisfies #63's "sequenced after the model-family verdict" gate with
   the verdict = stay. #63 stays open: its remaining blocker is the owner's
   scent-assignment product decision, not the model.
2. **Library expansion: deferred.** No new game-footage renders exist locally to source
   (D-004 follow-up 2), and follow-up 3's domain-fit lesson — a light painting carried the
   Fire denominator through D-001/D-002 — counsels a careful scene-read of any candidate
   assets, not a blanket rule (D-004's out-of-domain test is "not a scene", not "not a
   game render"; the royalty-free `forest.jpg` stays in the denominator). The re-ground
   half of #60 stands as landed (D-004); the expansion half and the non-scene-asset
   disposition (`rog_0`, `sh_3`, `val_4`) are deferred together. The thin denominators
   (Fire 4, Rain 2) and the no-held-out-split structural blocker (D-005) stand as the
   library's state until renders exist. #60 closes on this disposition.
3. **#64 Part B (dynamic capture FPS): parked.** Part A shipped via #74/D-007. Of the
   scope doc's (`docs/development/ISSUE-64-SCOPE.md`) owner decision points, §5.2 (the
   Windows-scoped opt-in shape) was accepted at promotion; §5.1 (<50 ms stage target) and
   §5.3 (background-CPU coexistence priority) have no recorded answer — the park resolves
   neither. B's case rests on demonstrated wall-clock pressure, not CPU: dxcam's
   CPU-per-frame measured above mss's (~0.052 vs ~0.024 CPU-s/frame, D-007), weakening
   the CPU-side premise that scoped B (§3.3/§3.4). Parked, not cancelled: #64 closes with
   the reopen trigger below, which supersedes §3.4's promotion gate while the park stands.
4. **#62 (fine-tuning feasibility): deferral ratified.** D-005's assessment stands as the
   decision material: NO-GO for now, deferred not rejected. Ruling 1 removes the "the
   family decision might move the model" concern, but the data blocker is decisive on its
   own — with expansion deferred (ruling 2) the library still cannot support a
   falsifiable trial. #62 closes on the ratified deferral.

**Reopen if.** (1) The owner authorizes a dependency investigation, or new evidence shows
the shipped model is the recognition bottleneck. (2) The owner supplies game-footage
renders — priority order unchanged: Fire, then Rain, then Forest. (3) Wall-clock pressure
at the capture stage is demonstrated on a real install (e.g. grab time contending with
the AI budget at the configured FPS). (4) The library supports a falsifiable trial and a
recognition gap worth training on remains (D-005's gate, unchanged).

**Related:** D-004 (follow-ups 1–3 dispositioned here), D-005 (#62 assessment), D-007
(Part A shipped; Part B parked), `docs/development/ISSUE-64-SCOPE.md` (§3.3/§3.4/§5.x via
ruling 3), issues #60, #62, #63, #64.

**Postscript (2026-12-23) — #64 Part B (dynamic capture FPS) re-evaluated on owner
un-park: evaluated-not-promoted. Ruling 3 stands.**

The owner un-parked Part B to run the scope doc's slice-B protocol
(`docs/development/ISSUE-64-SCOPE.md` §3.4). Rig: a capture-loop harness driving the
real `ScreenCapture` (mss GDI, `capture_max_side=1280`) against the real 4K display at
the shipped `capture_fps=10` with SS-010 pacing; idle vs a self-contained on-screen
animation; CPU via stdlib `process_time` / `GetSystemTimes` only (no new package).
Harness and raw logs live in the local-only calibration dir (never committed).

- **Capture CPU is content-independent — no dynamic-FPS leverage.** Idle and moving are
  effectively unchanged in the capture stage: per-frame CPU p50 ~31 ms both; capture
  CPU-s/s ~0.14 (idle) vs ~0.15 (moving). The fixed-size BitBlt + resize dominate;
  scene motion does not move the capture thread's own CPU.
- **Capture CPU is a small background footprint, not a pressure point.** Load-independent
  per-frame cost is ~31 ms (p50); measured CPU-s/s ~0.13-0.15 at the rate the loop
  achieved is ~0.7% of a 20-core machine, and at the configured 10 fps it projects to
  ~0.3-0.5 CPU-s/s (~1.5-2.5% of the machine). Against `PERFORMANCE.md` (<15%
  scene-detect, <25% heavy-gameplay) and the "run comfortably in the background while a
  game is running" goal, the FR10-capped <=20% cut of an already ~1-2% stage cannot move
  coexistence. This matches ruling 3's weakening of the CPU premise (dxcam measures
  *higher* CPU/frame, D-007).
- **FR10 caps the legal saving below the gate.** FR10 as shipped
  (`(buffer_size+1)/capture_fps <= 0.5`, `buffer_size=3`) requires `capture_fps >= 8`;
  the largest idle reduction it permits (10 -> 8) is a 20% capture-CPU cut — under the
  >=30% bar — and any lower floor pushes the runtime vote phase past the SS-008 500 ms
  budget (the same (buffer_size+1)/fps arithmetic FR10 pins), leaving nothing of §3.4's
  <400 ms promotion margin (plus §3.3's motion-triggered up-scale trap, +1-2 frames). The
  >=30% saving and the vote-budget constraint are mutually unsatisfiable as shipped.
- **Step-2 prototype not run.** §3.4 step 2 gates the frame-diff prototype on capture
  CPU being a real pressure point; the profile says it is not, and the FR10 cap makes
  the gate unreachable regardless.

**Caveat (disclosed).** Current-state mss grab wall measured ~299 ms p50 (180/180 frames
overran the 100 ms interval; achieved ~3.3 fps) and did **not** reproduce the recorded
~60 ms baseline (scope §1; D-007, same day). It was stable across repeats and across
idle/moving, so it is a measurement-state observation of this machine, not a product
fact; the 10 fps CPU figure above is projected from per-frame CPU. It is also a
*latency* issue dynamic FPS would worsen (fewer frames), not remedy — the latency lever
is the Part A dxcam backend (D-007, shipped opt-in).

**Verdict: evaluated-not-promoted.** Ruling 3 stands; #64 Part B closes on this record.
Reopen trigger (3) (demonstrated wall-clock pressure) is not met by Part B's tools.

**Caveat resolution (2026-12-23, follow-up investigation).** The ~299 ms grab wall was
resolved as a transient display-path slow state on this machine; it does not reproduce.
Same rig, later that day: grab span 46-50 ms p50 — inside the recorded 56-67 ms band
(scope §1; D-007) — with resize (3.7 vs 3.8 ms) and dxcam (6.9 ms) unchanged; the
17:23-17:26 window (stable across its three runs) was the only episode. Its signature
(wall 299 ms vs ~31 ms CPU p50; pixel-proportional cost; no driver errors or TDRs; a
session-transition event three minutes before the window) points at the GDI
readback/composition path on this hybrid-graphics machine (Intel UHD 770 + RTX 5070 Ti
driving the 4K panel), not at compute contention: a controlled GPU-saturation test
(~27 TFLOPS sustained, 93% utilization measured around it) left the grab wall unchanged
(49.9 vs 49.9 ms p50). The exact trigger is not retroactively identifiable — no
GPU-side telemetry existed for the window. Guidance: an anomalously slow grab wall
means check machine/display state before suspecting a product regression; dxcam
(D-007, shipped opt-in) remains the latency lever. The caveat's characterization — "a
measurement-state observation of this machine, not a product fact" — is confirmed.

---

## D-007 — Native capture: opt-in dxcam DXGI backend at the capture seam; mss stays the default (#74)

**Date:** 2026-12-23. **Status:** decided by the owner (Windows-scoped opt-in shape,
§5.2 of `docs/development/ISSUE-64-SCOPE.md`; spike verdict on #64, 2026-12-23);
implemented per the approved spec/plan
(`docs/superpowers/specs/2026-12-23-native-capture-backend-design.md`).

**Decision.** A Windows-only DXGI capture backend (dxcam 0.3.0, one-shot
`grab(new_frame_only=False)`, `output_color="BGRA"` pass-through) becomes a
*supported, opt-in* path behind the existing capture seam, following the D-006
pattern:

1. `requirements.txt` is untouched — the default install, CI (Linux), and the
   mss code path are byte-identical to before. New `requirements-native.txt`
   (`-r requirements.txt` + `dxcam==0.3.0`) is the documented install; the
   wheel is win_amd64 cp310–cp314 only.
2. New top-level config key `capture_backend` (default `"mss"`, allowed
   `{mss, dxcam}`), YAML/env only like `ai_model`. `dxcam` on non-Windows is
   a boot-time `ConfigError` naming the key and reason, not a runtime mystery.
3. **Primary-monitor-only:** dxcam cannot address a non-primary output (its
   region validation is bounded by the primary resolution; the mss dict carries
   no DXGI devicename to map), so `monitor_index` requires mss — an int index
   with `capture_backend: dxcam` warns and keeps mss for the run.
4. **Fallback latches per run, every step logged:** import/camera-creation
   failure → one WARNING + mss; mid-run `grab()` raise → one ERROR + latch;
   more than 3 consecutive `None` ticks → one ERROR + latch (≤3 are a boot
   grace, served by mss with DEBUG). The dxcam import is function-level only —
   a default run never puts `dxcam` in `sys.modules`.
5. Rejected shapes (spike comment on #64, 2026-12-23): dxcam threaded mode
   (dxgi-async p90 64–68 ms — misses the gate) and winrt/WGC (p50 19.03 ms but
   p90 24.32 ms — p90 misses, plus extra surface area).

**Why.** The shipped mss/GDI grab is the largest single pipeline stage on GPU
installs (p50 ~60.6 ms at 4K vs the <50 ms stage target). The owner chose the
explicit opt-in shape over auto-probe (hides capability behind magic; makes the
non-Windows guard a runtime surprise) and over default-on (forces a Windows
wheel on every install and CI). The BGRA pass-through ruling keeps the Frame
contract at 4-channel BGRA for both backends with zero downstream change: BGR
channels 0–2 match `np.array(mss screenshot)`, alpha is not guaranteed by DXGI
but is unused downstream (the AI preprocess drops it; the debug save converts
BGRA2BGR).

**Evidence.** Spike record on #64 (comment, 2026-12-23): dxcam 0.3.0 dxgi-sync
p50 **17.21 ms** vs mss **60.61 ms** at 4K under 10 fps pacing (~3.5×
wall-clock, ~14% margin under the ≤20 ms promotion gate); correctness matrix
passing — pixel-equality vs mss at the noise floor, channel order verified, no
DDA flip, physical-pixel coordinate agreement at 150% DPI. CPU trade-off
recorded, not blocking: ~0.052 vs ~0.024 CPU-s/frame (≈0.5 vs ≈0.24 core at
10 fps; ISSUE-64-SCOPE §5.3 owner question stays open). Acceptance
re-measurement on the 4K dev machine, 2026-12-23, repo venv +
`requirements-native.txt` (throwaway harness, deadline-paced 10 fps, 20
warmup + 180 samples, same session): mss control grab p50 **66.9 ms**;
dxcam BGRA pass-through grab p50 **13.3 ms** (reproducibility run: 10.0 ms) —
clears the ≤20 ms gate with >30% margin, and below the spike's RGB/BGR rows
(the pass-through skips dxcam's internal conversion, as the wheel source
predicted; the spike ran in a scratch venv with newer numpy/cv2). Both dxcam
runs logged the backend INFO line and zero fallback WARNING/ERROR lines — the
dxcam path was exercised, not silently latched.

**Reopen if.** The acceptance run shows the BGRA path regressing past 20 ms
(the recorded alternative is `output_color="BGR"` + conversion at the seam);
dxcam upstream changes the one-shot semantics; a multi-monitor mapping need
appears (today `monitor_index` + dxcam is a warned no-op); or #64 Part B
(dynamic capture FPS) redefines the pacing contract this seam was frozen
against. eFSE guidance is unchanged by this decision: DXGI is blind to true
exclusive-fullscreen exactly as GDI is.

---

## D-006 — GPU path: opt-in CUDA install (`requirements-gpu.txt`), gradients suppressed (#61)

**Date:** 2026-12-18. **Status:** decided by the owner (option C of the #61 decision memo,
signed off 2026-12-18); implemented in the same PR — no training run, fp16 stays excluded,
CI stays CPU.

**Decision.** GPU inference becomes a *supported, opt-in* path:

1. `requirements.txt` keeps its bare `torch==2.13.0` pin — the default install and the CI
   path are untouched. A new `requirements-gpu.txt` (`-r requirements.txt` + the pytorch
   cu130 extra index + `torch==2.13.0+cu130`) is the documented GPU install; PyPI does not
   host `+cu*` local-version wheels, so the extra index is the only route.
2. `_classify` now wraps the forward pass in `torch.no_grad()` — previously every frame
   built an autograd graph, the §4.3 GPU-memory risk. The torch reference is captured at
   lazy load; the fake-bundle test path falls back to `nullcontext`, so CI still never
   imports torch.
3. OOM/driver-failure behavior is unchanged and was already defined by the D4 latches: a
   load failure turns recognition off for the run (one actionable error + crash report);
   a predict failure degrades that frame to None (first occurrence logged + reported).

**Why C, not A or B.** A (document-only) leaves a fresh Windows install silently on
non-CUDA torch — the dev machine's `+cu130` build came from an explicit index install
during the GPU-lever work (D-002 postscript), not from the bare pin. B (pin CUDA in
`requirements.txt`) forces a multi-GB download on CPU-only machines and CI for what is an
enabler, not a default. C makes the supported path explicit and reproducible with zero
change to the default.

**Evidence.** D-004 measured GPU median 44.6 ms vs CPU 100.5 ms with score drift ≤ 0.0009
across 46 vectors — the GPU path is score-safe. The cu130 index URL was verified reachable
(HTTP 200) on 2026-12-18. Device auto-detection (`cuda` if available, else `cpu`) and both
branches are pinned by tests (`tests/unit/ai/test_ai_engine.py`: fake torch/transformers
via `sys.modules`, recording no_grad seam).

**Reopen if.** GPU becomes a default expectation — heavier models land, or CPU latency
stops fitting the budget. Switching to B is then a small change to two files.

**Postscript (2026-12-23).** Item 3's "OOM/driver-failure behavior is
unchanged" clause is amended by D-014: a GPU-class load/inference failure
while on cuda now gets exactly one CPU retry per run (one device-aware ERROR
+ crash report) before the D4 latch; the latch itself stands.

---

## D-005 — Fine-tuning / prompt-tuning feasibility: NO-GO for now; the gate's own preconditions are unmet (#62)

**Date:** 2026-12-16. **Status:** decided by the PM; docs-only — no training run, no model
download, no dependency change, no `requirements.txt` change, no shipped code. The go/no-go
*decision* is the owner's, so issue #62 stays open; this record is the assessment it is made on.

**Decision.** The §4.4 study runs, and it returns **NO-GO for a training trial on the current
library — deferred, not rejected.** Three rulings:

1. **The gate cannot be evaluated yet, and that is the primary reason.** §4.4's own go/no-go is
   "proceed only if §4.1 + §4.2 leave a recognition gap worth training on." §4.1 did not close
   the family question — D-004 ruling 3 records it as **unanswered, not answered-negative**,
   blocked on an owner dependency decision. Training is backbone-specific (CoOp context vectors,
   ProLIP's projection matrix, LoRA adapters are all fitted to one model): if the family decision
   moves the shipped model, every trained artifact is thrown away. §4.4 sits downstream of an
   open owner decision and should not be spent before it.
2. **The library cannot support a falsifiable trial.** Every option in the literature is
   few-shot (1–16 shots/class), and the local library has **Fire 4, Rain 2** — with **no held-out
   split** and no way to make one locally. Training on the library and re-scoring the library
   measures memorization, not generalization.
3. **If it reopens, the cheapest option that fits the architecture is CoOp-class prompt
   learning**, not the heavier methods — and the classifier-head route is rejected on
   architectural grounds before data is even considered (below).

**What the library can actually supply** (recomputed from `labels_reground.json`, local-only;
matches D-004's denominators):

| | total | game renders | royalty-free photos |
|---|---|---|---|
| Fire | **4** | 4 | **0** |
| Forest | 5 | 3 | 2 |
| Ocean | 7 | 6 | 1 |
| Rain | **2** | 1 | 1 |
| Snow | 7 | 5 | 2 |
| empty-label (warm-FP denominator) | 16 | 15 | 1 |

36 in-domain assets = 30 game renders + 6 royalty-free photos, of which 3 renders are non-scenes
(`rog_0`, `sh_3`, `val_4`). The shot protocol is the binding constraint: CoOp's standard
16-shot setting is 4 images/class = 80 images for five labels, and 4-shot is 20. **Fire has
exactly 4** — spending all of them on training leaves zero Fire for evaluation, and Fire is the
axis every prior verdict (D-001, D-002, D-004) was judged on. **Rain has 2**, below even the
4-shot floor. The royalty-free items are photographs, not game renders, so they do not cover the
domain the app actually sees (D-004 follow-up 3 makes the same point about `fire.jpg`).

**No held-out set is the structural blocker.** The scored set is the only local data, and it is
the same set every prior verdict was measured on: D-001 and D-002 scored the 37-asset library,
and D-004 re-scored it after the re-ground (36 in-domain once `fire.jpg` left the domain). The
counts above are D-004's denominators, not a new measurement. A trial today has nothing disjoint
to be scored *against*, and D-004 follow-up 2 records that no new renders exist locally to build
one.

**Is the gap even a capacity gap?** The issue asks this directly, and the project's own evidence
says only partly:

- **Warm false positives are a label-set mechanism, not a representation failure.** D-001's
  mechanism finding: Fire wins on warm renders "only because it is the sole fire-adjacent label
  in a five-label set — it absorbs the residual softmax mass that has nowhere else to go." The
  shipped template already cut warm FPs 9 → 2 by re-phrasing, with no training.
- **The one measured lever that changes the model's fire sensitivity points the wrong way.**
  D-004's laion2b candidate (different training corpus, same architecture) raised true Fire
  2/4 → 3/4 but moved warm FPs **2 → 9** and regressed Rain and Snow. That is the closest thing
  in this project to "train it better on fire-ish data", and it made the dominant defect worse.
  Not proof against game-render training, but the only direct evidence available.
- **Forest is a semantic misread, not a capacity gap.** D-002's postscript: the misses stay
  confidently wrong on the larger checkpoint (`bf_0` 0.786 → 0.904, `sh_4` 0.852 → 0.803).
  Three Forest game renders would not fix that; that is precisely the overfitting case.
- **What a fine-tune plausibly could fix** is the recall misses (`uni_2` 0.212, `sh_2`'s brazier
  0.007 — no model on the shelf detects it). But at n=4 a fix cannot be told apart from
  memorization.

**Option specifics — verified at pick-up, not asserted from memory.** The issue explicitly
forbade carrying the scope doc's claims forward, so each was checked against a primary source.

| Option | Trainable surface (verified) | Data need | Cost (verified) | Licensing / stack fit |
|---|---|---|---|---|
| **CoOp** (arXiv 2109.01134, IJCV 2022) | M context vectors × 512 dims; M=16 → **8,192 params ≈ 0.005%** | 1–16 shots/class (5 labels → 20–80 images) | wall-clock **not stated** in paper or repo; reference config is single-GPU ViT-B/32, SGD 2e-3, ≤200 epochs | **MIT** repo (`KaiyangZhou/CoOp`) with a **verified `vit_b32` trainer config**; keeps the zero-shot text path |
| **ProLIP** (arXiv **2410.05270**, v1 Oct **2024**, WACV **2026**) | only the frozen vision encoder's final projection `W_o` (512×768) = **393,216 params ≈ 0.26%** | 1–16 shots/class, no validation set needed | feature save ≤57 s + **~7 s training** on a V100-32GB (§5.5) | **reference repo has NO license file** (GitHub API `license: null`) — cannot be vendored; **no game-render evaluation** (11 natural/remote-sensing benchmarks); SigLIP transfer **is** demonstrated (SigLIP ViT-B/16 0-shot 75.26 → 85.35 at N=16) |
| **CLIP-LoRA** (arXiv 2405.18541) | LoRA r=2 on q/k/v of both encoders, dropout 0.25 | 1–16 shots/class | **~50 min measured on a single A100 80 GB** (Table 1); the paper separately *designs for* one 24 GB GPU; ViT-B/32 backbone | paper config; `peft` route (Apache-2.0) |
| **Full ViT-B/32 fine-tune** | all **151,277,440** params (read from the shipped checkpoint's safetensors header: vision tower 87,456,050 + text tower 63,166,029 + the two projections 393,216 / 262,144) | needs far more than the library holds | memory unmeasured here — scope doc §4.4 and issue #62 both assert a 16 GB card covers it; the documented small-data failure mode is exactly this project's risk | no upside over the cheap options at n=4 |
| **Classifier head / linear probe** | ~2.6K params (512→5) | fewest | minutes | **rejected — needs code outside the config-driven path** (below) |
| **Training-free** (TPT arXiv 2209.07511; 2403.01209; 2406.14830) | none | none | TPT optimizes prompts **per test frame** → per-frame latency against the <200 ms budget | 2403.01209 needs an LLM and targets multi-label; 2406.14830 trains a decoder head |

Corrections to the issue's framing, recorded because they change the pick:

- **ProLIP is not a 2025 paper.** v1 is October 2024; the venue is WACV 2026, and the reference
  repo is `astra-vision/ProLIP`. A *different* paper also goes by "ProLIP" — NAVER's
  *Probabilistic Language-Image Pre-Training* (arXiv 2410.18857, ICLR 2025; official repo
  `naver-ai/prolip`) — so the two must not be cited interchangeably.
- Its description is half right: it does tune only a small projection matrix, but that matrix is
  **inside CLIP's own vision encoder**, not a bridge between CLIP features and an LLM text
  encoder. "Fast" and "transfers to SigLIP" verify; "SOTA-class few-shot" is the authors' claim,
  not independently reproduced here.
- **"<1% params" for the PEFT route holds** and is now measured rather than asserted: r=8 LoRA
  on the vision tower's four attention projections is 4·2·8·768·12 = **589,824 params = 0.39%**
  of the shipped checkpoint (width 768, 12 blocks, read from the safetensors header).
- **The test-time method is TPT, not "TLP"** (arXiv 2207.07435 is an astrophysics paper).

**Stack, architecture and precedent — checked against this repo, the pinned stack and D-004.**

- `transformers==5.14.1` has **no CLIP prompt-learning surface**: there is no `PromptLearningMixin`
  and no `prompt_*` CLIP model — the only `Prompt*` classes in the installed package are vision
  prompt encoders (SAM, SAM2, SAM3-tracker, EdgeTam, Depth-Anything). The PEFT picture is
  narrower than "none", and an earlier draft of this record got it wrong: `PreTrainedModel`
  inherits `PeftAdapterMixin` (`modeling_utils.py:1199`), so `CLIPModel.add_adapter` exists — but
  `peft` is not installed, and transformers gates the integration at `peft>=0.19.1`
  (`integrations/peft.py:47`). Either way the issue's dependency claim holds: a trial needs a
  package the pinned stack does not have.
- **A trial does not have to touch `requirements.txt`.** `.github/workflows/ci.yml` installs a
  curated subset and never imports torch or transformers, so a training dependency cannot break
  CI — and D-004 set the precedent for running a candidate in an **isolated venv under the
  local-only calibration directory**. Issue #62 ties the owner sign-off gate to the item "most
  likely to touch `requirements.txt`" without separating *running* a trial from *shipping* an
  artifact, so this record **recommends** reading the gate as covering shipping a trained
  artifact; that reading is the owner's to confirm, not established here. No dependency change
  is proposed.
- **The classifier-head route does not fit the shipped architecture.** `bootstrap.py:192` sets
  `scene_labels = sorted(config["decision"]["scene_mappings"].keys())`, and `ai_engine.py`
  formats prompts from that list and zips the softmax back onto the labels (lines 57, 188). The
  zero-shot text path **is** the vocabulary mechanism, and §4.5 (vocabulary expansion) is scoped
  on it staying config-driven. A trained head has no code path in `predict_scene` — it needs
  logic outside the config-driven route plus fixed class indices. Prompt learning and LoRA both
  keep the text path and are unaffected. (An empty vocabulary degrades safely today:
  `ai_engine.py:113-116` returns None.)
- **Dependency footprint if a PEFT route were ever taken:** `peft` 0.22.0 is Apache-2.0, a
  pure-Python wheel, requires Python ≥3.11 (the venv is 3.12.10), and declares ten core
  requirements — notably `torch>=1.13.0`, an unbounded `transformers`, `accelerate>=0.21.0` as a
  hard dependency, and `huggingface_hub>=0.25.0`. Adding `datasets` would additionally force
  `huggingface_hub` 1.26.0 → ≥1.31.0 plus pyarrow/pandas. CoOp needs none of this — the
  reference repo trains context vectors directly.

**Recommendation.** Do not spend a training trial now. In priority order:

1. **Close §4.1 first** (the owner dependency decision). It decides both the family lever and
   *which* backbone §4.4 would train.
2. **Grow the library before growing the method.** D-004 follow-up 2's order still stands —
   Fire first (n=4 is the weakest denominator among the labels with ≥4 assets, and the one every
   verdict turns on), then Rain (n=2, the smallest denominator outright) — and a trial
   additionally needs a **held-out split** disjoint from the set D-001/D-002/D-004 scored.
3. **Then run the cheapest thing that fits**: CoOp-class prompt learning in an isolated venv
   (MIT reference implementation, verified ViT-B/32 config, ~8K params, no new shipped
   dependency). ProLIP is the strongest-evidenced option and becomes the better pick *if* the
   family question resolves toward SigLIP — but its reference repo is unlicensed, so it would
   mean reimplementing from the paper or asking the authors, and it has no game-render evidence.
4. **Do not** full fine-tune, and do not add a classifier head.

**Owner sign-off items (surfaced, not decided here).**

1. **The §4.1 dependency decision** — still outstanding from D-004 and now gating §4.4 by
   sequencing, not just by preference.
2. **Data acquisition is a product/privacy question, not an engineering one.** Either licensed
   game renders are sourced, or a labeling path is built from the user's own gameplay. The
   shipped product stores no frames (ADR-0004's privacy section: no screenshots saved, no
   recordings created), so the second would be a **new** product and privacy decision for the
   owner rather than something an existing policy already settles — an earlier draft of this
   record cited an owner-gating rule that does not exist in ADR-0003/0004 or
   `docs/vision/NON_GOALS.md`. Nothing here proposes either route.
3. **No dependency change is proposed.** If a trial is ever greenlit, the recommendation is an
   isolated venv (D-004 precedent) with `requirements.txt` untouched; whether the owner reads
   the sign-off gate as also covering the experiment itself is theirs to confirm (see above).

**Reopen if.** §4.1 resolves to a shipped model (then §4.4 can be scoped against that backbone);
or the library gains Fire/Rain renders **with a held-out split** (a trial needs enough Fire that
training and evaluation do not consume the same images); or a live defect shows a trained model
is the only remaining lever; or the owner greenlights a licensed/local data source and accepts
the isolated-venv trial.

**Method note.** No experiment was run for this record — no training, no new model weights
downloaded. The recognition numbers are D-001/D-002/D-004's, re-read from the local calibration
directory; the library arithmetic above was recomputed from `labels_reground.json`; the stack and
architecture facts were checked against this repo's venv, `requirements.txt`, CI workflow and
source. The literature claims were verified by two independent research passes against primary
sources (arXiv, PyPI metadata, GitHub API, publisher pages), which is also where the corrections
above came from. Evidence stays local-only per the standing rule; nothing from
`scenesense-calibration/` is committed.

**Review round.** An independent QA review of this record (fresh whole-branch pass, PR #67)
found five Important faults, all corrected here, and six Minor wording faults. The corrections
that change substance rather than phrasing:

- The PEFT claim was **wrong**: `PreTrainedModel` inherits `PeftAdapterMixin`, so `CLIPModel`
  does expose `add_adapter` once `peft` is installed. The corrected bullet keeps the conclusion
  (a new package is needed either way) but states the mechanism accurately.
- The "no held-out set" argument rested on a count ("all 36 in-domain assets … the evaluation set
  for D-001, D-002 and D-004") that the prior records slice differently. It now rests on what is
  actually true — the scored set is the only local data and is the same set every verdict used.
- The owner sign-off gate was **re-read** as covering shipping rather than running a trial. The
  issue does not draw that distinction, so it is recorded as a recommendation for the owner to
  confirm, not as fact.
- The privacy citation was **withdrawn**: no owner-gating rule on screen data exists in
  ADR-0003/0004 or `docs/vision/NON_GOALS.md`. The owner question stands; the invented
  authority does not.
- CLIP-LoRA's "~50 min" is a measurement on an **A100 80 GB**, not on a 24 GB card; the 24 GB
  figure is the paper's design target. Full-fine-tune memory on a 16 GB card is **unmeasured
  here** and is now attributed to the scope doc rather than asserted.

The reviewer independently re-derived the library table, the checkpoint parameter split, the
percentages, the cited arXiv IDs and venues, the CoOp repo config and license, and the peft
dependency metadata, and confirmed the NO-GO logic. The verdict did not move; five statements
were wrong or unsupported, which is the same argument D-004's review round made for review on
verdict work.

**Related:** issue #62 (this study — stays open, the decision is the owner's), D-004 (§4.1 spike
verdict + the library denominators this builds on), D-002 (the trade; its postscript names
fine-tuning as Phase 2 research), D-001 (the softmax mechanism and the margins-not-crossings
rule), scope doc `docs/development/PHASE2-SCOPE.md` §4.4.

**Postscript (2026-12-23).** The owner ratified this deferral (D-008 ruling 4); issue #62
closed on it. The "stays open, the decision is the owner's" note above is superseded by
that ratification; the assessment itself stands as written.

---

## D-004 — Phase 2 first slice: re-ground lands; the model-family spike is NEGATIVE and half blocked (#59, #60)

**Date:** 2026-12-15. **Status:** decided by the PM; docs-only — no model swap, no
dependency change, no shipped code. Adoption is owner-gated and was **not** taken.

**Decision.** The Phase 2 first slice (scope doc §6: §4.1 spike + a modest §4.2
re-ground) produced three rulings:

1. **The re-ground pass lands, and the shipped pair (enter 0.35 / exit 0.20) stands** —
   re-derived, not inherited. The library's ground truth changed materially; the
   warm-FP set did not.
2. **No measured candidate is adopt-worthy.** ViT-B-32-laion2b fails the §4.1 bar on
   warm false positives (9/16 vs the baseline's 2/16), regresses Rain and Snow, loses
   top-1 agreement, and has a *worse* warm-vs-Fire margin. **D-002 stands.**
3. **The family question is only half answered.** The candidate the scope doc names —
   SigLIP2 ViT-B/16-224 — could not be measured at all inside the pinned dependency
   stack. That is an owner decision (change the stack, or accept the current ceiling),
   not an engineering one, so it is handed over rather than resolved here.

**Re-ground (#60) — what the truth actually is.** A full visual pass over all 37
assets (contact sheets at a common scale, then full-resolution zooms on every
judgement call), under one written rule per label: **Fire** = visible flame or burning
(warm light, sunrise, golden hour, lanterns and a lone torch do not count);
**Forest** = contiguous tree canopy (scattered trees do not); **Snow** = snow cover on
ground or structures; **Ocean** = a substantial visible water body; **Rain** = visible
rain (fog, smoke and mist do not count).

Two changes stand; a third was made and then reverted on review:

- `sh_1` **Fire removed** — an AC Shadows valley at sunrise; the warm glow is the sun,
  there is no flame. Forest kept (wooded hillslopes around the village; borderline).
- `royalty_free/fire.jpg` **out of domain** — an abstract orange light-trail painting on
  black. Not a fire scene and not a game render, so it is excluded from *both*
  denominators rather than counted as a Fire positive or a warm false positive; its
  scores are still measured and reported (Fire 0.902 — the single strongest fire-like
  score in the library, and it was carrying the Fire denominator in D-001/D-002).

`sh_2` was **first marked Fire-removed and then reverted**: the first pass read it at
montage scale and mistook a **lit brazier on a tripod** — a visible flame, right-middle
of the snowy courtyard — for a torch light. The rule excludes a torch *light*, not a
visible flame, so `sh_2` keeps `["Snow", "Fire"]`. This was caught by an independent QA
re-read at full resolution, not by the original pass; the miss is recorded here because
it is the one labelling error in the slice and it moves the Fire denominator.

Kept and flagged rather than changed, per the "genuinely uncertain → keep the current
label" rule: `ods_2` Snow (snow-capped distant peaks above a spring-meadow foreground),
`sh_1` Forest, `val_2` Ocean (harbour/fjord water, not open ocean), `val_3` `[]` (a
candle-lit church interior — D-001's reading upheld), and **`uni_1` `[]`** — D-001's
second judgement call resolves as "does not move": a grey city with chimney/steam
plumes and no flame, so it stays a warm render and stays a warm-FP candidate.
`syn_2` Rain is **confirmed** at full resolution (visible rain streaks, wet surfaces);
it was uncertain at thumbnail scale. Three assets are non-scenes and are flagged, not
removed: `rog_0` (store card), `sh_3` (menu UI), `val_4` (character key art).

The out-of-domain rule is **"not a scene"**, not "not a game render": `forest.jpg` is a
royalty-free photograph and stays in the warm denominator, while `fire.jpg` leaves it
because a light painting is not a place a player is in. Note the denominator asymmetry
against D-001: its "9 of 15 warm renders" was AC-only, whereas the /16 below includes
one royalty-free non-scene.

New denominators: warm **16** (membership unchanged), Fire **4** (was 6: `sh_1`'s Fire
and `fire.jpg` leave), Forest 5, Ocean 7, Rain 2, Snow 7, plus 1 out-of-domain asset.
**The modest expansion did not happen**: no new renders exist locally, so Fire n is now
4, not 6 — see the owner follow-ups below.

**Recalibrated single global pair.** Swept enter 0.25–0.50 × exit 0.10–0.30 through
the real `SceneStabilizer` on the re-grounded library:

- The inherited ≥80% activation bar is met by **no** pair (Fire 2/4 = 50%, Forest 3/5
  = 60% at every viable enter) — the same "no pair passes" result D-002 recorded, now
  on re-grounded truth. D-002's supersession of the bar is what makes 0.35 shippable.
- **enter 0.35 is the highest enter that holds Forest 3/5.** 0.40 costs Forest
  (`sh_1` 0.356 → below) without removing a single warm FP; 0.30 admits `rog_2` (Fire
  0.333, sitting 0.017 under the shipped enter — the operating point is thin).
- The structural gates (crossfade correctness, alternating silence) do **not**
  discriminate: every enter ≥ 0.25 passes with every exit 0.10–0.30. Exit is therefore
  not re-derived by new evidence — **0.20 stands by continuity**, not by measurement.

**Same-run measurement** (re-grounded library, shipped `game footage: {}` template as
the primary row, enter 0.35, fp32; baseline re-measured in this run, D-002's published
numbers used only as historical reference):

| Row | Device / env | Median latency | Warm FP /16 | Fire | Forest | Ocean | Rain | Snow | top-1 in truth | warm-vs-Fire margin |
|---|---|---|---|---|---|---|---|---|---|---|
| **Baseline** ViT-B/32 (shipped) | CPU, repo venv | 100.5 ms (p90 113.5) | **2** | 2/4 | 3/5 | 6/7 | 2/2 | 6/7 | 17/20 | −0.530 |
| **Baseline** ViT-B/32 (shipped) | CUDA, repo venv | 44.6 ms (p90 45.5) | 2 | 2/4 | 3/5 | 6/7 | 2/2 | 6/7 | 17/20 | −0.530 |
| **Candidate** ViT-B-32-laion2b, **in-environment** — same repo venv, same `CLIPModel`/`CLIPProcessor` path, same preprocessing | CPU | 99.1 ms (p90 101.8) | **9** | 3/4 | 3/5 | 6/7 | **1/2** | **4/7** | 16/20 | −0.835 |
| Candidate, same weights via open_clip (isolated spike venv) | CPU | 67.6 ms | **10** | 3/4 | 3/5 | 6/7 | **1/2** | **4/7** | 16/20 | −0.868 |
| Candidate, secondary template `"{} in a video game environment"` | CPU, spike venv | 69.6 ms | 8 | 3/4 | 1/5 | 6/7 | 1/2 | 6/7 | 16/20 | −0.778 |
| **Control** open_clip ViT-B-32 / `openai` (shipped weights), QuickGELU forced to the tag's expectation | CPU, spike venv | 66.5 ms | 3 | 2/4 | 2/5 | 6/7 | 2/2 | 6/7 | 17/20 | −0.518 |
| **SigLIP2 ViT-B/16-224** | — | **not measurable** | — | — | — | — | — | — | — | — |

The candidate's primary row needs no environment excuse: the LAION-2B weights are
reachable through the **shipped** `CLIPModel` path with no dependency change, so it is
measured in the same venv, on the same torch build, with the same preprocessing and the
same latency clock as the baseline. The open_clip row is corroboration from a second
harness — same activation vector, one extra warm FP.

Baseline validity check: the GPU row reproduces the CPU row to max score drift **0.0009**
across all 46 vectors — the same drift D-002 recorded, so the two device rows are one
measurement, not two. The baseline also reproduces D-002's recorded warm FPs to the
third decimal (`val_3` 0.411, `uni_1` 0.536) on a warm set whose membership re-grounding
did not move — so the re-ground changed the *denominators*, not the shipped behaviour.

**Latency is a weak instrument here and is not what decides this verdict.** Repeated
runs of the *same* architecture in the *same* venv gave baseline CPU medians of 113.7 ms
and 100.5 ms — a 12% spread that is larger than any cross-environment effect worth
inferring, so no cross-environment correction is applied to the isolated-venv rows. The
in-environment candidate row sidesteps the problem: 99.1 ms against the baseline's
100.5 ms, same session, same clock. The §4.1 gate is absolute (<200 ms on CPU) and every
row's median clears it by ≥2x. The gate is read as a **median**, following D-002's
postscript and D-003's budget-only perf assertions rather than inventing the convention
here; individual frames do spike past 200 ms in every environment (baseline CPU max
195.5–203.8 across runs), and a worst-case reading would fail the shipped model too.

**Verdict against the §4.1 bar** — a candidate is adopt-worthy only if it is strictly
better than the same-run baseline with **no label regressing** and <200 ms on CPU:

- Fewer warm FPs? **No — 9 vs 2.** laion2b's Fire axis is shifted up across the board:
  true Fire lands at 0.961–0.999, but the warm renders it false-positives on run
  0.487–0.836 and **all nine** are Fire-topped, so at the shipped enter it fires on
  nine of sixteen warm renders — including both D-001 judgement calls, harder than
  the baseline (`val_3` 0.716 vs 0.411, `uni_1` 0.702 vs 0.536).
- Higher per-label activation? **Mixed, net negative.** Fire 3/4 (better), Forest 3/5
  and Ocean 6/7 (equal), **Rain 1/2 and Snow 4/7 (both regress)**.
- top-1 agreement? **Worse** — 16/20 vs 17/20, and the two misses are not the same
  assets (candidate drops `sh_1` to Rain and `syn_2` to Snow).
- Margin? **Worse, and this reverses an earlier reading of the same data.** The
  threshold-free warm-vs-Fire margin is **−0.835** against the baseline's −0.530. An
  earlier draft of this record reported the candidate as *ahead* on margin (+0.093 vs
  −0.325) and argued a separating threshold existed near 0.90; that was an artifact of
  `sh_2`'s Fire label having been dropped. With the label restored, no model detects
  `sh_2`'s brazier (baseline 0.007, candidate 0.002), so the margin is set by the
  candidate's much higher warm ceiling, not by a Fire floor it beats. The margin column
  is therefore a weak discriminator on this library and should not be read alone — the
  warm-FP count and the per-label regressions carry the verdict.
- Latency? **Yes**, 99.1 ms CPU median against the baseline's 100.5 ms in the same
  session — the budget is not the objection.

**NEGATIVE. Not adopt-worthy** — worse on warm FPs, worse on top-1, worse on margin,
with two labels regressing, and better only on Fire. No threshold rescues it: at
enter 0.90 the candidate does reach warm FP 0/16 while holding Fire 3/4, but Forest
falls to 2/5, Ocean to 3/7 and Rain to 1/2 by then, so there is no operating point that
is strictly better. The sweep was run for the candidate as well: no (enter, exit) pair
meets the targets, and Rain/Snow regress at every enter in the grid.

**Harness control.** The isolated-venv rows ran under `open_clip_torch` 4.3.0 with CPU
torch 2.15.0, so the repo environment was untouched — but "different venv" is exactly
how a false negative would sneak in, and one did: the first pass fed a pre-cast float
tensor to torchvision's `ToTensor`, which rescales only uint8, so the model saw pixel
values up to 998 instead of 2.1 and every score was noise. Fixed, then controlled. The
control runs the same architecture with the `openai` tag (the shipped weights) through
the same spike harness; the two paths are preprocessing-equivalent — both resize the
shortest edge to 224 and center-crop, with identical normalization constants (verified
against `CLIPProcessor` and open_clip's transform).

An earlier draft of this record ran that control with open_clip's default
`quick_gelu=False` while the `openai` tag documents `quick_gelu=True`; open_clip only
*warns* on the mismatch and loads anyway, so the control was a mis-configured reference
and its residuals (Ocean 7/7, Snow 5/7, Rain 1/2) were GELU artifacts, not environment
noise. With the tag's expectation forced, the control reproduces the shipped read far
more tightly: **four of five label axes match exactly** (Fire 2/4, Ocean 6/7, Rain 2/2,
Snow 6/7), top-1 agreement matches at 17/20, the margin matches to 0.012 (−0.518 vs
−0.530), and max per-score drift over the 36 in-domain library renders is **0.028**.
Two residuals remain: warm FP 3 vs 2 (`rog_2`) and Forest 2/5 vs 3/5 (`sh_1`, 0.319 vs
0.356 — a 0.037 difference straddling the shipped enter).

**Harness noise is therefore ~0.03 in score and ≤1 activation point per label; the
candidate's gap is 7 warm FPs and two labels regressing** — the verdict does not turn on
the control, and the in-environment candidate row does not depend on it at all.

**SigLIP2 — why it could not be measured.** Every route was tried; all four findings
were reproduced through the official `transformers` `zero-shot-image-classification`
pipeline, so none is a harness artifact:

1. `google/siglip2-base-patch16-224` — the checkpoint issue #59 names — **cannot be
   loaded by `Siglip2Model`** in the pinned `transformers==5.14.1`. That class builds the
   NAFlex architecture (Linear patch embedding, 256 positional embeddings); the
   checkpoint ships a Conv2d patch embedding with 196 positions. Hard `RuntimeError`.
2. Its `config.json` declares `model_type: siglip`, so auto-mapping loads it into
   `SiglipModel` (the v1 class) with no shape mismatch — and the result is **degenerate**:
   cross-modal cosine ≈ 0.00 for every image/label pair, every label scores ~1.5e-4, and
   the top label is arbitrary (a burning village ranks `Snow`; an ocean photo ranks
   `Fire`). The failure is specifically the **text tower**, and an earlier draft of this
   record mis-described it as "differing prompts give well-spread embeddings" — that was
   comparing prompts of different *structure*. Measured properly: the five scene prompts
   `game footage: {label}` sit at pairwise cosine **0.9964–0.9997** — the tower is blind
   to the scene noun — while three structurally different prompts spread to 0.56–0.64.
   So the tower responds to phrasing but cannot discriminate the labels, which is why
   every label lands at ~1.5e-4 and the top label is arbitrary. An independent QA re-read
   reached the same correction and found it on both SigLIP classes.
3. `google/siglip2-base-patch16-naflex` — the checkpoint `Siglip2Model` *is* built for —
   loads and runs, and is **equally degenerate** (all scores ~1e-4, ocean photo → `Fire`).
4. SigLIP v1 (`google/siglip-base-patch16-224`) needs **`sentencepiece`**, which is not
   in the pinned dependency set — a new package, owner-gated.

So the scope doc's "no new package" premise holds for *installation* but not for
*usability*: the class named in the issue exists in the pinned version, and the
checkpoint the issue names does not work with it. Measuring a genuinely different family
requires a dependency change, which is a product-owner decision.

**Is the blocker version-fixable?** Probed, because that is what turns the blocker into
a decision. With `transformers==5.27.1` installed into an isolated `--target` directory
(neither the repo venv nor the spike venv's site-packages touched), through the same
official pipeline: the **named** `siglip2-base-patch16-224` is **unchanged** — still
degenerate, top labels arbitrary (`val_1` → `Snow`, `bf_1` → `Forest`, `forest3` →
`Snow`). The NAFlex variant improves but is still not usable: top scores land in
1.4e-5–0.078, and although the top label is now right on five of six probes (both fire
renders → `Fire`, `forest3` → `Forest`, `ocean` → `Ocean`, `snow` → `Snow`; the warm
`ods_1` → `Fire` is wrong), a sigmoid operating range that compressed is not something
any threshold can be set in. So an upgrade buys a stack change and a non-named
checkpoint, not a measurement. This is a 6-asset probe, not a calibration run — it is
recorded to size the decision, not to score the candidate.

**Why this over the alternatives.** Measuring rather than swapping: the deliverable was
a verdict, and the one candidate that could be measured loses decisively. Isolated venv
rather than installing `open_clip_torch` into the repo venv: the D-002 baseline
environment is the thing being compared against, and it must not move. Reporting the
SigLIP2 blocker instead of silently dropping the candidate: the family swap is D-002's
#1 named direction and is now *unanswered*, not answered-negative — the owner should not
read this record as "SigLIP2 was tried and lost".

One alternative was missed on the first pass and is now the primary candidate row: the
same LAION-2B weights load through the **shipped** `CLIPModel` path with no dependency
change, so "a different model" did not require a new harness or a new environment. An
earlier draft implied every alternative route needs a dependency; it does not. The
consequence for the owner: the **recipe** lever (different training data, same
architecture) was measured and loses, while the **family** lever stays unmeasured.

**D-002 reopen conditions, engaged explicitly.**

- *"The GPU checkpoint (#46) is calibrated and beats this trade"* — evaluated and not
  met in D-002's postscript; nothing in this run reopens it.
- *"`val_3`/`uni_1` prove costly live"* — re-examined visually: both stay warm renders
  (D-001's readings upheld) and both stay warm FPs at the shipped enter (`uni_1` 0.536,
  `val_3` 0.411). No live-cost evidence either way; unchanged.
- *"the owner prefers per-label thresholds once that machinery exists anyway"* — not
  triggered: this run recalibrated the **single global** pair, which is what the shipped
  stabilizer applies. Per-label thresholds remain unscoped machinery.

**What changed in the read of the shipped trade.** D-002 recorded "true Fire 3/6" with
the misses `sh_1`, `sh_2`, `uni_2`. On re-grounded truth only `sh_1` was never a Fire
render (`sh_2`'s brazier stands, per the correction above) and `fire.jpg` left the
domain, so the denominator is 4 and the shipped read is **Fire 2/4** — the same 50% as
D-002's 3/6. **Do not compare the fractions**: the misses are different. `sh_2`'s brazier
scores 0.007 — the model reads a flame-lit courtyard as Snow and does not miss it in any
sense a scorer would notice — and `uni_2` (0.212, a real burning barricade) is the
judgement-call miss. The honest reading is that the Fire denominator moved, not that
Fire recall improved.

**Owner follow-ups (not done here, by design).**

1. **Dependency decision on the family question.** Measuring SigLIP2 needs a stack
   change, and the version probe above shows a transformers bump alone does not buy it:
   the named checkpoint stays broken at 5.27.1, and the NAFlex fallback needs both the
   bump and a checkpoint swap. The other routes are `sentencepiece` (SigLIP v1) or
   `open_clip_torch` in the shipped path. Until one is chosen, the "different model
   family" lever is unmeasured — it is **not** answered-negative.
2. **The library needs renders, and the spike could not expand it.** No new assets
   exist locally. Priority order from the measured gaps: real **Fire** renders (n=4 is
   the weakest denominator in the project and the one D-002's trade was judged on, and
   no model on the shelf detects `sh_2`'s brazier at 0.007), then **Rain** (n=2), then
   Forest (n=5). Three assets are non-scenes (`rog_0`, `sh_3`, `val_4`) and should be
   replaced or excluded if the library is rebuilt.
3. **Screen assets for domain fit before scoring.** The strongest fire-like image in the
   library was a light painting; it carried the Fire denominator through D-001 and D-002.

**Reopen if.** A dependency decision unblocks a SigLIP-family measurement (then re-run
this same harness on the re-grounded library — the method is reusable as-is); or the
owner supplies Fire/Rain renders that move a denominator enough to change the ranking;
or `uni_2` proves costly live (a genuine fire scored 0.212 while the worst warm render
scored 0.536 — the shipped trade's one real recall loss).

**Review round.** An independent QA review of this record's method caught four things
the first pass got wrong, and this entry is corrected for all of them: the `sh_2`
labelling error above; a mis-configured harness control (QuickGELU) whose residuals had
been read as environment noise; an unsupported mechanism claim about the SigLIP2 text
tower; and a latency-comparability argument built on run-to-run noise larger than the
effect inferred. It also found the in-environment candidate route described above. The
verdict did not move — it strengthened, since the corrected margin reverses from
"candidate ahead" to "candidate behind" — but four statements in the first draft were
wrong, which is the argument for the review round on measurement work. One caveat on the
sweep evidence: the on-disk sweep dump was produced with the activation target forced to
0.00, so its `PASS` lines mean only that the structural gates held; the ≥80% activation
conclusion is derived from the activation table, not from that file.

**Evidence is local-only** (`scenesense-calibration/`: `labels_reground.json`,
`out_of_domain.json`, the harness scripts `family_spike.py`, `openclip_spike.py`,
`reground_report.py`, `sweep_thresholds.py`, `probe_siglip_family.py`,
`contact_sheets.py`, `zoom_sheets.py`, the score/timing vectors, the sweep and report
dumps) — never committed, per the standing local-only rule. The isolated spike venv
lives under that directory too.

**Related:** D-001 (margins-not-crossings rule; the `val_3`/`uni_1` calls), D-002 (the
trade this run re-measures), issues #59 (spike) and #60 (re-ground), scope doc
`docs/development/PHASE2-SCOPE.md` §4.1/§4.2.

**Postscript (2026-12-23).** Owner follow-ups 1–3 are dispositioned by **D-008**: the
family decision resolves as *current ceiling accepted* (no dependency change — the lever
stays unmeasured, not answered-negative); the library expansion is *deferred* (no renders
to source; reopen when the owner supplies game footage); the screen-assets/domain-fit
point defers with the expansion. This record's measurements and rulings stand as written.

**Postscript (2026-12-23) — the `sh_2` brazier-class Fire miss: accepted known
limitation (owner ruling).** The owner ruled **accept + record** on the question
follow-up 2 raised alongside the render priorities: a scene whose only fire content is
a small or distant flame source — the `sh_2` lit brazier — does not trigger Fire on the
shipped model, and that stays the case. The miss is recorded as a documented, accepted
limitation on the same footing as the Forest gap (D-002's postscript): `sh_2`'s brazier
scores **0.007** on Fire (the shipped-trade read above), no model on the shelf detects
it (baseline 0.007, the laion2b candidate 0.002), and every config-level lever is
measured and exhausted on this frontier — threshold, prompt, Fire-wording and vocabulary
(D-001's table), the shipped template trade (D-002), the checkpoint swap (D-002's
postscript), and the sink labels, which target warm false positives, not recall (D-010).
The two levers that could move recall are owner-closed: the model-family ceiling is
accepted (D-008 ruling 1) and fine-tuning is NO-GO for now (D-005; D-008 ruling 4). Two
misses stay distinct here and in any user-facing wording: `sh_2` (0.007 — below any
viable enter, a model-capacity limit) and `uni_2` (0.212 — the judgement-call miss,
whose live-cost reopen stands unchanged).

**Sourcing is not reopened by this ruling.** This record's reopen-if and D-008's reopen
condition 2 (the owner supplies game-footage renders — Fire first, then Rain, then
Forest) remain the only paths back, and none is scheduled. If renders are ever supplied,
the honest note stands: sourcing buys a stronger **measurement** foundation (Fire n=4 is
the weakest denominator in the project — follow-up 2 above) and a possible future
falsifiable fine-tuning trial (D-005's reopen) — **not** a recall improvement on the
shipped ViT-B/32; the brazier miss stays accepted until a model change lands. A
brazier-class render (small or distant flame) is also the only asset shape that
exercises this miss — a big-flame render would not. The reopen paths are the recorded
ones, unchanged: `uni_2`-class misses proving costly live; the owner supplying renders;
or the family / fine-tuning gates reopening (D-008's conditions 1 and 4; D-005's gate).

---

## D-003 — Issue #29 remaining subtasks: test-side scenario sims, budget-only perf assertions (#29)

**Date:** 2026-12-15. **Status:** decided by the PM; shipped on
`feat/issue29-sim-perf-tests`.

**Decision.** The hardware-simulation and performance-test subtasks ship as
test-only changes with three pinned rulings:

1. **No `app/` surface.** Scenario behaviour for the device-controller tests
   lives in test-side subclasses of the real `SimulatedTransport`
   (`tests/integration/test_simulated_device_scenarios.py`), injected via the
   existing `SerialController(transport=...)` seam or class-patched for the
   Bootstrap-route FR1. A `transport_factory` seam or app-side behavior knobs
   were rejected: injection + subclassing already covers every scenario
   (verified by QA experiments), and the real class is the behavioral
   contract firmware #20 must mirror — the tests exercise it directly.
2. **Strict sims record, never raise.** The controller classifies a raised
   `ValueError` as a dead port (`_write`) and `_run` swallows everything
   else, so a raising sim produces a silent disconnect instead of a test
   failure. Sims record protocol violations in `strict_errors`; every
   scenario asserts it empty.
3. **Perf tests assert budgets, not tightened numbers.** Wall-clock
   assertions exist only at the product criteria (SS-008's 0.5 s
   end-to-end; the capture-FPS pacing window) with a >=1.6x margin rule and
   timestamp-based loop counting. They live in `tests/integration/` (repo
   convention), not a new `tests/performance/` directory; real-display and
   real-CLIP timing stay manual (SS-010/SS-009).

**Evidence.** Round-1 reviews (QA + Dev, both with executed experiments;
ledger `docs/agent-workflow/29/discussions.md`): FR9 measured 0.25-0.27 s
against the 0.5 s budget (~1.9x margin, coverage-invariant); FR8's
slow-then-fast design separates shipped pacing (~5 fast-phase iterations per
0.5 s) from a deadline-replay burst (~12); negative checks proved the
same-id/fresh-id, nack-definitive, FR9 and FR10 assertions bite. Full suite
340 passed; coverage 90.97% vs the 87 floor; ruff baseline unchanged at 83.

**Reopen if.** Firmware #20 needs the sim itself to model busy/replace
semantics in `app/`; or the new wall-clock tests prove structurally flaky
(the remedy is wider margins or arithmetic conversion, never deleting the
gate); or a perf budget changes in config (FR10 then fails by design).

**Related:** issue #29 (closes with this PR), #19/PR #37 (controller),
#20 (firmware adopts `SimulatedTransport` as its reference behavior).

---

## D-002 — Adopt the `game footage: {}` prompt template; checkpoint deferred to GPU (#41, #34, #46)

**Date:** 2026-12-15. **Status:** decided by the product owner; shipped on
`fix/fire-warm-fp-template`.

**Decision.** The owner took the D-001 reopen condition: `game footage: {}` is
accepted as a deliberate trade and shipped as `PROMPT_TEMPLATE`. The checkpoint
swap (#46) is deferred to the Phase-2 GPU revisit, not rejected; the ~3.2 GB
probe cache (`clip-vit-large-patch14-336`) was deleted at the owner's request
and is re-downloadable if #46 resumes.

**Measured trade (37-asset local library, enter 0.35, `spike_scores.json`).**
Warm-imagery Fire FPs 9 -> 2 (`val_3` 0.411, `uni_1` 0.536 remain). Forest
2/5 -> 3/5 (`sh_1` Forest 0.030 -> 0.356). True Fire 5/6 -> 3/6: `sh_1`
flips to Forest, `uni_2` to Rain 0.414 — neither render goes silent, both
re-scent; `sh_2` was already below bar. Strong fires keep >= 0.744 (`fire.jpg`
0.902, `val_1` 0.895, `bf_1` 0.744). Unchanged: Ocean 6/7, Rain 2/2, Snow
6/7. AC-only truth activation 14/20 -> 13/20.

**Why this over the alternatives.** One-line change, no new machinery. The
Fire-only thresholds need per-label plumbing for less relief (T=0.40 removes
2 of 9; T~0.80 removes all 9 but costs 3 of 6 true Fires, and `bf_1` survives
by 0.006). The >= 80% Fire-label bar is restated as scene-level activation:
every ground-truth render still fires *a* scent, and the D-001 noise cases
stop smelling like smoke.

**Reopen if.** The GPU checkpoint (#46) is calibrated and beats this trade;
or `val_3`/`uni_1` prove costly live; or the owner prefers per-label
thresholds once that machinery exists anyway.

**Related:** D-001 (ruling + frontier table), issue #41 (closes with this
decision), #34 (Forest gap persists: `bf_0` 0.144, `sh_4` 0.036), #46
(checkpoint deferred — evaluated and closed, see postscript).

**Postscript (2026-12-15) — GPU reopen condition evaluated: NOT met. This
decision stands.**

Checkpoint swap (#46) calibrated on GPU per the reopen condition:
`openai/clip-vit-large-patch14-336` ("L/14-336") and `openai/clip-vit-large-patch14`
224-input ("L/14-224") on an RTX 5070 Ti (16 GB, Blackwell sm_120), torch
2.13.0+cu130, fp32, same template (`game footage: {}`), same 37-asset library,
same ground truth. Validity check: GPU fp32 B/32 scores reproduce the CPU table
above to max drift 0.0009 across all 37 common assets.

- **Latency objection is dead.** Per-frame medians (preprocess included, through
  the real `AIEngine`): B/32 41 ms, L/14-224 50 ms, L/14-336 62 ms (p90 75) —
  all inside the 200 ms budget with 3–5x headroom. fp16 offered no speed benefit
  at these sizes and perturbed scores; fp32 is what was gated on.
- **Recognition regressed.** L/14-336 at enter 0.35: warm-imagery Fire FPs
  2 -> 3 (`val_3` 0.625, `uni_1` 0.422, `ods_1` 0.357), Forest 3/5 -> 2/5
  (`sh_1` flips to Ocean 0.472), Snow 6/7 -> 5/7, true Fire 3/6 -> 4/6
  (`uni_2` back at 0.527). The 224 variant triples the wall (6 FPs).
- **No threshold rescues it.** Sweep 0.25–0.50: enter 0.25 grows warm FPs to
  8/16; enter > 0.625 costs `uni_2` and worsens Forest/Snow. No (enter, exit)
  pair passes — same as the B/32 baseline.
- **Forest's miss is checkpoint-independent.** The renders the swap was supposed
  to rescue stay confidently Ocean on the larger checkpoint (`bf_0` 0.786 ->
  0.904; `sh_4` 0.852 -> 0.803). #34's last lever is closed.

**Verdict: NEGATIVE** — neither candidate beats the trade above; D-002 stands.
Issue #46 closed (measured, not deferred); #34 closed 2026-12-15 at the
Phase 1 closeout — the Forest gap persists with every known lever (prompt,
threshold, vocabulary, wording, checkpoint) exhausted and stands as a
documented, accepted limitation; a different model family, fine-tuning, or
re-grounded truth would be new work (Phase 2 research), not a lever on this
frontier.

Evidence is local-only: calibration harness + GPU score vectors
(`scores_gpu_b32.json`, `scores_gpu_l14_336.json`, `scores_gpu_l14_224.json`
under the local-only `scenesense-calibration/harness/`) — never committed, per
the standing local-only rule. Kept side effect: the dev venv now runs CUDA
torch (B/32 inference on this machine 98 -> 41 ms); `requirements.txt`
unchanged (`torch==2.13.0` is PEP 440-satisfied by `2.13.0+cu130`).

---

## D-001 — Fire-on-warm is noise, not a mood feature (#41)

**Date:** 2026-12-15. **Status:** ruled; no fix shipped — every measured lever breaks the
activation bar, and the one lever that does not needs a product decision. *(Superseded by
D-002: the owner made that product decision the same day.)*

**Decision.** A scene may enter as `Fire` only when the frame actually contains fire.
Warm palettes, golden-hour lighting, gold UI accents and torch-lit interiors are not Fire,
and firing Smoke on them is a defect to be fixed, not a mood to accept.

**Evidence.** With the shipped configuration (5-label vocabulary, template
`"{} in a video game environment"`, enter 0.35 / exit 0.20), 9 of the 15 AC renders whose
ground truth is none of the five scenes score Fire >= 0.35 and fire Smoke: `ods_1` 0.786,
`val_3` 0.720, `val_4` 0.581, `sh_3` 0.565, `ods_0` 0.562, `rog_2` 0.543, `uni_1` 0.538,
`syn_0` 0.388, `ods_3` 0.381. Two of them are fire-*adjacent* judgement calls and are
recorded as such: `val_3` is a torch-lit stone hall, `uni_1` a grey city with chimney smoke
plumes. Neither contains a flame the player would expect to smell, and Smoke is the mapped
scent, so both count as noise — but they could move under re-ground-truthing.

Live behaviour is worse than the stills: the 2026-12-13 run logged
`Stable scene: Fire (confidence=0.70 ...)` then `Scent triggered: Smoke for Fire
(intensity=0.5, duration=2.0s)` at 16:40:36Z on a warm desktop with no fire content, and
Smoke fired 7 times in the next 5 minutes while Fire/Forest oscillated 0.26–0.95
(`logs/scenesense/app.log`, gitignored, hence quoted).

**Mechanism.** Not "warm colour is near fire". Warm renders go to whichever warm label
exists (`Sunset` tops `ods_1`/`ods_2`/`sh_1`/`sh_4`/`syn_3`/`val_2`/`bf_4`; `Torch` tops
`uni_0`/`uni_1`/`uni_2`/`val_1`/`val_2`/`val_4`/`forest.jpg`/`bf_1`). Fire wins only
because it is the sole fire-adjacent label in a five-label set: it absorbs the residual
softmax mass that has nowhere else to go.

**The frontier (measured 2026-12-15, 37-asset local library, enter 0.35).**

| Lever | Warm FP (of 9) | True Fire >= 0.35 | Forest | Rain | Cost |
|---|---|---|---|---|---|
| Shipped config | 9 | 5/6 | 2/5 | 2/2 | reference |
| Fire-only enter threshold T ~ 0.80 (clean band 0.786–0.806) | 0 | 3/6 | 2/5 | 2/2 | loses `sh_1` 0.572, `uni_2` 0.532; `bf_1` 0.806 survives by 0.006 |
| Fire-only enter threshold T = 0.40 | 7 | 5/6 | 2/5 | 2/2 | free partial win: drops `ods_3` 0.381 and `syn_0` 0.388 at no cost — but cannot reach zero |
| Template `game footage: {}` | 2 | 3/6 | 3/5 | 2/2 | loses `uni_2`, `sh_1`; gains `sh_1` Forest 0.030 -> 0.356 |
| Per-label Fire wording, narrowed (5 variants) | 0–3 | 2/6 | 1–2/5 | 2/2 | "flames burning": `bf_1` 0.806 -> 0.038, `uni_2` 0.532 -> 0.009 |
| Per-label Fire wording, broadened (3 variants) | 1–6 | 2/6 | 1–2/5 | 2/2 | control: "Wildfire" -> `bf_1` 0.047, "fire or burning flames or glowing embers" -> 0.081 |
| Vocabulary `+Campfire` | 7 | 5/6 by crossing | 2/5 | 1/2 | `syn_2` Rain 0.419 -> 0.202; Fire-on-Fire mean 0.651 -> 0.530 |
| Vocabulary `+Warm interior lighting` | 1 | 4/6 | 1/5 | 1/2 | `uni_2` 0.532 -> 0.345; sink tops `bf_1`, a true fire render |
| Vocabulary all 8 candidates | 0 | 0/6 | 1/5 | 1/2 | `fire.jpg` 0.272, `val_1` 0.120 |
| Checkpoint swap (`clip-vit-large-patch14-336`, 15-render probe) | 5 | 5/6 | not measured | not measured | ~1.7 GB download; ~2.35 s per frame measured (same-session B/32 median ~130 ms) |

Threshold crossings are what the stabilizer acts on (>= enter in ALL window frames), but
they hide margin loss: `+Campfire` keeps 5/6 only by crossing. Compare margins too.

**Criterion used to rule levers out.** A lever is shippable only if it removes the warm
false positives without dropping Fire activation below the project's existing bar — >= 80%
of ground-truth Fire renders at or above enter (SS-011 design bar, #34). Baseline Fire is
5/6 = 83%. No config-level lever both zeroes the warm set and holds Fire at 5/6: of those
that hold 5/6, T=0.40 leaves 7 of 9 warm false positives, `+Campfire` costs Rain and the
margin, and the vocabulary sinks all cost Forest, Rain or true Fire. Stacking levers could
do better but is overfitting on n=6 Fire renders.

**Reproduction.** Local-only harness (never committed), under the user's
`scenesense-calibration/` directory: `harness/spike_vocab_expansion.py` ->
`harness/vocab_run1.txt` + `vocab_scores.json`; `harness/spike_fire_text.py` ->
`harness/fire_text_run1.txt` and `harness/fire_text_run2.txt` ->
`fire_text_scores.json`; the 2026-12-13
`harness/spike_prompt_variants.py` -> `spike_scores.json`. Run with
`.venv/Scripts/python -I <script> <calibration_dir> <out_json>`. The tables above are the
auditable summary; the raw vectors stay local by policy.

**What is blocked.** The lever that could satisfy the bar is a checkpoint swap — deferred,
not rejected, and not yet calibrated. A 15-render probe (Dev review, 2026-12-15, not a
calibration run) scored `openai/clip-vit-large-patch14-336` against B/32 in one session:
warm FP 9 -> 5 with true Fire unchanged at 5/6, so a bigger checkpoint does separate warm
palettes from flame — partially. The obstacle is latency, measured on this machine at
~2.35 s per frame against a same-session B/32 median of ~130 ms and the 200 ms Phase-1
target in
`docs/research/LATENCY.md`. A 224-input ViT-L/14 candidate would cut the vision cost
roughly in half but was not tested. Download size (~1.7 GB: HF API metadata 2026-12-15,
`model.safetensors` 1711 MB plus a duplicate 1711 MB `.bin`), an inference path ~12x over
budget (~12x), and a full calibration run are a product-owner decision; tracked as issue
#46, not started.

**Reopen if.** A candidate checkpoint is calibrated on a larger library and separates warm
palettes from flame without costing recall; or the product wants a warm-scene scent as a
feature; or the owner accepts losing `sh_1`/`uni_2` and opts for the ~0.80 Fire-only
threshold or the `game footage: {}` template as a deliberate trade.

**Related:** issue #41 (ruling recorded there), issue #34 (activation gap — same checkpoint
question; Forest misses are semantic misreads that survive every wording),
`docs/superpowers/specs/2026-12-15-fire-warm-fp-levers-design.md`.