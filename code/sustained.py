import subprocess,json,time,os,re,urllib.request,random,threading,glob,sys
OUT=os.path.expanduser("~/ebpf-testbed/sustained-2026-12-17.jsonl")
COUNTERS=["tetragon_events_exported_total","tetragon_events_export_failed_total",
"tetragon_export_ratelimit_events_dropped_total","tetragon_bpf_missed_events_total",
"tetragon_observer_ringbuf_events_lost_total","tetragon_observer_ringbuf_queue_events_lost_total",
"tetragon_observer_ringbuf_events_received_total","tetragon_observer_ringbuf_queue_events_received_total",
"tetragon_observer_ringbuf_errors_total","tetragon_notify_overflowed_events_total",
"tetragon_handler_errors_total","tetragon_errors_total","tetragon_msg_op_total",
"tetragon_event_cache_fetch_failures_total","tetragon_events_missing_process_info_total",
"tetragon_field_filter_failed_total","tetragon_events_exported_bytes_total"]
DUR=int(os.environ.get("SUSTAINED_DUR","180"))
def sh(cmd,timeout=600):
    return subprocess.run(["bash","-c",cmd],text=True,capture_output=True,timeout=timeout)
def metrics(binary=None):
    txt=urllib.request.urlopen("http://172.18.0.2:2112/metrics",timeout=5).read().decode()
    d={"counters":{c:0.0 for c in COUNTERS},"present":{c:False for c in COUNTERS},"exec":0.0,"exit":0.0}
    for line in txt.splitlines():
        if line.startswith("#"): continue
        m=re.match(r'([a-zA-Z_:][a-zA-Z0-9_:]*)(\{[^}]*\})? ([0-9.eE+-]+)$',line)
        if not m: continue
        name,labels,val=m.group(1),m.group(2) or "",float(m.group(3))
        if name in d["counters"]:
            d["counters"][name]+=val; d["present"][name]=True
        if binary and name=="tetragon_events_total" and f'binary="{binary}"' in labels:
            if 'event_type="PROCESS_EXEC"' in labels: d["exec"]+=val
            elif 'event_type="PROCESS_EXIT"' in labels: d["exit"]+=val
    return d
CGROUP_PATH=None
def resolve_cgroup():
    global CGROUP_PATH
    r=sh("kubectl get pod -n kube-system -l app.kubernetes.io/name=tetragon -o json",timeout=60)
    pod=json.loads(r.stdout)["items"][0]
    cid=None
    for cs in pod["status"]["containerStatuses"]:
        if cs["name"]=="tetragon": cid=cs["containerID"].split("://")[-1]
    hits=glob.glob(f"/sys/fs/cgroup/**/cri-containerd-{cid}.scope/cpu.stat",recursive=True)
    CGROUP_PATH=hits[0] if hits else None
    print("cgroup",CGROUP_PATH,flush=True)
    return CGROUP_PATH
def cpu_stat():
    d={}
    if CGROUP_PATH:
        try:
            for line in open(CGROUP_PATH):
                p=line.split()
                if len(p)==2:
                    try: d[p[0]]=int(p[1])
                    except: pass
        except Exception as e:
            d={"error":str(e)[:80]}
    return d
def disk_free_gb():
    st=os.statvfs("/"); return round(st.f_bavail*st.f_frsize/1e9,2)
def done_keys():
    s=set()
    if os.path.exists(OUT):
        for line in open(OUT):
            try:
                r=json.loads(line); s.add((r["stage"],r["cap"],r.get("rate_target"),r["rep"]))
            except: pass
    return s
def rec(r):
    with open(OUT,"a") as f:
        f.write(json.dumps(r)+"\n"); f.flush(); os.fsync(f.fileno())
    summ={k:r.get(k) for k in ["stage","cap","rate_target","rep","attempted","confirmed","achieved_rate","exec_at_deadline","exec_quiescence","quiesced","drain_s","disk_free_gb"]}
    summ["deltas"]={k.replace("tetragon_",""):v for k,v in r["counter_deltas"].items() if v}
    print("CELL",json.dumps(summ),flush=True)
def set_cap(cap):
    lim="cpu=0" if cap=="uncapped" else f"cpu={cap}"
    print("SET_CAP",cap,flush=True)
    sh(f"kubectl set resources ds/tetragon -n kube-system -c tetragon --limits={lim}")
    r=sh("kubectl rollout status ds/tetragon -n kube-system --timeout=240s")
    print(r.stdout.strip(),r.stderr.strip()[-200:],flush=True)
    time.sleep(15); resolve_cgroup()
    # warmup prime sensor
    tag=f"warm_{cap}_{int(time.time())%100000}"
    uniq=f"/tmp/ctl/{tag}/true"; setup_uniq(uniq)
    sh(f"kubectl exec -n exp ctlgen -- /tmp/genbin 500 500 {uniq} {tag} 8",timeout=120)
    time.sleep(10)
    print("warmup done disk",disk_free_gb(),flush=True)
def setup_uniq(path):
    d=os.path.dirname(path)
    sh(f"kubectl exec -n exp ctlgen -- sh -c 'mkdir -p {d} && cp /bin/true {path} && chmod +x {path}'",timeout=60)
