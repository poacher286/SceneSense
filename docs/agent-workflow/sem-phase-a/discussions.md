# SEM Phase A — Review Discussions Ledger

Feature: Scent Experience Manager (Phase A) — issue #135
Spec: `docs/superpowers/specs/SCENT_EXPERIENCE_MANAGER_SPEC.md`
Plan: `docs/superpowers/plans/2026-12-30-scent-experience-manager.md`

## Round 1 — draft spec + plan review (scenesense-test, scenesense-dev)

### Dev round (scenesense-dev) — verdict: technically implementable with amendments

PM verified each finding against the cited code before ruling. Plan amendments
below are folded into the plan doc (revision 1) before approval.

| Finding ID | Raised by | Description | Severity | PM response | Resolution | Doc reference | Status |
|---|---|---|---|---|---|---|---|
| DEV-1 | scenesense-dev | `DeviceStateChanged(false)` published from `_disconnect` inside mid-command `_reconnect` collides with C1: transient hiccups would fault SEM while the controller keeps resending | Important | ACCEPT | Pin publish points: `connected=false` only on TERMINAL loss (heartbeat timeout, give-up paths, loop exception net) — not inside mid-command `_reconnect`; `connected=true` only on handshake success after a terminal loss. SEM rule: an in-flight action's outcome arriving after a fault is logged and ignored (no state change) | plan §3 SerialController | Resolved |
| DEV-2 | scenesense-dev | `action_timeout_seconds` default 5.0 < controller worst-case cycle (~9 s: (1+retries)×timeout same-id + handshake + resend) → spurious faults; late outcomes undefined | Important | ACCEPT | Default raised to 15.0 (still configurable); late/unknown `action_id` outcomes: log + drop, never mutate state | plan §4 config | Resolved |
| DEV-3 | scenesense-dev | Liveness gap: confirmation cancelled on primary drift, engine dedupe then silences the device permanently (regression vs today, where the first fire already reached the device) | Important | ACCEPT (modified) | Confirmation validity check changed from "tracked primary == target" to "target ∈ tracked stable ACTIVE SET" (still stably present, not necessarily primary). Drift to an unmapped label keeps Forest in the active set → entry proceeds; engine untouched, no mapping knowledge in SEM | plan §3 SEM logic | Resolved |
| DEV-4 | scenesense-dev | Post-reconnect `status_request` failure leaves SEM stuck in DEVICE_FAULT with a healthy device (connected=true published once) | Important | ACCEPT | While DEVICE_FAULT and connected=true, tick re-sends `status_request` on a bounded interval (>= max(action_timeout_seconds, 5 s)) until acked; no cap (heartbeat keeps the link honest) | plan §3 fault handling | Resolved |
| DEV-5 | scenesense-dev | CONFIRMING ambiguities: deadline-failure branch, second trigger during CONFIRMING (engine fires primary+secondaries back-to-back), transition target validity for secondary-scene targets | Important | ACCEPT | Pinned: (a) entry-confirm deadline failure with target no longer in active set → IDLE, no stop (no output issued); transition-candidate failure → revert to previous SUSTAINING, no stop/purge. (b) CONFIRMING: same-scent trigger ignored; different-scent trigger replaces target + restarts deadline (latest-wins, avoids intermediate bursts). (c) validity = active-set membership (secondary targets qualify by construction at fire time) | plan §3 SEM logic | Resolved |
| DEV-6 | scenesense-dev | Dispatch-order subtlety: engine's nested ScentTriggered reaches SEM before SEM's own StableScene handler for the same publish | Minor | ACCEPT | Wiring pinned (SEM initialized after decision engine, before threads start); rule: `on_scent_triggered` reads only the payload, never tracking state updated by the same publish | plan §3 ordering note | Resolved |
| DEV-7 | scenesense-dev | Degraded boot unspecified; disabled SEM must still subscribe to avoid "No subscribers" warnings | Minor | ACCEPT | Bootstrap try/except + degraded list includes `sem`; `enabled=false` → SEM subscribes but no-ops internally (controller `_disabled` pattern) | plan §2/§3 | Resolved |
| DEV-8 | scenesense-dev | Teardown race: port thread can publish into SEM handlers after `sem.stop()` | Minor | ACCEPT | SEM stores subscription ids from `event_bus.subscribe` and unsubscribes them in `stop()`; running-guard no-op as belt-and-braces | plan §3 | Resolved |
| DEV-9 | scenesense-dev | Exposure undercount on lost-ack resend (device may fire twice); entry releases bypass the budget vs spec §10 | Minor | ACCEPT (documented limitation) + PM RATIFICATION | Lost-ack double-fire: exposure counts COMMANDED release seconds, not device-side truth — documented known limitation, pending physical validation. Budget gates refreshes only: entries require a confirmed scene change (user-driven, bounded by transitions); refreshes are the only unattended repeat source. Explicitly ratified in D-013 | D-013; SEM doc limitations | Resolved |
| DEV-10 | scenesense-dev | `_send_command` ~8 exit points must each resolve exactly one outcome; `_disabled`/queue-full drops produce no outcome (SEM hangs until timeout) | Minor | ACCEPT | Refactor to a single resolve point; publish `failed` immediately on disabled-drop and queue-full drop (oldest dropped action_id gets `failed`) | plan §3 SerialController | Resolved |
| DEV-11 | scenesense-dev | Unpinned details: consecutive-refresh reset point, eligibility-window dedupe semantics, entry.enabled=false behavior, status "ready" gating | Minor | ACCEPT | Pinned: counter resets on acked entry release or committed transition; one refresh may be pending at a time (no second while unresolved) + interval since last completed release; `entry.enabled=false` suppresses the IDLE entry burst only — transition commits still release the new scene's scent; safe-state verification accepts any acked `status_request` (state payload logged, not gated — busy mid-run is legitimate) | plan §3/§4 | Resolved |

