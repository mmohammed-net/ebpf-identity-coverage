#!/usr/bin/env python3
"""Experiment 6-7 (Block C): coverage estimator + event-type accounting.

Offline analysis only. Stdlib only (no numpy) for reproducibility.

Estimator summary
-----------------
Stage-accounted nowcast (window-end / quiescence, no fitted parameters;
3 = ringbuf messages per exec lifecycle: clone/exec/exit class,
2 = exported events per lifecycle: exec+exit):

    true_exec_est   = (ringbuf_received + bpf_missed) / 3
    metrics_cov_id  = exec_delivered / true_exec_est
    metrics_cov_ctr = 1 - (bpf_missed + queue_lost) / (ringbuf_received + bpf_missed)
    export_cov_id   = exported / (2 * true_exec_est)

Note queue_lost is a subset of ringbuf_received (queue_received + queue_lost
== ringbuf_received exactly in these data), so it is NOT added to the
denominator. metrics_cov_ctr uses health counters only (no exec numerator).

Early forecast (sustained cells, horizon H=30 s primary, 60 s sensitivity):
features are computed from per-second scrapes at/before H only
(sustained-backlog.csv). Primary model is an affine calibration of the
identity-at-H, eventual = a + b * identity_H, fit on training folds only.
Secondary model is ridge regression (lambda=1.0, standardised features,
clipped to [0,100]) on a small interpretable feature set. Evaluation is
leave-one-rate-out (LORO) and leave-one-cap-out (LOCO); every sustained
cell is predicted exactly once per scheme by a model that never saw its
rate (resp. cap). Baselines: naive 100% (export-counter estimator),
identity-at-H uncalibrated, steady-state slope ratio, and deadline
coverage (ground-truth denominator; not available at H, shown as a
reference bound).

Alerts (per-cell, first fire time in generator-time seconds):
  queue_lost>0, notify>0, notify-rate>5% (trailing 10 s),
  backlog-slope>5% (trailing 30 s proxy-backlog slope / offered slope).
Proxy backlog = true_exec_est_cum - exec_delivered_cum (operator-derived;
the CSV's confirmed-minus-delivered backlog uses ground truth and is
not used as a feature). Thresholds are round numbers; the 30 s backlog
window was selected after inspecting 10/20/30 s variants on these same
cells, so alert precision/recall is descriptive, not held-out.

Accounting (Exp. 7): exec/exit/clone-class-residual breakdown, export
shortfall decomposition, and cpu.stat throttled_usec aggregation.
Clone-class residual = queue_received - exec_delivered - exit_delivered
(no direct clone counter exists; labelled residual, not a clone count).

Outputs: JSON with per-cell predictions, fold metrics, alert outcomes,
accounting tables and throttling aggregation. Printed summary to stdout.
"""
import csv
import json
import math
import os
import statistics
import sys
from collections import defaultdict

GOAL = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RAW = os.path.join(GOAL, "data", "recorded-run")
OUT = os.path.join(RAW, "estimator-2026-12-17.json")

CTR = {
    "exported": "tetragon_events_exported_total",
    "export_failed": "tetragon_events_export_failed_total",
    "ratelimit": "tetragon_export_ratelimit_events_dropped_total",
    "bpf_missed": "tetragon_bpf_missed_events_total",
    "ringbuf_lost": "tetragon_observer_ringbuf_events_lost_total",
    "queue_lost": "tetragon_observer_ringbuf_queue_events_lost_total",
    "ringbuf_recv": "tetragon_observer_ringbuf_events_received_total",
    "queue_recv": "tetragon_observer_ringbuf_queue_events_received_total",
    "notify": "tetragon_notify_overflowed_events_total",
    "msg_op": "tetragon_msg_op_total",
    "cache_fail": "tetragon_event_cache_fetch_failures_total",
}


def load_jsonl(name):
    with open(os.path.join(RAW, name)) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def ctr(row, key):
    return float(row["counter_deltas"][CTR[key]])


def err_stats(errors):
    """errors: list of (pred - actual) in percentage points."""
    if not errors:
        return None
    return {
        "n": len(errors),
        "mae_pp": sum(abs(e) for e in errors) / len(errors),
        "rmse_pp": math.sqrt(sum(e * e for e in errors) / len(errors)),
        "max_abs_pp": max(abs(e) for e in errors),
        "bias_pp": sum(errors) / len(errors),
    }


