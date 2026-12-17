# Recorded run results — 2026-12-15 (protocol v2 frozen + S3b addendum)

Testbed: home VM 4 vCPU/8 GB, kernel 6.11.0-29, kind single-node,
Kubernetes v1.37.0, Cilium 1.20.3, Tetragon 1.8.0, Kyverno v1.20.0
(ValidatingPolicy CEL; legacy ClusterPolicy rejected by Kyverno 1.20),
Hubble Relay on. Arm order randomized seed 20261215:
P2, P3, P1a, P0, P1b. Raw data:
`data/` (policy/coverage/coverage-cap/overhead
JSONL, churn JSON). Disk 8.6 GB free at end (never below 8.6 GB;
5 GB flag not triggered).

## Policy cells (admitted / 100 attempts; Wilson 95% CI for 0/100 =
[0, 3.7%], 100/100 = [96.3, 100%])

| Arm | S0 legit | S1 attacker | S2 spoof | S3 copied cross-ns | S3b copied same-ns* | S5 hostNetwork | S5c opt-out spoof |
|---|---|---|---|---|---|---|---|
| P0 none | 100 | 100 | 0 | 100 | 100 | 100 | 0 |
| P1a ipBlock | **0** | 0 | 0 | 0 | 0 | 100 | 0 |
| P1b iptables | 100 | 0 | 0 | 0 | 0 | 0 | 0 |
| P2 identity | 100 | 0 | 0 | **0** | **100** | **100** | 0 |
| P3 identity+admission | 100 | 0 | 0 | 0† | 0† | 100 | 0 |

\* S3b exploratory per 2026-12-15 addendum; paper inclusion TBD by
Muzzamil. † P3 copied-label measured as creation attempts: 100/100
denied by Kyverno in both namespaces (ok = created = 0).

Deviations logged: first P1b pass invalid (crictl absent on host,
iptables never applied; attacker 100/100) — discarded, P1b redone via
nsenter into web netns (table shows redo). Spoof attempts use nc bound
to client IP; HTTP-success metric: spoof = 0/100 under every arm
including P0. Diagnostic tcpdump in web netns captured one spoofed SYN
arriving, SYN-ACK returned to the real client, RST followed — return
path, not policy, kills the handshake; which sub-variant's SYN arrived
was not isolated. S5 hostNetwork pod admitted under P2/P3/P1a (host
identity not constrained by namespaced identity/CIDR policy), blocked
only by P1b iptables.

## Churn

10 delete/recreate cycles: client IP changed 10/10, natural reuse
0/10. Forced-reuse bypass cell not executed; churn-cost contrast is
qualitative: P1b allowlist stale after every cycle (update required),
P2 identity follows label with no policy change.

## Coverage (Tetragon, exec injection, 3 reps/cell — protocol asked
≥10; scaled, labeled partial)

Uncapped: coverage 100% at 1/4/16/64 workers (568–1,460 exec/s,
up to 32,000 attempted/rep, exec+exit both fully observed,
export-failed delta 0). Knee not reached uncapped.
CPU-capped agent, 16 workers × 1,000 (16,000 attempted/rep):
- 250m: coverage 97.2 / 98.7 / 97.2%
- 100m: coverage 54.5 / 51.1 / 58.7%
Export-failed counter delta = 0 in every loss cell: loss is silent
in Tetragon's own failure counter. C1 (implicit reported = 100%)
calibration error = loss rate: 1.3–2.9 pp at 250m, 41–49 pp at 100m.
C2 sampling and C3 counter-based reporting not implemented this run;
sequence recall not measured (exec/exit pair completeness not scored
per sequence). Tetragon CPU limit restored to uncapped after cells.

## Overhead (HTTP GET, 200/rep, 5 reps/arm — protocol asked ≥10 and
iperf3/wrk; scaled, labeled partial)

Median per-GET ms: P0 4.08, P2 4.19, P1b 3.96, P0 re-baseline 3.80.
All arms within rep-to-rep noise; no overhead claim. Exec rate
(Tetragon on) 554–572/s single worker.

## Pre-registered contrasts / verdicts