### QA round (scenesense-test) — verdict: conditionally testable (16/18 as drafted); conditions folded into plan revision 1

Baseline evidence cited by QA: `tests/integration/test_device_pipeline.py -x -q` → 2 passed; FR3 same-id test → 1 passed (pre-change, on this branch).

| Finding ID | Raised by | Description | Severity | PM response | Resolution | Doc reference | Status |
|---|---|---|---|---|---|---|---|
| QA-1 | scenesense-test | Stale-outcome matching + exposure under-count when a timed-out release is late-acked (safety direction: more scent than budgeted) | Important | ACCEPT | Overlaps DEV-2 (default raised to 15.0 > worst-case controller cycle ≈9 s) + pinned rule: an `acked` release outcome ALWAYS adds its duration to exposure whatever the state; stale outcomes never drive scheduling. D-013 records the rationale | plan §3 faults; D-013 | Resolved |
| QA-2 | scenesense-test | Chicken-and-egg: lazy connect means no `connected=True` before the first command; health gating on events would deadlock entry | Important | ACCEPT | Pinned: SEM assumes device healthy at construction; only `connected=False` flips it; SEM-001 precondition notes it | plan §3 faults | Resolved |
| QA-3 | scenesense-test | Refresh confidence gate runs on stale data (stabilizer publishes only on set-change/drift — C5 claim verified); dominance-drift handling unspecified | Important | ACCEPT | (a) documented as Phase A limitation (confidence sampled at scene-change events; true current-confidence gating is a Phase C candidate); (b) drift events update tracked primary AND reset refresh anchor/counters | plan §3 refresh; D-013 | Resolved |
| QA-4 | scenesense-test | No concurrency coverage: handlers on 3 threads, all scenario tests single-threaded; `start()` thread never exercised; no deadlock found (argument only) | Important | ACCEPT | Added to test strategy: `start()` smoke test (house precedent) + contention tests with the house `sys.setswitchinterval(1e-6)` pattern (outcome-vs-tick on purge deadline, duplicate fault triggers, stop-acked vs tick) | plan §6 | Resolved |
| QA-5 | scenesense-test | Regression blast radius understated: exact break list (device_pipeline 2 tests incl. subscribers_count/get_metrics assertions; FR1-FR6 publish sites; FR4 resend too; 26 controller test sites); FR1 5.0 s timeout flake-prone with SEM latency ≈3.5-4.0 s | Important | ACCEPT | Test strategy re-point list expanded with the executed evidence and the FR1 timeout bump | plan §6 | Resolved |
| QA-6 | scenesense-test | Refresh duration has no firmware-cap validation (>10 s → NACK invalid_duration → fault loop) | Important | ACCEPT | Config validation rejects durations > FIRMWARE_MAX_DURATION_S naming the key; entry path clamps the engine-resolved duration at publish; SEM-017 covers it | plan §4 | Resolved |
| QA-7 | scenesense-test | `enabled:false` semantics: inert-but-unsubscribed would spam "No subscribers" warnings | Minor | ACCEPT (confirms DEV-7 ruling) | SEM always subscribes; handlers no-op when disabled | plan §3 lifecycle | Resolved |
| QA-8 | scenesense-test | SEM-007 anchor ambiguity: does a rejected attempt move `last_transition_start`? (flapping could lock out transitions) | Minor | ACCEPT | Anchor moves on ACCEPTED transitions only; both directions tested | plan §3 transition | Resolved |
| QA-9 | scenesense-test | Purge deadline origin: stop-send vs stop-ack (retries could eat the purge window; spec §3.3 requires OFF confirmation first) | Minor | ACCEPT | Deadline anchored at stop ACK | plan §3 transition | Resolved |
| QA-10 | scenesense-test | Wokwi SIM-013 feasibility VERIFIED by firmware source (busy state, stop closes pins, pin labels); placement wording ambiguous | Minor | ACCEPT | Placement explicit: SIM-013 block AFTER SIM-012, BEFORE SIM-011 (reset stays last); c8 expect-pin is a separate SIM-012 addition | plan §6 | Resolved |
| QA-11 | scenesense-test | SEM-016 tautological as planned; AI-failure stall edge (predict_scene None → window stalls → stale scene) unaddressed | Minor | ACCEPT | SEM-016 re-pinned to what it proves (no persisted state read; IDLE publishes nothing; cancelled/pre-fault actions never re-emitted); stall edge recorded as D-013 limitation (bounded by max_consecutive_refreshes) | plan §6; D-013 | Resolved |
| QA-12 | scenesense-test | Spec §10 bullet 1 (outputs OFF at startup) unaddressed in plan | Minor | ACCEPT (documented reasoning) | D-013 records: firmware boots pins low (controller.cpp:16-20), first activate only after successful handshake, SEM starts IDLE publishing nothing until confirmation — satisfied without a startup status_request | D-013 | Resolved |

