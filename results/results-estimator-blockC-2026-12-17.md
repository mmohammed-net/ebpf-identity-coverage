# Coverage estimator + event-type accounting — 2026-12-17 (Block C, experiments 6–7)

Standalone results for review. Manuscript NOT edited. Offline analysis only;
no VM cells run.
Code: `files/code/coverage_estimator.py` (stdlib only, rerunnable).
Raw output: `data/estimator-2026-12-17.json`
(per-cell predictions, fold metrics/coefficients, alert outcomes, pooled
accounting, throttling aggregation).
Inputs: sustained/burst 34 cells + 5,437 per-second rows (Block A),
controlled-rate 60 cells (2026-12-16), Exp. 5 sequence 15 cells as an
identity cross-check (Block B). Restart cells (Exp. 4) are excluded from
the estimator: counters reset across pod replacement (see Limits).

## Headline

- **Window-end (quiescence) coverage is recoverable from health counters
  alone, essentially exactly.** Counter-only metrics estimator
  `1 − (bpf_missed + queue_lost)/(ringbuf_received + bpf_missed)`:
  MAE **0.01 pp**, max 0.12 pp over all 94 sustained+burst+controlled
  cells (sustained alone: MAE 0.01, max 0.06). Export estimator
  `exported / (2·(ringbuf_received + bpf_missed)/3)`: MAE **0.02 pp**
  sustained, 0.12 burst, 0.64 controlled (small-n background bias, below).
  The naive export-counter estimator (predict 100%) errs by MAE 32.7 pp
  (metrics) / 65.6 pp (export) on sustained cells.
- **Early forecast at H = 30 s** (affine calibration of identity-at-H,
  held out): metrics MAE **2.81 pp** leave-one-rate-out (LORO) /
  **3.30 pp** leave-one-cap-out (LOCO); export MAE **1.75 / 1.19 pp**.
  A small ridge model is better for metrics (2.62 / 2.40) and LORO export
  (1.48) but worse for LOCO export (1.88). Worst held-out cell ~10.9 pp
  (100m/1000, the late-queue-onset regime).
- **Alerts separate by channel.** Metrics loss >5% (equivalently >20% in
  these cells — all 15 positive sustained cells exceed 20%):
  `queue_lost > 0` gives precision/recall **1.00/1.00** sustained
  (15 TP, 0 FP, 6 TN), firing at median 19.9 s (range 10.9–61.5),
  median lead to generator end 164 s (119–205). Export loss >5%/>20%:
  `notify > 0` gives **1.00/1.00** sustained (18 TP, 0 FP), median fire
  11.4 s. The same notify rule is a false alarm for *metrics* loss
  (precision 0.83 sustained; 10 FP / 13 burst cells, where metrics loss
  is ≤4.4% but export loss is ~44%). Alert thresholds are descriptive
  on these cells, not held-out (see honesty notes).
- **Accounting closes.** Exec loss = (bpf_missed + queue_lost)/3 within
  0.07 pp in every pooled sustained cell; export shortfall decomposes as
  (exec+exit loss) + notify + residual, with |residual| ≤ 7,899 events
  on shortfalls of 0.4–3.0 M (background-scale). Export shortfall is
  1.2–3.6× the naive "2× exec loss" sustained, and 16–35× in burst —
  notify overflow, not exec loss, dominates the export gap wherever
  metrics loss is small.

## Estimator definitions (operator-available inputs only)

Ground truth (confirmed) is used only for scoring and for fitting
calibration coefficients on training folds. Features use health counters
and the metrics exec count from per-second scrapes. The CSV's
confirmed-minus-delivered "backlog" uses ground truth and is **not** a
feature; proxy backlog = estimated-true-cum − delivered-cum is used
instead. Delivered exec here is the unique-binary series; in production
the operator would use total PROCESS_EXEC, so background events enter
both numerator and denominator (the controlled-cell bias below is the
visible trace of that mismatch in this dataset).

Structural constants: 3 ringbuf messages per exec lifecycle
(clone/exec/exit class), 2 exported events per lifecycle (exec+exit).
`queue_lost` is a subset of `ringbuf_received`
(`queue_received + queue_lost = ringbuf_received` exactly, every cell),
so it is not added to the denominator.

