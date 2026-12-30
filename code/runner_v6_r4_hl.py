#!/usr/bin/env python3
"""v6 HOST-LIMITED prospective runner (blocks A/B/Ccal/C). Runs ON home VM.
Dated amendment 2026-12-29 22:04 PST (user: reduce gate to 500):
preflight gate 1200->500 exec/s; target rates scaled 1/6 (A 167/333/500,
B 333, Ccal 83, C 167/333) preserving ratios/durations/caps/order seeds.
This is NOT the original 1000-3000/s prospective validation; outputs are
separate *-HL files and must be labelled host-limited scaled-rate.
Validity: clean only if achieved_rate within 90-110% of scaled target
(and generator completes); otherwise invalid-segregated. Early abort if
progress rate <80% of scaled target after 20s (t>15s).
Frozen protocol: TNSM-ebpf-v6-prospective-protocol-2026-12-27.md
Adapted from sustained.py (2026-12-17): same counters, 1s scrapes,
unique binary per cell, quiescence = key counters stable 8s, max 120s
post-deadline, warmup after each cap change, disk floor abort <5.5GB.
Order: fully shuffled across caps (protocol: randomized cap/rate order),
seeds below, plan.json written before first cell of each block.
Resume: cells already in block JSONL are skipped.
"""
import subprocess, json, time, os, re, urllib.request, random, threading, glob, sys, datetime

BASE = os.path.expanduser("~/ebpf-testbed/v6prospective")
os.makedirs(BASE, exist_ok=True)
COUNTERS = ["tetragon_events_exported_total","tetragon_events_export_failed_total",
"tetragon_export_ratelimit_events_dropped_total","tetragon_bpf_missed_events_total",
"tetragon_observer_ringbuf_events_lost_total","tetragon_observer_ringbuf_queue_events_lost_total",
"tetragon_observer_ringbuf_events_received_total","tetragon_observer_ringbuf_queue_events_received_total",
"tetragon_observer_ringbuf_errors_total","tetragon_notify_overflowed_events_total",
"tetragon_handler_errors_total","tetragon_errors_total","tetragon_msg_op_total",
"tetragon_event_cache_fetch_failures_total","tetragon_events_missing_process_info_total",
"tetragon_field_filter_failed_total","tetragon_events_exported_bytes_total"]
SEEDS = {"A": 2026122701, "B": 2026122702, "C": 2026122703}
PREFLIGHT_GATE = 500  # 2026-12-29 amendment, was 1200
RATE_DIVISOR = 6      # host-limited scaled rates, see docstring
AMENDMENT = "2026-12-29_host_limited_gate500_rate_scale_1_6_vfork_tiny"
METRICS_URL = None

def sh(cmd, timeout=600):
    return subprocess.run(["bash","-c",cmd], text=True, capture_output=True, timeout=timeout)

def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()

def discover_metrics():
    global METRICS_URL
    cands = ["172.18.0.2"]
    r = sh("kubectl get nodes -o jsonpath='{.items[0].status.addresses[?(@.type==\"InternalIP\")].address}'", timeout=60)
    ip = r.stdout.strip()
    if ip and ip not in cands: cands.insert(0, ip)
    for ip in cands:
        try:
            txt = urllib.request.urlopen(f"http://{ip}:2112/metrics", timeout=5).read().decode()
            if "tetragon_events_exported_total" in txt:
                METRICS_URL = f"http://{ip}:2112/metrics"
                print("METRICS_URL", METRICS_URL, flush=True)
                return METRICS_URL
        except Exception as e:
            print("metrics probe fail", ip, str(e)[:100], flush=True)
    raise RuntimeError("Tetragon metrics unreachable at " + ",".join(cands))

def fetch_metrics_text(retries=6):
    global METRICS_URL
    last=None
    for i in range(retries):
        try:
            return urllib.request.urlopen(METRICS_URL, timeout=5).read().decode()
        except Exception as e:
            last=e; print("metrics fetch fail",i,str(e)[:100],flush=True)
            time.sleep(min(30,2*(i+1)))
            try: discover_metrics()
            except Exception as e2: print("rediscover fail",str(e2)[:100],flush=True)
    raise last

