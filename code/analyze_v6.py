#!/usr/bin/env python3
"""Analysis for v6 prospective blocks A/B/C. Frozen affine equations from
protocol (metrics clip(7.21+0.956*idH), export clip(3.68+0.969*idH), H=30s).
Cluster bootstrap by cap x rate condition, 20000 resamples, seed 20261227.
Usage: analyze_v6.py [dir]  (dir holds v6-A.jsonl etc; default script dir)
Writes analysis-v6.json + analysis-v6.md in same dir, prints markdown."""
import json, os, sys, math, random, statistics
from collections import defaultdict

BASE = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
CTR = {"exported":"tetragon_events_exported_total","bpf_missed":"tetragon_bpf_missed_events_total",
"queue_lost":"tetragon_observer_ringbuf_queue_events_lost_total",
"notify":"tetragon_notify_overflowed_events_total",
"ringbuf_recv":"tetragon_observer_ringbuf_events_received_total",
"queue_recv":"tetragon_observer_ringbuf_queue_events_received_total",
"export_failed":"tetragon_events_export_failed_total",
"ratelimit":"tetragon_export_ratelimit_events_dropped_total",
"ringbuf_lost":"tetragon_observer_ringbuf_events_lost_total"}
AFF = {"metrics":(7.21,0.956), "export":(3.68,0.969)}
H = 30.0

def clip(x): return min(100.0, max(0.0, x))
def load(block):
    p = os.path.join(BASE, f"v6-{block}.jsonl")
    if not os.path.exists(p): return []
    return [json.loads(l) for l in open(p) if l.strip()]
def ctr(r,k): return float(r["counter_deltas"][CTR[k]])
def err_stats(errs):
    if not errs: return None
    return {"n":len(errs), "mae_pp":round(statistics.mean(abs(e) for e in errs),3),
            "bias_pp":round(statistics.mean(errs),3),
            "worst_pp":round(max(abs(e) for e in errs),3),
            "rmse_pp":round(math.sqrt(statistics.mean(e*e for e in errs)),3)}

def series_gen(r):
    """per-scrape rows in generator time with counter deltas vs before."""
    off = r.get("gen_start_offset_est") or 0.0
    rows = []
    for s in r.get("series",[]):
        if "counters" not in s: continue
        d = {k: s["counters"][v]-r["counter_before"][v] for k,v in CTR.items()}
        rows.append({"t_gen":round(s["t"]-off,2), "exec":s["exec"], "exit":s["exit"], **d})
    return rows

def confirmed_at(r, tgen):
    c = 0
    for p in r.get("progress",[]):
        if p["t"] <= tgen: c = p["confirmed"]
        else: break
    return c

def identity_at(r, tgen=H, k_msg=3.0, k_exp=2.0, f_exec=1.0):
    rows = [x for x in series_gen(r) if x["t_gen"] <= tgen]
    if not rows: return None
    b = rows[-1]
    true_est = (b["ringbuf_recv"]+b["bpf_missed"])/k_msg
    if true_est <= 0: return None
    return {"t_used":b["t_gen"], "true_est":true_est,
            "identity_metrics_pct": b["exec"]/(f_exec*true_est)*100.0,
            "identity_export_pct": b["exported"]/(k_exp*true_est)*100.0}

def slope(xs, ys):
    if len(xs) < 3: return None
    mx, my = statistics.mean(xs), statistics.mean(ys)
    den = sum((x-mx)**2 for x in xs)
    return sum((x-mx)*(y-my) for x,y in zip(xs,ys))/den if den else None

def cell_common(r):
    conf = float(r["confirmed"]) if r.get("confirmed") else None
    out = {"cell_id":r["cell_id"], "cap":r["cap"], "rate_target":r["rate_target"],
           "duration_target_s":r["duration_target_s"], "rep":r["rep"],
           "attempted":r.get("attempted"), "confirmed":r.get("confirmed"),
           "achieved_rate":r.get("achieved_rate"), "gen_elapsed_s":r.get("gen_elapsed_s"),
           "quiesced":r.get("quiesced"), "drain_s":r.get("drain_s"),
           "cap_changed":r.get("cap_changed"), "disk_free_gb":r.get("disk_free_gb"),
           "wall_start_utc":r.get("wall_start_utc")}
    if conf:
        out["metrics_deadline_pct"] = (r["exec_at_deadline"]/conf*100.0
                                       if r.get("exec_at_deadline") is not None else None)
        out["metrics_quiescence_pct"] = r["exec_quiescence"]/conf*100.0
        out["exit_quiescence_pct"] = r["exit_quiescence"]/conf*100.0
        out["export_deadline_pct"] = (r["exported_delta_at_deadline"]/(2*conf)*100.0
                                      if r.get("exported_delta_at_deadline") is not None else None)
        out["export_quiescence_pct"] = ctr(r,"exported")/(2*conf)*100.0
    rows = series_gen(r)
    for k in ["bpf_missed","queue_lost","notify"]:
        hits = [x["t_gen"] for x in rows if x[k] > 0]
        out[f"onset_{k}_s"] = hits[0] if hits else None
    dur = r["duration_target_s"]
    win = [(x["t_gen"], confirmed_at(r,x["t_gen"])-x["exec"]) for x in rows
           if dur*0.25 <= x["t_gen"] <= (r.get("gen_elapsed_s") or dur)]
    out["backlog_slope_per_s"] = slope([w[0] for w in win],[w[1] for w in win])
    out["backlog_peak"] = max((confirmed_at(r,x["t_gen"])-x["exec"] for x in rows), default=None)
    out["deltas"] = {k:ctr(r,k) for k in CTR}
    return out