```
true_exec_est   = (ringbuf_received + bpf_missed) / 3
metrics_cov_id  = exec_delivered / true_exec_est
metrics_cov_ctr = 1 - (bpf_missed + queue_lost) / (ringbuf_received + bpf_missed)
export_cov_id   = exported / (2 * true_exec_est)
```

## Experiment 6A — window-end nowcast (no fitted parameters)

Error vs actual quiescence coverage, pp. Deadline baseline =
exec-at-deadline/confirmed (ground-truth denominator, unavailable to the
operator; shown because it is the usual "coverage at deadline" number).
Conditional export = exported/(exported+notify), the stage-local reading.

| dataset | estimator | MAE | RMSE | max | bias |
|---|---|---|---|---|---|
| sustained (21) | metrics counter-only | **0.01** | 0.02 | 0.06 | −0.00 |
| sustained | metrics identity | 0.03 | 0.04 | 0.11 | −0.03 |
| sustained | export identity | **0.02** | 0.02 | 0.05 | −0.02 |
| sustained | metrics naive 100% | 32.69 | 43.07 | 76.98 | +32.69 |
| sustained | export naive 100% | 65.63 | 72.90 | 93.08 | +65.63 |
| sustained | export conditional | 9.72 | 12.91 | 23.64 | +9.71 |
| sustained | metrics deadline (GT) | 4.42 | 5.80 | 11.97 | −4.42 |
| burst (13) | metrics counter-only | **0.03** | 0.04 | 0.07 | +0.03 |
| burst | export identity | 0.12 | 0.19 | 0.46 | −0.12 |
| burst | metrics naive 100% / deadline | 1.57 / 35.00 | 2.17 / 44.43 | 4.44 / 70.20 | +1.57 / −35.00 |
| burst | export naive 100% / conditional | 34.16 / 0.90 | 38.95 / 1.26 | 45.84 / 2.57 | +34.15 / +0.89 |
| controlled (60) | metrics counter-only | **0.01** | 0.03 | 0.12 | +0.01 |
| controlled | metrics identity | 0.64 | 0.85 | 2.64 | −0.64 |
| controlled | export identity | 0.64 | 0.85 | 2.64 | −0.64 |
| controlled | naive 100% (metrics/export) | 0.38 / 0.44 | 1.61 / 1.60 | 10.93 / 10.87 | +0.38 / +0.31 |
| all 94 | metrics counter-only | **0.01** | 0.03 | 0.12 | +0.01 |
| all 94 | export identity | 0.43 | 0.68 | 2.64 | −0.43 |

Reading:
- The counter-only metrics estimator needs no exec numerator and no
  denominator ground truth; it is exact because exec loss is
  (bpf_missed + queue_lost)/3 to within 0.07 pp (Exp. 7) and
  (ringbuf+bpf)/confirmed = 3.001–3.003 sustained.
- Identity estimators that divide by true_exec_est inherit background
  contamination: in controlled cells (n=3,000/rep) background ringbuf
  messages inflate (ringbuf+bpf)/confirmed to 3.011–3.031, biasing
  identity/export estimates down by 0.64 pp MAE (max 2.64). The
  counter-only form is immune because background messages are delivered,
  not lost, so they barely move the loss fraction. At sustained n
  (180k–540k) the same background is negligible (bias −0.02/−0.03 pp).
- Exp. 5 cross-check (15 sequence cells, confirmed = background +
  sequence steps = 31,500): counter-only MAE 0.01 pp (max 0.04),
  export identity MAE 0.10 pp (max 0.32). Identity holds outside the
  cells it was derived on, including a mixed background+sequence load.
- Caveat: this is a *closed-window* estimator. Applied mid-load at
  H=30 s, counter-only overestimates eventual metrics coverage by
  MAE 17.6 pp (bias +17.6, max +33.5), because queue_lost is counted
  only when backlog is actually dropped. Delivered-identity at H
  underestimates by 4.4 pp (backlog not yet delivered). The two bracket
  eventual coverage and converge at quiescence; neither alone is an
  early estimator. Rolling-window use in production would need the
  window to close (or lag the scrape) — edge effects untested.