def metrics(binary=None):
    txt = fetch_metrics_text()
    d = {"counters":{c:0.0 for c in COUNTERS}, "present":{c:False for c in COUNTERS},
         "exec":0.0, "exit":0.0, "event_types":{}}
    for line in txt.splitlines():
        if line.startswith("#"): continue
        m = re.match(r'([a-zA-Z_:][a-zA-Z0-9_:]*)(\{[^}]*\})? ([0-9.eE+-]+)$', line)
        if not m: continue
        name, labels, val = m.group(1), m.group(2) or "", float(m.group(3))
        if name in d["counters"]:
            d["counters"][name] += val; d["present"][name] = True
        if name == "tetragon_events_total":
            mm = re.search(r'event_type="([^"]+)"', labels)
            if mm: d["event_types"][mm.group(1)] = d["event_types"].get(mm.group(1),0.0)+val
            if binary and f'binary="{binary}"' in labels:
                if 'event_type="PROCESS_EXEC"' in labels: d["exec"] += val
                elif 'event_type="PROCESS_EXIT"' in labels: d["exit"] += val
    return d

CGROUP_PATH = None
def resolve_cgroup():
    global CGROUP_PATH
    r = sh("kubectl get pod -n kube-system -l app.kubernetes.io/name=tetragon -o json", timeout=60)
    pod = json.loads(r.stdout)["items"][0]
    cid = None
    for cs in pod["status"]["containerStatuses"]:
        if cs["name"] == "tetragon": cid = cs["containerID"].split("://")[-1]
    hits = glob.glob(f"/sys/fs/cgroup/**/cri-containerd-{cid}.scope/cpu.stat", recursive=True)
    CGROUP_PATH = hits[0] if hits else None
    print("cgroup", CGROUP_PATH, flush=True)
    return CGROUP_PATH

def cpu_stat():
    d = {}
    if CGROUP_PATH:
        try:
            for line in open(CGROUP_PATH):
                p = line.split()
                if len(p) == 2:
                    try: d[p[0]] = int(p[1])
                    except Exception: pass
        except Exception as e:
            d = {"error": str(e)[:80]}
    return d

def disk_free_gb():
    st = os.statvfs("/"); return round(st.f_bavail*st.f_frsize/1e9, 2)

def ensure_ctlgen():
    r = sh("kubectl -n exp get pod ctlgen -o jsonpath='{.status.phase}'")
    if r.stdout.strip() != "Running":
        y = """apiVersion: v1
kind: Pod
metadata: {name: ctlgen, namespace: exp, labels: {app: ctlgen}}
spec:
  containers:
  - name: c
    image: python:3.12-alpine
    command: ["sleep","infinity"]
"""
        open("/tmp/ctlgen.yaml","w").write(y)
        print(sh("kubectl apply -f /tmp/ctlgen.yaml").stdout, flush=True)
        sh("kubectl -n exp wait --for=condition=Ready pod/ctlgen --timeout=180s", timeout=200)
    for b in ["genfast","genmixfast","true_tiny_nostdlib"]:
        src = os.path.expanduser(f"~/ebpf-testbed/v6prospective/{b}")
        if os.path.exists(src):
            print(sh(f"kubectl -n exp cp {src} ctlgen:/tmp/{b} && kubectl -n exp exec ctlgen -- chmod +x /tmp/{b}").stdout, flush=True)
    print("ctlgen ready", sh("kubectl -n exp get pod ctlgen -o wide").stdout.strip(), flush=True)

def setup_uniq(path):
    d = os.path.dirname(path)
    sh(f"kubectl exec -n exp ctlgen -- sh -c 'mkdir -p {d} && cp /tmp/true_tiny_nostdlib {path} && chmod +x {path} && touch {d}/mixfile && chmod 644 {d}/mixfile'", timeout=60)