Config cross-check (QA, no finding): env-leaf exclusion for `excluded_scenes`
needed and sufficient; settings UI untouched (4-key subset); config.yaml drift
guard confirmed; no deadlock found in the cross-thread publish chain.

## Approval

- QA (scenesense-test): testability confirmed — conditions QA-1/2/3/4/5/6 pinned in plan revision 1.
- Dev (scenesense-dev): technical feasibility confirmed — amendments DEV-1..DEV-5 folded in.
- PM: PLAN: APPROVED + SPEC: APPROVED (2026-12-30). No Critical findings; no unresolved Important findings; no escalation required (no critical product/hardware decision was unresolvable from repo + spec).
## Integration rulings (post-implementation, 2026-12-30)

Recorded in full in `docs/DECISIONS.md` D-018 item 16; ledger summary:

- **PM:** FR9 `test_end_to_end_vote_phase_within_500ms` re-point
  (`tests/integration/test_performance_budget.py`, missed by the plan's QA-5
  list) RATIFIED — SEM entry confirmation structurally supersedes the
  pre-SEM endpoint; 0.5 s budget now enforced on the perception chain
  (first prediction → `ScentTriggered`), wire activate asserted within the
  confirmation window. `docs/implementation/PERFORMANCE.md` amended.
- **PM:** `safety_stop` reason extension (D-018 item 15) ratified into the
  `ScentAction.reason` vocabulary.
- **PM:** QA interpretations (a)–(d) ratified (exit-debounce tick anchor;
  in-flight refresh resolves before exit stop; safe-state verification waits
  for pending best-effort stop; SEM deep-merges partial config dicts).
