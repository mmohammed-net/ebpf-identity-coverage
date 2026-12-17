#!/usr/bin/env python3
"""Workload/injection harness skeleton for #10+#24 (no eBPF dependency).

Generates a ground-truth injection log: timestamped, labeled events
including multi-step security sequences and spoof scenarios. The agent
under test (emulated here, eBPF on a privileged host later) consumes a
delivered subset; recall/loss/calibration are computed against this log.

Config-driven rates; deterministic given seed. Output: JSONL injection log
+ summary dict. Stdlib only.
"""
from __future__ import annotations

import json
import random
from dataclasses import dataclass, field, asdict


@dataclass
class Config:
    duration_s: float = 10.0
    benign_rate: float = 100.0        # events/sec, steady component
    burst_factor: float = 1.0         # >1 enables bursty modulation
    sequence_rate: float = 2.0        # labeled sequences/sec
    sequence_len: int = 3             # steps per sequence
    spoof_rate: float = 0.5           # spoof attempts/sec
    churn_rate: float = 0.2           # endpoint restarts/sec
    endpoints: int = 8
    seed: int = 42


SPOOF_TYPES = ["ip_spoof", "mac_spoof", "ip_mac_spoof",
               "copied_label", "host_world", "churn_ip_reuse"]
SEQ_STEPS = ["exec_unexpected", "egress_new_dst", "file_access_sensitive",
             "dns_tunnel_query", "privilege_change"]


@dataclass
class Event:
    seq_no: int
    t: float
    kind: str                 # benign | sequence_step | spoof | churn
    endpoint: str
    identity: str
    label: str = ""
    sequence_id: int = -1
    step: int = -1


def generate(cfg: Config) -> list[Event]:
    rng = random.Random(cfg.seed)
    events: list[Event] = []
    eps = [f"ep{i}" for i in range(cfg.endpoints)]
    ident = {ep: f"id-{ep}" for ep in eps}
    n = 0

    def add(t, kind, ep, label="", sid=-1, step=-1):
        nonlocal n
        events.append(Event(n, round(t, 6), kind, ep, ident[ep], label, sid, step))
        n += 1

    # Benign background (Poisson; bursty via rate modulation windows)
    t = 0.0
    while t < cfg.duration_s:
        rate = cfg.benign_rate
        if cfg.burst_factor > 1.0 and (int(t) % 4 == 0):
            rate *= cfg.burst_factor
        t += rng.expovariate(rate)
        if t < cfg.duration_s:
            add(t, "benign", rng.choice(eps), "service_flow")

    # Labeled multi-step sequences (ground truth for recall)
    sid = 0
    t = rng.expovariate(cfg.sequence_rate) if cfg.sequence_rate else cfg.duration_s
    while t < cfg.duration_s:
        ep = rng.choice(eps)
        steps = SEQ_STEPS[:cfg.sequence_len]
        tt = t
        for i, s in enumerate(steps):
            add(tt, "sequence_step", ep, s, sid, i)
            tt += rng.uniform(0.01, 0.2)
        sid += 1
        t += rng.expovariate(cfg.sequence_rate)

    # Spoof attempts
    t = rng.expovariate(cfg.spoof_rate) if cfg.spoof_rate else cfg.duration_s
    while t < cfg.duration_s:
        add(t, "spoof", rng.choice(eps), rng.choice(SPOOF_TYPES))
        t += rng.expovariate(cfg.spoof_rate)

    # Churn: endpoint restarts, identity re-issued
    t = rng.expovariate(cfg.churn_rate) if cfg.churn_rate else cfg.duration_s
    gen = 0
    while t < cfg.duration_s:
        ep = rng.choice(eps)
        gen += 1
        ident[ep] = f"id-{ep}-g{gen}"
        add(t, "churn", ep, "restart_ip_reuse")
        t += rng.expovariate(cfg.churn_rate)

    events.sort(key=lambda e: e.t)
    for i, e in enumerate(events):
        e.seq_no = i
    return events


def summarize(events: list[Event]) -> dict:
    from collections import Counter
    kinds = Counter(e.kind for e in events)
    seqs = {e.sequence_id for e in events if e.kind == "sequence_step"}
    return {"total": len(events), "by_kind": dict(kinds),
            "sequences": len(seqs),
            "spoof_types": dict(Counter(e.label for e in events if e.kind == "spoof"))}


def write_log(events: list[Event], path: str) -> None:
    with open(path, "w") as f:
        for e in events:
            f.write(json.dumps(asdict(e)) + "\n")


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--duration", type=float, default=10.0)
    p.add_argument("--benign-rate", type=float, default=100.0)
    p.add_argument("--burst-factor", type=float, default=1.0)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--out", default="injection-log.jsonl")
    a = p.parse_args()
    cfg = Config(duration_s=a.duration, benign_rate=a.benign_rate,
                 burst_factor=a.burst_factor, seed=a.seed)
    ev = generate(cfg)
    write_log(ev, a.out)
    print(json.dumps(summarize(ev), indent=2))
    print(f"wrote {a.out}")