CURRENT_CAP = [None]
def set_cap(cap, force=False):
    if CURRENT_CAP[0] == cap and not force:
        print("CAP_UNCHANGED", cap, flush=True); return False
    lim = "cpu=0" if cap == "uncapped" else f"cpu={cap}"
    print("SET_CAP", cap, now_iso(), flush=True)
    print(sh(f"kubectl set resources ds/tetragon -n kube-system -c tetragon --limits={lim}").stdout.strip(), flush=True)
    r = sh("kubectl rollout status ds/tetragon -n kube-system --timeout=240s", timeout=300)
    print(r.stdout.strip(), r.stderr.strip()[-200:], flush=True)
    time.sleep(15); resolve_cgroup()
    for i in range(12):
        try:
            discover_metrics(); break
        except Exception:
            print("metrics wait after cap",i,flush=True); time.sleep(10)
    tag = f"warm6_{cap}_{int(time.time())%100000}"
    uniq = f"/tmp/ctl/{tag}/true"; setup_uniq(uniq)
    r = sh(f"kubectl exec -n exp ctlgen -- /tmp/genfast 500 500 {uniq} {tag} 8 vfork", timeout=120)
    print("warmup gen", r.stdout.strip()[-200:], r.stderr.strip()[-200:], flush=True)
    time.sleep(10)
    CURRENT_CAP[0] = cap
    print("warmup done disk", disk_free_gb(), flush=True)
    return True

def out_path(block):
    return os.path.join(BASE, f"v6-{block}-HL.jsonl")

def done_keys(block):
    s = set(); p = out_path(block)
    if os.path.exists(p):
        for line in open(p):
            try:
                r = json.loads(line)
                if r.get("confirmed") is not None and not r.get("invalid"):
                    s.add(r["cell_id"])
            except Exception: pass
    return s

def rec(block, r):
    path = out_path(block) if not r.get("invalid") else os.path.join(BASE,f"v6-{block}-HL-invalid.jsonl")
    with open(path, "a") as f:
        f.write(json.dumps(r)+"\n"); f.flush(); os.fsync(f.fileno())
    summ = {k: r.get(k) for k in ["cell_id","block","cap","rate_target","duration_target_s","rep",
            "attempted","confirmed","achieved_rate","exec_at_deadline","exec_quiescence",
            "quiesced","drain_s","disk_free_gb","cap_changed"]}
    summ["deltas"] = {k.replace("tetragon_",""): v for k,v in r["counter_deltas"].items() if v}
    print("CELL", json.dumps(summ), flush=True)

def kill_generators(tag=None):
    pat = tag if tag else "genfast|genmixfast|genbin|genmix"
    r = sh(f"kubectl -n exp exec ctlgen -- sh -c 'ps aux | grep -E \"{pat}\" | grep -v grep'", timeout=60)
    lines=[l for l in r.stdout.splitlines() if l.strip()]
    if lines:
        print("ORPHAN_GENERATORS", len(lines), flush=True)
        for l in lines: print(" ",l[:160],flush=True)
        sh("kubectl -n exp exec ctlgen -- sh -c 'killall genfast genmixfast genbin genmix 2>/dev/null; true'", timeout=60)
        time.sleep(3)
    return len(lines)

def preflight_probe():
    """Environment gate (amended 2026-12-29): 2000 exec at 2000/s must achieve >=500/s, else abort block for watcher retry."""
    tag=f"probe_{int(time.time())%1000000}"; uniq=f"/tmp/ctl/{tag}/true"; setup_uniq(uniq)
    try:
        r=sh(f"kubectl exec -n exp ctlgen -- /tmp/genfast 2000 2000 {uniq} {tag} 8 vfork", timeout=120)
    except subprocess.TimeoutExpired:
        # 2026-12-29 addendum: preflight timeout = environment fail -> exit4 retry, not chain-final exit1
        print("PREFLIGHT_TIMEOUT 120s rate<16.7", flush=True)
        kill_generators(tag)
        return 0
    fin=None
    for line in r.stdout.splitlines():
        try:
            o=json.loads(line)
            if o.get("type")=="final": fin=o
        except Exception: pass
    rate = fin["confirmed"]/fin["elapsed"] if fin and fin.get("elapsed") else 0
    print("PREFLIGHT", json.dumps({"final":fin,"achieved_rate":round(rate,1)}), flush=True)
    kill_generators(tag)
    return rate