## Experiment 6B — early forecast of eventual coverage (held out)

Sustained cells only (n=21; burst/controlled durations are too short for
a 30 s horizon). Features from scrapes at/before H only: identity-at-H,
steady-state slope ratio (trailing-20 s delivered slope / offered slope,
offered slope = (ringbuf+bpf slope)/3), queue-lost fraction,
log10(offered slope). Primary model: affine `eventual = a + b·identity_H`
fit on training folds only. Secondary: ridge (λ=1, standardised,
clipped [0,100]) on [identity, ss-slope, queue-frac, log-rate] (metrics)
or [identity, ss-slope, log-rate] (export). LORO = leave-one-rate-out,
LOCO = leave-one-cap-out; each cell predicted once per scheme by a model
that never saw its rate (resp. cap). Errors in pp vs quiescence coverage.

H = 30 s (primary; ~1/6 into a 180 s cell):

| target | model | LORO MAE/RMSE/max | LOCO MAE/RMSE/max |
|---|---|---|---|
| metrics | naive 100% | 32.69 / 43.07 / 76.98 | same |
| metrics | identity-at-H (uncalibrated) | 4.42 / 6.02 / 14.62 | same |
| metrics | steady-state slope | 4.76 / 6.47 / 16.46 | same |
| metrics | deadline coverage (GT, ref.) | 4.42 / 5.80 / 11.97 | same |
| metrics | **affine (held out)** | **2.81 / 4.32 / 10.86** | **3.30 / 4.67 / 9.09** |
| metrics | ridge (held out) | 2.62 / 3.09 / 6.55 | 2.40 / 3.15 / 6.98 |
| export | naive 100% | 65.63 / 72.90 / 93.08 | same |
| export | identity-at-H | 2.72 / 3.36 / 7.71 | same |
| export | steady-state slope | 2.93 / 3.66 / 9.12 | same |
| export | **affine (held out)** | **1.75 / 2.29 / 5.39** | **1.19 / 1.73 / 4.70** |
| export | ridge (held out) | 1.48 / 1.90 / 4.52 | 1.88 / 2.50 / 6.14 |

H = 60 s (sensitivity): metrics affine 2.65 LORO / 2.78 LOCO, ridge
1.63 / 3.54; export affine 1.82 / 1.26, ridge 1.78 / 1.78. Waiting
longer does not uniformly help — identity-at-H bias is drain-recovery,
which does not shrink much between 30 s and 120 s (identity MAE
4.42 → 4.59 → 4.65 at H=30/60/120 in the prototype sweep; only 30/60
are in the saved JSON).

Failures, explicit:
- Worst regime is **100m/1000** in every scheme: affine under-predicts
  metrics coverage by 8.8–10.9 pp (actual ~75.7%, predicted ~64.8–66.6%)
  and export by ~4.7–5.4 pp. This is the late-queue-onset cell
  (queue-lost onset 57–61 s, after H) with the largest drain recovery
  (+11.9 pp deadline→quiescence); at H=30 its identity looks like a
  worse cell than it becomes. Ridge partially fixes it (queue-frac ≈ 0
  at H is informative) but does not close it.
- LOCO affine metrics is the weakest headline number (MAE 3.30, 100m
  fold MAE 6.76 vs 250m fold 0.94, uncapped 0.00): training on
  250m+uncapped gives a=13.5, b=0.87, which compresses the 100m range —
  under-predicting 100m/1000 and over-predicting 100m/3000 (32.7 vs
  23.8). Cap extrapolation is the hard direction; rate extrapolation
  is easier. Uncapped-fold error is 0.00 only because identity-at-H is
  already ~100 and predictions clip — not evidence of generalisation.
- Ridge LOCO export fails on the uncapped fold (MAE 4.88): log-rate
  extrapolates outside the capped training range. Ridge is not
  uniformly better; the 1-feature affine is the safer default, ridge
  the better metrics forecaster in these folds.
- The forecast target implicitly assumes the cell design: load
  continues at the H-regime to ~180 s, then drains. A load that stops
  at 40 s or runs for an hour has a different eventual coverage;
  remaining-duration dependence is untested. n=21 with uncapped
  1 rep/rate at below-target achieved rates — fold MAEs have wide
  uncertainty; per-fold values are in the JSON.

