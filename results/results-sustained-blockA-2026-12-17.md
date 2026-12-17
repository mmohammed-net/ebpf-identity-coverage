# Sustained + burst-to-quiescence experiments — 2026-12-17 (Block A, experiments 1–2)

Standalone results for review. Manuscript NOT edited.
Raw data: `data/sustained-2026-12-17.jsonl` (34 records, 7.8 MB,
full 1 s series + 250 ms generator progress per cell),
`data/sustained-backlog.csv` (5,437 per-second rows),
`sustained-cell-stats.json`, harness `sustained.py` + generator `gen.c` (same folder),
run log `sustained.log`. Checkpoint copies were pulled to the workspace after each block.
VM: single-node-kind-vm, kind single node, Cilium 1.20.3, Tetragon 1.8.0. Cap restored
uncapped (cpu=0) after; disk 7.2 GB free at end (>5 GB floor, never below ~7.2 GB);
generator pod `ctlgen` deleted; exp/atk pods intact.

## Design and deviations (read first)

- Generator: compiled C (static, recreated — prior `ctlgen` pod had been deleted),
  pthread workers, nanosleep pacing, fork/exec/waitpid confirmation, unique binary
  path per cell-rep (`/tmp/ctl/sus17_<stage>_<cap>_<rate>_<rep>/true`, busybox `true`
  copy), unique argv ID per event. Progress (attempted/confirmed cumulative) streamed
  every 250 ms, so per-second confirmed counts are measured, not assumed from rate.
- Experiment 1 (sustained): target rates 1000/2000/3000 exec/s × caps
  uncapped/250m/100m. Capped cells 3 reps each (18 cells); uncapped 1 rep/rate
  (3 cells, disclosed). Cell order randomized within cap (seed 20261217);
  cap blocks ordered 250m → 100m → uncapped. n = rate × 180 s per cell
  (180k/360k/540k), 8 workers.
  **Deviation:** n is fixed at 180 s × target rate, so cells that could not hold the
  target ran longer than 180 s: 3000-target cells achieved 2427–2627/s capped
  (elapsed 206–223 s) and only 1577/s uncapped (342 s); uncapped 2000 achieved
  1693/s (213 s). Uncapped Tetragon competes with the generator for the 4 vCPUs,
  so uncapped achieved rates are *below* capped ones at the same target — uncapped
  cells are a no-loss reference at their achieved rate, not at target rate.
  1000/2000 capped and 1000 uncapped held target (achieved 998–999.9/s, 180.0–180.2 s).
- Experiment 2 (burst): 16 workers, 16,000 attempted total per rep (1000/worker,
  matching the recorded-run burst definition), no pacing, achieved ~2280–2550/s
  capped, 1635/s uncapped. 5 reps at 250m and 100m, 3 reps uncapped.
- Metrics scraped every 1 s (all 17 counters + matched exec/exit for the unique
  binary; 5,437 scrapes, 0 scrape errors) plus Tetragon cgroup `cpu.stat` read
  directly from the host cgroup path each scrape (no exec pollution).
- Deadline = generator finish (final progress line). Quiescence = exec + exported +
  bpf_missed + queue_lost + notify counters stable 8 s, max 120 s post-deadline.
  **All 34 cells quiesced** (drain 9–65 s); none hit the 120 s cap.
- Attempted = confirmed in every cell: 7,768,000/7,768,000. No denominator shrinkage.
- "Backlog" below = confirmed cumulative − delivered (metrics-matched exec)
  cumulative. This gap includes both in-flight lag and permanently lost events;
  the two cannot be separated per-second from counters alone. Its slope in steady
  state = input rate − delivered rate. Peak gap occurs at/near generator end.
- CIs are t-based 95% over reps (n=3 sustained capped, n=5 burst capped); with
  n=3 they are wide — ranges are given alongside.

## Experiment 1 — sustained load

Deadline vs quiescence coverage (metrics-matched exec / confirmed), mean [95% CI], range:

| cap | rate target (achieved) | n/rep | deadline % | quiescence % | drain s |
|---|---|---|---|---|---|
| uncapped | 1000 (999) | 180k, 1 rep | 100.00 | 100.00 | 9.9 |
| uncapped | 2000 (1693) | 360k, 1 rep | 100.00 | 100.00 | 9.4 |
| uncapped | 3000 (1577) | 540k, 1 rep | 100.00 | 100.00 | 10.5 |
| 250m | 1000 (1000) | 180k ×3 | 100.00 | 100.00 [100,100] | 14.0 |
| 250m | 2000 (1999) | 360k ×3 | 73.15 [71.4,74.9] | 78.59 [76.8,80.4] 77.8–79.3 | 27.2 |
| 250m | 3000 (2427–2529) | 540k ×3 | 57.22 [53.3,61.2] | 60.92 [57.0,64.8] 59.1–62.0 | 26.8 |
| 100m | 1000 (999) | 180k ×3 | 63.67 [59.8,67.5] | 75.54 [71.9,79.1] 74.0–76.9 | 61.5 |
| 100m | 2000 (1998) | 360k ×3 | 26.76 [23.5,30.0] | 32.70 [29.6,35.8] 31.3–33.6 | 59.1 |
| 100m | 3000 (2502–2627) | 540k ×3 | 19.42 [18.5,20.3] | 23.39 [22.4,24.4] 23.0–23.8 | 58.6 |