def run_cell(stage,cap,rate,rep,n,workers):
    if (stage,cap,rate if stage=="sustained" else None,rep) in done_keys():
        print("SKIP done",stage,cap,rate,rep,flush=True); return
    if disk_free_gb()<5.5:
        print("DISK LOW ABORT",disk_free_gb(),flush=True); sys.exit(3)
    tag=f"sus17_{stage}_{cap}_{rate}_{rep}"
    uniq=f"/tmp/ctl/{tag}/true"; setup_uniq(uniq)
    before=metrics(uniq); cpu0=cpu_stat()
    progress=[]; final={}; gen_start_est=[None]
    t_launch=time.time()
    proc=subprocess.Popen(["kubectl","exec","-n","exp","ctlgen","--","/tmp/genbin",str(rate),str(n),uniq,tag,str(workers)],
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    def reader():
        for line in proc.stdout:
            now=time.time()
            try: o=json.loads(line)
            except: continue
            o["recv_offset"]=round(now-t_launch,3)
            if gen_start_est[0] is None:
                gen_start_est[0]=now-o["t"]
            progress.append(o)
            if o.get("type")=="final": final.update(o)
    th=threading.Thread(target=reader,daemon=True); th.start()
    series=[]; deadline=None; stable_since=None; last_key=None; quiesced=False
    while True:
        t0=time.time()
        try:
            m=metrics(uniq); cs=cpu_stat()
            key=(m["exec"],m["counters"]["tetragon_events_exported_total"],
                 m["counters"]["tetragon_bpf_missed_events_total"],
                 m["counters"]["tetragon_observer_ringbuf_queue_events_lost_total"],
                 m["counters"]["tetragon_notify_overflowed_events_total"])
            series.append({"t":round(t0-t_launch,2),"exec":m["exec"],"exit":m["exit"],
                           "counters":m["counters"],"cpu":cs,"scrape_s":round(time.time()-t0,3)})
        except Exception as e:
            series.append({"t":round(t0-t_launch,2),"scrape_error":str(e)[:120]})
            key=last_key
        gen_done = proc.poll() is not None and bool(final)
        if gen_done:
            if deadline is None:
                deadline=t_launch+final["recv_offset"]
            if key==last_key and key is not None:
                if stable_since is None: stable_since=time.time()
                if time.time()-stable_since>=8:
                    quiesced=True; break
            else:
                stable_since=None
            if time.time()-deadline>120: break
        last_key=key
        # 1s cadence
        dt=1.0-(time.time()-t0)
        if dt>0: time.sleep(dt)
        if time.time()-t_launch>900:
            print("CELL TIMEOUT",tag,flush=True); proc.kill(); break
    proc.wait(timeout=60); th.join(timeout=10)
    after=metrics(uniq); cpu1=cpu_stat()
    gen_elapsed=final.get("elapsed")
    # deadline exec: first series point at/after deadline recv offset
    d_off=final.get("recv_offset")
    def exec_at(off):
        cand=[s for s in series if "exec" in s and s["t"]>=off]
        return cand[0]["exec"] if cand else None
    r={"stage":stage,"cap":cap,"rate_target":rate if stage=="sustained" else None,
       "burst_rate_arg":rate,"rep":rep,"n_target":n,"workers":workers,"duration_target_s":DUR if stage=="sustained" else None,
       "tag":tag,"uniq":uniq,
       "attempted":final.get("attempted"),"confirmed":final.get("confirmed"),
       "gen_elapsed_s":gen_elapsed,
       "achieved_rate":round(final["confirmed"]/gen_elapsed,1) if gen_elapsed and final.get("confirmed") else None,
       "exec_at_deadline":exec_at(d_off) if d_off else None,
       "exec_at_deadline_plus5":exec_at(d_off+5) if d_off else None,
       "exec_at_deadline_plus10":exec_at(d_off+10) if d_off else None,
       "exec_at_deadline_plus30":exec_at(d_off+30) if d_off else None,
       "exec_quiescence":after["exec"],"exit_quiescence":after["exit"],
       "deadline_offset_s":d_off,"quiescence_offset_s":round(time.time()-t_launch,2),
       "drain_s":round(time.time()-deadline,2) if deadline else None,"quiesced":quiesced,
       "gen_start_offset_est":round(gen_start_est[0]-t_launch,3) if gen_start_est[0] else None,
       "counter_before":before["counters"],"counter_after":after["counters"],
       "counter_deltas":{c:after["counters"][c]-before["counters"][c] for c in COUNTERS},
       "counter_present_after":after["present"],
       "cpu_stat_before":cpu0,"cpu_stat_after":cpu1,
       "cpu_stat_delta":{k:cpu1.get(k,0)-cpu0.get(k,0) for k in cpu1 if isinstance(cpu1.get(k),int)},
       "disk_free_gb":disk_free_gb(),"progress":progress,"series":series}
    rec(r)
    time.sleep(5)
def main():
    print("START dur",DUR,"disk",disk_free_gb(),flush=True)
    random.seed(20261217)
    plan=[]
    # capped sustained first (key), then burst at 100m while capped, burst 250m, uncapped sustained+burst
    for cap in ["250m","100m"]:
        cells=[(rate,rep) for rate in [1000,2000,3000] for rep in range(3)]
        random.shuffle(cells)
        plan.append(("sustained",cap,cells))
    plan.append(("burst","100m",[(0,rep) for rep in range(5)]))
    plan.append(("burst","250m",[(0,rep) for rep in range(5)]))
    cells=[(rate,0) for rate in [1000,2000,3000]]
    random.shuffle(cells)
    plan.append(("sustained","uncapped",cells))
    plan.append(("burst","uncapped",[(0,rep) for rep in range(3)]))
    for stage,cap,cells in plan:
        # skip cap change if all done
        if all((stage,cap,rate if stage=="sustained" else None,rep) in done_keys() for rate,rep in cells):
            print("SKIP block",stage,cap,flush=True); continue
        set_cap(cap)
        for rate,rep in cells:
            if stage=="sustained":
                run_cell(stage,cap,rate,rep,rate*DUR,8)
            else:
                run_cell(stage,cap,0,rep,16000,16)
    set_cap("uncapped")
    print("SUSTAINED_DONE disk",disk_free_gb(),flush=True)
if __name__=="__main__":
    main()
