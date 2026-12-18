# Issue #64 Scoping — Native Capture APIs + Dynamic Capture FPS

> **Version:** 1.0
> **Status:** Scoped 2026-12-18 — evaluation plan only; no implementation. Issue #64 stays
> open until the evaluation slices run.
> **Date:** 2026-12-18
> **Module:** `development`
> **Type:** Docs-only scoping. No product code, dependencies, config, tests, or CI change.

Issue #64 (`[Phase 2][P3] Native capture APIs + dynamic capture FPS evaluation`, per
`PHASE2-SCOPE.md` §4.6) asks: evaluate replacing mss with platform-native capture
(Windows DXGI / Desktop Duplication) and/or adding dynamic capture FPS. **Evaluate only;
promote if profiling says so.** This document supplies what §4.6 lacked — a fresh
post-SS-010 real-display baseline (measured today), a verified candidate list with
caveats, concrete evaluation protocols and promotion gates for both halves, and the
owner decision points.

---

# 1. Fresh grounding: post-SS-010 baseline (measured 2026-12-18)

§4.6 records that "no post-SS-010 real-display capture measurement is recorded." There
now is one. Method: dev machine, primary display 3840×2160, shipped
`ScreenCapture.capture_once()` (mss 10.2.0 GDI path), `capture_max_side=1280`, paced at
`capture_fps=10` with the SS-010 deadline loop, n=180 after a 20-frame warmup.
Throwaway harness (job scratch dir, not committed); the section is reproducible without it.

| Stage | p50 | p90 | max | Target |
|---|---|---|---|---|
| grab + NumPy copy | **60.6 ms** | 70.9 ms | 88.4 ms | <50 ms — **missed** |
| resize 4K→1280 (INTER_AREA) | 3.8 ms | 3.9 ms | 4.9 ms | <10 ms — met |
| `capture_once` total | 65.4 ms | 75.7 ms | 93.2 ms | — |

Findings:

- **The capture stage misses its own <50 ms target at 4K** (`SCREEN_CAPTURE.md` latency
  table; `PERFORMANCE.md` budget). The pre-SS-010 record (p50 56 / p90 72, 4K) is
  corroborated — the miss is persistent, not a regression.
- **The end-to-end budget is not at risk.** The vote phase measures 0.25–0.27 s against
  the 500 ms criterion (FR9); capture's 65 ms plus inference fits with room. The miss is
  stage-level, not pipeline-level.
- **#61 (D-006) shifts the balance §4.6 leaned on.** §4.6 demoted this item because "AI
  inference (87–130 ms CPU) dominates." On GPU installs inference is now ~44.6 ms
  (D-004) — **capture at 60.6 ms p50 is the largest single stage**. On CPU installs
  inference (100.5 ms) still dominates. The P3 ranking is not relitigated here; the point
  is that "capture is not the bottleneck" is now configuration-dependent.
- **Tails are run-dependent.** A same-day re-run measured grab p50 58.6 / p90 77.5 ms and
  resize p50 4.9 / max 33.7 ms — the p50 headline and both target conclusions reproduce;
  the tails swing.

---

# 2. Part A — native capture: candidates and caveats

Facts verified 2026-12-18 (sources §7). Note that every published candidate figure is an
fps ceiling at 1080p/1440p or a high-refresh monitor — a different axis from this
project's need (per-grab latency at 4K, polled at 10 fps). Slice A measures the real axis.