## Alerts

Per-cell first-fire time (generator-time s), evaluated against eventual
(quiescence) loss. Sustained positives: metrics loss >5% in 15/21 cells
(all 15 also >20%; the other 6 are 250m/1000 and uncapped at 0%),
export loss >5%/>20% in 18/21 (all capped cells; 250m/1000 export loss
is ~37.5% despite 0% metrics loss). Burst: metrics loss >5% in 0/13,
export loss >5% in 10/13 (all capped). Controlled: metrics loss >5% in
1/60 (100m/3000 rep, 10.9%), >20% in 0/60; queue_lost and notify are 0
in all 60 controlled cells.

| rule | target | sustained P/R (TP/FP/FN/TN) | fire median (range) | lead to gen-end median (range) | burst FP |
|---|---|---|---|---|---|
| queue_lost > 0 | metrics >5% (= >20%) | **1.00/1.00** (15/0/0/6) | 19.9 s (10.9–61.5) | 164 s (119–205) | 0/13 |
| backlog slope >5%, trailing 30 s | metrics >5% | 1.00/1.00 (15/0/0/6) | 30.9 s (30.1–31.2) | 150 s (149–192) | 0/13 |
| queue OR backlog-30 | metrics >5% | 1.00/1.00 (15/0/0/6) | 19.9 s (10.9–30.9) | 164 s (149–205) | 0/13 |
| notify > 0 | export >5% (= >20%) | **1.00/1.00** (18/0/0/3) | 11.4 s (3.9–14.9) | 172 s (165–217) | 0 FP, recall 10/10 |
| notify > 0 | metrics >5% | 0.83/1.00 (15/3/0/3) | — | — | **10 FP/13** |
| notify rate >5%, trailing 10 s | export >5% | 1.00/1.00 (18/0/0/3) | 12.9 s | 169 s | 0 FP, recall 10/10 |
| queue_lost > 0 | export >5% | 1.00/0.83 (15/0/3/3) | — | — | recall 0/10 |

Reading:
- Two alerts, two channels: **queue-lost onset (or 30 s backlog slope)
  for metrics loss, notify onset for export loss.** Either rule used
  for the other channel misleads in a specific, measured way: notify
  fires in every capped cell including zero-metrics-loss 250m/1000 and
  all capped bursts; queue-lost never fires in burst/controlled even
  though export loss there is ~44% (burst) — and it misses the one
  controlled metrics-loss cell (10.9%, bpf-stage only, queue_lost=0).
  Short/burst metrics loss is bpf-stage and queue-silent; no rule here
  catches it. That is a recall failure outside the sustained regime,
  stated plainly.
- Backlog-slope window matters: trailing-10 s/>5% false-fires on
  250m/1000 transients (3 FP sustained, 5 FP burst) and trailing-20 s
  still false-fires (2 FP); trailing-30 s does not, because burst
  backlog is already draining and 250m/1000 slope averages ~0. The
  30 s window was chosen after inspecting these variants on the same
  cells — descriptive, not held-out. Queue>0 and notify>0 are
  zero-threshold rules with nothing to tune.
- Combined queue-OR-backlog fires by 30.9 s in every positive sustained
  cell (backlog catches 100m/1000 and 250m/2000, whose queue onset is
  42–61 s; queue catches the fast cells at 11–24 s).
- Lead time is lead to *cell* end under a fixed 180 s design; in
  production the load end is unknown, so fire-time-from-onset
  (11–31 s) is the transferable number. In burst, the export alert
  fires during drain (median lead −0.7 s, range −4.6 to +2.9): it
  confirms loss already incurred, it does not precede it.

## Experiment 7 — accounting by event type

Pooled over reps. Clone-class residual = queue_received − exec − exit
(no direct clone/fork counter exists; if the third message is exactly
one clone-class message per lifecycle, residual/confirmed reads as
clone coverage — labelled residual, not a measured clone count, and
background messages also land in it: no-loss cells read 100.1–100.4%
sustained/burst, 101–103% controlled).