def run_cell(block, cell):
    """cell: dict cell_id,cap,rate,dur,rep,mix(bool)"""
    if cell["cell_id"] in done_keys(block):
        print("SKIP done", cell["cell_id"], flush=True); return
    if disk_free_gb() < 5.5:
        print("DISK LOW ABORT", disk_free_gb(), flush=True); sys.exit(3)
    cap_changed = set_cap(cell["cap"])
    rate, dur = cell["rate"], cell["dur"]
    n = int(rate*dur)
    tag = "v6_" + cell["cell_id"].replace("/","_")
    uniq = f"/tmp/ctl/{tag}/true"; setup_uniq(uniq)
    ufile = f"/tmp/ctl/{tag}/mixfile"
    before = metrics(uniq); cpu0 = cpu_stat()
    progress = []; final = {}; gen_start_est = [None]
    t_launch = time.time(); wall_start = now_iso()
    if cell.get("mix"):
        cmd = ["kubectl","exec","-n","exp","ctlgen","--","/tmp/genmixfast",
               str(rate),str(n),uniq,ufile,tag,"8"]
    else:
        cmd = ["kubectl","exec","-n","exp","ctlgen","--","/tmp/genfast",
               str(rate),str(n),uniq,tag,"8","vfork"]
    errf=open(os.path.join(BASE,f"gen-{tag}.stderr"),"w"); proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errf, text=True)
    def reader():
        for line in proc.stdout:
            now = time.time()
            try: o = json.loads(line)
            except Exception: continue
            o["recv_offset"] = round(now-t_launch,3)
            if gen_start_est[0] is None and "t" in o:
                gen_start_est[0] = now-o["t"]
            progress.append(o)
            if o.get("type") == "final": final.update(o)
    th = threading.Thread(target=reader, daemon=True); th.start()
    series = []; deadline = None; stable_since = None; last_key = None; quiesced = False
    timeout_s = dur*2 + 240
    while True:
        t0 = time.time()
        try:
            m = metrics(uniq); cs = cpu_stat()
            key = (m["exec"], m["counters"]["tetragon_events_exported_total"],
                   m["counters"]["tetragon_bpf_missed_events_total"],
                   m["counters"]["tetragon_observer_ringbuf_queue_events_lost_total"],
                   m["counters"]["tetragon_notify_overflowed_events_total"])
            series.append({"t":round(t0-t_launch,2), "exec":m["exec"], "exit":m["exit"],
                           "counters":m["counters"], "event_types":m["event_types"],
                           "cpu":cs, "scrape_s":round(time.time()-t0,3)})
        except Exception as e:
            series.append({"t":round(t0-t_launch,2), "scrape_error":str(e)[:120]})
            key = last_key
        gen_done = proc.poll() is not None and bool(final)
        if gen_done:
            if deadline is None:
                deadline = t_launch + final["recv_offset"]
            if key == last_key and key is not None:
                if stable_since is None: stable_since = time.time()
                if time.time()-stable_since >= 8:
                    quiesced = True; break
            else:
                stable_since = None
            if time.time()-deadline > 120: break
        last_key = key
        # host-limited validity early abort: progress rate <80% of scaled target
        if not gen_done and time.time()-t_launch>20 and progress:
            lp=progress[-1]
            if lp.get("t",0)>15 and lp.get("confirmed",0)/max(lp["t"],1) < 0.80*rate:
                print("CELL_RATE_COLLAPSE",tag,lp,flush=True); break
        dt = 1.0-(time.time()-t0)
        if dt > 0: time.sleep(dt)
        if time.time()-t_launch > timeout_s:
            print("CELL TIMEOUT", tag, flush=True); break
    if proc.poll() is None:
        kill_generators(tag)
        try: proc.wait(timeout=30)
        except Exception: proc.kill()
    th.join(timeout=10)
    stderr_tail = ""
    try:
        errf.close(); stderr_tail = open(os.path.join(BASE,f"gen-{tag}.stderr")).read()[-500:]
    except Exception: pass
    invalid = None
    if not final: invalid = "generator_incomplete_rate_collapse_or_timeout"
    try:
        after = metrics(uniq)
    except Exception as e:
        print("AFTER_METRICS_FAIL",str(e)[:120],flush=True)
        after = before; invalid = (invalid or "") + ";after_metrics_unreachable"
    cpu1 = cpu_stat()
    gen_elapsed = final.get("elapsed")
    d_off = final.get("recv_offset")
    achieved = (final["confirmed"]/gen_elapsed) if gen_elapsed and final.get("confirmed") else None
    achieved_ratio = (achieved/rate) if achieved else None
    if final and (achieved_ratio is None or not (0.90 <= achieved_ratio <= 1.10)):
        invalid = (invalid or "") + f";achieved_rate_outside_90_110pct_scaled_target ratio={achieved_ratio}"
    if final and final.get("confirmed",0) < 0.99*n:
        invalid = (invalid or "") + ";confirmed_below_99pct_n"
    def at_off(off, field="exec"):
        cand = [s for s in series if field in s and s["t"] >= off]
        return cand[0][field] if cand else None
    def exported_at(off):
        cand = [s for s in series if "counters" in s and s["t"] >= off]
        return (cand[0]["counters"]["tetragon_events_exported_total"]
                - before["counters"]["tetragon_events_exported_total"]) if cand else None
    r = {"cell_id":cell["cell_id"], "block":block, "cap":cell["cap"],
         "rate_target":rate, "rate_target_original":cell.get("rate_original"), "duration_target_s":dur, "rep":cell["rep"], "amendment":AMENDMENT, "host_limited":True, "achieved_ratio":round(achieved_ratio,4) if achieved_ratio else None,
         "mix":bool(cell.get("mix")), "n_target":n, "workers":8, "generator":"genfast_vfork", "target_binary":"tiny_nostdlib_exit_group",
         "tag":tag, "uniq":uniq, "cap_changed":cap_changed,
         "wall_start_utc":wall_start, "wall_end_utc":now_iso(),
         "attempted":final.get("attempted"), "confirmed":final.get("confirmed"),
         "att_cls":final.get("att_cls"), "conf_cls":final.get("conf_cls"),
         "gen_elapsed_s":gen_elapsed,
         "achieved_rate":round(final["confirmed"]/gen_elapsed,1) if gen_elapsed and final.get("confirmed") else None,
         "exec_at_deadline":at_off(d_off) if d_off else None,
         "exit_at_deadline":at_off(d_off,"exit") if d_off else None,
         "exported_delta_at_deadline":exported_at(d_off) if d_off else None,
         "exec_quiescence":after["exec"], "exit_quiescence":after["exit"],
         "event_types_before":before["event_types"], "event_types_after":after["event_types"],
         "deadline_offset_s":d_off, "quiescence_offset_s":round(time.time()-t_launch,2),
         "drain_s":round(time.time()-deadline,2) if deadline else None, "quiesced":quiesced,
         "gen_start_offset_est":round(gen_start_est[0]-t_launch,3) if gen_start_est[0] else None,
         "counter_before":before["counters"], "counter_after":after["counters"],
         "counter_deltas":{c:after["counters"][c]-before["counters"][c] for c in COUNTERS},
         "counter_present_after":after["present"],
         "cpu_stat_before":cpu0, "cpu_stat_after":cpu1,
         "cpu_stat_delta":{k:cpu1.get(k,0)-cpu0.get(k,0) for k in cpu1 if isinstance(cpu1.get(k),int)},
         "disk_free_gb":disk_free_gb(), "gen_stderr_tail":stderr_tail, "invalid":invalid,
         "progress":progress, "series":series}
    rec(block, r)
    time.sleep(5)
    return r

