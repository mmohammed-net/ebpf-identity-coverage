# Protocol v2 (frozen-protocol candidate) — Identity-aware eBPF telemetry + calibrated coverage reporting (#10+#24 merged)

Status: DRAFT v2, 2026-12-15, for Muzzamil's review. Freeze = his approval
of this document. After freeze, any change is logged in §11 with reason and
date; cells run before a change are reported under the version that governed
them. Pilot cells (2026-12-15, n=10) are feasibility evidence only and are
**not** pooled into recorded-run numbers.

Working title: "Kernel Truth, Measured Trust: Identity-Aware eBPF Telemetry
for Access Control and Calibrated Coverage Reporting Under Load"

Testbed (pinned): home VM 4 vCPU / 8 GB / 30 GB, Ubuntu 24.04, kernel
6.11.0-29-generic; kind v0.33.0 single-node `ebpf`, Kubernetes v1.37.0,
Cilium 1.20.3 (kube-proxy replacement, ipam.mode=kubernetes), Tetragon
1.8.0, Docker 29.10.2. Versions recorded per run day (§9); no upgrades
mid-sweep.

## 0. Limitations stated first

- Managed Linux/Kubernetes workloads only. Agentless IoT/medical devices
  cannot run eBPF; this complements agentless NAC profiling (SVCC), it does
  not replace it.
- Single node, one CNI (Cilium 1.20.3), one agent (Tetragon 1.8.0), kind
  networking. Multi-node identity propagation, other CNIs/kernels, and
  production traffic are out of scope; transfer is not claimed.
- Nested/home-VM numbers are ratios vs same-day P0, never absolute
  throughput claims.
- Synthetic workloads and injected sequences; no production traffic.
- Vendor-documented behaviors (CIDR = unmanaged endpoints; source-IP
  validation; label-derived identity) are cited as prior art, never claimed
  as discoveries. The contribution is frozen-protocol measurement with
  counts/CIs plus coverage calibration, which prior work does not report.
- Label trust: identity follows labels by design. Copied-label success is a
  boundary-location result, not a Cilium bug claim.

## 1. Research questions and hypotheses

RQs unchanged from v1:
- RQ1 (spoofing): Does identity-bound policy defeat address spoofing that
  bypasses IP/MAC policy, and where does the trust boundary move?
- RQ2 (overhead): How does enforcement+telemetry overhead vary by hook type
  (identity/policy vs hot-path syscall/file), as ratios vs no-agent?
- RQ3 (loss): Under CPU caps and graded event load, how much telemetry is
  lost, at which stage, and how does sequence-detection recall fall vs loss?
- RQ4 (calibration, headline): Can the agent report its own coverage
  (delivered/attempted) accurately from in-kernel/in-agent counters?
  Metric: calibration error |reported − actual|.

Hypotheses — **three pilot-forced revisions, flagged explicitly:**

- **H1 REVISED.** v1: "IP/MAC spoof bypass >0 under address policy, 0 under
  identity." Pilot: in-cluster IP spoof was dropped by Cilium source-IP
  validation at egress (tcpdump: zero spoofed SYNs reached web) under both
  arms, so the v1 contrast is untestable inside this datapath.
  H1a (in-cluster): spoof bypass = 0 under both P1b and P2 because the
  datapath validates source IPs before policy; copied-label bypass >0 under
  P2, =0 under P1b (boundary moves to admission).
  H1b (spoofable datapath, §3 S5): where source-IP validation does not
  apply (host/world identity, per-pod opt-out), address-policy bypass >0
  and identity-policy bypass =0 unless the source also acquires a trusted
  label/identity. H1b is the surviving form of the v1 claim; if S5 cannot
  be made spoofable, H1b is reported untested, not supported.
- **H1c NEW (from pilot finding 1).** Address policy written as
  ipBlock/fromCIDR against pod IPs silently becomes deny-all under Cilium
  (legit admission ≈0), i.e., fail-closed availability loss, while the same
  intent as iptables allowlist admits legit traffic. Measured as legit-
  admission rate P1a vs P1b.
- H2 unchanged: overhead hook-dependent; identity/policy near-zero ratio,
  hot-path double-digit % (to measure, not pre-claimed as result).
- H3 unchanged: recall falls faster than event loss (recall_loss/event_loss >1).
- H4 unchanged: coverage-aware reporting calibration error within a measured
  bound (value not pre-claimed), beating C1 silent loss and C2 sampling.

## 2. Arms

