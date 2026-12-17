import subprocess,json,time,os,re,urllib.request,threading,sys,datetime,glob,hashlib
OUT=os.path.expanduser("~/ebpf-testbed/host-restart-seq-2026-12-17.jsonl")
COUNTERS=["tetragon_events_exported_total","tetragon_events_export_failed_total",
"tetragon_export_ratelimit_events_dropped_total","tetragon_bpf_missed_events_total",
"tetragon_observer_ringbuf_events_lost_total","tetragon_observer_ringbuf_queue_events_lost_total",
"tetragon_observer_ringbuf_events_received_total","tetragon_observer_ringbuf_queue_events_received_total",
"tetragon_observer_ringbuf_errors_total","tetragon_notify_overflowed_events_total",
"tetragon_handler_errors_total","tetragon_errors_total","tetragon_msg_op_total",
"tetragon_event_cache_fetch_failures_total","tetragon_events_missing_process_info_total",
"tetragon_field_filter_failed_total","tetragon_events_exported_bytes_total"]
def sh(cmd,timeout=600):
    return subprocess.run(["bash","-c",cmd],text=True,capture_output=True,timeout=timeout)
def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()
def disk_free_gb():
    st=os.statvfs("/"); return round(st.f_bavail*st.f_frsize/1e9,2)
def rec(r):
    r["recorded_at"]=now_iso(); r["disk_free_gb"]=disk_free_gb()
    with open(OUT,"a") as f:
        f.write(json.dumps(r)+"\n"); f.flush(); os.fsync(f.fileno())
    summ={k:v for k,v in r.items() if k not in ("series","progress","counter_before","counter_after","attempts_detail","cm_before","cm_after")}
    print("REC",json.dumps(summ)[:1500],flush=True)
def metrics(binaries=None):
    if isinstance(binaries,str): binaries=[binaries]
    txt=urllib.request.urlopen("http://172.18.0.2:2112/metrics",timeout=5).read().decode()
    d={"counters":{c:0.0 for c in COUNTERS},"present":{c:False for c in COUNTERS},"exec":{},"exit":{}}
    for b in (binaries or []): d["exec"][b]=0.0; d["exit"][b]=0.0
    for line in txt.splitlines():
        if line.startswith("#"): continue
        m=re.match(r'([a-zA-Z_:][a-zA-Z0-9_:]*)(\{[^}]*\})? ([0-9.eE+-]+)$',line)
        if not m: continue
        name,labels,val=m.group(1),m.group(2) or "",float(m.group(3))
        if name in d["counters"]:
            d["counters"][name]+=val; d["present"][name]=True
        if name=="tetragon_events_total":
            for b in (binaries or []):
                if f'binary="{b}"' in labels:
                    if 'event_type="PROCESS_EXEC"' in labels: d["exec"][b]+=val
                    elif 'event_type="PROCESS_EXIT"' in labels: d["exit"][b]+=val
    return d
def apply_yaml(y):
    r=subprocess.run(["kubectl","apply","-f","-"],input=y,text=True,capture_output=True,timeout=60)
    return {"rc":r.returncode,"out":r.stdout.strip()[-300:],"err":r.stderr.strip()[-300:]}
def web_ip():
    return sh("kubectl -n exp get pod web -o jsonpath='{.status.podIP}'").stdout.strip()
def attempts(ns,pod,ip,n,timeout_s=2):
    # in-pod sequential loop; busybox wget
    script=f"ok=0; for i in $(seq 1 {n}); do if wget -qO- -T {timeout_s} http://{ip}/ >/dev/null 2>&1; then ok=$((ok+1)); echo \"$i ok\"; else echo \"$i fail\"; fi; done; echo TOTAL_OK=$ok"
    t0=time.time()
    r=sh(f"kubectl -n {ns} exec {pod} -- sh -c '{script}'",timeout=n*(timeout_s+2)+60)
    lines=r.stdout.strip().splitlines()
    ok=sum(1 for l in lines if l.endswith(" ok"))
    return {"ns":ns,"pod":pod,"dst_ip":ip,"n":n,"ok":ok,"elapsed_s":round(time.time()-t0,2),
            "rc":r.returncode,"detail":lines[-5:],"err":r.stderr.strip()[-200:]}
P2_YAML="""apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata: {name: web-allow-client-identity, namespace: exp}
spec:
  endpointSelector: {matchLabels: {app: web}}
  ingress:
  - fromEndpoints:
    - matchLabels: {app: client}
    toPorts:
    - ports: [{port: "80", protocol: TCP}]
"""
P3_YAML="""apiVersion: policies.kyverno.io/v1
kind: ValidatingPolicy
metadata: {name: ebpf-p3}
spec:
  validationActions: [Deny]
  failurePolicy: Fail
  matchConstraints:
    resourceRules:
    - apiGroups: [""]
      apiVersions: ["v1"]
      operations: ["CREATE"]
      resources: ["pods"]
  validations:
  - expression: "!(has(object.metadata.labels) && 'app' in object.metadata.labels && object.metadata.labels.app == 'client' && !(has(object.spec.serviceAccountName) && object.spec.serviceAccountName == 'client-sa'))"
    message: "app=client label restricted to client-sa"
"""
def cilium_cm():
    r=sh("kubectl -n kube-system get cm cilium-config -o json")
    d=json.loads(r.stdout)["data"]
    return d