def clip100(x):
    return min(100.0, max(0.0, x))


# ---------------------------------------------------------------- cells
def normalise(row, dataset):
    execq = row.get("exec_quiescence", row.get("exec_matched_quiescence"))
    exitq = row.get("exit_quiescence", row.get("exit_matched_quiescence"))
    return {
        "dataset": dataset,
        "stage": row["stage"],
        "cap": row["cap"],
        "rate_target": row.get("rate_target"),
        "rep": row["rep"],
        "confirmed": float(row["confirmed"]),
        "exec_q": float(execq),
        "exit_q": float(exitq),
        "exec_deadline": row.get("exec_at_deadline"),
        "gen_elapsed_s": row.get("gen_elapsed_s"),
        "quiescence_offset_s": row.get("quiescence_offset_s"),
        "achieved_rate": row.get("achieved_rate"),
        "counters": {k: ctr(row, k) for k in CTR},
        "cpu_delta": row.get("cpu_stat_delta") or {},
    }


def actuals(cell):
    conf = cell["confirmed"]
    return {
        "metrics_cov_pct": cell["exec_q"] / conf * 100.0,
        "exit_cov_pct": cell["exit_q"] / conf * 100.0,
        "export_cov_pct": cell["counters"]["exported"] / (2.0 * conf) * 100.0,
    }


def nowcast(cell):
    c = cell["counters"]
    true_est = (c["ringbuf_recv"] + c["bpf_missed"]) / 3.0
    return {
        "true_exec_est": true_est,
        "msgs_per_confirmed": (c["ringbuf_recv"] + c["bpf_missed"]) / cell["confirmed"],
        "metrics_cov_identity_pct": cell["exec_q"] / true_est * 100.0,
        "metrics_cov_counteronly_pct": (
            1.0 - (c["bpf_missed"] + c["queue_lost"]) / (c["ringbuf_recv"] + c["bpf_missed"])
        ) * 100.0,
        "export_cov_identity_pct": c["exported"] / (2.0 * true_est) * 100.0,
        "export_cov_conditional_pct": (
            c["exported"] / (c["exported"] + c["notify"]) * 100.0
            if c["exported"] + c["notify"] > 0 else 100.0
        ),
        "naive_pct": 100.0,
    }


# ------------------------------------------------------- linear algebra
def solve(A, b):
    """Gaussian elimination with partial pivoting (small dense systems)."""
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12:
            raise ValueError("singular system")
        M[col], M[piv] = M[piv], M[col]
        for r in range(n):
            if r != col:
                f = M[r][col] / M[col][col]
                for cc in range(col, n + 1):
                    M[r][cc] -= f * M[col][cc]
    return [M[i][n] / M[i][i] for i in range(n)]


def fit_affine(xs, ys):
    n = len(xs)
    mx, my = statistics.mean(xs), statistics.mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx else 0.0
    return my - b * mx, b


def fit_ridge(X, Y, lam=1.0):
    """Standardised ridge with intercept = train mean. Returns predictor."""
    k = len(X[0])
    mu = [statistics.mean(col) for col in zip(*X)]
    sd = []
    for j, col in enumerate(zip(*X)):
        s = statistics.pstdev(col)
        sd.append(s if s > 0 else 1.0)
    ybar = statistics.mean(Y)
    Z = [[(x[j] - mu[j]) / sd[j] for j in range(k)] for x in X]
    A = [[sum(z[i] * z[j] for z in Z) + (lam if i == j else 0.0)
          for j in range(k)] for i in range(k)]
    rhs = [sum(z[i] * (y - ybar) for z, y in zip(Z, Y)) for i in range(k)]
    beta = solve(A, rhs)

    def predict(x):
        return clip100(ybar + sum(beta[j] * (x[j] - mu[j]) / sd[j] for j in range(k)))

    return predict, {"mu": mu, "sd": sd, "beta_std": beta, "ybar": ybar, "lambda": lam}