def forecast_cells(rows, k_msg=3.0, k_exp=2.0, f_exec=1.0, actual_scale=None):
    """actual_scale: fn(r)->(metrics_actual_pct, export_actual_pct) override (mix)."""
    per = []
    for r in rows:
        c = cell_common(r)
        if actual_scale:
            c["metrics_quiescence_pct"], c["export_quiescence_pct"] = actual_scale(r)
        idh = identity_at(r, H, k_msg, k_exp, f_exec)
        c["identity_H"] = idh
        if idh:
            for tgt, key, act in [("metrics","identity_metrics_pct","metrics_quiescence_pct"),
                                  ("export","identity_export_pct","export_quiescence_pct")]:
                a,b = AFF[tgt]
                pred_aff = clip(a+b*idh[key]); pred_id = clip(idh[key])
                c[f"{tgt}_affine_pred_pct"] = pred_aff
                c[f"{tgt}_identity_pred_pct"] = pred_id
                c[f"{tgt}_affine_err_pp"] = pred_aff-c[act]
                c[f"{tgt}_identity_err_pp"] = pred_id-c[act]
        per.append(c)
    return per

def forecast_summary(per, label):
    out = {}
    for subset_name, subset in [("capped",[c for c in per if c["cap"]!="uncapped"]),
                                ("all",per)]:
        out[subset_name] = {}
        for tgt in ["metrics","export"]:
            sub = [c for c in subset if f"{tgt}_affine_err_pp" in c]
            out[subset_name][tgt] = {
                "affine": err_stats([c[f"{tgt}_affine_err_pp"] for c in sub]),
                "identity": err_stats([c[f"{tgt}_identity_err_pp"] for c in sub])}
            # cluster bootstrap by cap x rate: identity MAE - affine MAE
            clusters = defaultdict(list)
            for c in sub: clusters[(c["cap"],c["rate_target"])].append(c)
            keys = list(clusters)
            if len(keys) >= 2 and sub:
                rng = random.Random(20261227); diffs = []
                for _ in range(20000):
                    sample = []
                    for _ in keys: sample += clusters[rng.choice(keys)]
                    diffs.append(statistics.mean(abs(c[f"{tgt}_identity_err_pp"]) for c in sample)
                                 - statistics.mean(abs(c[f"{tgt}_affine_err_pp"]) for c in sample))
                diffs.sort()
                out[subset_name][tgt]["identity_minus_affine_mae"] = {
                    "point_pp": round(out[subset_name][tgt]["identity"]["mae_pp"]
                                      - out[subset_name][tgt]["affine"]["mae_pp"],3),
                    "ci95_pp": [round(diffs[int(0.025*len(diffs))],3),
                                round(diffs[int(0.975*len(diffs))],3)],
                    "n_clusters": len(keys), "resamples": 20000, "seed": 20261227}
    return out

def mean_ci(vals):
    vals = [v for v in vals if v is not None]
    if not vals: return None
    m = statistics.mean(vals)
    if len(vals) == 1: return {"n":1,"mean":round(m,2)}
    t95 = {2:4.303,3:3.182,4:2.776,5:2.571}.get(len(vals),1.96)
    half = t95*statistics.stdev(vals)/math.sqrt(len(vals))
    return {"n":len(vals),"mean":round(m,2),"ci95":[round(m-half,2),round(m+half,2)],
            "range":[round(min(vals),2),round(max(vals),2)]}