def exp3():
    ip=web_ip()
    cm=cilium_cm()
    base={"stage":"exp3_config_baseline","web_ip":ip,
      "allow_localhost_cm":cm.get("allow-localhost","ABSENT"),
      "enable_host_firewall":cm.get("enable-host-firewall"),
      "agent_help_default":sh("kubectl -n kube-system exec ds/cilium -c cilium-agent -- cilium-agent --help 2>&1 | grep -A0 'allow-localhost'").stdout.strip(),
      "helm_values":sh("helm get values cilium -n kube-system").stdout,
      "helm_list":sh("helm list -n kube-system").stdout,
      "cm_keys_sha256":hashlib.sha256(json.dumps(cm,sort_keys=True).encode()).hexdigest(),
      "cm_before":cm,
      "pods":sh("kubectl get pods -n exp,atk -o wide 2>/dev/null || kubectl get pods -A -o wide | grep -E 'exp|atk'").stdout,
      "kind_nodes":sh("kind get nodes --name ebpf").stdout,
      "kind_config_file":open(os.path.expanduser("~/ebpf-testbed/kind-cilium.yaml")).read(),
      "kind_help_commands":sh("kind --help").stdout,
      "free":sh("free -m").stdout,"df":sh("df -h /").stdout,
      "docker_ps":sh("docker ps --format '{{.Names}} {{.Image}} {{.Status}}'").stdout}
    rec(base)
    print("apply P2",apply_yaml(P2_YAML),flush=True); time.sleep(8)
    for cell,ns,pod,n in [("baseline_auto_P2_hostatk","atk","hostatk",30),
                          ("baseline_auto_P2_client","exp","client",20),
                          ("baseline_auto_P2_attacker","atk","attacker",20)]:
        a=attempts(ns,pod,ip,n); rec({"stage":"exp3_attempts","cell":cell,"allow_localhost":"auto(default,absent)","policy":"P2",**a})
    # allow-localhost=policy via helm extraConfig
    t0=time.time()
    r=sh("helm upgrade cilium cilium/cilium -n kube-system --version 1.20.3 --reuse-values --set extraConfig.allow-localhost=policy 2>&1 | tail -20",timeout=600)
    rec({"stage":"exp3_helm_policy","rc":r.returncode,"out":r.stdout[-1000:],"err":r.stderr[-500:],
         "elapsed_s":round(time.time()-t0,2),"allow_localhost_cm":cilium_cm().get("allow-localhost","ABSENT")})
    t0=time.time()
    r=sh("kubectl -n kube-system rollout restart ds/cilium && kubectl -n kube-system rollout status ds/cilium --timeout=300s",timeout=360)
    rec({"stage":"exp3_cilium_restart_policy","rc":r.returncode,"out":r.stdout[-500:],"err":r.stderr[-500:],
         "elapsed_s":round(time.time()-t0,2),"pods_after":sh("kubectl get pods -A -o wide | grep -E 'cilium|exp|atk'").stdout})
    time.sleep(15); ip=web_ip()
    for cell,ns,pod,n in [("policy_P2_hostatk","atk","hostatk",30),
                          ("policy_P2_client","exp","client",20),
                          ("policy_P2_attacker","atk","attacker",20)]:
        a=attempts(ns,pod,ip,n); rec({"stage":"exp3_attempts","cell":cell,"allow_localhost":"policy","policy":"P2",**a})
    # P3 under policy config
    print("apply P3",apply_yaml(P3_YAML),flush=True); time.sleep(8)
    a=attempts("atk","hostatk",ip,30)
    rec({"stage":"exp3_attempts","cell":"policy_P2P3_hostatk_existing","allow_localhost":"policy","policy":"P2+P3",**a})
    # creation attempts: hostNetwork app=client in atk (5), non-host app=client in atk (2)
    for kind,hostnet,n in [("hostnetwork_clientlabel",True,5),("pod_clientlabel",False,2)]:
        results=[]
        for i in range(n):
            name=f"p3probe-{kind[:4]}-{i}"
            y=f"""apiVersion: v1
kind: Pod
metadata: {{name: {name}, namespace: atk, labels: {{app: client}}}}
spec:
  hostNetwork: {str(hostnet).lower()}
  containers: [{{name: c, image: busybox:1.36, command: ["sleep","30"]}}]
"""
            rr=subprocess.run(["kubectl","apply","-f","-"],input=y,text=True,capture_output=True,timeout=60)
            results.append({"i":i,"rc":rr.returncode,"out":rr.stdout.strip()[-200:],"err":rr.stderr.strip()[-400:]})
            sh(f"kubectl -n atk delete pod {name} --ignore-not-found --wait=false")
        rec({"stage":"exp3_p3_creation","cell":kind,"allow_localhost":"policy","results":results,
             "denied":sum(1 for x in results if x["rc"]!=0),"n":n})
    sh("kubectl delete validatingpolicy ebpf-p3 --ignore-not-found"); time.sleep(5)
    # restore default: helm upgrade removing extraConfig (reuse-values keeps it; set extraConfig=null)
    t0=time.time()
    r=sh("helm upgrade cilium cilium/cilium -n kube-system --version 1.20.3 --reuse-values --set extraConfig=null 2>&1 | tail -20",timeout=600)
    cm2=cilium_cm()
    rec({"stage":"exp3_helm_restore","rc":r.returncode,"out":r.stdout[-1000:],"err":r.stderr[-500:],
         "elapsed_s":round(time.time()-t0,2),"allow_localhost_cm":cm2.get("allow-localhost","ABSENT"),
         "cm_keys_sha256":hashlib.sha256(json.dumps(cm2,sort_keys=True).encode()).hexdigest(),"cm_after":cm2,
         "helm_values":sh("helm get values cilium -n kube-system").stdout})
    t0=time.time()
    r=sh("kubectl -n kube-system rollout restart ds/cilium && kubectl -n kube-system rollout status ds/cilium --timeout=300s",timeout=360)
    rec({"stage":"exp3_cilium_restart_restore","rc":r.returncode,"out":r.stdout[-500:],"err":r.stderr[-500:],
         "elapsed_s":round(time.time()-t0,2),"pods_after":sh("kubectl get pods -A -o wide | grep -E 'cilium|exp|atk'").stdout})
    time.sleep(15); ip=web_ip()
    for cell,ns,pod,n in [("restored_auto_P2_hostatk","atk","hostatk",30),
                          ("restored_auto_P2_client","exp","client",20)]:
        a=attempts(ns,pod,ip,n); rec({"stage":"exp3_attempts","cell":cell,"allow_localhost":"auto(restored)","policy":"P2",**a})
    # cleanup P2 exp (restore original: no exp CNP, no kyverno policy)
    sh("kubectl -n exp delete cnp web-allow-client-identity --ignore-not-found; kubectl delete validatingpolicy ebpf-p3 --ignore-not-found")
    time.sleep(5)
    rec({"stage":"exp3_done","cnp_all":sh("kubectl get cnp -A").stdout,
         "validatingpolicy":sh("kubectl get validatingpolicy 2>&1").stdout,
         "allow_localhost_cm":cilium_cm().get("allow-localhost","ABSENT"),
         "second_node":"NOT ATTEMPTED destructively: kind CLI has no add-node command (create/delete/get only); supported worker addition = recreate cluster with new config, prohibited. Manual kubeadm join of a second kindest/node container is unsupported by kind and would schedule Cilium/Tetragon DaemonSets onto it, altering testbed; not attempted. RAM/disk recorded in baseline.",
         "pods":sh("kubectl get pods -A -o wide | grep -E 'exp|atk|cilium'").stdout})
    print("EXP3_DONE",flush=True)

