# eBPF TNSM v6 prospective validation protocol — frozen 2026-12-27

Status: **frozen, not yet run**. The home VM was unreachable on 2026-12-27
(proxy CONNECT failed), so no newly collected data are reported in v6.
Do not tune coefficients, thresholds, horizons, or exclusions after seeing
these cells; amendments must be dated addenda.

## A. Frozen forecast test on newly collected data
- Deployable equations fixed from v5 all-21 fit:
  metrics `clip[0,100](7.21 + 0.956*identity_met_H)`;
  export `clip[0,100](3.68 + 0.969*identity_exp_H)`, H=30 s.
- New sustained cells: caps 100m/250m/uncapped × target rates
  1000/2000/3000 exec/s × 3 reps = 27 cell-reps, randomized cap/rate order
  (seed recorded before run), fixed-n = target×180 s, confirmed denominator,
  quiescence counters stable 8 s (max 120 s).
- Primary endpoints: MAE/bias/worst for affine vs uncalibrated identity-at-H,
  separately capped-only and all cells; cluster bootstrap by cap×rate
  condition (20,000 resamples, seed 20261227). Success is descriptive:
  report whether identity-minus-affine MAE interval excludes zero; no
  post-hoc coefficient refit in the primary analysis.

## B. Matched-rate duration experiment
- Same achieved-rate target 2000 exec/s, caps 100m/250m, durations
  10/30/60/180 s, 5 reps/cell = 40 cell-reps, randomized order.
  n scales with duration; report achieved rate and exclude/relabel only by
  pre-stated achieved-rate tolerance (±10%) before outcome inspection.
- Endpoints: deadline and quiescence coverage by channel, queue/notify/BPF
  onset, backlog slope, drain time. This isolates duration at matched rate,
  unlike burst-vs-sustained contrasts that also change pacing/n.

## C. Independent environment / workload mix
- Preferred: second node or separate VM/cluster with same versions; if
  unavailable, same VM but workload mix is a weaker independence level and
  must be labelled as such.
- Mix: short-lived exec lifecycle (50%), long-lived process with periodic
  file/network events (25%), fork-without-exec (15%), TracingPolicy-style
  extra event type (10%), at 1000/2000 exec-equivalent/s, caps 100m/250m,
  3 reps/cell. Calibrate message/event constants in a no-loss window first,
  freeze them, then score estimator/forecast without recalibration.
- Endpoints: constant drift, nowcast residual, forecast MAE, stage shares,
  sequence completeness. A constant-drift alarm is a valid negative result.

## Reporting rule
Publish all cells including failures/censored drains; retain raw JSONL,
per-second scrapes, generator confirmed counts, achieved rates, counter
deltas, seeds, order, VM/cluster versions, and analysis code. Manuscript
claims stay scoped to v5 data until A–C are run.

## Dated amendment 2026-12-29 22:04 PST — host-limited gate 500 (user-directed)
User asked to reduce preflight gate to 500 exec/s. Host max achieved
~435-660 exec/s (2 vCPU, load ~1-2, Tetragon 2/2) cannot sustain original
1000-3000/s targets, so gate reduction alone would record cells at
~17-50% of target as if clean. Amendment, before any clean cell:
preflight gate 1200 -> 500 exec/s; target rates scaled 1/6 preserving
ratios/durations/caps/order seeds (A 167/333/500, B 333, Ccal 83,
C 167/333); validity clean only if generator completes with achieved
rate 90-110% of scaled target and confirmed >=99% n, else
invalid-segregated; early abort if progress <80% scaled target.
Outputs separate *-HL files (runner_v6_r3_hl.py / chain_v6_r3_hl.sh).
This is host-limited scaled-rate evidence, NOT the original
1000-3000/s prospective validation; manuscript claims must label it so
and original A/B/C endpoints remain unrun.

## Dated amendment 2026-12-29 22:16 PST — fast generator for HL cells
Before any clean HL cell, options benchmarked in ctlgen pod (2 vCPU,
load ~1-5, Tetragon uncapped/2/2, n=2000 unless noted): current
fork+busybox-true workers8 388/s, w16 423/s, w32 339/s; VM-host
namespace fork+true w8 248/s, w16 238/s, w32 205/s (worse; rejected).
Tiny nostdlib static exit_group target: fork w8 488/s, posix_spawn
w8 542/s/w16 878/s, busybox spawn w8 562/s, vfork+tiny w8 1577/s.
Paced vfork+tiny: 1000/s achieved 977/s with exact Tetragon
PROCESS_EXEC/EXIT delta 2000/2000; burst w32 1892/s; paced 2000
w32 1709/s and 3000 w32 1889/s, so original 2000-3000 targets still
not cleanly sustainable. Batching execs rejected (would change
denominator/event semantics); k8s already minimal (kyverno/operators/
CoreDNS scaled away; only ctlgen/cilium/etcd/apiserver/controller/
scheduler/tetragon running). Safest fastest HL implementation:
genfast vfork + unique tiny nostdlib target, genmixfast vfork for
exec class only (fork-noexec remains fork), workers8, gate500 and
1/6 scaled rates unchanged. Same unique-binary PROCESS_EXEC/EXIT
semantics, cheaper fork/target than Dec-17 busybox fork; label
generator/target change in every record. Still host-limited scaled
evidence, not original validation.