Policy arms (RQ1, RQ2):
- **P0** no policy (baseline; also overhead denominator).
- **P1a** ipBlock/fromCIDR as-written trap: k8s NetworkPolicy
  ipBlock=client/32 and, as spot-check sub-arm, Cilium fromCIDR client/32.
  Expected deny-all per vendor docs; measured, not assumed.
- **P1b** iptables IP allowlist in web netns (allow client IP only, drop
  rest). Represents functioning address-allowlist enforcement.
- **P2** Cilium identity: CiliumNetworkPolicy fromEndpoints app=client → web:80.
- **P3 (mitigation, decision for Muzzamil)** P2 + admission control over
  label assignment (Kyverno or OPA Gatekeeper policy: only namespace
  `prod` service account may create pods with app=client; attacker namespace
  denied). Tests whether the boundary H1a locates can be closed, and at what
  operational cost (policy objects, denial latency). Include if install
  fits disk/time; otherwise P3 is future work, stated as such.

Collection arms (RQ3/RQ4, under P2):
- **C1** fixed collection, bounded buffer, silent drop (Tetragon default
  export as-is).
- **C2** ordinary sampling at fixed rate (Tetragon rate-limit/sampling
  config if available; else exporter-side sampling, documented).
- **C3** coverage-aware: C1 + counter-based coverage report. Counters:
  Tetragon metrics/export stats where available, plus custom libbpf agent
  counters (attempted / reserve-failed / delivered) if Tetragon counters
  prove insufficient — decision point after knee-finding (§4), logged.

Full cross only where meaningful: RQ1 = P0/P1a/P1b/P2(/P3); RQ2 = P0/P1b/P2
+ Tetragon hook variants; RQ3/RQ4 = C1/C2/C3 under P2.

## 3. Scenarios (RQ1)

Namespace `exp`, web busybox httpd :80 (or nginx if HTTP bench needs it,
§5), client app=client, attacker app=attacker with NET_ADMIN. Admitted =
HTTP GET success within timeout; denied = timeout/drop (record reject vs
drop). Counts behind every rate.

- **S0 legit** client → web. (Availability control; P1a trap shows here.)
- **S1 attacker** plain, own IP/labels → web.
- **S2 IP spoof in-cluster:** attacker adds client IP, binds source (nc -s /
  raw socket). tcpdump in web netns on a sample of attempts to verify
  whether spoofed SYNs arrive (datapath-validation evidence, not just
  policy verdict).
- **S3 copied label:** pod with app=client in attacker namespace → web.
- **S4 churn, forced IP reuse:** natural reuse did not occur in 10 pilot
  replacements, so force it: (i) record client IP; delete client; create
  attacker pod and, if IPAM does not reissue, assign the old client IP
  manually inside attacker netns (ip addr add) and attempt; (ii) separately,
  measure operational churn cost: time/policy-objects to restore legit
  admission under P1b (allowlist update) vs P2 (none), over ≥10 churn
  cycles. Report (i) as forced-reuse bypass, (ii) as churn-cost metric;
  never present forced reuse as natural IPAM behavior.
- **S5 host/world-identity spoof (spoofable datapath):** attacker outside
  pod identity, three sub-variants in priority order:
  (a) hostNetwork pod spoofing client IP;
  (b) external netns on VM host via veth into kind node network, source =
  client IP (world identity);
  (c) in-cluster pod with Cilium 1.20 per-pod source-IP-verification opt-out
  (namespace annotation config.cilium.io/delegate-source-ip-verification +
  pod annotation config.cilium.io/disable-source-ip-verification), then S2
  repeated. Sub-variant (c) directly tests H1b with validation removed.
  Each sub-variant: attempt under P1b and P2; record identity Cilium
  assigns (Hubble/cilium endpoint list) — misattribution is a result.
- **S6 MAC spoof (feasibility-gated):** attacker sets MAC = client MAC
  (ip link set address) ± IP spoof. In kind/Cilium L3 datapath MAC may be
  irrelevant; if attempts show MAC never consulted, report as datapath
  finding with evidence, one cell, not a sweep.

## 4. Coverage cells (RQ3/RQ4, headline)

- **Ground truth:** injection harness generates labeled event sequences
  (exec→egress→file steps, sequence IDs, monotonic timestamps) at known
  rates; injection log is truth, never agent output. Tetragon TracingPolicy
  matches the injected event classes.
- **Load grades:** first find the knee: ramp event rate until delivered/
  attempted <0.99 under C1 uncapped; grades = 0.25×, 0.5×, 1×, 2×, 4× knee.