# ---------- shared generator infra ----------
def ensure_ctlgen():
    r=sh("kubectl -n exp get pod ctlgen -o jsonpath='{.status.phase}'")
    if r.stdout.strip()!="Running":
        y="""apiVersion: v1
kind: Pod
metadata: {name: ctlgen, namespace: exp, labels: {app: ctlgen}}
spec:
  containers:
  - name: c
    image: python:3.12-alpine
    command: ["sleep","infinity"]
"""
        print(apply_yaml(y),flush=True)
        sh("kubectl -n exp wait --for=condition=Ready pod/ctlgen --timeout=180s",timeout=200)
    sh("kubectl -n exp cp ~/ebpf-testbed/genbin ctlgen:/tmp/genbin && kubectl -n exp exec ctlgen -- chmod +x /tmp/genbin")
    seq_code='''import subprocess,sys,json,time,threading
tag=sys.argv[1]; paths=sys.argv[2:5]; nseq=500; workers=25
attempted=[0]; confirmed=[0]; lock=threading.Lock(); t0=time.time()
def run_seq(i):
    for s,p in enumerate(paths):
        with lock: attempted[0]+=1
        r=subprocess.run([p,f"{tag}-seq{i}-step{s}"],capture_output=True)
        if r.returncode==0:
            with lock: confirmed[0]+=1
threads=[]
idx=list(range(nseq))
def worker():
    while True:
        with lock:
            if not idx: return
            i=idx.pop()
        run_seq(i)
for _ in range(workers):
    t=threading.Thread(target=worker); t.start(); threads.append(t)
for t in threads: t.join()
print(json.dumps({"type":"final","attempted":attempted[0],"confirmed":confirmed[0],"elapsed":round(time.time()-t0,3)}))
'''
    open("/tmp/seqgen.py","w").write(seq_code)
    sh("kubectl -n exp cp /tmp/seqgen.py ctlgen:/tmp/seqgen.py")
    print("ctlgen ready",sh("kubectl -n exp get pod ctlgen -o wide").stdout,flush=True)
def setup_uniq(path):
    d=os.path.dirname(path)
    sh(f"kubectl exec -n exp ctlgen -- sh -c 'mkdir -p {d} && cp /bin/true {path} && chmod +x {path}'",timeout=60)
def set_cap(cap,warm=True):
    lim="cpu=0" if cap=="uncapped" else f"cpu={cap}"
    print("SET_CAP",cap,flush=True)
    sh(f"kubectl set resources ds/tetragon -n kube-system -c tetragon --limits={lim}")
    r=sh("kubectl rollout status ds/tetragon -n kube-system --timeout=240s",timeout=300)
    print(r.stdout.strip(),r.stderr.strip()[-200:],flush=True)
    time.sleep(12)
    if warm:
        tag=f"warmB_{cap}_{int(time.time())%1000000}"
        uniq=f"/tmp/ctl/{tag}/true"; setup_uniq(uniq)
        for attempt in range(6):
            sh(f"kubectl exec -n exp ctlgen -- /tmp/genbin 500 500 {uniq} {tag} 8",timeout=120)
            time.sleep(6)
            try: got=metrics(uniq)["exec"][uniq]
            except Exception: got=None
            print("warm probe",cap,attempt,got,flush=True)
            if got and got>=450: break
            time.sleep(8)
