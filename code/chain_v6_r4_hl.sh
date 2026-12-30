#!/bin/bash
# Watcher v3 HOST-LIMITED: load<30 x3 -> blocks A B Ccal C, runner_v6_r3_hl.
# Dated amendment 2026-12-29 22:04 PST user gate 500: preflight >=500 exec/s,
# target rates scaled 1/6, validity achieved 90-110% scaled target.
# NOT original 1000-3000/s validation; outputs *-HL, label host-limited.
# Exit 4 from a block = environment not ready: back to load wait, retry block
# (clean cells skipped on resume, invalid segregated). Max wall 20h.
cd ~/ebpf-testbed/v6prospective || exit 1
echo "CHAIN_R2_START $(date -Is) kernel=$(uname -r) nproc=$(nproc)"
echo "ENV_LABEL host_limited amendment=2026-12-29_gate500_rate_scale_1_6_vfork_tiny load_gate=<30 sustained 3x60s preflight_gate=>=500exec/s validity=achieved_90_110pct_scaled gpd=masked"
uptime
deadline=$(( $(date +%s) + 20*3600 ))
run_block() {
  local block=$1
  while true; do
    # load gate
    local ok=0
    while [ $ok -lt 3 ]; do
      if [ $(date +%s) -gt $deadline ]; then echo "CHAIN_R2_DEADLINE"; return 9; fi
      load1=$(awk '{print $1}' /proc/loadavg)
      if awk "BEGIN{exit !($load1 < 30)}"; then ok=$((ok+1)); else ok=0; fi
      echo "WAIT $(date -Is) block=$block load1=$load1 ok=$ok"
      sleep 60
    done
    echo "LOAD_SETTLED $(date -Is) block=$block"; uptime
    if [ "$block" = "Ccal" ]; then
      kubectl apply -f tracingpolicy-openat.yaml; sleep 20
    fi
    python3 runner_v6_r4_hl.py "$block"; rc=$?
    echo "BLOCK $block EXIT $rc $(date -Is)"
    if [ $rc -eq 0 ]; then return 0; fi
    if [ $rc -eq 4 ]; then echo "ENV_RETRY block=$block after 300s"; sleep 300; continue; fi
    return $rc
  done
}
for b in A B Ccal C; do
  run_block $b; rc=$?
  echo "BLOCK $b FINAL_RC $rc $(date -Is)"
  if [ $rc -ne 0 ]; then break; fi
done
echo "CLEANUP $(date -Is)"
kubectl delete -f tracingpolicy-openat.yaml --ignore-not-found
kubectl set resources ds/tetragon -n kube-system -c tetragon --limits=cpu=0
kubectl rollout status ds/tetragon -n kube-system --timeout=240s
# restore kyverno controllers scaled to 0 on 2026-12-27
kubectl -n kyverno scale deploy kyverno-background-controller kyverno-cleanup-controller kyverno-reports-controller --replicas=1 2>/dev/null
kubectl -n exp exec ctlgen -- sh -c 'killall genfast genmixfast genbin genmix 2>/dev/null; true'
echo "CHAIN_R2_DONE $(date -Is)"; uptime; df -h / | tail -1; ls -la v6-*-HL*.jsonl 2>/dev/null
