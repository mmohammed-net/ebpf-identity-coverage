#!/usr/bin/env python3
"""Unit tests for harness.py — run: python3 test_harness.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Config, generate, summarize, write_log, SPOOF_TYPES


def test_deterministic():
    a = generate(Config(seed=7))
    b = generate(Config(seed=7))
    assert [(e.t, e.kind, e.label) for e in a] == [(e.t, e.kind, e.label) for e in b]


def test_sorted_and_numbered():
    ev = generate(Config())
    assert [e.t for e in ev] == sorted(e.t for e in ev)
    assert [e.seq_no for e in ev] == list(range(len(ev)))


def test_kinds_and_sequences():
    cfg = Config(duration_s=20.0)
    ev = generate(cfg)
    s = summarize(ev)
    assert s["by_kind"]["benign"] > 500
    assert s["sequences"] > 10
    for sid in {e.sequence_id for e in ev if e.kind == "sequence_step"}:
        steps = [e.step for e in ev if e.sequence_id == sid]
        assert steps == list(range(cfg.sequence_len)), (sid, steps)


def test_spoof_labels_valid():
    ev = generate(Config(duration_s=30.0, spoof_rate=5.0))
    labels = {e.label for e in ev if e.kind == "spoof"}
    assert labels and labels <= set(SPOOF_TYPES)


def test_burst_increases_volume():
    base = len(generate(Config(duration_s=20.0, burst_factor=1.0)))
    burst = len(generate(Config(duration_s=20.0, burst_factor=5.0)))
    assert burst > base


def test_write_log():
    ev = generate(Config(duration_s=2.0))
    with tempfile.NamedTemporaryFile(suffix=".jsonl", delete=False) as f:
        path = f.name
    write_log(ev, path)
    lines = open(path).read().strip().splitlines()
    assert len(lines) == len(ev)
    os.unlink(path)


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("all tests passed")