def tetragon_pod():
    r=sh("kubectl -n kube-system get pod -l app.kubernetes.io/name=tetragon -o json",timeout=30)
    try:
        items=json.loads(r.stdout)["items"]
    except Exception:
        return None
    if not items: return None
    p=items[0]
    ready=None; started=None
    for c in p["status"].get("conditions",[]):
        if c["type"]=="Ready": ready={"status":c["status"],"lastTransitionTime":c.get("lastTransitionTime")}
    for cs in p["status"].get("containerStatuses",[]):
        if cs["name"]=="tetragon":
            st=cs.get("state",{}).get("running",{})
            started=st.get("startedAt")
    return {"name":p["metadata"]["name"],"uid":p["metadata"]["uid"],
            "creationTimestamp":p["metadata"]["creationTimestamp"],
            "phase":p["status"].get("phase"),"ready":ready,"tetragon_startedAt":started,
            "deletionTimestamp":p["metadata"].get("deletionTimestamp")}
def export_files():
    r=sh("docker exec ebpf-control-plane sh -c 'ls -la --time-style=full-iso /var/log/tetragon/; echo ---; ls -la --time-style=full-iso /var/log/pods/kube-system_tetragon-*/export-stdout/ 2>/dev/null'",timeout=30)
    return r.stdout