Headline contrast with the 2026-12-16 controlled cells (n=3000, ~1–3 s of load):
there, quiescence coverage was 100% except 250m/3000 (98.71%) and 100m/3000
(96.72%), and deadline→quiescence gain closed almost all the gap. Sustained for
3 minutes, the same caps/rates do not recover: the deadline→quiescence gain is
only +3.7 to +11.9 pp, and eventual loss reaches 21.4% (250m/2000), 39.1%
(250m/3000), 24.5% (100m/1000), 67.3% (100m/2000), 76.6% (100m/3000).
Short-cell "lag, not loss" does not extrapolate to sustained load.

### Backlog (confirmed − delivered) growth and service rates

Steady-state window 30–170 s of generator time, mean over reps:

| cap/rate | backlog slope /s | delivered exec slope /s | exported slope /s | backlog peak (mean) |
|---|---|---|---|---|
| 250m/1000 | −0.2 (≈0) | 1000 | 1199 | 696 |
| 250m/2000 | +557 | 1443 | 782 | 98,321 |
| 250m/3000 | +1061 | 1396 | 767 | 232,106 |
| 100m/1000 | +364 | 636 | 314 | 65,690 |
| 100m/2000 | +1476 | 523 | 265 | 263,703 |
| 100m/3000 | +2080 | 494 | 260 | 435,146 |
| uncapped (all) | ≈0 | = achieved rate | = 2× achieved | ≤281 |

- Metrics-channel service rate saturates ≈1400–1450 exec/s at 250m and
  ≈490–640 exec/s at 100m (falling as input rate rises — overload makes the
  agent slower, not just backlogged). Export-channel service rate saturates
  ≈1200 events/s at 250m/1000 input, ≈770–780 at higher input; ≈260–314 at 100m.
- The only capped cell with zero metrics loss is 250m/1000 (input below the
  ≈1400/s metrics service rate) — but see export channel below.

### Lag→loss transition: counter onset times

First scrape (generator-time s, per rep) at which each loss counter became nonzero:

| cap/rate | notify-overflow onset | bpf_missed onset | queue-lost onset |
|---|---|---|---|
| 250m/1000 | 11.9–14.9 | never | never |
| 250m/2000 | 3.9–5.9 | 7.9–18.9 | 41.9–43.9 |
| 250m/3000 | 3.9–5.9 | 2.9–5.9 | 17.9–23.9 |
| 100m/1000 | 10.2–11.9 | 43.6–163.3 (tiny totals) | 56.8–61.5 |
| 100m/2000 | 11.9–14.0 | 1.9–7.9 | 15.9–16.9 |
| 100m/3000 | 10.9–13.9 | 0.9–1.9 | 10.9–12.9 |
| uncapped | never | never | never |

Sequence as load sustains: notify-overflow first (export path saturates within
~4–15 s in every capped cell, including 250m/1000), then bpf_missed, then
queue-lost once the ring-buffer queue backlog builds (~11–62 s depending on
cap/rate; earlier at higher rate and lower cap). Queue-lost onset is the
lag→loss transition for the metrics channel: before it, short cells recovered
to ~100% at quiescence; after sustained queue loss, they do not.

### Stage accounting (pooled over reps; units differ by stage)

| cap/rate | confirmed | exec loss | bpf_missed (msg) | queue_lost (msg) | notify (events) | exported /(2·confirmed) |
|---|---|---|---|---|---|---|
| 250m/1000 | 540,000 | 0 | 0 | 0 | 405,495 | 62.5% |
| 250m/2000 | 1,080,000 | 231,189 | 19,140 | 674,767 | 1,210,564 | 22.5% |
| 250m/3000 | 1,620,000 | 633,034 | 105,191 | 1,794,118 | 1,392,525 | 17.8% |
| 100m/1000 | 540,000 | 132,091 | 750 | 396,629 | 584,680 | 21.2% |
| 100m/2000 | 1,080,000 | 726,882 | 105,148 | 2,076,073 | 492,248 | 9.7% |
| 100m/3000 | 1,620,000 | 1,241,084 | 390,736 | 3,335,403 | 523,060 | 7.0% |
| uncapped pooled | 1,080,000 | 0 | 0 | 0 | 0 | 100.0% |

Residuals, explicit:
- ringbuf_received − (queue_received + queue_lost) = **0 exactly** in every
  cell. Queue stage closes.
- queue_received − (exported + notify) per confirmed exec: 1.001 at
  250m/1000 and uncapped (the known ~3-messages-vs-2-events unit difference),
  falling to 0.79 (250m/2000), 0.61 (250m/3000), 0.76 (100m/1000), 0.33
  (100m/2000), 0.24 (100m/3000). The residual shrinks because queue loss
  removes clone-class messages before they can become the unexported third
  message — it is not a new loss term; do not sum across stages.