# ------------------------------------------------- per-second features
def load_backlog():
    groups = defaultdict(list)
    with open(os.path.join(RAW, "sustained-backlog.csv")) as fh:
        for r in csv.DictReader(fh):
            key = (r["stage"], r["cap"], r["rate_target"], r["rep"])
            groups[key].append({k: (float(v) if v not in ("", None) else None)
                                for k, v in r.items()
                                if k not in ("stage", "cap")})
    for key in groups:
        groups[key].sort(key=lambda r: r["t_gen_s"])
    return groups


def cell_key(cell):
    rate = "" if cell["rate_target"] is None else str(cell["rate_target"])
    return (cell["stage"], cell["cap"], rate, str(cell["rep"]))


def at(series, t):
    cand = [r for r in series if r["t_gen_s"] <= t]
    return cand[-1] if cand else None


def slope(series, t, field, win=20.0):
    a, b = at(series, t - win), at(series, t)
    if a is None or b is None or b["t_gen_s"] == a["t_gen_s"]:
        return None
    return (b[field] - a[field]) / (b["t_gen_s"] - a["t_gen_s"])


def horizon_features(series, H):
    """Operator-available features from scrapes at/before horizon H (gen-time s)."""
    b = at(series, H)
    true_est = (b["ringbuf_recv"] + b["bpf_missed"]) / 3.0
    offered_slope = (slope(series, H, "ringbuf_recv") + slope(series, H, "bpf_missed")) / 3.0
    return {
        "t_used_s": b["t_gen_s"],
        "true_exec_est_cum": true_est,
        "offered_slope_per_s": offered_slope,
        "identity_metrics_pct": b["delivered_exec_cum"] / true_est * 100.0,
        "identity_export_pct": b["exported"] / (2.0 * true_est) * 100.0,
        "ss_metrics_pct": slope(series, H, "delivered_exec_cum") / offered_slope * 100.0,
        "ss_export_pct": slope(series, H, "exported") / (2.0 * offered_slope) * 100.0,
        "queue_lost_frac_pct": b["queue_lost"] / (b["ringbuf_recv"] + b["bpf_missed"]) * 100.0,
        "notify_frac_pct": b["notify"] / (2.0 * true_est) * 100.0,
        "bpf_frac_pct": b["bpf_missed"] / (b["ringbuf_recv"] + b["bpf_missed"]) * 100.0,
        "proxy_backlog": true_est - b["delivered_exec_cum"],
        # Counter-only identity at H: an upper bracket early on, because
        # queue_lost is counted only when backlog is actually dropped,
        # whereas identity_metrics_pct is a lower bracket (backlog not
        # yet delivered). They converge at quiescence.
        "counteronly_metrics_at_H_pct": (
            1.0 - (b["bpf_missed"] + b["queue_lost"])
            / (b["ringbuf_recv"] + b["bpf_missed"])) * 100.0,
        "log10_offered_slope": math.log10(offered_slope),
    }


RIDGE_KEYS = {
    "metrics": ["identity_metrics_pct", "ss_metrics_pct", "queue_lost_frac_pct",
                "log10_offered_slope"],
    "export": ["identity_export_pct", "ss_export_pct", "log10_offered_slope"],
}
IDENTITY_KEY = {"metrics": "identity_metrics_pct", "export": "identity_export_pct"}
SS_KEY = {"metrics": "ss_metrics_pct", "export": "ss_export_pct"}
ACTUAL_KEY = {"metrics": "metrics_cov_pct", "export": "export_cov_pct"}