class StreamCounter:
    """Reader thread counting matched exec/exit IDs from a filtered stream."""
    def __init__(self,cmd,tag_uniq,t_launch,kind):
        self.cmd=cmd; self.uniq=tag_uniq; self.t_launch=t_launch; self.kind=kind
        self.exec_ids={}; self.exit_ids={}; self.lines=0; self.first_exec_receipt=None
        self.segments=[]; self.stop=False; self.proc=None; self.lock=threading.Lock()
        self.thread=threading.Thread(target=self._run,daemon=True)
    def start(self): self.thread.start()
    def _run(self):
        while not self.stop:
            seg_start=time.time()
            self.proc=subprocess.Popen(["bash","-c",self.cmd],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
            try:
                for line in self.proc.stdout:
                    receipt=time.time()
                    # kubectl --timestamps prefix
                    ts_prefix=None; payload=line
                    m=re.match(r'^(\d{4}-\d{2}-\d{2}T[\d:.]+Z) (\{.*)$',line.strip())
                    if m: ts_prefix=m.group(1); payload=m.group(2)
                    try: o=json.loads(payload)
                    except Exception: continue
                    for k,store in (("process_exec",self.exec_ids),("process_exit",self.exit_ids)):
                        if k in o:
                            p=o[k].get("process",{})
                            if p.get("binary")==self.uniq or self.uniq in (p.get("binary") or ""):
                                aid=p.get("arguments","")
                                with self.lock:
                                    self.lines+=1
                                    if aid not in store:
                                        store[aid]={"receipt_offset":round(receipt-self.t_launch,3),
                                                    "event_time":o.get("time"),"start_time":p.get("start_time"),
                                                    "kubectl_ts":ts_prefix}
                                        if k=="process_exec" and self.first_exec_receipt is None:
                                            self.first_exec_receipt=round(receipt-self.t_launch,3)
            except Exception as e:
                pass
            self.segments.append({"start_offset":round(seg_start-self.t_launch,2),
                                  "end_offset":round(time.time()-self.t_launch,2),
                                  "rc":self.proc.poll()})
            if self.stop: break
            time.sleep(0.5)
    def counts(self):
        with self.lock:
            return len(self.exec_ids),len(self.exit_ids)
    def terminate(self):
        self.stop=True
        if self.proc:
            try: self.proc.terminate()
            except Exception: pass
        time.sleep(1)
        if self.proc:
            try: self.proc.kill()
            except Exception: pass
def interp_confirmed(progress,offset):
    # progress entries have recv_offset, confirmed; linear interp
    pts=[(p["recv_offset"],p["confirmed"]) for p in progress if "confirmed" in p]
    if not pts: return None
    if offset<=pts[0][0]: return pts[0][1]
    for (t1,c1),(t2,c2) in zip(pts,pts[1:]):
        if t1<=offset<=t2:
            return round(c1+(c2-c1)*(offset-t1)/max(t2-t1,1e-9),1)
    return pts[-1][1]

def exp4_rep(cap,rep):
    tag=f"rst17_{cap}_{rep}_{int(time.time())%100000}"
    uniq=f"/tmp/ctl/{tag}/true"; setup_uniq(uniq)
    sh("mkdir -p /tmp/blockb")
    pod_before=tetragon_pod()
    files_before=export_files()
    t_launch=time.time()
    # streams filtered to uniq
    file_stream=StreamCounter(
        f"docker exec ebpf-control-plane tail -n 0 -F -s 0.1 /var/log/tetragon/tetragon.log 2>/dev/null | grep --line-buffered -F '{uniq}'",
        uniq,t_launch,"export_file_tail")
    kube_stream=StreamCounter(
        f"kubectl logs -n kube-system -l app.kubernetes.io/name=tetragon -c export-stdout -f --tail=0 --timestamps 2>/dev/null | grep --line-buffered -F '{uniq}'",
        uniq,t_launch,"kubectl_logs_stream")
    file_stream.start(); kube_stream.start(); time.sleep(2)
    n=180000; rate=2000
    proc=subprocess.Popen(["kubectl","exec","-n","exp","ctlgen","--","/tmp/genbin",str(rate),str(n),uniq,tag,"8"],
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    progress=[]; final={}
    def reader():
        for line in proc.stdout:
            now=time.time()
            try: o=json.loads(line)
            except Exception: continue
            o["recv_offset"]=round(now-t_launch,3); progress.append(o)
            if o.get("type")=="final": final.update(o)
    th=threading.Thread(target=reader,daemon=True); th.start()
    series=[]; deleted=False; delete_offset=None; delete_cmd=None
    stable_since=None; last_key=None; deadline_offset=None
    while True:
        t0=time.time(); off=round(t0-t_launch,2)
        entry={"t":off}
        try:
            m=metrics(uniq)
            entry["exec"]=m["exec"][uniq]; entry["exit"]=m["exit"][uniq]
            entry["exported"]=m["counters"]["tetragon_events_exported_total"]
            entry["counters"]={k.replace("tetragon_",""):v for k,v in m["counters"].items()}
            key=(entry["exec"],entry["exported"])
        except Exception as e:
            entry["scrape_error"]=str(e)[:100]; key=last_key
        fe,fx=file_stream.counts(); ke,kx=kube_stream.counts()
        entry["export_file_exec_unique"]=fe; entry["export_file_exit_unique"]=fx
        entry["kubectl_stream_exec_unique"]=ke; entry["kubectl_stream_exit_unique"]=kx
        try: entry["pod"]=tetragon_pod()
        except Exception as e: entry["pod_error"]=str(e)[:80]
        series.append(entry)
        if not deleted and off>=12:
            # delete ~10s after gen start (launch+2 stream setup + exec latency)
            pod_before=entry.get("pod") or pod_before
            r=sh("kubectl delete pod -n kube-system -l app.kubernetes.io/name=tetragon --wait=false",timeout=60)
            deleted=True; delete_offset=round(time.time()-t_launch,3)
            delete_cmd={"rc":r.returncode,"out":r.stdout.strip()[-200:],"err":r.stderr.strip()[-200:]}
            print(f"DELETED {cap} rep{rep} at {delete_offset}",flush=True)
        gen_done=proc.poll() is not None and bool(final)
        if gen_done:
            if deadline_offset is None: deadline_offset=final["recv_offset"]
            if key==last_key and key is not None:
                if stable_since is None: stable_since=time.time()
                if time.time()-stable_since>=10: break
            else: stable_since=None
            if time.time()-t_launch-deadline_offset>75: break
        last_key=key
        dt=1.0-(time.time()-t0)
        if dt>0: time.sleep(dt)
        if time.time()-t_launch>420:
            print("REP TIMEOUT",tag,flush=True); proc.kill(); break
    proc.wait(timeout=60); th.join(timeout=10)
    time.sleep(3)
    file_stream.terminate(); kube_stream.terminate()
    # post-hoc channels
    since=datetime.datetime.fromtimestamp(t_launch-5,datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lr=sh(f"kubectl logs -n kube-system -l app.kubernetes.io/name=tetragon -c export-stdout --since-time={since} --timestamps 2>/dev/null | grep -F '{uniq}'",timeout=300)
    post_ids={}; post_exit={}
    for line in lr.stdout.splitlines():
        m=re.match(r'^(\d{4}-\d{2}-\d{2}T[\d:.]+Z) (\{.*)$',line.strip())
        payload=m.group(2) if m else line
        try: o=json.loads(payload)
        except Exception: continue
        for k,store in (("process_exec",post_ids),("process_exit",post_exit)):
            if k in o and o[k].get("process",{}).get("binary")==uniq:
                store[o[k]["process"].get("arguments","")]={"event_time":o.get("time"),"kubectl_ts":m.group(1) if m else None}
    fr=sh(f"docker exec ebpf-control-plane sh -c \"grep -h -F '{uniq}' /var/log/tetragon/*.log 2>/dev/null\"",timeout=300)
    file_post_ids={}; file_post_exit={}
    for line in fr.stdout.splitlines():
        try: o=json.loads(line)
        except Exception: continue
        for k,store in (("process_exec",file_post_ids),("process_exit",file_post_exit)):
            if k in o and o[k].get("process",{}).get("binary")==uniq:
                store[o[k]["process"].get("arguments","")]={"event_time":o.get("time"),"start_time":o[k]["process"].get("start_time")}
    try: final_metrics=metrics(uniq)
    except Exception: final_metrics={"exec":{uniq:None},"exit":{uniq:None},"counters":{}}
    # analysis
    old_max=max([s["exec"] for s in series if "exec" in s and delete_offset and s["t"]<delete_offset],default=None)
    new_series=[s for s in series if "exec" in s and delete_offset and s["t"]>delete_offset]
    # new pod segment: exec resets; first >0 after a scrape error or after exec < old_max
    first_new=None
    seen_reset=False
    for s in new_series:
        if old_max is not None and s["exec"]<old_max: seen_reset=True
        if seen_reset and s["exec"]>0:
            first_new=s; break
    if first_new is None:
        # maybe old_max small; take first exec>0 after delete with pod name changed
        for s in new_series:
            if s["exec"]>0 and s.get("pod") and pod_before and s["pod"]["name"]!=pod_before["name"]:
                first_new=s; break
    # sustained recovery: rolling 5s metrics delivered / confirmed >=0.9
    sustained=None
    if first_new:
        for s in series:
            if s["t"]<first_new["t"] or "exec" not in s: continue
            prev=[x for x in series if "exec" in x and x["t"]<=s["t"]-5]
            if not prev: continue
            p=prev[-1]
            if p["t"]<delete_offset: continue
            d_exec=s["exec"]-p["exec"]
            c_now=interp_confirmed(progress,s["t"]); c_prev=interp_confirmed(progress,p["t"])
            if c_now is None or c_prev is None or c_now-c_prev<100: continue
            if d_exec/(c_now-c_prev)>=0.9:
                sustained={"t":s["t"],"window_delivered":d_exec,"window_confirmed":round(c_now-c_prev,1),
                           "ratio":round(d_exec/(c_now-c_prev),3)}
                break
    # export first after delete (receipt)
    def first_after(store):
        cand=[(v["receipt_offset"],k,v) for k,v in store.items() if v.get("receipt_offset") is not None and delete_offset and v["receipt_offset"]>delete_offset]
        return min(cand) if cand else None
    fe_first=first_after(file_stream.exec_ids); ke_first=first_after(kube_stream.exec_ids)
    # pod ready: first series pod != before with Ready True
    pod_ready=None; pod_new=None
    for s in series:
        p=s.get("pod")
        if p and pod_before and p["name"]!=pod_before["name"]:
            if pod_new is None: pod_new={"t":s["t"],**p}
            if p.get("ready",{}).get("status")=="True":
                pod_ready={"t":s["t"],**p}; break
    confirmed=final.get("confirmed")
    r={"stage":"exp4_restart","cap":cap,"rep":rep,"tag":tag,"uniq":uniq,"rate_target":rate,"n_target":n,
       "attempted":final.get("attempted"),"confirmed":confirmed,"gen_elapsed_s":final.get("elapsed"),
       "achieved_rate":round(confirmed/final["elapsed"],1) if confirmed and final.get("elapsed") else None,
       "delete_offset_s":delete_offset,"delete_cmd":delete_cmd,"pod_before":pod_before,
       "pod_new_first_seen":pod_new,"pod_ready_first_seen":pod_ready,
       "old_segment_exec_max":old_max,
       "first_new_metrics":({"t":first_new["t"],"exec":first_new["exec"]} if first_new else None),
       "blind_metrics_s":(round(first_new["t"]-delete_offset,2) if first_new and delete_offset else None),
       "sustained_recovery":sustained,
       "blind_to_sustained_s":(round(sustained["t"]-delete_offset,2) if sustained and delete_offset else None),
       "first_export_file_after_delete":({"receipt_offset":fe_first[0],"id":fe_first[1],**fe_first[2]} if fe_first else None),
       "first_kubectl_stream_after_delete":({"receipt_offset":ke_first[0],"id":ke_first[1],**ke_first[2]} if ke_first else None),
       "confirmed_at_delete":interp_confirmed(progress,delete_offset) if delete_offset else None,
       "confirmed_at_first_new":interp_confirmed(progress,first_new["t"]) if first_new else None,
       "confirmed_at_sustained":interp_confirmed(progress,sustained["t"]) if sustained else None,
       "confirmed_at_pod_ready":interp_confirmed(progress,pod_ready["t"]) if pod_ready else None,
       "final_metrics_exec":final_metrics["exec"].get(uniq),"final_metrics_exit":final_metrics["exit"].get(uniq),
       "export_file_stream_exec_unique":len(file_stream.exec_ids),"export_file_stream_exit_unique":len(file_stream.exit_ids),
       "kubectl_stream_exec_unique":len(kube_stream.exec_ids),"kubectl_stream_exit_unique":len(kube_stream.exit_ids),
       "kubectl_posthoc_exec_unique":len(post_ids),"kubectl_posthoc_exit_unique":len(post_exit),
       "export_file_posthoc_exec_unique":len(file_post_ids),"export_file_posthoc_exit_unique":len(file_post_exit),
       "file_stream_segments":file_stream.segments,"kubectl_stream_segments":kube_stream.segments,
       "scrape_errors":sum(1 for s in series if "scrape_error" in s),
       "deadline_offset_s":deadline_offset,"export_files_before":files_before,"export_files_after":export_files(),
       "progress":progress,"series":series}
    if r["confirmed_at_delete"] is not None and r["confirmed_at_first_new"] is not None:
        r["confirmed_during_blind_metrics"]=round(r["confirmed_at_first_new"]-r["confirmed_at_delete"],1)
    rec(r)
    time.sleep(10)
def exp4():
    ensure_ctlgen()
    for cap,reps in [("uncapped",5),("100m",3)]:
        set_cap(cap)
        for rep in range(reps):
            exp4_rep(cap,rep)
    set_cap("uncapped")
    rec({"stage":"exp4_done","pods":sh("kubectl get pods -A -o wide | grep -E 'tetragon|exp|atk'").stdout})
    print("EXP4_DONE",flush=True)

def parse_channel_ids(lines,tag,uniq_paths=None):
    # returns exec id dict for seq tag
    ids={}
    for line in lines:
        if tag not in line: continue
        m=re.match(r'^(\d{4}-\d{2}-\d{2}T[\d:.]+Z) (\{.*)$',line.strip())
        payload=m.group(2) if m else line
        try: o=json.loads(payload)
        except Exception: continue
        if "process_exec" in o:
            p=o["process_exec"].get("process",{})
            a=p.get("arguments","")
            mm=re.match(rf"{re.escape(tag)}-seq(\d+)-step(\d)$",a)
            if mm:
                ids[a]={"seq":int(mm.group(1)),"step":int(mm.group(2)),"binary":p.get("binary"),
                        "event_time":o.get("time"),"start_time":p.get("start_time"),
                        "kubectl_ts":m.group(1) if m else None,"dup":ids.get(a,{}).get("dup",0)+ (1 if a in ids else 0)}
    return ids
def seq_stats(ids):
    seen={}
    for v in ids.values(): seen.setdefault(v["seq"],set()).add(v["step"])
    return {"exec_unique_ids":len(ids),"seq_seen_any":len(seen),
            "seq_complete":sum(1 for v in seen.values() if len(v)==3),
            "step_counts":[sum(1 for v in ids.values() if v["step"]==s) for s in range(3)],
            "duplicates":sum(v.get("dup",0) for v in ids.values())}
def exp5_rep(cap,rep):
    tag=f"seq17_{cap}_{rep}_{int(time.time())%100000}"
    paths=[f"/tmp/ctl/{tag}/step{s}/true" for s in range(3)]
    for p in paths: setup_uniq(p)
    bg_uniq=f"/tmp/ctl/{tag}bg/true"; setup_uniq(bg_uniq)
    files_before=export_files()
    before=metrics(paths)
    t_launch=time.time()
    # streams filtered to seq tag (not bg)
    file_cmd=f"docker exec ebpf-control-plane tail -n 0 -F -s 0.1 /var/log/tetragon/tetragon.log 2>/dev/null | grep --line-buffered -F '{tag}-seq'"
    kube_cmd=f"kubectl logs -n kube-system -l app.kubernetes.io/name=tetragon -c export-stdout -f --tail=0 --timestamps 2>/dev/null | grep --line-buffered -F '{tag}-seq'"
    # reuse StreamCounter with uniq=tag prefix trick: binary check fails; instead collect raw via files
    sh("mkdir -p /tmp/blockb")
    f_file=f"/tmp/blockb/{tag}_file.log"; f_kube=f"/tmp/blockb/{tag}_kube.log"
    sp1=subprocess.Popen(["bash","-c",f"{file_cmd} > {f_file}"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    sp2=subprocess.Popen(["bash","-c",f"{kube_cmd} > {f_kube}"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    time.sleep(2)
    res={}
    def bgf():
        r=sh(f"kubectl exec -n exp ctlgen -- /tmp/genbin 2000 30000 {bg_uniq} {tag}bg 8",timeout=300)
        res["bg"]=r.stdout; res["bg_t"]=time.time()-t_launch
    def sqf():
        r=sh(f"kubectl exec -n exp ctlgen -- python3 /tmp/seqgen.py {tag} {' '.join(paths)}",timeout=300)
        res["seq"]=r.stdout; res["seq_t"]=time.time()-t_launch; res["seq_err"]=r.stderr[-300:]
    t1=threading.Thread(target=bgf); t2=threading.Thread(target=sqf)
    t1.start(); time.sleep(0.5); t2.start(); t1.join(); t2.join()
    # quiescence on step metrics + exported
    series=[]; stable_since=None; last_key=None; t_end=time.time()
    while time.time()-t_end<90:
        t0=time.time()
        try:
            m=metrics(paths)
            key=(tuple(m["exec"][p] for p in paths),m["counters"]["tetragon_events_exported_total"])
            series.append({"t":round(t0-t_launch,2),"step_exec":[m["exec"][p] for p in paths],
                           "exported":m["counters"]["tetragon_events_exported_total"],
                           "notify":m["counters"]["tetragon_notify_overflowed_events_total"],
                           "queue_lost":m["counters"]["tetragon_observer_ringbuf_queue_events_lost_total"],
                           "bpf_missed":m["counters"]["tetragon_bpf_missed_events_total"]})
        except Exception as e:
            series.append({"t":round(t0-t_launch,2),"scrape_error":str(e)[:80]}); key=last_key
        if key==last_key and key is not None:
            if stable_since is None: stable_since=time.time()
            if time.time()-stable_since>=8: break
        else: stable_since=None
        last_key=key
        dt=1.0-(time.time()-t0)
        if dt>0: time.sleep(dt)
    time.sleep(3)
    for sp in (sp1,sp2):
        try: sp.terminate()
        except Exception: pass
    time.sleep(2)
    for sp in (sp1,sp2):
        try: sp.kill()
        except Exception: pass
    after=metrics(paths+ [bg_uniq])
    # channels
    def read_lines(fn):
        try: return open(fn,errors="ignore").read().splitlines()
        except Exception: return []
    file_stream_ids=parse_channel_ids(read_lines(f_file),tag)
    kube_stream_ids=parse_channel_ids(read_lines(f_kube),tag)
    since=datetime.datetime.fromtimestamp(t_launch-5,datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lr=sh(f"kubectl logs -n kube-system -l app.kubernetes.io/name=tetragon -c export-stdout --since-time={since} --timestamps 2>/dev/null | grep -F '{tag}-seq'",timeout=300)
    kube_post_ids=parse_channel_ids(lr.stdout.splitlines(),tag)
    fr=sh(f"docker exec ebpf-control-plane sh -c \"grep -h -F '{tag}-seq' /var/log/tetragon/*.log 2>/dev/null\"",timeout=300)
    file_post_ids=parse_channel_ids(fr.stdout.splitlines(),tag)
    try: g=json.loads(res["seq"].strip().splitlines()[-1])
    except Exception: g={"attempted":None,"confirmed":None,"raw":res.get("seq","")[-300:]}
    try: bg=json.loads(res["bg"].strip().splitlines()[-1])
    except Exception: bg={}
    expected={f"{tag}-seq{i}-step{s}" for i in range(500) for s in range(3)}
    def recon(ids):
        st=seq_stats(ids)
        st["missing_ids"]=len(expected-set(ids.keys()))
        st["unexpected_ids"]=len(set(ids.keys())-expected)
        return st
    # lag event_time-start_time for file posthoc
    lags=[]
    for v in file_post_ids.values():
        try:
            et=datetime.datetime.fromisoformat(v["event_time"].replace("Z","+00:00"))
            st_=datetime.datetime.fromisoformat(v["start_time"].replace("Z","+00:00"))
            lags.append((et-st_).total_seconds())
        except Exception: pass
    lags.sort()
    def pct(p):
        return round(lags[min(len(lags)-1,int(p*len(lags)))],3) if lags else None
    r={"stage":"exp5_sequence","cap":cap,"rep":rep,"tag":tag,"paths":paths,"bg_uniq":bg_uniq,
       "bg_rate_target":2000,"bg_n":30000,"bg_attempted":bg.get("attempted"),"bg_confirmed":bg.get("confirmed"),
       "bg_elapsed_s":bg.get("elapsed"),"seq_attempted":g.get("attempted"),"seq_confirmed":g.get("confirmed"),
       "seq_elapsed_s":g.get("elapsed"),"seq_err":res.get("seq_err"),
       "metrics_step_exec":[after["exec"][p] for p in paths],
       "metrics_step_exit":[after["exit"][p] for p in paths],
       "metrics_bg_exec":after["exec"].get(bg_uniq),
       "channels":{"export_file_tail_stream":recon(file_stream_ids),
                   "kubectl_logs_stream":recon(kube_stream_ids),
                   "kubectl_logs_posthoc":recon(kube_post_ids),
                   "export_file_posthoc_all_rotated":recon(file_post_ids)},
       "counter_deltas":{c:after["counters"][c]-before["counters"][c] for c in COUNTERS},
       "export_lag_s":{"n":len(lags),"p50":pct(0.5),"p95":pct(0.95),"max":round(lags[-1],3) if lags else None},
       "export_files_before":files_before,"export_files_after":export_files(),
       "stream_file_bytes":{"file":os.path.getsize(f_file) if os.path.exists(f_file) else None,
                            "kube":os.path.getsize(f_kube) if os.path.exists(f_kube) else None},
       "series":series}
    rec(r)
    sh(f"rm -f {f_file} {f_kube}")
    time.sleep(5)
def exp5():
    ensure_ctlgen()
    # artifact config record
    rec({"stage":"exp5_artifact_config",
         "tetragon_cm_export":sh("kubectl -n kube-system get cm tetragon-config -o json | python3 -c \"import json,sys; d=json.load(sys.stdin)['data']; print({k:v for k,v in d.items() if 'export' in k})\"").stdout,
         "export_stdout_args":sh("kubectl -n kube-system get ds tetragon -o json | python3 -c \"import json,sys; d=json.load(sys.stdin); [print(c['name'],c['image'],c.get('args')) for c in d['spec']['template']['spec']['containers']]\"").stdout,
         "volumes":sh("kubectl -n kube-system get ds tetragon -o json | python3 -c \"import json,sys; print(json.load(sys.stdin)['spec']['template']['spec']['volumes'])\"").stdout,
         "export_files":export_files(),
         "kubelet_log_config_grep":sh("docker exec ebpf-control-plane sh -c 'grep -iE \"containerLog\" /var/lib/kubelet/config.yaml; echo rc=$?'").stdout})
    for cap in ["uncapped","250m","100m"]:
        set_cap(cap)
        for rep in range(5):
            exp5_rep(cap,rep)
    set_cap("uncapped")
    rec({"stage":"exp5_done","pods":sh("kubectl get pods -A -o wide | grep -E 'tetragon|exp|atk'").stdout})
    print("EXP5_DONE",flush=True)

if __name__=="__main__":
    stage=sys.argv[1]
    if disk_free_gb()<5.5:
        print("DISK LOW ABORT",disk_free_gb()); sys.exit(3)
    {"exp3":exp3,"exp4":exp4,"exp5":exp5}[stage]()