| Candidate | Stack | Platform | License / maturity | Published figures |
|---|---|---|---|---|
| **mss 10.2.0** (shipped) | GDI BitBlt | Win/mac/Linux | pinned in `requirements.txt` | baseline: p50 60.6 ms @4K (§1); ~44 fps @180 Hz (rustcam author's first-party bench) |
| **dxcam** | DXGI DDA (+ optional WGC backend, `dxcam[winrt]`) | Windows | MIT; active (created 2022, updated 2026) | 239 fps vs python-mss 76 @240 Hz output (author bench); 129 fps @180 Hz (rustcam author's first-party bench) |
| **D3DShot** | pure-Python DXGI DDA | Windows 8.1+ | MIT but **GitHub-archived** (read-only; last push 2022-07) | ~58 fps numpy @1440p/1080p; 118 fps @240 Hz (dxcam author's bench); claims eFSE capture — conflicts with PocketDesk/MS docs (§2.1), verify |
| **rustcam** | Rust-backed DDA (GIL-free hot loop) | Windows | new (0.1.x, 2026), small community | 180+ fps @180 Hz (author bench) |
| **WGC direct** (e.g. pywgc) | Windows.Graphics.Capture | Win10 1803+ | mixed maturity | Qiita 4K C++ harness: GDI 54.2 / DDA 8.7 / WGC 3.0–5.6 ms (copy+Map, init excluded); pywgc window-scoped `grab()` median 0.47 ms (~5.6 ms end-to-end with conversion — window capture, not the desktop-capture job) |

The Qiita 4K API-level numbers are the useful orientation: GDI ~54 ms ≈ our measured mss
path; DDA ~8.7 ms; WGC ~3 ms — 6–18× faster at the API level, before Python conversion
overhead. (Their GDI figure captured the full virtual desktop and is noted by the author
as pessimistic; the cited figures are best-of-runs, not medians; treat ratios, not
absolutes.)

## 2.1 Exclusive-fullscreen caveat — no regression, but no rescue either

True exclusive fullscreen (eFSE) bypasses DWM: Desktop Duplication returns
`DXGI_ERROR_ACCESS_LOST`, GDI BitBlt returns black, and WGC may find no composed surface
(PocketDesk `EXCLUSIVE-FULLSCREEN.md` states it flatly — "gets nothing" — and documents
NVFBC deprecated past Win10 1803; the Microsoft Q&A answer hedges — "may be no composed
desktop surface" — and is a moderator forum answer, not product documentation). **The shipped mss/GDI path is already blind to true eFSE** —
switching to DDA/WGC does not regress this, and no desktop-level API can fix it. With
Windows fullscreen optimizations on (the Win10/11 default), most games run as emulated
fullscreen, which DDA captures normally; borderless always works. Product guidance
(borderless/windowed) is unchanged by #64. The only true-eFSE paths are kernel mirror
drivers or Present-hooking (OBS-style) — explicitly out of scope (anti-cheat/AV risk,
per-game work, signed-driver burden).

## 2.2 Cross-platform caveat — the D-006 pattern applies

Every native candidate is Windows-only; mss is the cross-platform default (§4.6 caveat).
House precedent from #61: the default install stays as-is and the capability is opt-in
(`requirements-gpu.txt`). A native backend should take the same shape: mss default,
Windows-native opt-in with graceful fallback, integrated at the single seam
`ScreenCapture.capture_once()` (the grab is already isolated at `capture.py:55`). CI
(Linux, curated subset, never imports torch) would likewise never import native
dependencies — the D-006 posture extends cleanly.

## 2.3 Evaluation protocol (slice A) and promotion gate

1. Spike in a scratch venv (no repo dependency change): dxcam (dxgi and winrt backends)
   vs mss, same monitor, 4K, paced at 10 fps.
2. Measure end-to-end grab→NumPy p50/p90/max (n≥180 each) plus CPU-seconds per frame.
3. Correctness matrix: pixel-equality vs mss on static content (channel order and the
   DDA vertically-flip texture), multi-monitor geometry, DPI scaling, HDR behavior note,
   `ACCESS_LOST` recovery, monitor hot-plug.
4. **Promote to an implementation issue only if** native p50 ≤ 20 ms (clears the <50 ms
   target with margin), the correctness matrix passes, and the owner accepts the
   Windows-scoped opt-in shape (§2.2, §5.2). Otherwise record the numbers in
   `DECISIONS.md` and close Part A as evaluated-not-promoted (the D-004 pattern: a
   negative result is a result).

---

# 3. Part B — dynamic capture FPS: constraints and plan

## 3.1 What is pinned today

- Loop: fixed `interval = 1/capture_fps` with SS-010 deadline pacing
  (`bootstrap.py` `_capture_loop`); CI FR7 pins pacing (~10/s at 10 fps, accepted
  `[5, 16]`), FR8 pins skip-don't-burst overruns.
- Budget: FR9 pins the vote phase <500 ms (~0.25–0.27 s measured); FR10 pins the same
  arithmetically from `DEFAULT_CONFIG`.

## 3.2 The quorum math — a real floor

The stabilizer needs 3 consecutive frames (`buffer_size=3`, `config/loader.py`). Three
vote-span models coexist in the repo and do not agree exactly: FR9 measures 0.25–0.27 s
(first prediction → activation, with a **stubbed** AI feed), `PERFORMANCE.md` cites
≈0.3 s, and FR10 pins `(buffer_size+1)/capture_fps ≤ 0.5 s` arithmetically. A wall-clock
model from scene change is inference + 2×interval + overhead — inference stretches the
span only when it exceeds the interval (44.6–100.5 ms vs 100–333 ms at 10/3 fps), so the
inference term is conservative padding and the FR9 match at 10 fps is partly handoff
overhead. Numbers: 5 fps → 0.40 s + inference ≈ 0.45 s (GPU) / 0.50 s (CPU) — inside
500 ms at best, zero margin; 3 fps → 0.67 s + inference ≈ 0.77 s on CPU (**violated**).
So the floor depends on the bound held: **≈5 fps** against the raw 500 ms criterion;
**≈6 fps (GPU) / ≈7 fps (CPU)** under §3.4's <400 ms promotion margin; **≥8 fps** under
FR10 as shipped ((3+1)/fps ≤ 0.5) until re-derived. Any dynamic-FPS implementation must
revisit FR7/FR8/FR10 regardless. `PERFORMANCE.md`'s own Future-Improvements example
(idle → 5 FPS, high CPU → 3 FPS) predates the FR10 pin and conflicts with the shipped
criterion (4/5 = 0.8 s, 4/3 = 1.33 s).

## 3.3 Signals and benefit (unmeasured)

- No CPU-usage figure is recorded anywhere. The shipped 4K path spends ≈0.6 wall-seconds
  per second on grab at 10 fps (61 ms × 10) — an upper-bound CPU estimate, since GDI
  BitBlt includes compositor wait — and whether that matters depends on the game's CPU
  demand; `PERFORMANCE.md` targets <15% during scene detection and <25% during heavy
  gameplay, and the product goal is "run comfortably in the background while a game is
  running." Measure before believing any saving case.
- Signal options, cheapest first: (a) frame-diff on the already-resized 1280 px frames
  (cv2 — already a dependency, ~1 ms); (b) stabilizer/decision state (scene stable vs
  transitioning — free, but lags inference by a frame); (c) system CPU load (psutil — not
  in `requirements.txt`; a new dependency needs owner sign-off per the Phase 2 posture).
- Interaction trap: down-scaling only pays off while the scene is stable, but FR9's
  budget applies during transitions. A motion-triggered up-scale detects motion on frames
  already captured at the low rate — +1–2 frames of detection delay at 6 fps ≈ +0.2–0.3 s,
  which eats the budget. The evaluation must model transition latency, not just steady
  state.

## 3.4 Evaluation protocol (slice B) and promotion gate

1. Profile the running pipeline on the dev machine: capture-thread CPU-seconds/s at 10
   fps, idle scene vs moving scene, against the `PERFORMANCE.md` targets.
2. Only if the profile shows capture CPU is a real pressure point: prototype signal (a)
   in a scratch harness; measure the transition-delay it adds to the vote phase; verify
   FR9 arithmetic at the proposed floor.
3. **Promote only if** the prototype shows a real saving (≥30% capture-CPU reduction in
   stable scenes), the vote phase stays <400 ms (margin under the 500 ms criterion), and
   no new hard dependency is introduced. Otherwise close Part B as evaluated-not-promoted.

---

# 4. Sequencing and effort

- **Slice A first** (~0.5–1 day, scratch-venv spike, no repo change until promotion): if
  native capture promotes, DDA grabs are cheap and fast enough that Part B's saving case
  may be moot — measure A before investing in B.
- **Slice B** (~0.5 day profiling; prototype only if the profile justifies it).
- Promotion creates implementation issues (A: backend seam + config + fallback + CI
  posture; B: loop change + FR-test updates + config keys). Non-promotion: numbers land
  in `DECISIONS.md` and #64 closes.

# 5. Owner decision points (scrutinize these)

1. **Is the <50 ms capture stage target still a requirement?** E2E 500 ms has ~2× headroom
   today. If the stage target is demoted to informational, Part A loses its latency
   promotion bar entirely and only the CPU-saving case remains.
2. **Windows-scoped opt-in native backend** — accept the D-006 pattern (mss default,
   native opt-in with fallback), or require cross-platform parity (which rules out every
   §2 candidate)?
3. **Is background CPU coexistence with games a current priority?** Part B only runs if
   yes; its benefit case is unmeasured without it.

# 6. Explicit non-goals

- No implementation, dependency, config, or CI change in this scoping.
- True-eFSE capture via kernel drivers or Present-hooking (§2.1).
- macOS (ScreenCaptureKit — `REFERENCES.md` lists it as "future optimization") and Linux
  native capture (no `REFERENCES.md` entry) — not Phase 2.
- Relitigating the P3 ranking (§1) or the Phase 2 scope itself.

# 7. References

**Repo:** `PHASE2-SCOPE.md` §4.6; `PERFORMANCE.md` (latency budget, SS-010 state, FR7–FR10
pins, Dynamic-FPS idea); `SCREEN_CAPTURE.md` (<50 ms capture target); `DECISIONS.md`
D-004 (GPU inference 44.6 ms), D-006 (opt-in pattern); `app/bootstrap.py` `_capture_loop`;
`tests/integration/test_performance_budget.py`; `config/loader.py` (stabilizer
`buffer_size`).

**Web (accessed 2026-12-18):**
- https://github.com/ra1nty/DXcam — dxcam (MIT, DXGI/WGC backends, author benchmarks)
- https://github.com/SerpentAI/D3DShot — D3DShot (pure-Python DXGI; MIT, GitHub-archived)
- https://pypi.org/project/rustcam — rustcam (Rust-backed DDA; the author's controlled
  first-party 180 Hz bench of rustcam/bettercam/dxcam/mss)
- https://qiita.com/i_saint/items/ad5b0545873d0cff4604 — 4K comparison of GDI / Desktop
  Duplication / WGC (C++ harness)
- https://learn.microsoft.com/en-us/answers/questions/5791521/wgc-capturing-exclusive-fullscreen-games-apps
  — Microsoft Q&A forum answer (hedged; moderator, not product documentation): WGC and
  exclusive fullscreen
- https://github.com/Yash-Awasthi/PocketDesk/blob/master/docs/EXCLUSIVE-FULLSCREEN.md —
  per-API table for true eFSE (DDA ACCESS_LOST, GDI black, WGC nothing, NVFBC deprecated)
- https://pypi.org/project/pywgc — WGC window-capture wrapper (grab-median figures)