| cell | exec % | exit % | clone-resid % | (rb+bpf)/conf | exec loss − (bpf+queue)/3, pp | bpf / queue share of exec loss | export % | shortfall / 2×exec loss |
|---|---|---|---|---|---|---|---|---|
| sust 250m/1000 | 100.00 | 100.00 | 100.14 | 3.001 | 0.000 | — / — | 62.47 | ∞ (exec loss 0) |
| sust 250m/2000 | 78.59 | 78.21 | 79.04 | 3.001 | −0.010 | 2.8% / 97.3% | 22.48 | 3.62× |
| sust 250m/3000 | 60.92 | 60.08 | 61.83 | 3.001 | −0.004 | 5.5% / 94.5% | 17.75 | 2.10× |
| sust 100m/1000 | 75.54 | 75.01 | 76.14 | 3.003 | −0.068 | 0.2% / 100.1% | 21.23 | 3.22× |
| sust 100m/2000 | 32.70 | 31.81 | 33.64 | 3.001 | −0.018 | 4.8% / 95.2% | 9.65 | 1.34× |
| sust 100m/3000 | 23.39 | 22.44 | 24.44 | 3.003 | −0.059 | 10.5% / 89.6% | 7.02 | 1.21× |
| sust uncapped | 100.00 | 100.00 | 100.09–100.14 | 3.001 | 0.000 | — | 100.00 | — |
| burst 250m | 98.77 | 98.71 | 99.17 | 3.003 | +0.017 | 98.6% / 0% | 56.27 | 35.4× |
| burst 100m | 97.15 | 97.06 | 98.32 | 3.010 | +0.042 | 98.5% / 0% | 54.92 | 15.8× |
| burst uncapped | 100.00 | 100.00 | 100.39 | 3.004 | 0.000 | — | 100.01 | — |
| controlled (pooled/cell) | 96.7–100 | 96.7–100 | 98.8–103.1 | 3.011–3.031 | 0.000–0.031 | ~98–100% / 0% where loss | 96.7–100.1 | 0.93–0.98× where loss |

Verdicts:
- **Ordering clone-residual > exec > exit** in every capped sustained
  cell (gaps 0.4–1.0 pp exec−exit, 0.5–1.0 pp clone−exec, widening
  with overload). Consistent with lifecycle order (clone first, exit
  last) under queue drops, but background inflates the residual by
  ~0.1 pp sustained, so the clone−exec gap is an upper bound. Exit
  coverage is the binding metrics number, ~0.5–1 pp below exec —
  exec-only coverage overstates pair completeness.
- **Message-loss allocation is uniform to within 0.07 pp:**
  (bpf_missed + queue_lost)/3 reproduces exec loss in sustained,
  burst (+0.02/+0.04 pp), and controlled (≤0.03 pp) alike, even though
  the losing stage flips (bpf ~99% of loss in burst/controlled,
  queue 90–100% sustained; bpf share sustained only 0.2–10.5%).
  Counters cannot allocate loss to exec vs exit vs clone individually;
  the /3 allocation is validated only in aggregate against exec.
- **Export shortfall decomposition closes:**
  `2·confirmed − exported = (exec_loss + exit_loss) + notify + residual`,
  residual −139 to −7,899 sustained (exported+notify exceeds delivered
  exec+exit by that much = background exported/notify events,
  0.03–0.49% of confirmed), −52/−133 burst, −16 to −27 per pooled
  controlled cell. Equivalently notify is exactly
  delivered-but-not-exported exec+exit, up to background. The naive
  "export shortfall ≈ 2× exec loss" fails wherever notify is large:
  shortfall is 3.6× that at 250m/2000, infinite at 250m/1000 (zero
  exec loss, 405k notify), 16–35× in burst; it only approaches 1×
  when queue loss dominates everything (100m/3000: 1.21×) or notify
  is zero (controlled: 0.93–0.98×).
- Stage residuals explicit: ringbuf − (queue_received + queue_lost)
  = 0 exactly all cells; msg_op − queue_received = 0 exactly;
  queue_received − (exported + notify) = clone-residual (0.24–1.00 per
  confirmed sustained, falling with queue loss — unit difference, not
  a loss term). export_failed = ratelimit_dropped = ringbuf_lost = 0
  throughout; cache fetch failures remain ≪ loss counts (Block A).

