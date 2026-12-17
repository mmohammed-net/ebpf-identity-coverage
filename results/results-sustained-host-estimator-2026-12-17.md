# Reviewer-concern experiments — 2026-12-17 (combined)

Manuscript NOT edited. VM restored: Tetragon uncapped, allow-localhost absent (default), disk 7.1GB free.
Block reports: results-sustained-blockA-2026-12-17.md, results-host-restart-seq-blockB-2026-12-17.md, results-estimator-blockC-2026-12-17.md.
Raw: data/sustained-2026-12-17.jsonl, sustained-backlog.csv, host-restart-seq-2026-12-17.jsonl, estimator-2026-12-17.json.

## 1 Sustained load (3min cells)
Quiescence coverage: 250m/1000 100%, 250m/2000 78.6%, 250m/3000* 60.9%, 100m/1000 75.5%, 100m/2000 32.7%, 100m/3000* 23.4%, uncapped 100% (*achieved 2427-2627/s). Deadline->quiescence gain only +3.7-11.9pp. Lag turns to loss: notify-overflow onset 4-15s, queue-lost onset 11-62s by cell. Sustained loss queue-stage dominated. Export channel far lower (250m/1000 exports 62.5% despite metrics 100%; 100m/3000 exports 7.0%).
## 2 Burst to quiescence
250m 75.3% deadline -> 98.8% quiescence; 100m 29.6% -> 97.2% (drain ~48s); queue-lost 0, residual BPF-stage. Recorded-run 51-58% was mostly undrained backlog. Export still ~55-56% capped.
## 3 HostNetwork
Default allow-localhost=auto: hostatk 30/30 under P2. allow-localhost=policy: 0/30, client 20/20. Restored 30/30. Reviewer correct: default, not identity failure. Second node untested/infeasible non-destructively (kind no add-node; recreate prohibited).
## 4 Restart repeat
Uncapped 5 reps blind 37.3-37.6s, Ready 22.5-23.4s, nothing delivered 14-15s after Ready, ~12% never matched. 100m blind ~62-63s, 1/3 zero-delivery censored.
## 5 Sequence/H3
ID-verified: complete seq uncapped 500/500, 250m 431-458, 100m 410-449; sequence loss > event loss capped. Prior zeros = log rotation + post-hoc retrieval (post-hoc kubectl logs 0/15 reps; streamed channels agree).
## 6 Estimator
Stage-accounted identity MAE 0.01pp metrics / 0.02pp export sustained (94 cells); naive 100% MAE 32.7/65.6pp. Early forecast H=30s held-out MAE 2.81pp LORO / 3.30pp LOCO metrics. Alerts: queue_lost>0 precision/recall 1.00/1.00 sustained metrics loss, median lead 164s; notify>0 1.00/1.00 export loss. Descriptive, not held-out.
## 7 Accounting
Exec loss=(bpf_missed+queue_lost)/3 within 0.07pp pooled sustained. Export shortfall=(exec+exit loss)+notify+residual; 1.2-3.6x naive 2x sustained. Throttling 109-123s was pooled 5 reps, throttled_usec sums across threads, not wall.