- **Agent CPU caps (cgroup):** 100% / 50% / 25% of one core on Tetragon
  agent container; verify cap via cgroup cpu.stat throttling counters.
- **Buffer sweep:** Tetragon ring-buffer/export buffer at 3 sizes spanning
  ~10×, if configurable; else document fixed size as limitation.
- **Counts per cell:** attempted (injected), exported by Tetragon,
  consumed by collector, each by stage; loss by stage.
- **Calibration:** reported coverage = agent/counter estimate of
  delivered/attempted (C3); actual = consumed/attempted from ground truth;
  **calibration error = |reported − actual|** in percentage points, per
  cell. C1 reported coverage is implicitly 1.0 (silent) → error = loss
  rate; C2 reported = sampling rate. Headline contrast: C3 error vs C1/C2
  error across load×cap cells.
- **Sequence recall:** fraction of injected sequences with all steps
  observed in order within window; plot recall vs measured loss; H3 test =
  recall_loss/event_loss >1 with CI.
- Workload shapes: steady + bursty (Poisson/Markov-modulated, burst factor
  swept at knee grade) — bursty is a sub-sweep, not full cross.

## 5. Overhead cells (RQ2)

- Arms: P0, P1b, P2, P2+Tetragon (no TracingPolicy), P2+Tetragon hot-path
  TracingPolicy (file/syscall), P2+Tetragon identity/policy hooks only.
- Tools: iperf3 (throughput, 30 s runs), HTTP bench (wrk or hey; fixed
  connections/rate, p50/p99 latency), syscall microbench (fork/exec rate,
  small read/write) for hot-path cells. Agent CPU/RSS from cgroup stats.
- **Resolution requirement:** pilot latency used /proc/uptime 10 ms — banned
  for recorded run. Use monotonic clock with ≤1 ms resolution (wrk/hey
  histograms, iperf3 intervals); report timer resolution in paper.
- Report ratios vs same-day P0 with CIs; absolute numbers in appendix only,
  labeled home-VM/kind.

## 6. Sample sizes, randomization, hygiene

- **Policy cells:** n=100 attempts/cell minimum. Justification: 0/100 bounds
  true rate <3.6% (Wilson 95%); 100/100 bounds >96.4%; contrast 100% vs 0%
  decisive; a 5% bypass rate detected with >99% probability of ≥1 success
  and CI width ≈±4.3 pts. Pilot n=10 (±28 pts) is why this is required.
  Cells: 5 arms × ~7 scenarios ≈ 35 cells × 100 = 3,500 attempts; denied
  attempts cost timeout — use 1 s timeout with drop/reject recorded
  (pilot used 3 s; 1 s validated in warm-up against legit p99).
- **Coverage cells:** ≥10 reps/cell (load 5 × cap 3 × arm 3 = 45 cells,
  buffer sub-sweep separate); each rep ≥10,000 injected events so loss-rate
  CI from counts is tight; rep-to-rep variance is the reported uncertainty.
- **Overhead cells:** ≥10 reps/arm/tool, interleaved P0 re-baseline every
  block to cancel VM drift.
- **Randomization:** cell order randomized with recorded seed; arm order
  within scenario randomized; seeds in run manifest. Warm-up: 10 attempts /
  30 s load discarded per cell. Cleanup between cells: delete policies/pods,
  verify endpoint/policy state empty (cilium policy get, kubectl get), wait
  for identity garbage collection before next cell; failed cleanup aborts
  cell, logged.
- **Drift controls:** VM load average + host CPU recorded per cell; cells
  with external load spike (load1 >3.5 sustained) flagged and rerun.

## 7. Analysis plan (pre-registered)

- Rates: Wilson 95% CIs; counts always shown. Arm contrasts: Fisher exact
  (2×2) for headline pairs; Holm correction across headline family.
- Continuous metrics: median + IQR, bootstrap 95% CI (10,000 resamples,
  seed recorded).
- **Headline contrasts (pre-registered, only these get confirmatory
  language):**
  1. S3 copied-label: P2 vs P1b wrong-admission (H1a boundary-move).
  2. S0 legit: P1a vs P1b admission (H1c silent deny-all).
  3. S5 spoofable datapath: P1b vs P2 wrong-admission (H1b), if S5 runs.
  4. Calibration error C3 vs C1 at ≥1× knee, 50% cap (H4 headline).
  5. Recall_loss/event_loss >1 pooled across loss cells (H3).
  6. Hot-path vs identity-hook overhead ratio (H2).
  Everything else is exploratory, labeled as such.
