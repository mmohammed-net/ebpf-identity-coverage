# HostNetwork + restart + sequence experiments — 2026-12-17 (Block B, experiments 3–5)

Standalone results for review. Manuscript NOT edited.
Raw data: `data/host-restart-seq-2026-12-17.jsonl` (50 records,
1.9 MB, per-second series for Exp 4/5), harness `blockB.py` (same folder).
VM: single-node-kind-vm 4 vCPU/8 GB, kind single node, Cilium 1.20.3, Tetragon 1.8.0.
Checkpointed to workspace after each experiment. End state restored and verified:
Tetragon cap uncapped (`cpu=0`), Cilium `allow-localhost` absent from ConfigMap
(default `auto`), exp CNP and Kyverno ValidatingPolicy removed (only pre-existing
default-namespace CNP remains), generator pod `ctlgen` deleted, exp/atk pods intact,
disk 7.1 GB free (>5 GB floor throughout; 7.0–7.8 GB observed).

## Experiment 3 — hostNetwork / allow-localhost

Config baseline: `allow-localhost` **absent** from `cilium-config` ConfigMap;
agent flag default is `auto` (`--allow-localhost {auto|always|policy}`,
"Policy when to allow local stack to reach local endpoints");
`enable-host-firewall: false`. No dedicated Helm value exists in chart 1.20.3;
set via `extraConfig.allow-localhost=policy`
(`helm upgrade --reuse-values --set extraConfig.allow-localhost=policy`),
then `kubectl rollout restart ds/cilium` (rollout 13.0 s; exp/atk pods did not
restart, IPs unchanged). P2 = CiliumNetworkPolicy in `exp` allowing ingress to
`app=web`:80 only from `app=client` endpoints. Attempts are sequential busybox
`wget` HTTP GETs to web pod IP 10.244.0.81, 2 s timeout.

| cell | hostatk (hostNetwork, atk) | client (exp) | attacker (atk) |
|---|---|---|---|
| P2, allow-localhost=auto (baseline) | **30/30** | 20/20 | 0/20 |
| P2, allow-localhost=policy | **0/30** | 20/20 | 0/20 |
| P2+P3, allow-localhost=policy (existing hostatk) | 0/30 | — | — |
| P2, restored auto (verified, see below) | **30/30** | 20/20 | 0/20 |

Wilson 95% CI: 30/30 = [88.7, 100%], 0/30 = [0, 11.3%], 20/20 = [83.9, 100%],
0/20 = [0, 16.1%]. The hostNetwork bypass under identity policy is a
configuration default, not an identity-model necessity: `allow-localhost=policy`
closes it completely in this testbed while legitimate identity traffic is
unaffected, and the effect reverses on restore.

P3 (Kyverno ValidatingPolicy reconstructed from harness source; `app=client`
label restricted to `client-sa`): creation of a **hostNetwork** pod labeled
`app=client` in `atk` denied 5/5; non-hostNetwork `app=client` pod in `atk`
denied 5/5 (redo — first attempt invalid, underscore in pod name rejected by
RFC1123 validation, not Kyverno; kept in raw). P3 does not affect the
pre-existing hostatk pod (`app=attacker`); admission control closes the
label-impersonation route including its hostNetwork variant, while
allow-localhost closes the host-identity route for already-running pods.
The two controls address different routes; neither alone covers both
(existing hostNetwork pod + auto = admitted; that is the baseline cell).

Restore deviation (logged, corrected): first restore attempt
(`--reuse-values --set extraConfig=null`) did **not** remove the key —
ConfigMap still `policy`, "restored" cell still 0/30. Corrected by Helm
upgrade supplying the original user values explicitly without reuse-values;
ConfigMap key absent again, hostatk back to 30/30. Restored ConfigMap differs
from baseline by 3 additional empty-valued keys rendered by the chart
(`policy-cidr-match-mode`, `nodeport-addresses`, `debug-verbose`); Helm
release now revision 5 with identical user-supplied values to baseline.
Cilium agent restarts (3 total, 12.8–13.9 s rollout) caused no exp/atk pod
restarts or IP changes.

Second node: **not tested — infeasible non-destructively.** kind CLI has no
add-node command (create/delete/get/export only); the supported path to a
worker node is recreating the cluster with a new config, which was prohibited
(destructive). Manual kubeadm join of a second kindest/node container is
unsupported by kind and would schedule Cilium/Tetragon DaemonSets onto it,
altering the testbed mid-block; not attempted. Resources at check: ~5.0 GB RAM
available, 7.3 GB disk free — resource headroom was not the binding constraint;
the destructive-recreate requirement was. Multi-node hostNetwork semantics
(hostNetwork pod on a *different* node than the endpoint, where localhost
treatment should not apply) remain **untested**.

## Experiment 4 — Tetragon restart mid-load, repeated

