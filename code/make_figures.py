#!/usr/bin/env python3
"""Regenerate TNSM manuscript figures (IEEE style, grayscale-safe)."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch
import os

OUT = os.path.join(os.path.dirname(__file__), "..", "figures")
plt.rcParams.update({
    "font.family": "serif", "font.size": 8,
    "axes.linewidth": 0.8, "xtick.labelsize": 7.5, "ytick.labelsize": 7.5,
})

# ---------- Calibration ----------
# actual, CI lo/hi, export-implied, health-implied (None = not read)
cells = [
    ("Uncapped",      100.00, 100.00, 100.00, 100.0, 100.00),
    ("250m\nrecorded", 98.92,  97.95,  99.68, 100.0, None),
    ("100m\nrecorded", 51.55,  48.04,  54.71, 100.0, None),
    ("250m\nrerun",    96.92,  94.83,  98.53, 100.0, 96.96),   # 100-3.04 bpf_missed
    ("100m\nrerun",    57.96,  51.35,  64.47, 100.0, 70.51),   # 100-29.49 missed+queue
]
labels = [c[0] for c in cells]
actual = np.array([c[1] for c in cells])
yerr = np.array([[c[1]-c[2] for c in cells], [c[3]-c[1] for c in cells]])
export = np.array([c[4] for c in cells], dtype=float)
health = [c[5] for c in cells]

fig, ax = plt.subplots(figsize=(3.5, 2.6))
x = np.arange(len(cells)); w = 0.26
ax.bar(x - w, actual, w, color="#333333", label="Actual coverage",
       yerr=yerr, error_kw=dict(ecolor="black", lw=0.8, capsize=2))
ax.bar(x, export, w, color="white", edgecolor="black", hatch="///",
       label="Export-counter implied")
hx = [i + w for i, h in enumerate(health) if h is not None]
hv = [h for h in health if h is not None]
ax.bar(hx, hv, w, color="#9e9e9e", edgecolor="black", hatch="...",
       label="Health-counter implied")
for i, h in enumerate(health):
    if h is None:
        ax.text(i + w, 3, "n/a", ha="center", va="bottom", fontsize=7, style="italic")
for i, v in enumerate(actual):
    ax.text(i - w, v + yerr[1][i] + 1.5, f"{v:.1f}", ha="center", va="bottom", fontsize=7)
ax.set_xticks(x); ax.set_xticklabels(labels)
ax.set_ylabel("Coverage (%)")
ax.set_ylim(0, 118)
ax.set_yticks([0, 20, 40, 60, 80, 100])
ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.14), ncol=2,
          frameon=False, fontsize=7, handlelength=1.6, columnspacing=1.0)
ax.spines[["top", "right"]].set_visible(False)
fig.tight_layout()
fig.savefig(os.path.join(OUT, "fig-calibration.pdf"), bbox_inches="tight")
fig.savefig(os.path.join(OUT, "fig-calibration.png"), dpi=300, bbox_inches="tight")
plt.close(fig)

with open(os.path.join(OUT, "fig-calibration-data.csv"), "w") as f:
    f.write("cell,actual_pct,ci_lo,ci_hi,export_implied_pct,health_implied_pct\n")
    for c in cells:
        h = "" if c[5] is None else f"{c[5]:.2f}"
        f.write(f"{c[0].replace(chr(10),' ')},{c[1]},{c[2]},{c[3]},{c[4]:.0f},{h}\n")

# ---------- Admission matrix ----------
arms = ["P0 none", "P1a ipBlock", "P1b iptables", "P2 identity", "P3 +admission"]
scen = ["Legit", "Attacker", "Spoof", "S3", "S3b*", "HostNet"]
M = np.array([
    [100, 100, 0, 100, 100, 100],
    [0,   0,   0, 0,   0,   100],
    [100, 0,   0, 0,   0,   0],
    [100, 0,   0, 0,   100, 100],
    [100, 0,   0, 0,   0,   100],
])
# desired: legit admitted (100), all attack scenarios denied (0)
desired = np.zeros_like(M); desired[:, 0] = 100
ok = (M == desired)

fig, ax = plt.subplots(figsize=(3.5, 2.7))
for i in range(len(arms)):
    for j in range(len(scen)):
        face = "#cfe3cf" if ok[i, j] else "#e8c4c4"   # light green / light red, grayscale-distinct with hatch
        hatch = None if ok[i, j] else "xx"
        ax.add_patch(plt.Rectangle((j, len(arms)-1-i), 1, 1, facecolor=face,
                                   edgecolor="white", linewidth=1.5, hatch=hatch))
        ax.text(j + 0.5, len(arms)-1-i + 0.5, str(M[i, j]),
                ha="center", va="center", fontsize=8)
ax.set_xlim(0, len(scen)); ax.set_ylim(0, len(arms))
ax.set_xticks(np.arange(len(scen)) + 0.5); ax.set_xticklabels(scen)
ax.set_yticks(np.arange(len(arms)) + 0.5); ax.set_yticklabels(arms[::-1])
ax.tick_params(length=0)
for s in ax.spines.values():
    s.set_visible(False)
ax.legend(handles=[Patch(facecolor="#cfe3cf", edgecolor="gray", label="Desired outcome"),
                   Patch(facecolor="#e8c4c4", edgecolor="gray", hatch="xx",
                         label="Undesired outcome")],
          loc="upper center", bbox_to_anchor=(0.5, 1.16), ncol=2,
          frameon=False, fontsize=7, handlelength=1.6, columnspacing=1.0)
fig.tight_layout()
fig.savefig(os.path.join(OUT, "fig-admission-matrix.pdf"), bbox_inches="tight")
fig.savefig(os.path.join(OUT, "fig-admission-matrix.png"), dpi=300, bbox_inches="tight")
plt.close(fig)
print("figures written to", OUT)
