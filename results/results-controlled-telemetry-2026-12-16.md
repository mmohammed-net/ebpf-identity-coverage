# Controlled telemetry experiment — 2026-12-16

Standalone results for review. Manuscript NOT edited. Addresses external review points 1–5.
Raw data: `data/controlled-telemetry.jsonl` (78 records),
`controlled-telemetry2.jsonl` (18 records), `controlled-artifacts/policy-artifacts-live.txt`.
VM: single-node-kind-vm, kind single node, Cilium 1.20.3, Tetragon 1.8.0. Cap restored uncapped
(cpu=0) after; disk 7.3 GB free at end; generator pod deleted.

Design: compiled C generator (8 pthread workers, nanosleep pacing, fork/exec/waitpid
confirmation), unique binary path per cell-rep (`/tmp/ctl/<tag>/true`), unique argv ID per
event (`<tag>-<worker>-<i>`). Rates 500/1000/2000/3000 exec/s target (3000 target achieved
~2400–2900, system fork/exec ceiling ~2700), caps uncapped/250m/100m, 5 reps/cell,
n=3000/cell-rep, cell order randomized within cap (seed 20261216). Metrics polled every
0.5 s during load and after, until quiescence (exec + exported counters stable 8 s,
max 60 s). All counters scraped together before/after each rep; cgroup cpu.stat
throttling deltas per rep.

## 1. Denominators and matching

Attempted = generator fork count; confirmed = waitpid exit-status-0 count
(generator-side, independent of Tetragon); matched = Tetragon
`tetragon_events_total{binary=<unique path>,PROCESS_EXEC}` at quiescence.

- Attempted = confirmed in every rate cell: 180,000/180,000. No denominator shrinkage.
- ID-matching cells (2000/s, n=3000, one per cap, streamed export log):
  attempted 3000, confirmed 3000, metrics-matched 3000, export-log exec lines 3000,
  unique argv IDs 3000, exit lines/unique IDs 3000 — at all three caps.
  Individual events are uniquely matchable; no duplicates observed.
- Denominator validation caught a real bug in the first sequence attempt (below):
  confirmed=0 while exec events fired. Attempted-only denominators would have hidden it.

## 2. Stage accounting

Stage flow (units differ by stage — this is the key correction):

```
confirmed exec lifecycle (~3 ringbuf messages each: clone/exec/exit class)
  -> BPF stage:        bpf_missed_events_total        [ringbuf messages]
  -> ringbuf received: observer_ringbuf_events_received_total [messages]
  -> queue:            observer_ringbuf_queue_events_received_total
                       observer_ringbuf_queue_events_lost_total
  -> notify:           notify_overflowed_events_total
  -> export:           events_exported_total [exec+exit events only]
                       events_export_failed_total, export_ratelimit_events_dropped_total
```

Pooled per cap over all rate cells (60,000 confirmed exec per cap):

| counter | uncapped | 250m | 100m |
|---|---|---|---|
| matched exec (quiescence) | 60,000 | 59,807 | 59,508 |
| exec loss vs confirmed | 0 | 193 | 492 |
| bpf_missed | 0 | 565 | 1,472 |
| ringbuf received | 180,957 | 180,760 | 179,755 |
| ringbuf lost | 0 | 0 | 0 |
| queue received | 180,957 | 180,760 | 179,755 |
| queue lost | 0 | 0 | 0 |
| notify overflow | 0 | 0 | 0 |
| exported | 120,080 | 119,699 | 119,095 |
| export failed / ratelimit dropped | 0 / 0 | 0 / 0 | 0 / 0 |

Residuals, explicit:
- ringbuf_received − (queue_received + queue_lost) = **0** at every cap. Queue stage closes.
- queue_received − (exported + notify + export_failed + ratelimit) = ~60,900 at every cap.
  This is a unit difference, not loss: ringbuf carries ~3 messages per exec lifecycle,
  export carries exec+exit (2). Residual ≈ 1.015 × confirmed exec, consistent across caps.
- bpf_missed / 3 ≈ exec loss: 250m 565/3=188 vs 193; 100m 1472/3=491 vs 492.
  BPF-stage loss accounts for essentially all exec loss at controlled rates;
  queue/notify/export stages lost nothing in these cells (unlike the earlier burst run).
- exported − (matched exec+exit) = 80–85 per cap = background cluster events.

No double counting if units are respected: do not sum bpf_missed (messages) with
queue_lost/notify (events) or compare either directly to exec counts without the ~3× factor.

## 3. Deadline coverage vs eventual delivery

Coverage pooled 5 reps/cell (15,000 confirmed/cell). Deadline = generator finish;
quiescence = counters stable 8 s.

