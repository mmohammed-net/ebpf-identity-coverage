import json,csv,statistics,math,os
BASE=os.path.expanduser(".")
rows=[json.loads(l) for l in open(f"{BASE}/sustained-2026-12-17.jsonl")]
SHORT={"bpf_missed":"tetragon_bpf_missed_events_total","queue_lost":"tetragon_observer_ringbuf_queue_events_lost_total",
"notify":"tetragon_notify_overflowed_events_total","ringbuf_recv":"tetragon_observer_ringbuf_events_received_total",
"queue_recv":"tetragon_observer_ringbuf_queue_events_received_total","exported":"tetragon_events_exported_total",
"export_failed":"tetragon_events_export_failed_total","ratelimit":"tetragon_export_ratelimit_events_dropped_total",
"ringbuf_lost":"tetragon_observer_ringbuf_events_lost_total","cache_fail":"tetragon_event_cache_fetch_failures_total"}
def confirmed_at(r,tgen):
    # step from progress (gen elapsed t)
    c=0
    for p in r["progress"]:
        if p["t"]<=tgen: c=p["confirmed"]
        else: break
    return c
def slope(xs,ys):
    if len(xs)<3: return None
    mx,my=statistics.mean(xs),statistics.mean(ys)
    den=sum((x-mx)**2 for x in xs)
    return sum((x-mx)*(y-my) for x,y in zip(xs,ys))/den if den else None
# backlog CSV (sustained + burst, per scrape ~1s)
csvpath=f"{BASE}/sustained-backlog.csv"
cell_stats=[]
with open(csvpath,"w",newline="") as f:
    w=csv.writer(f)
    w.writerow(["stage","cap","rate_target","rep","t_gen_s","confirmed_cum","delivered_exec_cum","backlog",
                "exit_cum"]+list(SHORT.keys())+["throttled_usec_delta","nr_throttled_delta","usage_usec_delta"])
    for r in rows:
        off=r["gen_start_offset_est"] or 0
        pts=[]
        for s in r["series"]:
            if "exec" not in s: continue
            tgen=round(s["t"]-off,2)
            conf=confirmed_at(r,tgen)
            backlog=conf-s["exec"]
            deltas={k:s["counters"][v]-r["counter_before"][v] for k,v in SHORT.items()}
            cpu=s.get("cpu",{})
            thr=cpu.get("throttled_usec",0)-r["cpu_stat_before"].get("throttled_usec",0) if cpu else ""
            nthr=cpu.get("nr_throttled",0)-r["cpu_stat_before"].get("nr_throttled",0) if cpu else ""
            use=cpu.get("usage_usec",0)-r["cpu_stat_before"].get("usage_usec",0) if cpu else ""
            w.writerow([r["stage"],r["cap"],r["rate_target"],r["rep"],tgen,conf,int(s["exec"]),int(backlog),int(s["exit"])]
                       +[int(deltas[k]) for k in SHORT]+[thr,nthr,use])
            pts.append({"t":tgen,"conf":conf,"exec":s["exec"],"backlog":backlog,**deltas})
        # per-cell stats
        gen_end=r["gen_elapsed_s"]
        during=[p for p in pts if 0<=p["t"]<=gen_end]
        peak=max((p["backlog"] for p in pts),default=0)
        peak_t=max(pts,key=lambda p:p["backlog"])["t"] if pts else None
        win=[p for p in during if 30<=p["t"]<=min(170,gen_end)]
        onset={}
        for k in ["bpf_missed","queue_lost","notify"]:
            hits=[p["t"] for p in pts if p[k]>0]
            onset[k]=hits[0] if hits else None
        backlog_1k=[p["t"] for p in pts if p["backlog"]>1000]
        cell_stats.append({
            "stage":r["stage"],"cap":r["cap"],"rate":r["rate_target"],"rep":r["rep"],
            "confirmed":r["confirmed"],"attempted":r["attempted"],"achieved":r["achieved_rate"],
            "gen_elapsed":gen_end,
            "deadline_pct":100*r["exec_at_deadline"]/r["confirmed"],
            "plus5_pct":100*r["exec_at_deadline_plus5"]/r["confirmed"] if r["exec_at_deadline_plus5"] else None,
            "plus30_pct":100*r["exec_at_deadline_plus30"]/r["confirmed"] if r.get("exec_at_deadline_plus30") else None,
            "quiesc_pct":100*r["exec_quiescence"]/r["confirmed"],
            "exit_quiesc_pct":100*r["exit_quiescence"]/r["confirmed"],
            "drain_s":r["drain_s"],"quiesced":r["quiesced"],
            "backlog_peak":peak,"backlog_peak_t":peak_t,
            "backlog_slope_30_170":slope([p["t"] for p in win],[p["backlog"] for p in win]),
            "exec_slope_30_170":slope([p["t"] for p in win],[p["exec"] for p in win]),
            "exported_slope_30_170":slope([p["t"] for p in win],[p["exported"] for p in win]),
            "onset":onset,"backlog_gt1000_t":backlog_1k[0] if backlog_1k else None,
            "deltas":{k:r["counter_deltas"][v] for k,v in SHORT.items()},
            "cpu_delta":r["cpu_stat_delta"],
            "scrape_errors":sum(1 for s in r["series"] if "scrape_error" in s),
            "n_scrapes":len(r["series"]),
        })
