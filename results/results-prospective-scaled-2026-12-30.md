# Prospective scaled-rate results (2026-12-29/30)

Host-limited 1/6 scaled rates (dated amendments in protocol file):
81/81 clean cells (A27 B40 Ccal2 C12), 0 invalid, all quiesced,
attempted=confirmed. Not original 1000-3000/s validation.

A deadline->quiescence coverage % (rep means): 100m 98.96/95.53/78.68->78.89
at 167/333/500 per s; 250m 99.61/99.96/98.28; uncapped 100/99.91/100.
Queue-lost and notify-overflow zero in all A cells; loss BPF-stage only.
B at 333/s pooled quiescence: 100m 96.29%, 250m 99.48%.
C mix exec/confirmed 49.59-50.00% (50% = exec class complete).
Frozen affine forecast capped A: metrics MAE 2.43 vs identity 2.26;
export 2.34 vs 2.48. Analysis: code/analyze_v6.py on data/v6-*-HL.jsonl
(rename to v6-A.jsonl etc. or copy to a scratch dir).
Duplicate-chain contaminated cells were discarded and rerun; see supplement.