- Unlike the short controlled cells (where bpf_missed/3 ≈ exec loss and
  queue/notify lost nothing), sustained exec loss is dominated by the queue
  stage: bpf_missed/3 accounts for only 0.2–5.5% of exec loss in capped
  sustained cells (e.g. 100m/3000: 130,245 of 1,241,084). The losing stage
  moves downstream as duration grows.
- Export channel: even where metrics delivery is 100% (250m/1000), only 62.5%
  of exec+exit events are exported; notify-overflow absorbs the rest
  (405,495 events pooled). At 100m/3000 exported is 7.0% of exec+exit.
  "Delivered" is channel-dependent at every capped operating point tested.
- export_failed = 0, export_ratelimit_dropped = 0, ringbuf_lost = 0 in all
  34 cells. Event-cache fetch failures grow with overload (pooled 829 at
  250m/1000 to 24,489 at 100m/3000) but remain ≪ loss counts.
- Throttling (cpu.stat deltas/rep): 250m cells 383–497 s throttled,
  ~1840–2395 periods, usage 46–60 CPU-s; 100m cells 500–596 s throttled,
  ~2244–2674 periods, usage 23–27 CPU-s; uncapped 0 throttled. Caps binding
  throughout; throttled time exceeds wall time because it sums across threads.

## Experiment 2 — burst to quiescence (16 workers × 16,000 attempted)

Mean [95% CI] over reps; deadline = generator finish (~6.3–6.8 s capped,
9.8 s uncapped):

| cap | reps | deadline % | +5 s % | quiescence % | lag gain (pp) | drain s |
|---|---|---|---|---|---|---|
| 250m | 5 | 75.29 [68.9,81.7] | 98.77 | 98.77 [97.7,99.9] 97.4–99.6 | +23.5 | 16.9 |
| 100m | 5 | 29.63 [28.6,30.7] | 48.89 | 97.15 [95.2,99.1] 95.6–99.4 | +67.5 | 48.2 |
| uncapped | 3 | 100.00 | 100.00 | 100.00 | 0 | 13.8* |

\* uncapped drain includes the 8 s stability window; counters were already
complete at deadline.

Lag vs drop separation (pooled):
- 250m: confirmed 80,000; exec loss at quiescence 987 (1.23%);
  bpf_missed 2,920 messages, /3 = 973 ≈ loss (residual 14);
  queue_lost 0; notify-overflow 67,996 events; exported 56.3% of exec+exit.
- 100m: confirmed 80,000; exec loss 2,282 (2.85%);
  bpf_missed 6,744, /3 = 2,248 ≈ loss (residual 34);
  queue_lost 0; notify-overflow 67,621; exported 54.9% of exec+exit.
- ringbuf_received − (queue_received + queue_lost) = 0; queue_received −
  (exported + notify) ≈ 0.98–0.99 per confirmed (unit difference, as before).
- Backlog peak: 100m mean 11,260 of 16,000 at generator end; 250m mean 4,166.
  Notify-overflow onset ~4–5 s (250m) / ~10–11 s (100m) — i.e. during drain,
  after the burst itself; queue-lost never fired in any burst rep.

Burst verdict: at 16k events the capped pipeline is lag-dominated, not
loss-dominated — deadline coverage (29.6% at 100m) understates eventual
metrics delivery (97.2%) by ~68 pp, and the small residual loss is BPF-stage
(bpf_missed/3 accounts for it within ~1.5%). This reverses the recorded-run
burst reading (51–58% at 100m with an 8 s drain): most of that "loss" was
undrained backlog. But the export channel still loses ~44–45% of exec+exit
events to notify-overflow even in burst — metrics recovery does not imply
log/export recovery. Sustained load (Exp. 1) is where lag converts to
queue-stage loss; a 16k burst never reaches queue-lost onset.

## Limits and untested

- Uncapped sustained: 1 rep/rate, achieved rates below target (1577–1693/s at
  2000/3000 targets) due to generator/agent CPU contention on 4 vCPUs.
  Uncapped behavior at a true sustained 3000/s is untested on this VM.
- 3000-target capped cells achieved 2427–2627/s; grades above ~2600/s not
  controlled. Fixed-n design means those cells ran 206–223 s, not 180 s.
- Backlog = confirmed − delivered conflates in-flight lag with cumulative
  loss; per-second split is not identifiable from these counters.
- Export-channel delivery is measured via exported/notify counters, not by
  ID-matching export-log lines (log rotation under sustained load makes
  line-level matching infeasible here; prior ID-matching was short-cell only).
- Single node, one CNI/sensor version, busybox `true` execs, as before.
  Rates between 1000–2000 at 250m and below 1000 at 100m (the exact
  zero-loss boundary) not bisected.
- No aborted/discarded cells; all 34 planned cells are in the JSONL.