## Throttled-time aggregation, defined precisely

What was measured: `cpu.stat` of the **single `tetragon` container's**
cgroup (resolved via container ID → `cri-containerd-<id>.scope/cpu.stat`;
the export-stdout sidecar is a different container and is not included),
read before generator launch and after quiescence. So each rep's delta
window is launch → quiescence (generator + drain + 8 s stability
window), **not** generator elapsed alone. `throttled_usec` delta is the
kernel's cumulative throttled time for that cgroup over the window;
`nr_periods`/`nr_throttled` count CFS bandwidth periods (period value
itself was not recorded; k8s default 100 ms assumed where used).

Why controlled 100m reads 109–123 s "per cell": that figure in the
2026-12-16 report is **pooled (summed) over the cell's 5 reps**
(109.4–122.6 s). Per rep it is 17.5–26.6 s. Three separate effects
stack, and none is a sum across containers:

1. **Sum over reps** (×5) in the pooled table.
2. **Window ≫ generator time:** per-rep wall window is 18.1–25.1 s
   (drain + 8 s stability) vs generator elapsed 1.0–6.0 s. The agent
   is throttled through the drain, not just during generation.
3. **Throttled time sums across CPUs/threads:** per rep,
   throttled/wall = 0.87–1.25 controlled 100m and **1.97–2.19**
   sustained capped (e.g. 517–535 s throttled over a 237–245 s window
   at 100m/1000; 383–393 s over ~193–196 s at 250m/1000). Mean
   throttled time per throttled period is ~150–220 ms, above a 100 ms
   period — impossible for a single runqueue, expected when several
   Tetragon threads on different vCPUs accrue throttled time in
   parallel within the same cgroup. `throttled_usec` is therefore not
   a wall-clock duration and must not be compared to elapsed time
   directly; report it per rep, with nr_periods/nr_throttled and
   usage alongside.

Sanity: usage ≈ cap × wall (100m sustained: 22.5–26.8 CPU-s over
234–277 s windows; 250m: 46–60 CPU-s over 193–249 s; uncapped
113–325 CPU-s, throttled 0). nr_throttled/nr_periods ≈ 0.98–0.99
sustained capped (throttled in essentially every period) vs
~0.70–0.80 controlled 100m. Full per-rep values in the JSON
(`throttling`).

## Limits and untested

- **Structural constant risk:** the estimator assumes 3 messages /
  2 exported events per lifecycle. Workload mix changes (long-lived
  processes whose exit falls outside the window, fork-without-exec,
  TracingPolicy/kprobe events, other Tetragon event types) change the
  ratio and break the identity in proportion. Untested — all cells are
  short-lived busybox `true` execs. A production deployment should
  calibrate the ratio in a known-good window and alarm on ratio drift.
- **Restart breaks it:** cumulative counters reset with the pod
  (Exp. 4); segment-wise application across a restart is untested.
  Counter-reset detection is a prerequisite, not evaluated here.
- **Closed-window only:** mid-load counter-only overestimates by
  17.6 pp MAE at H=30 (above). Rolling-window edge effects, scrape
  interval sensitivity, and lagged-window variants are untested.
- **Forecast scope:** n=21 sustained cells, one node/sensor version,
  uncapped achieved rates below target, fixed ~180 s design. Different
  remaining load duration, rate ramps, or caps between 100m–250m are
  extrapolations; LOCO already shows cap extrapolation is the weak
  direction (metrics affine 100m-fold MAE 6.76 pp).
- **Alerts are descriptive:** thresholds evaluated on the same cells
  that suggested them (30 s backlog window explicitly so). No held-out
  alert evaluation exists yet; precision/recall on new rates/caps/
  durations is untested. Burst/controlled recall failures for
  queue-based rules are measured above, not hypothetical.
- Export identity bias at small n (controlled −0.64 pp) is background
  contamination; a background-rate correction is possible but was not
  fitted (would need a background model, untested).

## Reproducibility

`python3 files/code/coverage_estimator.py` regenerates
`data/estimator-2026-12-17.json` and prints the
headline tables. No manuscript files were modified.