def forecast_eval(sustained, backlog, H):
    data = []
    for cell in sustained:
        feats = horizon_features(backlog[cell_key(cell)], H)
        data.append({"cell": cell, "feats": feats, "actual": actuals(cell)})
    out = {"horizon_s": H, "per_cell": [], "schemes": {}}
    # baselines over all sustained cells (no training involved)
    for target in ("metrics", "export"):
        y = [d["actual"][ACTUAL_KEY[target]] for d in data]
        base = {
            "naive100": err_stats([100.0 - v for v in y]),
            "identity_at_H": err_stats(
                [d["feats"][IDENTITY_KEY[target]] - v for d, v in zip(data, y)]),
            "steady_state_slope": err_stats(
                [d["feats"][SS_KEY[target]] - v for d, v in zip(data, y)]),
        }
        if target == "metrics":
            base["counteronly_at_H"] = err_stats(
                [d["feats"]["counteronly_metrics_at_H_pct"] - v
                 for d, v in zip(data, y)])
        if target == "metrics":
            base["deadline_coverage_gt"] = err_stats(
                [d["cell"]["exec_deadline"] / d["cell"]["confirmed"] * 100.0 - v
                 for d, v in zip(data, y)])
        out.setdefault("baselines", {})[target] = base
    for scheme, group_of in (("leave_one_rate_out", lambda c: c["rate_target"]),
                             ("leave_one_cap_out", lambda c: c["cap"])):
        groups = sorted({group_of(d["cell"]) for d in data}, key=str)
        scheme_out = {}
        for target in ("metrics", "export"):
            preds = {}  # id(cell) -> record
            fold_info = {}
            for grp in groups:
                train = [d for d in data if group_of(d["cell"]) != grp]
                test = [d for d in data if group_of(d["cell"]) == grp]
                a, b = fit_affine([d["feats"][IDENTITY_KEY[target]] for d in train],
                                  [d["actual"][ACTUAL_KEY[target]] for d in train])
                ridge, ridge_info = fit_ridge(
                    [[d["feats"][k] for k in RIDGE_KEYS[target]] for d in train],
                    [d["actual"][ACTUAL_KEY[target]] for d in train])
                fold_info[str(grp)] = {"affine_a": a, "affine_b": b,
                                       "ridge": ridge_info,
                                       "ridge_keys": RIDGE_KEYS[target],
                                       "n_train": len(train), "n_test": len(test)}
                for d in test:
                    preds[id(d["cell"])] = {
                        "group": str(grp),
                        "actual_pct": d["actual"][ACTUAL_KEY[target]],
                        "affine_pred_pct": clip100(a + b * d["feats"][IDENTITY_KEY[target]]),
                        "ridge_pred_pct": ridge([d["feats"][k] for k in RIDGE_KEYS[target]]),
                    }
            scheme_out[target] = {"folds": fold_info}
            for model in ("affine", "ridge"):
                scheme_out[target][model] = err_stats(
                    [p[f"{model}_pred_pct"] - p["actual_pct"] for p in preds.values()])
                scheme_out[target][model + "_by_fold"] = {
                    grp: err_stats([p[f"{model}_pred_pct"] - p["actual_pct"]
                                    for p in preds.values() if p["group"] == grp])
                    for grp in map(str, groups)}
            scheme_out[target]["predictions"] = [
                {"cap": d["cell"]["cap"], "rate_target": d["cell"]["rate_target"],
                 "rep": d["cell"]["rep"], **preds[id(d["cell"])]} for d in data]
        out["schemes"][scheme] = scheme_out
    out["per_cell"] = [
        {"cap": d["cell"]["cap"], "rate_target": d["cell"]["rate_target"],
         "rep": d["cell"]["rep"], "actual": d["actual"], "feats": d["feats"]}
        for d in data]
    return out


# ---------------------------------------------------------------- alerts
def _trailing(series, t, win):
    a = min(series, key=lambda r: abs(r["t_gen_s"] - (t - win)))
    if abs(a["t_gen_s"] - (t - win)) > 1.5:
        return None
    return a


def _offered_slope(a, b):
    dt = b["t_gen_s"] - a["t_gen_s"]
    return ((b["ringbuf_recv"] + b["bpf_missed"])
            - (a["ringbuf_recv"] + a["bpf_missed"])) / 3.0 / dt


def fire_queue(series):
    for r in series:
        if r["queue_lost"] > 0:
            return r["t_gen_s"]
    return None


def fire_notify(series):
    for r in series:
        if r["notify"] > 0:
            return r["t_gen_s"]
    return None


def fire_notify_rate(series, frac=0.05, win=10.0):
    for r in series:
        t = r["t_gen_s"]
        if t < win:
            continue
        a = _trailing(series, t, win)
        if a is None:
            continue
        offered = _offered_slope(a, r)
        rate = (r["notify"] - a["notify"]) / (t - a["t_gen_s"])
        if offered > 100 and rate / (2.0 * offered) > frac:
            return t
    return None