def plan(block):
    cells = []
    if block == "A":
        for cap in ["100m","250m","uncapped"]:
            for rate0 in [1000,2000,3000]:
                rate=round(rate0/RATE_DIVISOR)
                for rep in range(3):
                    cells.append({"cell_id":f"A-HL-{cap}-{rate}-r{rep}","cap":cap,"rate":rate,"rate_original":rate0,"dur":180,"rep":rep})
    elif block == "B":
        for cap in ["100m","250m"]:
            for dur in [10,30,60,180]:
                for rep in range(5):
                    cells.append({"cell_id":f"B-HL-{cap}-333-d{dur}-r{rep}","cap":cap,"rate":round(2000/RATE_DIVISOR),"rate_original":2000,"dur":dur,"rep":rep})
    elif block == "Ccal":
        # host-limited calibration: uncapped, 83 equiv/s (500/6), 60 s, 2 reps (not shuffled)
        for rep in range(2):
            cells.append({"cell_id":f"Ccal-HL-uncapped-83-r{rep}","cap":"uncapped","rate":round(500/RATE_DIVISOR),"rate_original":500,"dur":60,"rep":rep,"mix":True})
        return cells
    elif block == "C":
        for cap in ["100m","250m"]:
            for rate0 in [1000,2000]:
                rate=round(rate0/RATE_DIVISOR)
                for rep in range(3):
                    cells.append({"cell_id":f"C-HL-{cap}-{rate}-r{rep}","cap":cap,"rate":rate,"rate_original":rate0,"dur":180,"rep":rep,"mix":True})
    rng = random.Random(SEEDS[block]); rng.shuffle(cells)
    return cells