- **Dev/QA reconciliation:** dev's single reported failure (integration
  reason-only filter catching the transition stop) was QA's test bug, fixed
  by QA in `tests/integration/test_sem_pipeline.py` via the
  `_transition_releases` release-only helper; QA's final full-suite run:
  618 passed, 0 failed. Two mid-session dev defects (DEVICE_FAULT
  pending-expiry unreachable; refresh permanently blocked after dominance
  drift) were found by QA probes, fixed by dev, and re-verified by QA's
  pinned tests (`test_sem014_reconnect_verifies_safe_state_until_acked`,
  `test_sem003_dominance_drift`).
- **QA item 5 (serial_controller trailing newline):** moot — repo-wide
  `ruff format --check --exclude docs .` passes (PM gate run, 2026-12-30).

## Whole-branch review (2026-12-30)

Fresh whole-branch reviewer (opus) on 92c638f..eef78a2 per
superpowers:requesting-code-review. Verdict: ready to merge WITH fixes.
No Critical findings. Findings and PM rulings:

| ID | Severity | Description | PM ruling |
|----|----------|-------------|-----------|
| REV-1 | Important | `_send_stop` / `_send_status` link-loss return paths never call `_report_terminal_loss()` — asymmetric with DEV-1's pinned terminal-episode contract; `DeviceStateChanged` consumers silently miss the episode and health bookkeeping diverges. Reviewer confirmed with a live probe. | ACCEPT. Fix in one pass: call `_report_terminal_loss()` on both link-loss return paths; QA adds a stop-link-loss test asserting `states == [False]`. |
| REV-2 | Important | With `safety.disable_on_device_error: false`, a failed tracked action wedges SEM (no state change, no recovery) and a failed exit stop re-fires every tick with no backoff. Spec §10 never defined gate-off failure behavior. | ACCEPT with chosen behavior: a failed tracked action with gating off soft-resets SEM scheduling and returns to IDLE (kills the wedge; exit-stop failure no longer re-fires without a fresh debounce window). DEVICE_FAULT path with gating on unchanged. Spec §10 amended; D-018 item 17. |
| REV-3 | Minor | Wokwi scenario header still claims "STATUS: VERIFIED ... 2026-12-29" although SIM-013 + SIM-012 pins have never run; `.github/workflows/ci.yml` comment says SIM-001..SIM-012. | DONE (landed post-green): SIM-013 first ran green in the PR #136 wokwi job 2026-12-30 ("Scenario completed successfully"); scenario header + ci.yml comment/step-name updated in the same pass. |
| REV-4 | Minor | `_on_stable_scene` does not isinstance-validate `exited` (a malformed string would corrupt the active set via `set("abc")`). | DEFER — recorded; one-line hardening candidate for Phase B. |
| REV-5 | Minor | Stale `_exit_deadline` across a transition cycle skips the 3 s re-debounce after commit (effect small; stop is correct anyway). | DEFER — recorded; clearing on transition acceptance is a Phase B tidy-up. |
| REV-6 | Minor | `_FIRMWARE_MAX_DURATION_S` mirrored in `protocol.py` and `config/loader.py`; no drift test. | DEFER — recorded; cheap drift test for Phase B. |
| REV-7 | Minor | Never-queued drops for malformed release payloads publish no outcome (accurate as documented in DEVICE_CONTROLLER.md; SEM immune in practice; 15 s timeout is the backstop). | DEFER — recorded as accepted-as-documented. |

Fix-pass implementation notes (PM-accepted, 2026-12-30):
- REV-1 was applied to **three** `link_lost` return sites, not two: `_send_stop`
  has both a write-side and a mid-wait read-side link-death path, plus
  `_send_status`'s write-side path. The ruling's intent ("all link-loss
  return paths of `_send_stop`/`_send_status`") covers all three; idempotency
  of `_report_terminal_loss()` (via `_loss_reported`) confirmed by code read
  and probe.
- REV-2's ruled "return to IDLE" required making the `ENTRY_RELEASE -> IDLE`
  and `REFRESH_RELEASE -> IDLE` edges explicit in `_ALLOWED_TRANSITIONS`
  (previously `_set_state(IDLE)` was silently rejected from those states).
  Spec §6 transition list amended accordingly; gating-on DEVICE_FAULT path
  untouched. `_outstanding_releases` intentionally not cleared by the
  soft-reset (matches exit-stop-acked semantics; late acks still count
  toward exposure per QA-1).