def fire_backlog_slope(series, frac=0.05, win=30.0):
    for r in series:
        t = r["t_gen_s"]
        if t < win:
            continue
        a = _trailing(series, t, win)
        if a is None:
            continue
        offered = _offered_slope(a, r)
        backlog_now = (r["ringbuf_recv"] + r["bpf_missed"]) / 3.0 - r["delivered_exec_cum"]
        backlog_then = (a["ringbuf_recv"] + a["bpf_missed"]) / 3.0 - a["delivered_exec_cum"]
        slope_bl = (backlog_now - backlog_then) / (t - a["t_gen_s"])
        if offered > 100 and slope_bl / offered > frac:
            return t
    return None


ALERT_RULES = {
    "queue_lost_gt0": fire_queue,
    "notify_gt0": fire_notify,
    "notify_rate_gt5pct_10s": fire_notify_rate,
    "backlog_slope_gt5pct_30s": fire_backlog_slope,
    "queue_or_backlog30": lambda s: min(
        [t for t in (fire_queue(s), fire_backlog_slope(s)) if t is not None],
        default=None),
}


def alert_eval(cells, backlog):
    """cells: sustained+burst (per-second series available)."""
    per_cell = []
    for cell in cells:
        series = backlog[cell_key(cell)]
        act = actuals(cell)
        per_cell.append({
            "dataset": cell["dataset"], "cap": cell["cap"],
            "rate_target": cell["rate_target"], "rep": cell["rep"],
            "gen_elapsed_s": cell["gen_elapsed_s"],
            "metrics_loss_pct": 100.0 - act["metrics_cov_pct"],
            "export_loss_pct": 100.0 - act["export_cov_pct"],
            "fire_t_gen_s": {name: fn(series) for name, fn in ALERT_RULES.items()},
        })
    summary = {}
    for dataset in ("sustained", "burst"):
        subset = [p for p in per_cell if p["dataset"] == dataset]
        summary[dataset] = {}
        for target in ("metrics", "export"):
            for thr in (5.0, 20.0):
                entry = {}
                for rule in ALERT_RULES:
                    tp = fp = fn = tn = 0
                    leads, fires = [], []
                    for p in subset:
                        pos = p[f"{target}_loss_pct"] > thr
                        fired = p["fire_t_gen_s"][rule] is not None
                        tp += pos and fired
                        fp += (not pos) and fired
                        fn += pos and not fired
                        tn += (not pos) and not fired
                        if fired:
                            fires.append(p["fire_t_gen_s"][rule])
                        if pos and fired:
                            leads.append(p["gen_elapsed_s"] - p["fire_t_gen_s"][rule])
                    entry[rule] = {
                        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
                        "precision": tp / (tp + fp) if tp + fp else None,
                        "recall": tp / (tp + fn) if tp + fn else None,
                        "fire_t_median_s": statistics.median(fires) if fires else None,
                        "fire_t_range_s": [min(fires), max(fires)] if fires else None,
                        "lead_to_gen_end_median_s": (
                            statistics.median(leads) if leads else None),
                        "lead_to_gen_end_range_s": (
                            [min(leads), max(leads)] if leads else None),
                    }
                summary[dataset][f"{target}_loss_gt{int(thr)}pct"] = entry
    return {"per_cell": per_cell, "summary": summary}