def main():
    block = sys.argv[1]
    print("START block", block, now_iso(), "disk", disk_free_gb(), flush=True)
    cells = plan(block)
    plan_rec = {"block":block, "seed":SEEDS.get(block), "written_utc":now_iso(), "amendment":AMENDMENT, "preflight_gate":PREFLIGHT_GATE, "rate_divisor":RATE_DIVISOR,
                "order":[c["cell_id"] for c in cells], "cells":cells}
    pp = os.path.join(BASE, f"plan-{block}-HL.json")
    if not os.path.exists(pp):
        open(pp,"w").write(json.dumps(plan_rec, indent=1))
        print("PLAN_WRITTEN", pp, flush=True)
    else:
        old = json.load(open(pp))
        assert old["order"] == plan_rec["order"], "plan order mismatch on resume"
        print("PLAN_RESUME_OK", pp, flush=True)
    discover_metrics(); ensure_ctlgen(); resolve_cgroup()
    kill_generators()
    if os.environ.get("SKIP_PREFLIGHT")!="1":
        pr = preflight_probe()
        if pr < PREFLIGHT_GATE:
            print("PREFLIGHT_FAIL rate",pr,"exit4 watcher-retry",flush=True); sys.exit(4)
    # record current cap from DS to avoid needless rollout on first cell if matching
    r = sh("kubectl -n kube-system get ds tetragon -o jsonpath='{.spec.template.spec.containers[0].resources.limits.cpu}'")
    cur = r.stdout.strip()
    CURRENT_CAP[0] = "uncapped" if cur in ("","0") else cur
    print("CURRENT_CAP_AT_START", CURRENT_CAP[0], flush=True)
    consec_invalid=0
    for cell in cells:
        r=run_cell(block, cell)
        if r and r.get("invalid"):
            consec_invalid+=1
            print("CONSEC_INVALID",consec_invalid,flush=True)
            if consec_invalid>=2:
                print("BLOCK_ENV_ABORT exit4 watcher-retry",flush=True); sys.exit(4)
        elif r:
            consec_invalid=0
    print("BLOCK_DONE", block, now_iso(), "disk", disk_free_gb(), flush=True)

if __name__ == "__main__":
    main()