json.dump(cell_stats,open(f"{BASE}/sustained-cell-stats.json","w"),indent=1)
# group summaries
from collections import defaultdict
groups=defaultdict(list)
for c in cell_stats: groups[(c["stage"],c["cap"],c["rate"])].append(c)
T95={1:12.706,2:4.303,3:3.182,4:2.776}
for key in sorted(groups,key=lambda k:(k[0],k[1],k[2] or 0)):
    g=groups[key]; n=len(g)
    def ms(field):
        vals=[c[field] for c in g if c[field] is not None]
        if not vals: return "NA"
        m=statistics.mean(vals)
        if len(vals)>1:
            sd=statistics.stdev(vals); half=T95.get(len(vals)-1,1.96)*sd/math.sqrt(len(vals))
            return f"{m:.2f} [{m-half:.2f},{m+half:.2f}] range {min(vals):.2f}-{max(vals):.2f}"
        return f"{m:.2f} (n=1)"
    print("\n",key,"n=",n,"confirmed/rep",g[0]["confirmed"],"achieved",[c["achieved"] for c in g])
    for fld in ["deadline_pct","plus5_pct","plus30_pct","quiesc_pct","exit_quiesc_pct","drain_s","backlog_peak","backlog_slope_30_170","exec_slope_30_170","exported_slope_30_170"]:
        print(" ",fld,ms(fld))
    print("  onset bpf/queue/notify",[(c["onset"]["bpf_missed"],c["onset"]["queue_lost"],c["onset"]["notify"]) for c in g])
    print("  backlog>1k t",[c["backlog_gt1000_t"] for c in g],"peak_t",[c["backlog_peak_t"] for c in g])
    for k in SHORT:
        vals=[c["deltas"][k] for c in g]
        print(f"  delta {k}: total {sum(vals):.0f} per-rep {[int(v) for v in vals]}")
    print("  cpu throttled_s/rep",[round(c["cpu_delta"].get("throttled_usec",0)/1e6,1) for c in g],
          "nr_throttled",[c["cpu_delta"].get("nr_throttled") for c in g],
          "usage_s",[round(c["cpu_delta"].get("usage_usec",0)/1e6,1) for c in g])
    print("  scrape_errors",[c["scrape_errors"] for c in g],"quiesced",[c["quiesced"] for c in g])
    # pooled stage accounting
    conf=sum(c["confirmed"] for c in g)
    execq=sum(c["quiesc_pct"]/100*c["confirmed"] for c in g)
    print(f"  POOLED conf {conf} exec_loss {conf-execq:.0f} bpf/3 {sum(c['deltas']['bpf_missed'] for c in g)/3:.0f} "
          f"ringbuf_recv-queue_recv-queue_lost {sum(c['deltas']['ringbuf_recv']-c['deltas']['queue_recv']-c['deltas']['queue_lost'] for c in g):.0f} "
          f"queue_recv-exported-notify {sum(c['deltas']['queue_recv']-c['deltas']['exported']-c['deltas']['notify'] for c in g):.0f} "
          f"(per conf {sum(c['deltas']['queue_recv']-c['deltas']['exported']-c['deltas']['notify'] for c in g)/conf:.3f}) "
          f"exported/(2conf) {sum(c['deltas']['exported'] for c in g)/(2*conf)*100:.2f}%")
print("\nCSV",csvpath,os.path.getsize(csvpath))
