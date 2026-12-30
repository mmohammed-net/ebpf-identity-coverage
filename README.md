# Lag Becomes Loss: Identity Policy and eBPF Telemetry Coverage Under Sustained Load

Code, protocol, results, figures, and raw data for the manuscript by
Muzzamil Mohammed (Independent Researcher, Fremont, CA, USA).

## Contents
- `supplement/` — supplementary material (TeX + PDF): predecessor-block inventory, provenance chronology, claim-to-evidence map
- `protocol-v2-frozen-2026-12-15.md` — frozen protocol with dated addenda
- `TNSM-ebpf-v6-prospective-protocol-2026-12-27.md` — prospective protocol + host-limited scaled-rate amendments (2026-12-29); 81/81 clean scaled cells in `data/v6-*-HL.jsonl`, analysis `code/analyze_v6.py`, summary `results/results-prospective-scaled-2026-12-30.md`
- `results/` — per-block result reports
- `code/` — harness, coverage estimator, figure scripts, generator
- `figures/` — v5 figures (PDF/PNG) and figure data CSVs
- `data/` — raw JSONL/CSV/JSON per cell-rep (see data dictionary below)
- `reproducibility/policy-artifacts.yaml` — P1a/P2/P3 policy artifacts
  (P2 live-exported; P1a/P3 reconstructed from harness source, disclosed)

## Environment
Single-node kind cluster on a 4 vCPU / 8 GB Ubuntu 24.04 VM (kernel 6.11),
Kubernetes v1.37.0, Cilium 1.20.3, Tetragon 1.8.0, Kyverno v1.20.0.

## Reproduce analysis (no cluster needed)
- Estimator/forecast: `python3 code/coverage_estimator.py` (stdlib only;
  reads raw JSONL/CSV in `data/`).
- Figures: scripts in `code/make_*.py` write to `figures/`.
- Claim-to-file map: the supplement's claim-to-evidence table maps each
  headline claim to its experiment block; blocks map to `results/` reports
  and `data/` files of the same name/date.

## Data dictionary
One JSONL record per cell-rep: stage, cap, rate_target, rep, attempted,
confirmed (waitpid exit-0 denominator), achieved_rate, exec at deadline and
quiescence, counter_deltas (Tetragon health/export families), cpu_stat_delta,
per-second series where recorded. `sustained-backlog.csv`: 5,437 per-second
rows (sustained + burst + drain). `estimator-2026-12-17.json`: estimator,
forecast folds, and alert outputs.

## Citation
M. Mohammed, "Lag Becomes Loss: Identity Policy and eBPF Telemetry Coverage
Under Sustained Load," manuscript, 2026.