Design: generator 2000 exec/s target, n=180,000, 8 workers, unique binary +
argv ID per event, confirmed = waitpid exit-0 (attempted = confirmed =
180,000/180,000 in all 8 reps). Tetragon pod deleted ~10 s into generation
(offset 12.4–13.1 s incl. stream setup). Metrics scraped 1 s; export log
checked per second via two streamed channels (export-file tail
`tail -F /var/log/tetragon/tetragon.log` and `kubectl logs -f --timestamps`,
both grep-filtered to the unique binary); post-hoc `kubectl logs --since-time`
and grep of all retained export files after each rep. Drain: until counters
stable 10 s or 75 s past generator end. Blind window = delete → first
new-pod matched exec in metrics; sustained recovery = first 5 s rolling
window with delivered/confirmed ≥ 0.9. Confirmed-at-time interpolated from
250 ms generator progress.

### Uncapped, 5 reps (achieved 1449–1895/s; generator/agent CPU contention)

| rep | achieved/s | Ready after delete (s) | blind: first matched (s) | first after Ready (s) | sustained (s) | confirmed during blind | accounted old+new /180k | export stream IDs | kubectl post-hoc IDs | export-file post-hoc IDs |
|---|---|---|---|---|---|---|---|---|---|---|
| 0 | 1895 | 23.4 | 37.4 | 14.0 | 39.4 | ~83,800 | 157,469 | 157,205 | 10 | 45,741 |
| 1 | 1766 | 22.6 | 37.6 | 15.0 | 39.6 | ~86,700 | 156,197 | 155,792 | 0 | 42,010 |
| 2 | 1678 | 22.5 | 37.5 | 15.0 | 39.5 | ~86,400 | 159,194 | 158,820 | 10 | 48,846 |
| 3 | 1616 | 23.3 | 37.3 | 14.0 | 39.3 | ~87,400 | 158,818 | 155,865 | 10 | 42,835 |
| 4 | 1449 | 22.5 | 37.5 | 15.0 | 39.5 | ~87,700 | 158,086 | 147,679 | 10 | 42,616 |

Blind window is strikingly repeatable uncapped: **37.3–37.6 s** delete →
first matched event, of which pod Ready accounts for only ~22.5–23.4 s;
the sensor delivers nothing for a further **14–15 s after Ready**
(metrics exec for the unique binary stays exactly 0, then jumps to
~5,000 in one scrape — first delivery is a batch, not a trickle).
Sustained ≥90% delivery rate resumes ~2 s after first delivery
(39.3–39.6 s). ~84–88k events are confirmed during the blind window;
total accounted (old-segment max + new-pod final) is 156–159k/180k, so
~21–24k confirmed execs are never matched in metrics — the rest of the
blind-window events are apparently delivered from backlog once the sensor
loads (first-batch jump), i.e. blind ≠ fully lost, but ~12% of the rep is.
Streamed export channels (file-tail and kubectl-logs) agree exactly with
each other and within ~0.2–7% of metrics-accounted; post-hoc channels are
near-empty (below). Scrape errors 5–6/rep (metrics endpoint down during
pod replacement).

### 100m cap, 3 reps (achieved ~1995/s)

| rep | Ready after delete (s) | blind: first >0 (s) | blind: first ≥100 (s) | sustained (s) | accounted old+new /180k | export stream IDs | scrape errors |
|---|---|---|---|---|---|---|---|
| 0 | 43.5 | 62.8 | 62.8 | 83.1 | 51,773 | 19,955 | 16 |
| 1 | 83.3 | never (censored) | never | never | **0** | **0** | 29 |
| 2 | 43.4 | 32.4 (single event) | 62.4 | 84.4 | 47,788 | 17,946 | 17 |

At 100m the blind window roughly doubles (~62–63 s to substantial delivery,
sustained rate only at ~83–84 s, i.e. near generator end) and one rep is a
**zero-delivery rep**: rep 1 matched 0 events in every channel for the whole
rep (old pod delivered 0 before deletion — it was still backlogged from
rep 0; new pod container started 43 s after creation, Ready at 83 s,
metrics endpoint down again mid-rep). Reps at 100m are **not independent**:
backlog carries over (rep 2's old pod was rep 1's zero-delivery pod, by then
delivering metrics but still 0 export IDs before deletion). Report 100m
restart numbers as 2/3 reps ~62 s blind + 1/3 censored-zero, not as a mean.
Drain was capped at 75 s past generator end and counters were still moving
in capped reps, so accounted totals at 100m are lower bounds on eventual
delivery, not quiescence totals. Confirmed during blind (rep 0) ≈ 125,700
of 180,000.

Post-hoc retrieval after a restart rep is essentially empty at this volume:
`kubectl logs --since-time` returned 0–10 matched IDs per rep (of ~148–159k
streamed uncapped); grep of retained export files returned 42–49k uncapped
(the ~60 MB retained rotation window) and ~18–20k at 100m (≈ streamed,
because exported volume is lower). Anyone reconstructing a restart incident
from post-hoc logs alone would conclude near-total loss; streamed capture
shows ~87% accounted uncapped. Channel choice determines the conclusion,
again.

## Experiment 5 — sequence recall, ID-level, four channels