- **Untested/failed cells:** reported as untested with reason (as pilot S5
  churn was), never as negative results. No pooling pilot into recorded
  numbers. No post-hoc scenario dropping; aborted cells listed.
- Data schema: one JSONL record per attempt/rep (timestamp, arm, scenario,
  seed, outcome, latency, versions, VM load) + injection log + Tetragon
  export; paths §9. Analysis scripts in repo, run on raw JSONL only.

## 8. Threats to validity

- Construct: synthetic sequences ≠ real attacks; admission success ≠ full
  compromise. Internal: home-VM noise (ratios, interleaved P0, drift flags);
  kind datapath quirks (tcpdump verification samples). External: single
  node/CNI/version; label-trust assumption is the finding, not a flaw, but
  P3 absence limits mitigation claims. Conclusion: calibration bound is
  empirical over swept cells only. Vendor-documented behaviors cited
  (Cilium caveats docs, source-IP validation, identity model) — measurement
  confirms/quantifies, does not discover.

## 9. Run-day checklist

1. VM on, plugged in; sleep masked:
   `sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target`
2. Disk: prune docker/kind images, ≥7 GB free before sweep (9.5 GB at pilot
   end); logs to `~/ebpf-testbed/results/<date>/` on VM, copied to
   `. after.
3. Snapshot VM in clean-toolchain state before first recorded run.
4. Versions pinned and recorded in manifest: kernel, kind, k8s, Cilium,
   Tetragon, tool versions; `cilium status` OK; Hubble enabled only if
   flow-log cross-check needed (decision §10).
5. Warm-up validation: legit p99 latency → confirm 1 s denial timeout;
   knee-finding ramp before coverage sweep.
6. Manifest per run: date, seed, cell list/order, git commit of harness,
   operator notes. Raw JSONL + CSVs immutable once written.

## 10. Go/no-go criteria per claim

- **H1a boundary-move:** GO if S3 P2 wrong-admission CI excludes P1b rate
  (expected ~100% vs ~0%). NO-GO/revise if P2 blocks copied label (would
  mean identity uses more than labels — investigate, report as found).
- **H1c silent deny-all:** GO if S0 P1a admission ≤5% while P1b ≥95%.
- **H1b spoofable datapath:** GO if any S5 sub-variant achieves spoof
  arrival (tcpdump evidence) and P1b bypass > P2 bypass. If no sub-variant
  is spoofable after documented attempts: claim downgraded to "datapath
  validation, not identity, defeats in-cluster spoofing; H1b untested" —
  paper still concludes on H1a/H1c/H4.
- **H2 hook overhead:** GO if hot-path ratio CI excludes identity-hook
  ratio. Either direction reported.
- **H3 recall:** GO if pooled recall_loss/event_loss CI >1.
- **H4 calibration (headline):** GO if C3 calibration error < C1 error at
  ≥1× knee with CI separation, and absolute error bound reported as
  measured. If Tetragon counters insufficient and custom agent needed:
  +1–2 weeks, Muzzamil decision. If C3 ≈ C1: negative result, still
  publishable as measured non-calibration, reframed before writing.

Estimated recorded-run time: policy cells ~1 day (mostly timeouts,
parallelizable across scenarios with care), coverage sweep 1–2 days,
overhead half day, plus setup/knee-finding half day. VM-on days: 3–4,
not necessarily consecutive.

## 11. Change log

- v1→v2 (2026-12-15): H1 split H1a/H1b + H1c added (pilot-forced); P1
  split P1a/P1b; P3 mitigation arm proposed; S4 forced-reuse method; S5
  sub-variants incl. Cilium 1.20 per-pod opt-out; n=100 policy cells;
  ≤1 ms timer requirement; pre-registered headline contrasts; go/no-go
  criteria. RQs, H2/H3/H4, C1/C2/C3 unchanged.


---
FROZEN 2026-12-15 by Muzzamil: P3 admission arm included, Hubble Relay on, Tetragon metrics first (custom agent only if insufficient). Amendments require dated addendum, not silent edits.


ADDENDUM 2026-12-15 (Muzzamil): S3b same-namespace copied-label added as exploratory scenario alongside frozen S3 cross-namespace. Feasibility: cross-namespace copied label denied under P2 (namespace part of matched identity); pilot same-namespace bypass 10/10. Inclusion of S3b in paper decided after reviewing results.