# ------------------------------------------------------------- accounting
def accounting(cells):
    groups = defaultdict(list)
    for cell in cells:
        groups[(cell["dataset"], cell["cap"], cell["rate_target"])].append(cell)
    pooled = []
    for (dataset, cap, rate), rs in sorted(groups.items(), key=str):
        conf = sum(r["confirmed"] for r in rs)
        execq = sum(r["exec_q"] for r in rs)
        exitq = sum(r["exit_q"] for r in rs)
        s = {k: sum(r["counters"][k] for r in rs) for k in CTR}
        clone_resid = s["queue_recv"] - execq - exitq
        exec_loss, exit_loss = conf - execq, conf - exitq
        export_shortfall = 2.0 * conf - s["exported"]
        pooled.append({
            "dataset": dataset, "cap": cap, "rate_target": rate,
            "n_reps": len(rs), "confirmed": conf,
            "exec_cov_pct": execq / conf * 100.0,
            "exit_cov_pct": exitq / conf * 100.0,
            "clone_class_residual_per_confirmed": clone_resid / conf,
            "clone_class_residual_cov_pct_if_one_per_lifecycle": clone_resid / conf * 100.0,
            "msgs_per_confirmed_rb_plus_bpf": (s["ringbuf_recv"] + s["bpf_missed"]) / conf,
            "ringbuf_minus_queue_recv_minus_queue_lost":
                s["ringbuf_recv"] - s["queue_recv"] - s["queue_lost"],
            "msg_op_minus_queue_recv": s["msg_op"] - s["queue_recv"],
            "exec_loss": exec_loss,
            "bpf_missed": s["bpf_missed"], "queue_lost": s["queue_lost"],
            "notify": s["notify"], "exported": s["exported"],
            "bpf_plus_queue_over_3": (s["bpf_missed"] + s["queue_lost"]) / 3.0,
            "exec_loss_minus_bpf_queue_over_3_pp":
                (exec_loss - (s["bpf_missed"] + s["queue_lost"]) / 3.0) / conf * 100.0,
            "bpf_share_of_exec_loss_pct": (
                s["bpf_missed"] / 3.0 / exec_loss * 100.0 if exec_loss else None),
            "queue_share_of_exec_loss_pct": (
                s["queue_lost"] / 3.0 / exec_loss * 100.0 if exec_loss else None),
            "export_cov_pct": s["exported"] / (2.0 * conf) * 100.0,
            "export_shortfall": export_shortfall,
            "export_shortfall_over_2x_exec_loss": (
                export_shortfall / (2.0 * exec_loss) if exec_loss else None),
            "export_decomp_exec_exit_loss": exec_loss + exit_loss,
            "export_decomp_notify": s["notify"],
            "export_decomp_residual":
                export_shortfall - (exec_loss + exit_loss) - s["notify"],
            "exported_plus_notify_minus_exec_exit":
                s["exported"] + s["notify"] - execq - exitq,
            "queue_recv_minus_exported_notify_per_confirmed":
                (s["queue_recv"] - s["exported"] - s["notify"]) / conf,
            "export_failed": s["export_failed"], "ratelimit": s["ratelimit"],
            "ringbuf_lost": s["ringbuf_lost"], "cache_fail": s["cache_fail"],
        })
    return pooled


def throttling(cells):
    groups = defaultdict(list)
    for cell in cells:
        if cell["cpu_delta"]:
            groups[(cell["dataset"], cell["cap"], cell["rate_target"])].append(cell)
    out = []
    for (dataset, cap, rate), rs in sorted(groups.items(), key=str):
        per_rep = []
        for r in rs:
            d = r["cpu_delta"]
            per_rep.append({
                "rep": r["rep"],
                "throttled_s": d.get("throttled_usec", 0) / 1e6,
                "nr_periods": d.get("nr_periods"),
                "nr_throttled": d.get("nr_throttled"),
                "usage_cpu_s": d.get("usage_usec", 0) / 1e6,
                "gen_elapsed_s": r["gen_elapsed_s"],
                "window_wall_s_quiescence_offset": r["quiescence_offset_s"],
            })
        out.append({
            "dataset": dataset, "cap": cap, "rate_target": rate,
            "n_reps": len(rs),
            "throttled_s_pooled_sum_over_reps": sum(p["throttled_s"] for p in per_rep),
            "throttled_s_per_rep": [p["throttled_s"] for p in per_rep],
            "throttled_over_window_wall_per_rep": [
                p["throttled_s"] / p["window_wall_s_quiescence_offset"]
                if p["window_wall_s_quiescence_offset"] else None for p in per_rep],
            "nr_periods_per_rep": [p["nr_periods"] for p in per_rep],
            "nr_throttled_per_rep": [p["nr_throttled"] for p in per_rep],
            "usage_cpu_s_per_rep": [p["usage_cpu_s"] for p in per_rep],
            "gen_elapsed_s_per_rep": [p["gen_elapsed_s"] for p in per_rep],
            "window_wall_s_per_rep": [p["window_wall_s_quiescence_offset"]
                                      for p in per_rep],
            "per_rep": per_rep,
        })
    return out