| cap | rate target | achieved | deadline % | +5 s % | quiescence % |
|---|---|---|---|---|---|
| uncapped | 500–3000 | 501–2515 | 100.00 | 100.00 | 100.00 |
| 250m | 500 | 501 | 100.00 | 100.00 | 100.00 |
| 250m | 1000 | 1001 | 99.95 | 100.00 | 100.00 |
| 250m | 2000 | 1977 | 97.79 | 100.00 | 100.00 |
| 250m | 3000 | 2803 | 82.37 | 98.71 | 98.71 |
| 100m | 500 | 499 | 98.42 | 100.00 | 100.00 |
| 100m | 1000 | 1001 | 87.65 | 100.00 | 100.00 |
| 100m | 2000 | 1967 | 63.30 | 100.00 | 100.00 |
| 100m | 3000 | 2902 | 55.85 | 96.72 | 96.72 |

Deadline coverage massively understates eventual delivery under caps: at 100m/2000,
63.30% at deadline → 100.00% at quiescence. The earlier single-drain-window numbers
conflated delivery lag with loss. Eventual loss at controlled rates is small
(≤3.28% worst cell) and BPF-stage only. Per-rep 0.5 s delivery series in raw JSONL.
Cells with deadline→quiescence gain >0: uncapped 0/20, 250m 5/20, 100m 15/20;
max single-rep gain 2,042 events (100m/3000).

Throttling evidence (cpu.stat deltas, pooled per cell): uncapped throttled 0 s;
250m cells 23–39 s throttled, ~200 periods; 100m cells 109–123 s throttled, ~620–660
periods. Caps were binding throughout.

## 4. Restart mid-load

Rate 2000/s, n=40,000 (~20 s), Tetragon pod deleted at ~8.5 s, one run per cap.
Confirmed 40,000/40,000 in all three. Metrics scrape errors during restart:
uncapped 4, 250m 8, 100m 15 (1 s polling). Matched exec before deletion
(last segment maximum): uncapped 16,244; 250m 13,294; 100m 6,173.
New-pod matched exec for the unique binary remained **0** through generator end
+30 s in all three, although the pod returned Ready and a post-restart check
(~1 min later) counted correctly (496/496). Interpretation: sensor blind window
extends well beyond pod Ready / metrics availability; events generated during
restart + sensor-load window are unaccounted in metrics (old-pod counters die with
the pod). Bounded statement: at 2000/s, ≥ ~24,000 confirmed exec (uncapped) fall in
the unaccounted window. Exact blind-window duration not isolated (single run/cap).

## 5. Sequence zeros and policy artifacts

First sequence attempt reproduced a denominator trap: step binaries named
`step0/1/2` are copies of the busybox binary, which dispatches on argv0 —
"applet not found", exit nonzero, confirmed 0/1500, yet exec events fired and
step metrics counted ~500/step. Any sequence scoring that does not confirm
successful execution can report recall over failed executions.

Rerun with basename `true` (unique directory per step), 500 seq × 3 steps,
background 2000/s, 5 reps/cap, streamed export log + metrics:
- Confirmed 1500/1500 every rep.
- Metrics step counts: uncapped 500/500/500 (one rep 123/124/124 — metrics series
  undercount vs log, cause not isolated); 250m 483–500/step; 100m 489–500/step.
  No metric-channel zeros.
- Export-log channel: uncapped complete 500/500 all reps; 250m complete 354–436/500;
  100m complete 80/500 once and **0/500 in 4 of 5 reps** while metrics show
  ~490–500/step. Sequence zeros reproduce in the log-stream channel, not in
  Tetragon metrics: they are an export-log retrieval artifact (kubectl logs -f /
  container-log rotation under load), not event loss. Channel choice determines
  the sequence conclusion; metrics and log disagree in both directions in
  individual reps, so neither alone is ground truth without ID-level reconciliation.

Policy/admission artifacts: live collection in
`controlled-artifacts/policy-artifacts-live.txt`. Only the default-namespace
CiliumNetworkPolicy `web-allow-client-identity` remains live; exp/atk policies and
the Kyverno ValidatingPolicy from the recorded run were cleaned up after that run
and are not retrievable live. Embedded definitions in the prior harness
(`policy_driver.py`) are included in the artifact file. Exact P3 artifact as-applied
is therefore not publishable from live state; it must be reconstructed from harness
source or re-applied and exported.

## Deviations and limits

- 3000/s target achieved 2400–2900 (fork/exec ceiling); grades above ~2700 not controlled.
- Restart: one run per cap; blind-window end not isolated.
- ID-matching: one cell per cap (2000/s); log-stream matching at higher rates untested.
- Sequence background load fixed 2000/s; prior burst-load sequence condition not replicated.
- Single node, one CNI/sensor version, as before.
- Two aborted starts (generator rate ceiling; unique-binary series collision with
  aborted run) were discarded and rerun clean; no aborted data in the JSONL above.