def main():
    res = {"affine_frozen":AFF, "H_s":H}
    md = ["# v6 prospective analysis", ""]
    # ---- A
    A = load("A")
    if A:
        per = forecast_cells(A)
        res["A"] = {"n_cells":len(A), "per_cell":per, "summary":forecast_summary(per,"A")}
        md += [f"## A frozen forecast (n={len(A)})", "",
               "| subset | channel | affine MAE/bias/worst | identity MAE/bias/worst | id-aff MAE [95% cluster-boot] |",
               "|---|---|---|---|---|"]
        for subset in ["capped","all"]:
            for tgt in ["metrics","export"]:
                s = res["A"]["summary"][subset][tgt]
                d = s.get("identity_minus_affine_mae",{})
                md.append(f"| {subset} | {tgt} | {s['affine']['mae_pp']}/{s['affine']['bias_pp']}/{s['affine']['worst_pp']} "
                          f"| {s['identity']['mae_pp']}/{s['identity']['bias_pp']}/{s['identity']['worst_pp']} "
                          f"| {d.get('point_pp')} {d.get('ci95_pp')} |")
        md += ["", "| cell | achieved | metQ% | expQ% | idH met/exp | aff err met/exp | quiesced |",
               "|---|---|---|---|---|---|---|"]
        for c in per:
            idh = c.get("identity_H") or {}
            md.append(f"| {c['cell_id']} | {c['achieved_rate']} | {c['metrics_quiescence_pct']:.2f} | "
                      f"{c['export_quiescence_pct']:.2f} | {idh.get('identity_metrics_pct',float('nan')):.1f}/"
                      f"{idh.get('identity_export_pct',float('nan')):.1f} | "
                      f"{c.get('metrics_affine_err_pp',float('nan')):.2f}/{c.get('export_affine_err_pp',float('nan')):.2f} | {c['quiesced']} |")
        md.append("")
    # ---- B
    B = load("B")
    if B:
        per = [cell_common(r) for r in B]
        for c in per:
            c["achieved_within_10pct"] = bool(c["achieved_rate"] and 1800 <= c["achieved_rate"] <= 2200)
        groups = defaultdict(list)
        for c in per: groups[(c["cap"],c["duration_target_s"])].append(c)
        summ = {}
        md += [f"## B matched-rate duration (n={len(B)}, target 2000/s)", "",
               "| cap | dur s | n | achieved mean | met deadline% | met quiesc% | exp deadline% | exp quiesc% | drain s | backlog slope/s | onsets bpf/queue/notify (median s) |",
               "|---|---|---|---|---|---|---|---|---|---|---|"]
        for key in sorted(groups):
            g = groups[key]
            s = {f: mean_ci([c[f] for c in g]) for f in
                 ["achieved_rate","metrics_deadline_pct","metrics_quiescence_pct",
                  "export_deadline_pct","export_quiescence_pct","drain_s","backlog_slope_per_s"]}
            for k in ["bpf_missed","queue_lost","notify"]:
                vals = [c[f"onset_{k}_s"] for c in g if c[f"onset_{k}_s"] is not None]
                s[f"onset_{k}_median_s"] = round(statistics.median(vals),1) if vals else None
                s[f"onset_{k}_n"] = len(vals)
            s["n_within_10pct"] = sum(c["achieved_within_10pct"] for c in g)
            s["n_quiesced"] = sum(bool(c["quiesced"]) for c in g)
            summ[f"{key[0]}-d{key[1]}"] = s
            def fmt(f): 
                v = s[f]; return f"{v['mean']} {v.get('ci95','')}" if v else "NA"
            md.append(f"| {key[0]} | {key[1]} | {len(g)} | {fmt('achieved_rate')} | {fmt('metrics_deadline_pct')} | "
                      f"{fmt('metrics_quiescence_pct')} | {fmt('export_deadline_pct')} | {fmt('export_quiescence_pct')} | "
                      f"{fmt('drain_s')} | {fmt('backlog_slope_per_s')} | "
                      f"{s['onset_bpf_missed_median_s']}({s['onset_bpf_missed_n']}) / {s['onset_queue_lost_median_s']}({s['onset_queue_lost_n']}) / {s['onset_notify_median_s']}({s['onset_notify_n']}) |")
        md.append("")
        res["B"] = {"n_cells":len(B), "per_cell":per, "summary":summ}
    # ---- C calibration + mix
    Ccal, C = load("Ccal"), load("C")
    if Ccal:
        conf = sum(r["confirmed"] for r in Ccal)
        k_msg = sum(ctr(r,"ringbuf_recv")+ctr(r,"bpf_missed") for r in Ccal)/conf
        k_exp = sum(ctr(r,"exported") for r in Ccal)/conf
        k_exec = sum(r["exec_quiescence"] for r in Ccal)/conf
        k_exit = sum(r["exit_quiescence"] for r in Ccal)/conf
        cal = {"n_cells":len(Ccal), "confirmed":conf, "k_msg_per_unit":k_msg,
               "k_exported_per_unit":k_exp, "k_exec_per_unit":k_exec, "k_exit_per_unit":k_exit,
               "per_cell":[cell_common(r) for r in Ccal],
               "conf_cls_total":[sum((r.get("conf_cls") or [0]*4)[i] for r in Ccal) for i in range(4)]}
        res["Ccal"] = cal
        md += [f"## C calibration (uncapped 500/s, n={len(Ccal)}, confirmed={conf})",
               f"Frozen constants: k_msg={k_msg:.4f}/unit, k_exported={k_exp:.4f}/unit, "
               f"k_exec={k_exec:.4f}/unit, k_exit={k_exit:.4f}/unit; class confirmed {cal['conf_cls_total']}", ""]
        if C:
            def actuals_mix(r):
                conf_r = float(r["confirmed"]); exec_units = (r.get("conf_cls") or [0.5*conf_r])[0]
                return (r["exec_quiescence"]/exec_units*100.0 if exec_units else None,
                        ctr(r,"exported")/(k_exp*conf_r)*100.0)
            per = forecast_cells(C, k_msg=k_msg, k_exp=k_exp, f_exec=k_exec,
                                 actual_scale=actuals_mix)
            for c, r in zip(per, C):
                conf_r = float(r["confirmed"])
                c["k_msg_cell"] = (ctr(r,"ringbuf_recv")+ctr(r,"bpf_missed"))/conf_r
                c["k_exported_cell"] = ctr(r,"exported")/conf_r
                c["k_exec_cell"] = r["exec_quiescence"]/conf_r
                c["k_msg_drift_pct"] = (c["k_msg_cell"]/k_msg-1)*100
                c["k_exported_drift_pct"] = (c["k_exported_cell"]/k_exp-1)*100
                # nowcast identity at quiescence with frozen constants
                true_est = (ctr(r,"ringbuf_recv")+ctr(r,"bpf_missed"))/k_msg
                c["nowcast_metrics_pct"] = r["exec_quiescence"]/(k_exec*true_est)*100
                c["nowcast_export_pct"] = ctr(r,"exported")/(k_exp*true_est)*100
                c["nowcast_metrics_resid_pp"] = c["nowcast_metrics_pct"]-c["metrics_quiescence_pct"]
                c["nowcast_export_resid_pp"] = c["nowcast_export_pct"]-c["export_quiescence_pct"]
                exec_units = (r.get("conf_cls") or [1])[0]
                c["pair_completeness_pct"] = min(r["exec_quiescence"],r["exit_quiescence"])/exec_units*100
                tot_loss = ctr(r,"bpf_missed")+ctr(r,"queue_lost")
                c["stage_share_bpf_pct"] = ctr(r,"bpf_missed")/tot_loss*100 if tot_loss else None
                c["stage_share_queue_pct"] = ctr(r,"queue_lost")/tot_loss*100 if tot_loss else None
                c["conf_cls"] = r.get("conf_cls")
            res["C"] = {"n_cells":len(C), "per_cell":per,
                        "summary":forecast_summary(per,"C"),
                        "nowcast": {"metrics":err_stats([c["nowcast_metrics_resid_pp"] for c in per]),
                                    "export":err_stats([c["nowcast_export_resid_pp"] for c in per])},
                        "drift_k_msg_pct": mean_ci([c["k_msg_drift_pct"] for c in per]),
                        "drift_k_exported_pct": mean_ci([c["k_exported_drift_pct"] for c in per])}
            md += [f"## C workload mix, same VM weaker independence (n={len(C)})",
                   f"Nowcast residual MAE/bias/worst: metrics {res['C']['nowcast']['metrics']}, "
                   f"export {res['C']['nowcast']['export']}; k_msg drift % {res['C']['drift_k_msg_pct']}; "
                   f"k_exported drift % {res['C']['drift_k_exported_pct']}", "",
                   "| cell | achieved | metQ% (exec units) | expQ% (k_exp) | aff err met/exp | nowcast resid met/exp | k_msg drift% | pair% |",
                   "|---|---|---|---|---|---|---|---|"]
            for c in per:
                md.append(f"| {c['cell_id']} | {c['achieved_rate']} | {c['metrics_quiescence_pct']:.2f} | "
                          f"{c['export_quiescence_pct']:.2f} | {c.get('metrics_affine_err_pp',float('nan')):.2f}/"
                          f"{c.get('export_affine_err_pp',float('nan')):.2f} | {c['nowcast_metrics_resid_pp']:.2f}/"
                          f"{c['nowcast_export_resid_pp']:.2f} | {c['k_msg_drift_pct']:.1f} | {c['pair_completeness_pct']:.2f} |")
            md.append("")
    json.dump(res, open(os.path.join(BASE,"analysis-v6.json"),"w"), indent=1, default=str)
    open(os.path.join(BASE,"analysis-v6.md"),"w").write("\n".join(md)+"\n")
    print("\n".join(md))

if __name__ == "__main__":
    main()