# ------------------------------------------------------------------ main
def main():
    sus_raw = load_jsonl("sustained-2026-12-17.jsonl")
    ctl_raw = load_jsonl("controlled-telemetry.jsonl")
    sustained = [normalise(r, "sustained") for r in sus_raw if r["stage"] == "sustained"]
    burst = [normalise(r, "burst") for r in sus_raw if r["stage"] == "burst"]
    controlled = [normalise(r, "controlled") for r in ctl_raw
                  if r["stage"] == "controlled_rate"]
    backlog = load_backlog()

    result = {
        "meta": {
            "experiment": "Block C experiments 6-7: coverage estimator + "
                          "event-type accounting (offline, 2026-12-17 data)",
            "n_cells": {"sustained": len(sustained), "burst": len(burst),
                        "controlled_rate": len(controlled)},
            "notes": [
                "Nowcast identity has no fitted parameters (structural 3/2).",
                "Early-forecast affine/ridge are fit on training folds only "
                "(leave-one-rate-out / leave-one-cap-out over 21 sustained cells).",
                "Alert thresholds are round numbers evaluated descriptively on "
                "the same cells (30 s backlog window chosen after variant "
                "inspection); not held-out.",
                "Restart cells (Exp. 4) excluded from estimator: counters reset "
                "across pod replacement. Sequence cells (Exp. 5) used only as "
                "an identity cross-check in the report text, not in fitting.",
            ],
        }
    }

    # ---- nowcast evaluation per dataset
    nowcast_out = {}
    for name, cells in (("sustained", sustained), ("burst", burst),
                        ("controlled", controlled),
                        ("all94", sustained + burst + controlled)):
        entry = {"per_cell": []}
        for cell in cells:
            entry["per_cell"].append({
                "dataset": cell["dataset"], "cap": cell["cap"],
                "rate_target": cell["rate_target"], "rep": cell["rep"],
                "actual": actuals(cell), "nowcast": nowcast(cell)})
        for target, models in (
                ("metrics", ["metrics_cov_identity_pct",
                             "metrics_cov_counteronly_pct", "naive_pct"]),
                ("export", ["export_cov_identity_pct",
                            "export_cov_conditional_pct", "naive_pct"])):
            entry[target] = {
                m: err_stats([p["nowcast"][m] - p["actual"][ACTUAL_KEY[target]]
                              for p in entry["per_cell"]]) for m in models}
            if target == "metrics":
                entry[target]["deadline_coverage_gt"] = err_stats([
                    c["exec_deadline"] / c["confirmed"] * 100.0
                    - actuals(c)["metrics_cov_pct"] for c in cells])
        nowcast_out[name] = entry
    result["nowcast"] = nowcast_out

    # ---- early forecast
    result["forecast"] = {f"H{H}": forecast_eval(sustained, backlog, H)
                          for H in (30, 60)}

    # ---- alerts (sustained + burst per-second; controlled final counters)
    result["alerts"] = alert_eval(sustained + burst, backlog)
    result["alerts"]["controlled_final_counter_check"] = {
        "n_cells": len(controlled),
        "queue_lost_gt0_cells": sum(1 for c in controlled
                                    if c["counters"]["queue_lost"] > 0),
        "notify_gt0_cells": sum(1 for c in controlled
                                if c["counters"]["notify"] > 0),
        "metrics_loss_gt5pct_cells": sum(
            1 for c in controlled if 100.0 - actuals(c)["metrics_cov_pct"] > 5),
        "metrics_loss_gt20pct_cells": sum(
            1 for c in controlled if 100.0 - actuals(c)["metrics_cov_pct"] > 20),
        "max_metrics_loss_pct": max(100.0 - actuals(c)["metrics_cov_pct"]
                                    for c in controlled),
    }

    # ---- accounting + throttling
    result["accounting_pooled"] = accounting(sustained + burst + controlled)
    result["throttling"] = throttling(sustained + burst + controlled)

    # ---- Exp.5 identity cross-check (bg + sequence steps)
    exp5 = []
    for r in load_jsonl("host-restart-seq-2026-12-17.jsonl"):
        if r["stage"] != "exp5_sequence":
            continue
        conf = float(r["bg_confirmed"] + r["seq_confirmed"])
        execq = float(r["metrics_bg_exec"] + sum(r["metrics_step_exec"]))
        c = {k: ctr(r, k) for k in CTR}
        true_est = (c["ringbuf_recv"] + c["bpf_missed"]) / 3.0
        exp5.append({
            "cap": r["cap"], "rep": r["rep"], "confirmed_bg_plus_seq": conf,
            "exec_cov_pct": execq / conf * 100.0,
            "metrics_cov_identity_pct": execq / true_est * 100.0,
            "metrics_cov_counteronly_pct":
                (1 - (c["bpf_missed"] + c["queue_lost"])
                 / (c["ringbuf_recv"] + c["bpf_missed"])) * 100.0,
            "export_cov_pct": c["exported"] / (2 * conf) * 100.0,
            "export_cov_identity_pct": c["exported"] / (2 * true_est) * 100.0,
            "msgs_per_confirmed": (c["ringbuf_recv"] + c["bpf_missed"]) / conf,
        })
    result["exp5_identity_crosscheck"] = {
        "per_cell": exp5,
        "metrics_counteronly": err_stats(
            [p["metrics_cov_counteronly_pct"] - p["exec_cov_pct"] for p in exp5]),
        "metrics_identity": err_stats(
            [p["metrics_cov_identity_pct"] - p["exec_cov_pct"] for p in exp5]),
        "export_identity": err_stats(
            [p["export_cov_identity_pct"] - p["export_cov_pct"] for p in exp5]),
    }

    with open(OUT, "w") as fh:
        json.dump(result, fh, indent=1)
    print(f"wrote {OUT}")

    # ---- printed headline summary
    def fmt(s):
        return (f"MAE {s['mae_pp']:.2f} RMSE {s['rmse_pp']:.2f} "
                f"max {s['max_abs_pp']:.2f} bias {s['bias_pp']:+.2f} pp (n={s['n']})")

    print("\n== Nowcast identity (quiescence) ==")
    for name in ("sustained", "burst", "controlled", "all94"):
        e = nowcast_out[name]
        print(f"{name:11s} metrics counteronly {fmt(e['metrics']['metrics_cov_counteronly_pct'])}")
        print(f"{name:11s} metrics identity    {fmt(e['metrics']['metrics_cov_identity_pct'])}")
        print(f"{name:11s} export  identity    {fmt(e['export']['export_cov_identity_pct'])}")
        print(f"{name:11s} metrics naive100    {fmt(e['metrics']['naive_pct'])}")
        print(f"{name:11s} export  naive100    {fmt(e['export']['naive_pct'])}")
        print(f"{name:11s} export  conditional {fmt(e['export']['export_cov_conditional_pct'])}")
        print(f"{name:11s} metrics deadlineGT  {fmt(e['metrics']['deadline_coverage_gt'])}")

    for H in (30, 60):
        f = result["forecast"][f"H{H}"]
        print(f"\n== Early forecast H={H}s (sustained, held-out) ==")
        for target in ("metrics", "export"):
            print(f"{target} baseline identity_at_H {fmt(f['baselines'][target]['identity_at_H'])}")
            print(f"{target} baseline steady_state  {fmt(f['baselines'][target]['steady_state_slope'])}")
            print(f"{target} baseline naive100      {fmt(f['baselines'][target]['naive100'])}")
            for scheme in ("leave_one_rate_out", "leave_one_cap_out"):
                for model in ("affine", "ridge"):
                    print(f"{target} {scheme:20s} {model:6s} "
                          f"{fmt(f['schemes'][scheme][target][model])}")

    print("\n== Alerts (sustained) ==")
    for key, entry in result["alerts"]["summary"]["sustained"].items():
        for rule, v in entry.items():
            print(f"{key:24s} {rule:28s} TP{v['tp']} FP{v['fp']} FN{v['fn']} TN{v['tn']} "
                  f"prec {v['precision']} rec {v['recall']} "
                  f"fire_med {v['fire_t_median_s']} lead_med {v['lead_to_gen_end_median_s']}")
    print("\n== Alerts (burst, metrics loss>5: no positives) ==")
    for rule, v in result["alerts"]["summary"]["burst"]["metrics_loss_gt5pct"].items():
        print(f"{rule:28s} FP{v['fp']} TN{v['tn']} fire_med {v['fire_t_median_s']}")
    print("controlled final-counter check:",
          result["alerts"]["controlled_final_counter_check"])
    print("\nexp5 crosscheck:", result["exp5_identity_crosscheck"]["metrics_counteronly"],
          result["exp5_identity_crosscheck"]["export_identity"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
