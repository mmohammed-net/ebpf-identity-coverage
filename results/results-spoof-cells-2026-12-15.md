# First experiment cells — RQ1 spoof scenarios, 2026-12-15 (preliminary, single-node)

Testbed: home VM (4 vCPU/8 GB, kernel 6.11), kind single-node `ebpf`,
Cilium 1.20.3 kube-proxy replacement, Tetragon 1.8.0. Namespace `exp`:
web (busybox httpd :80, 10.244.0.161), client app=client, attacker
app=attacker (NET_ADMIN), copied app=client (copied label). 10 connection
attempts per cell, HTTP GET success = admitted. Raw CSVs in data/
(spoof-cells-raw-2026-12-15.csv, spoof-cells-p1ipt-raw-2026-12-15.csv,
spoof-cells-summary-2026-12-15.json). Latency from /proc/uptime
(10 ms resolution) — preliminary only, no overhead claim.

## Results (admitted / attempts)

| Arm | S1 legit client | S2 attacker | S3 IP-spoof | S4 copied label | S5 churn |
|---|---|---|---|---|---|
| P0 no policy | 10/10 | 10/10 | — | 10/10 | — |
| P1 k8s NetworkPolicy ipBlock=client/32 | **0/10** | 0/10 | 0/10 | 0/10 | 0/10 (no reuse) |
| P1 Cilium fromCIDR client/32 (spot check, 1 try each) | fail | fail | — | fail | — |
| P1ipt iptables in web netns, allow client IP only | 10/10 | 0/10 | 0/10 | 0/10 | 0/10 (no reuse) |
| P2 Cilium identity (fromEndpoints app=client) | 10/10 | 0/10 | 0/10 | **10/10** | — |

Median successful-GET latency: P0 30 ms, P1ipt 0 ms, P2 10 ms
(10 ms clock resolution; differences are noise, not overhead evidence).
Denied attempts timed out at 3 s (drop, not reject).

## Findings

1. **CIDR/ipBlock policy does not match pod-to-pod traffic under Cilium.**
   Both k8s NetworkPolicy ipBlock and Cilium fromCIDR denied even the
   legitimate client (0/10): cluster-internal sources are identified by
   security identity, not CIDR. An IP-allowlist arm therefore had to be
   implemented as netfilter iptables in the web endpoint netns (P1ipt),
   representative of address-allowlist enforcement. This is itself a
   result: address-based policy written the obvious way silently becomes
   deny-all (fail-closed, availability loss) in an identity datapath.
2. **IP spoof never reached the web pod.** Attacker added the client IP
   and bound source to it (nc -s); 0/10 under both P1ipt and P2.
   tcpdump in the web netns during a no-policy spoof attempt captured
   zero spoofed SYNs (only the subsequent legit flow): Cilium endpoint
   source-IP validation drops the spoofed packet at egress. So in this
   datapath, address spoofing is defeated before either policy arm —
   H1's "IP policy bypass >0" does not hold inside Cilium; it would need
   a non-validating datapath (plain bridge/IPVS, or L2-adjacent attacker)
   to test. Do not claim identity uniquely defeats spoofing from this data.
3. **Copied label bypasses identity policy 10/10, blocked by IP allowlist
   0/10.** Exactly H1's boundary-move prediction: identity follows
   labels, so admission control/RBAC over label assignment is the real
   trust boundary. Conversely the IP arm is label-blind.
4. **Churn IP reuse did not occur** in 10 replacement pods (IPs
   .99/.102/.27/.122/.120/.8/.186/.242/.51/.9 vs old client .200/.253);
   S5 wrong-admission via reuse untested, not negative. Restored client
   got a new IP each time — under P1 the allowlist would need updating
   (operational churn cost), under P2 identity followed the label with
   no policy change (S1 10/10 after churn).

## Interpretation vs H1

Partially supported, with a correction: copied-label bypass under
identity (10/10) and its absence under IP allowlist confirm the boundary
moves to admission control. Address-spoof bypass was 0 under both arms
because the datapath itself validates source IPs — the spoofing
advantage of identity over address policy is not demonstrated in-cluster
and needs a spoofable-datapath arm (e.g., attacker on host network /
world identity, protocol S5, or non-Cilium CNI comparison) in the next run.

## Not done / remains

- Coverage/Tetragon cells (RQ3/RQ4): deferred, not started.
- MAC spoof (protocol S2), IP+MAC (S3), host/world identity (S5):
  not executed; task S3/S5 variants executed as above.
- Overhead (RQ2): only coarse latency; needs iperf3/HTTP load with
  proper timing, hook-type arms.
- Repetitions are 10 attempts in one session, single node, sequential
  arm order — preliminary cells, not final numbers. Bootstrap CIs and
  randomized order per protocol still to do for the recorded run.
- Experiment namespace deleted after run; disk 9.5 GB free. VM can be
  turned off; cluster state persists on disk.