1. H1a S3 cross-ns P2 vs P1b: 0/100 vs 0/100 — **null as frozen**
   (namespace is part of matched identity). Exploratory S3b same-ns:
   P2 100/100 vs P1b 0/100, Fisher p ≈ 2×10⁻⁵⁹ — boundary-move
   confirmed same-namespace; P3 closes it (creation denied 100/100).
2. H1c S0 P1a vs P1b: 0/100 vs 100/100 — **supported**, silent
   deny-all measured at n=100. Note S5 host traffic still admitted
   under P1a: deny-all applies to pod identity, not host.
3. H1b spoofable datapath: **untested as designed** — spoof HTTP
   success 0 everywhere incl. P0 (return-path RST); hostNetwork
   admitted under identity policy is a separate host-identity finding,
   not an address-spoof bypass. Downgrade path per protocol §10.
4. H4 calibration: C1 silent-loss error quantified (up to ~49 pp at
   100m cap, failure counter 0); C3 not built, headline contrast
   **not yet testable**. Tetragon counters alone do not report the
   loss (export-failed = 0), supporting the custom-counter decision
   point in protocol §4.
5. H3 recall vs loss: **untested** (no sequence scoring).
6. H2 hook overhead: **no difference detected** at this resolution/
   reps; hot-path TracingPolicy arm not run.

## Remaining for full protocol completion

Coverage ≥10 reps + C2/C3 arms + sequence recall; overhead iperf3/wrk
≥10 reps + hot-path arm; forced-reuse churn cell; S5 sub-variant
isolation with SYN-arrival (not HTTP-success) metric; MAC spoof S6.
Policy block (RQ1) is complete at n=100 except forced-reuse.

## Completion run 2026-12-16 (remaining tests, user-directed)

Drivers rem_coverage.py / rem_overhead.py executed sequentially on VM
(COV_EXIT=0, OVR_EXIT=0), plus S5/MAC/churn cells. Raw:
data/remaining-{coverage,overhead,cells}.jsonl
(85 / 180 / 19 rows). Tetragon cap and args restored (cpu=0,
config-dir arg only); disk 8.6 GB free throughout (>5 GB floor).
Deviations logged: P2 overhead policy also allows port 5201 (iperf3);
P1b allows client IP on all ports. CIs are bootstrap 95% over reps.

### Coverage, 10 reps/cell, 16,000 attempted/rep (exec events)
- Uncapped 16 workers: 100.00% every rep (160,000/160,000),
  ~1,447 exec/s. Knee still not reached uncapped.
- 250m 16 workers: mean 98.92% [97.95, 99.68], 158,273/160,000.
  Grade cells at 250m: 4 workers 98.89% [98.21, 99.49];
  32 workers 99.55% [98.99, 100] — worker count is not the driver;
  agent CPU cap is.
- 100m 16 workers: mean 51.55% [48.04, 54.71], 82,472/160,000.
- Export-failed and rate-limit-dropped deltas = 0 in every
  CPU-cap loss cell. C1 (implicit reported = 100%) and C3
  (exported/(exported+failed+rl_dropped) = 1.0) calibration error
  both equal the loss: ~1.1 pp at 250m, ~48.5 pp at 100m.
  Tetragon's own counters do not report CPU-cap loss at all.

### C2 export rate-limit 30,000/min, 5 reps, uncapped agent
Rep 0 absorbed by burst allowance (32,054 exported, 0 dropped).
Reps 1–4: actual exported fraction 27.8–38.5% of exec+exit,
rate-limit-dropped counter tracks it; C2 reported-vs-actual
calibration error 0.05–0.06 pp. When loss happens at a stage
that has a counter, reporting is essentially exact; CPU-cap
ring-buffer loss has no counter and is silent. That contrast
is the calibration headline.

### Sequence recall (500 seq × 3 steps under 16k exec load, 10 reps)
- Uncapped: event/step/recall all 100% (5,000/5,000 seq).
- 250m: event 99.28%, step 98.77%, recall 98.28%
  (4,914/5,000) — recall loss ~1.7 pp vs event loss ~0.7 pp.