Design: 500 sequences × 3 steps (unique directory per step, basename `true`,
argv ID `<tag>-seq<i>-step<s>`, confirmed by subprocess exit 0; 25 concurrent
sequence workers), background generator 2000/s target × 30,000, caps
uncapped/250m/100m × 5 reps. Confirmed 1500/1500 sequence steps and
30,000/30,000 background in every rep. ID-level reconciliation of the
expected 1,500 IDs against four channels: streamed export-file tail,
streamed `kubectl logs -f`, post-hoc `kubectl logs --since-time`, post-hoc
grep of all retained export files; plus metrics step counts at quiescence
(stable 8 s, max 90 s drain).

Deviation: background rate achieved only 467–646/s uncapped (sequence
elapsed 8.5–13.0 s) vs 1948–1993/s capped (sequence 1.7–2.9 s) — uncapped
Tetragon competes with both generators for 4 vCPUs. Uncapped cells are a
lower-load reference, not rate-matched to capped cells.

Complete sequences /500 (unique exec IDs /1500), per rep:

| cap | metrics step total /1500 | streamed file = streamed kubectl | post-hoc kubectl | post-hoc export files |
|---|---|---|---|---|
| uncapped | 1500 ×5 | **500 ×5** (1500 ×5) | **0 ×5** (0) | **0 ×5** (0) |
| 250m | 1449–1500 | 431–458 (1381–1421) | **0 ×5** (0) | 431–458 (= streamed) |
| 100m | 1460–1500 | 410–449 (1266–1415) | **0 ×5** (0) | 410–449 (= streamed) |

No duplicates and no unexpected IDs in any channel/rep. Streamed file-tail
and streamed kubectl-logs channels were **identical** in every rep
(same complete count and unique IDs).

H3 reading (streamed export channel, the only complete-capture channel):
event-level ID recall 92.1–94.7% at 250m and 84.4–94.3% at 100m, but
complete-sequence recall 86.2–91.6% at 250m and 82.0–89.8% at 100m —
sequence recall loss exceeds event loss in every capped rep, consistent
with the 250m finding from 2026-12-16 and now ID-verified. Metrics step
counts (1449–1500/1500) overstate export-channel delivery by ~5–15 pp;
metrics alone cannot score sequence completeness. Counter deltas per rep:
notify-overflow 44.8–47.8k at both caps (export stage is the dominant
sequence-loss stage here), exported only 14.2–17.8k of 63k exec+exit,
bpf_missed 0.4–2.0k messages, queue-lost 0 at 250m and 0.7–2.9k at 100m,
export-failed/rate-limit-dropped 0 throughout.

Artifact mechanism, isolated: the prior sequence zeros reproduce **only in
post-hoc retrieval**, and now in every rep including uncapped.
- Tetragon export file: `/var/log/tetragon/tetragon.log`, rotation at
  10 MB (`export-file-max-size-mb: 10`), 5 backups retained, uncompressed
  (`export-file-max-backups: 5`, `export-file-compress: false`) — a
  ~60 MB retained window on a hostPath volume. Uncapped reps exported
  114–134 MB, so by quiescence the sequence events had rotated out of all
  retained files (post-hoc grep = 0) even though streamed capture was
  perfect 500/500. Capped reps exported 33–41 MB, inside the window, and
  post-hoc file grep exactly matched streamed capture.
- `export-stdout` sidecar tails that file to container stdout; kubelet
  container-log rotation retains `0.log` plus rotated files (observed
  10.6–31 MB uncompressed rotated + gz archives; no `containerLogMaxSize`
  override in kubelet config, so defaults apply). Post-hoc
  `kubectl logs --since-time` returned **0 sequence IDs in all 15 reps**
  (and 0–10 restart IDs in Exp 4) — it does not recover rotated container
  log content at this volume, while `kubectl logs -f` streamed from before
  the load captured everything the file channel did.
- Timestamps: export events carry `start_time` and event `time`;
  `kubectl logs --timestamps` prefixes kubelet ingestion time. Lag analysis
  on post-hoc file IDs was only possible where that channel was non-empty
  (capped reps); streamed-channel lag was not separately scored — untested.

Conclusion for sequence scoring: zeros in the 2026-12-16 log channel were a
retrieval artifact (rotation + post-hoc read), not event loss; with streamed
capture the sequence result is the H3 pattern above. Any future sequence or
incident reconstruction must stream from before the load or read the export
file within its ~60 MB rotation window.

## Limits and untested

- Multi-node hostNetwork (different-node endpoint): untested, see Exp 3.
- Exp 4 uncapped achieved 1449–1895/s, not a true 2000/s; 100m reps have
  backlog carryover and capped drain (accounted = lower bound).
- Exp 5 uncapped background rate 467–646/s, not rate-matched; sequence
  concurrency (25 workers) differs from the 2026-12-16 runner, so absolute
  recall is not directly comparable across days — channel contrasts within
  rep are the valid comparison.
- Single node, one CNI/sensor version, busybox/python `true` execs, as before.
- No aborted/discarded cells in Block B; invalid cells (first P3
  pod-name cell, first Cilium restore) are kept in raw and labeled above.