- 100m: event 47.87%, but step/recall bimodal: 8/10 reps
  step 85.7–100% / recall 85.4–100% (mean excl. anomalies:
  step 96.8%, recall 96.5%), 2/10 reps step/recall exactly 0%
  while load-event coverage was 33.8% and 58.3%. Zero reps are
  anomalous (sequence-binary metrics absent, cause not isolated:
  agent restart/metric reset suspected) and are reported, not
  dropped; pooled totals 3,858/5,000 seq, 11,613/15,000 steps.
  Interpretation: sequence steps are not lost at the load-event
  rate — loss is bursty/stage-specific, so H3 "recall falls
  faster than loss" is supported at 250m (small loss) but NOT
  as a simple function of event coverage at 100m.

### Overhead, arms randomized per rep, 10 reps
- iperf3 10 s Mbps means: P0 22,865; P1b 22,451; P2 22,303;
  P3 22,767. Paired ratios vs P0: P1b 0.983 [0.963, 1.004],
  P2 0.976 [0.950, 1.004], P3 0.996 [0.980, 1.014] — all CIs
  include 1.0; no throughput overhead claim.
- HTTP seq 200 req: p50 means P0 0.869, P1b 0.864, P2 0.876,
  P3 0.871 ms (all ok=200/200 every rep); p99 means 2.10 /
  2.87 / 2.52 / 2.34 ms, wide CIs, no claim. Concurrent
  16×50: 654–662 rps all arms, ok=800/800.
- Exec rate: ~600/s all policy arms; paired ratios vs P0
  0.997–1.004, CIs include 1.0.
- P2+hot-path TracingPolicy (__x64_sys_openat kprobe):
  exec rate 399/s, paired ratio vs P2 0.666 [0.641, 0.691]
  (−33%); HTTP p50 1.294 ms vs P2 0.876 (+48%), p99 6.27 vs
  2.52 ms. Hook placement on a hot syscall is the overhead
  story; policy arm choice is not. H2 supported for hot-path
  hooks, null for policy enforcement.

### S5 SYN-arrival isolation (20 raw SYNs spoofing client IP)
Opt-out pod (source-IP verification disabled): SYN arrived at
web 20/20 under P0, 20/20 under P1b (allowlist matches spoofed
address), 0/20 under P2 identity. Non-opt-out attacker: 0/20
even under P0 (source-IP validation drops at egress). H1b now
tested at SYN level: with verification opt-out, address policy
admits the spoof, identity does not. HTTP completion still
fails on return path (prior result), so claim is SYN-admission,
not session hijack.

### MAC spoof (S6)
First attempt invalid (empty MAC read via /sys in netns;
discarded, kept in raw). Redo: in-pod `ip link set eth0
address <client MAC>` succeeded (rc=0, NET_ADMIN effectively
available); with client MAC, attacker HTTP 0/20 under P0 and
0/20 under P2 — spoofed MAC breaks the endpoint's own
datapath (Cilium expects endpoint MAC), it does not admit.
Attacker pod recreated clean after (route/M-DOWN state).
S6 verdict: MAC spoof is self-defeating in-cluster, no bypass.

### Churn forced IP reuse
Natural reuse still never occurred. Forced: client deleted,
former IP assigned as secondary address on opt-out pod.
HTTP 0/20 under P0/P1b/P2 (return path to former IP does not
complete) — admission untestable at HTTP level, labeled as
such. SYN-arrival isolation (second former IP): 20/20 under
P0, 20/20 under stale P1b allowlist, 0/20 under P2. Stale
address allowlist admits SYNs from a reused address; identity
does not. Same SYN-level caveat as H1b.

### Updated verdicts
- H1b: supported at SYN-admission level (opt-out spoof and
  stale-reuse both 20/20 P1b vs 0/20 P2); session-level
  completion untested/blocked by return routing.
- H2: policy-arm overhead null (ratios ~0.98–1.00, CIs incl.
  1.0); hot-path kprobe overhead large (−33% exec, +48% p50).
- H3: supported at small loss (250m recall loss > event
  loss); at 100m loss is bursty/bimodal, recall does not
  track event coverage — report both, no simple law.
- H4: C1/C3 silent error ~48.5 pp at 100m cap (counters 0);
  C2 counter-backed reporting error ~0.05 pp. Calibration
  depends on whether the losing stage exposes a counter.
Remaining untested: session-level spoof/reuse completion,
multi-node, sequence zero-rep cause isolation.

## Coverage rerun with full Tetragon counter set 2026-12-16 (user-approved)

Reason: recorded run read only export-family counters
(exported/export-failed/rate-limit-dropped), so "silent loss" was
unestablished. Rerun same cells: uncapped/250m/100m x 16 workers x
10 reps x 16,000 attempted /bin/true execs, full counter scrape
before/after each rep (8 s drain). Raw:
data/coverage-rerun-full-counters.jsonl (30 rows).
VM freshly booted; sleep masked; disk 8.9 GB free at start, 7.9 GB
at end (>5 GB floor); Tetragon cap restored uncapped (cpu=0).
Deviation: capped-cell load rate higher than recorded run
(~2,650-2,820 exec/s vs ~1,447 uncapped recorded) and coverage
differs accordingly (250m 96.92% vs 98.92% recorded; 100m 57.96%
vs 51.55%); cells are comparable in design, not identical in load.

Counter names verified in Tetragon 1.8.0 exposition
(172.18.0.2:2112/metrics): tetragon_events_exported_total,
tetragon_events_export_failed_total,
tetragon_export_ratelimit_events_dropped_total,
tetragon_observer_ringbuf_events_lost_total,
tetragon_observer_ringbuf_queue_events_lost_total,
tetragon_observer_ringbuf_events_received_total,
tetragon_observer_ringbuf_queue_events_received_total,
tetragon_observer_ringbuf_errors_total,
tetragon_notify_overflowed_events_total,
tetragon_handler_errors_total, tetragon_errors_total,
tetragon_msg_op_total, tetragon_event_cache_fetch_failures_total,
tetragon_events_missing_process_info_total,
tetragon_field_filter_failed_total.
tetragon_bpf_missed_events_total is absent from exposition while
zero; it appears once nonzero (present in all 20 capped reps).

### Results (pooled 10 reps; coverage mean [bootstrap 95% CI])
- Uncapped: exec 160,000/160,000 = 100.00% [100,100]; every loss
  counter delta 0. Ring-buffer received 481,296 total events
  (exec+exit+clone etc.), exported 320,540.
- 250m: exec 155,075/160,000 = 96.92% [94.83,98.53].
  Export-failed = 0, rate-limit-dropped = 0, ringbuf-lost = 0,
  queue-lost = 0 in all reps. BUT bpf_missed total 14,653
  (mean 1,465/rep) vs ring-buffer received shortfall vs uncapped
  baseline 14,768: accounting closes within 115 events (0.8%).
  bpf_missed = 3.04% of baseline events vs exec loss 3.08 pp.
  Notify-overflow total 134,180; exported 175,791;
  exported+notify = 309,971 vs exec+exit observed 309,949
  (gap -22): export-stage accounting closes essentially exactly.
- 100m: exec 92,735/160,000 = 57.96% [51.35,64.47].
  Export-failed = 0, rate-limit-dropped = 0, ringbuf-lost = 0
  in all reps. bpf_missed total 17,606 vs received shortfall
  16,429 (overshoot 1,177). Queue-lost total 124,329
  (mean 12,433/rep, range 0-28,142); received - queue-received
  = 184,974, so queue-lost undercounts the in-window queue drop
  by 60,645 events at scrape time (backlog not yet resolved/
  counted within 8 s drain is the suspected cause, not isolated).
  Notify-overflow total 129,371; exported 46,522;
  exported+notify = 175,893 vs exec+exit observed 184,637
  (gap 8,744, 4.7%). missed+queue-lost = 29.49% of baseline
  events vs exec loss 42.04 pp: health counters report most,
  not all, of the loss at scrape time.

### Verdict: outcome A (export-zero / health-truth), partial at 100m
Silent loss is NOT confirmed. Export-family counters stayed at
zero under CPU-cap loss (export-family calibration error = full
loss: 3.08 pp at 250m, 42.04 pp at 100m in this rerun), while
health counters report the loss stage by stage: bpf_missed
accounts for the kernel-to-ring-buffer shortfall (near-exact at
250m), queue-lost and notify-overflow report downstream drops
(near-exact export accounting at 250m; partial/undercounting at
100m within the drain window). Corrected headline: calibration
depends on which counter family the operator reads; an
export-counter-only health check reports zero loss while health
counters report it. Prior "silent / no counter" wording in this
file and the TNSM draft must be narrowed accordingly; loss
magnitudes and the C2 rate-limit contrast (~0.05 pp) stand.
