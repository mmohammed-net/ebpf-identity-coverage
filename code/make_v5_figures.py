#!/usr/bin/env python3
"""Regenerate v5 manuscript figures from raw data (relative paths only).

Inputs: ../../data/{sustained-2026-12-17.jsonl,
sustained-backlog.csv}; forecast/identity MAEs are the audited values in
data/v5-forecast-audit.md (exact recomputation, n labelled in figure).
Outputs: ../figures/fig-{admission-matrix,regimes,backlog,estimator}-v5.{pdf,png}
plus fig-regimes-v5-data.csv / fig-backlog-v5-data.csv summaries.
"""
import collections, csv, json, os, statistics
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "figures")
RAW = os.path.join(HERE, "..", "..", "data", "recorded-run")
os.makedirs(OUT, exist_ok=True)
plt.rcParams.update({"font.family": "serif", "font.size": 8,
                     "axes.linewidth": 0.8, "xtick.labelsize": 7.5,
                     "ytick.labelsize": 7.5})

def save(fig, name):
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, name + ".pdf"), bbox_inches="tight")
    fig.savefig(os.path.join(OUT, name + ".png"), dpi=300, bbox_inches="tight")
    plt.close(fig)

# ---------- Admission matrix: P3 copied-label cells are creation-denied ----------
arms = ["P0 none", "P1a ipBlock", "P1b iptables", "P2 identity", "P3 +admission"]
scen = ["Legit", "Attacker", "Spoof", "S3", "S3b*", "HostNet†"]
M = np.array([[100,100,0,100,100,100],[0,0,0,0,0,100],[100,0,0,0,0,0],
              [100,0,0,0,100,100],[100,0,0,0,0,100]])
desired = np.array([[1,0,1,0,0,0],[0,1,1,1,1,0],[1,1,1,1,1,1],
                    [1,1,1,1,0,0],[1,1,1,1,1,0]], bool)
# P3 row, S3/S3b columns: creation attempts denied (0 created/100), a different
# measure from admission; mark with dagger + dotted pattern, not plain green.
creation = {(4, 3), (4, 4)}
fig, ax = plt.subplots(figsize=(3.5, 2.7))
for i in range(5):
    for j in range(6):
        if (i, j) in creation:
            face, hatch = "#d9e6f2", ".."
        elif desired[i, j]:
            face, hatch = "#cfe3cf", None
        else:
            face, hatch = "#e8c4c4", "xx"
        ax.add_patch(plt.Rectangle((j, i), 1, 1, facecolor=face,
                                   edgecolor="white", linewidth=1.5, hatch=hatch))
        label = "0‡" if (i, j) in creation else str(M[i, j])
        ax.text(j + .5, i + .5, label, ha="center", va="center", fontsize=8)
ax.set_xlim(0, 6); ax.set_ylim(5, 0)
ax.set_xticks(np.arange(6) + .5); ax.set_xticklabels(scen, fontsize=7)
ax.set_yticks(np.arange(5) + .5); ax.set_yticklabels(arms, fontsize=7)
ax.tick_params(length=0)
for s in ax.spines.values():
    s.set_visible(False)
ax.legend(handles=[Patch(facecolor="#cfe3cf", edgecolor="gray", label="Desired"),
                   Patch(facecolor="#e8c4c4", edgecolor="gray", hatch="xx",
                         label="Undesired"),
                   Patch(facecolor="#d9e6f2", edgecolor="gray", hatch="..",
                         label="‡Creation denied")],
          loc="upper center", bbox_to_anchor=(0.5, 1.18), ncol=3,
          frameon=False, fontsize=6.5, handlelength=1.4, columnspacing=0.8)
save(fig, "fig-admission-matrix-v5")

# ---------- Regimes: deadline + quiescence labels, rep-range error bars ----------
rows = [json.loads(l) for l in open(os.path.join(RAW, "sustained-2026-12-17.jsonl"))]
def cov(rs, field):
    return [r[field] / r["confirmed"] * 100 for r in rs]
conds = [("250m\nburst", [r for r in rows if r["stage"] == "burst" and r["cap"] == "250m"]),
         ("100m\nburst", [r for r in rows if r["stage"] == "burst" and r["cap"] == "100m"]),
         ("250m/2000\nsust.", [r for r in rows if r["stage"] == "sustained" and r["cap"] == "250m" and r["rate_target"] == 2000]),
         ("100m/1000\nsust.", [r for r in rows if r["stage"] == "sustained" and r["cap"] == "100m" and r["rate_target"] == 1000]),
         ("100m/2000\nsust.", [r for r in rows if r["stage"] == "sustained" and r["cap"] == "100m" and r["rate_target"] == 2000])]
fig, ax = plt.subplots(figsize=(3.5, 2.5))
w = 0.38
summary = []
for i, (lab, rs) in enumerate(conds):
    for k, (field, color, name) in enumerate(
            [("exec_at_deadline", "#999999", "Deadline"),
             ("exec_quiescence", "#222222", "Quiescence")]):
        v = cov(rs, field); m = statistics.mean(v)
        err = [[m - min(v)], [max(v) - m]]
        x = i + (k - 0.5) * w
        ax.bar(x, m, w, color=color, label=name if i == 0 else None,
               yerr=err, error_kw=dict(ecolor="black", lw=0.8, capsize=2))
        ax.text(x, max(v) + 2.5, f"{m:.1f}", ha="center", va="bottom", fontsize=6.5)
        summary.append([lab.replace("\n", " "), name, len(v), round(m, 2),
                        round(min(v), 2), round(max(v), 2)])
ax.set_xticks(range(len(conds)))
ax.set_xticklabels([c[0] for c in conds], fontsize=6.5)
ax.set_ylabel("Metrics-channel exec coverage (%)")
ax.set_ylim(0, 118); ax.set_yticks([0, 25, 50, 75, 100])
ax.legend(frameon=False, fontsize=7, loc="upper right")
ax.spines[["top", "right"]].set_visible(False)
save(fig, "fig-regimes-v5")
with open(os.path.join(OUT, "fig-regimes-v5-data.csv"), "w", newline="") as f:
    wr = csv.writer(f); wr.writerow(["condition", "point", "n_reps", "mean_pct", "min_pct", "max_pct"])
    wr.writerows(summary)

# ---------- Backlog: all six capped sustained conditions, rep min-max band ----------
brows = list(csv.DictReader(open(os.path.join(RAW, "sustained-backlog.csv"))))
styles = {("250m", "1000"): ("-", "#1b7837"), ("250m", "2000"): ("-", "#762a83"),
          ("250m", "3000"): ("--", "#762a83"), ("100m", "1000"): ("-", "#b2182b"),
          ("100m", "2000"): ("--", "#b2182b"), ("100m", "3000"): (":", "#b2182b")}
fig, ax = plt.subplots(figsize=(3.5, 2.5))
bsummary = []
for (cap, rate), (ls, color) in styles.items():
    series = collections.defaultdict(list)
    for r in brows:
        if r["stage"] == "sustained" and r["cap"] == cap and r["rate_target"] == rate:
            t = float(r["t_gen_s"])
            if 0 <= t <= 225:
                series[round(t)].append(float(r["backlog"]) / 1000)
    xs = sorted(series)
    mean = [statistics.mean(series[x]) for x in xs]
    lo = [min(series[x]) for x in xs]; hi = [max(series[x]) for x in xs]
    ax.plot(xs, mean, ls, color=color, lw=1.4, label=f"{cap}/{rate}")
    ax.fill_between(xs, lo, hi, color=color, alpha=0.15, linewidth=0)
    bsummary.append([cap, rate, max(hi), xs[int(np.argmax(hi))]])
ax.set_xlabel("Generator time (s)"); ax.set_ylabel("Backlog (k events)")
ax.set_xlim(0, 225)
ax.legend(frameon=False, fontsize=6.5, ncol=3, loc="upper left")
ax.spines[["top", "right"]].set_visible(False)
save(fig, "fig-backlog-v5")
with open(os.path.join(OUT, "fig-backlog-v5-data.csv"), "w", newline="") as f:
    wr = csv.writer(f); wr.writerow(["cap", "rate_target", "max_rep_backlog_k", "t_at_max_s"])
    wr.writerows(bsummary)

# ---------- Estimator: separated linear panels, n labelled ----------
# (a) identity check (closed window) vs held-out forecast + strongest baseline;
# (b) naive assume-complete straw man on its own linear scale. Audited values.
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(3.5, 2.6),
                               gridspec_kw={"width_ratios": [2.6, 1]})
labels = ["Nowcast $n$=94", "Export id. $n$=21", "Id-$H$ met.",
          "Affine LORO", "Affine LOCO", "Id-$H$ exp.",
          "Affine LORO", "Affine LOCO"]
vals = [0.01, 0.02, 4.42, 2.81, 3.30, 2.72, 1.75, 1.19]
colors = ["#222222", "#444444", "#bdbdbd", "#737373", "#969696",
          "#bdbdbd", "#737373", "#969696"]
ax1.bar(range(len(vals)), vals, color=colors, edgecolor="black", linewidth=0.5)
for i, v in enumerate(vals):
    ax1.text(i, v + 0.12, f"{v:g}", ha="center", fontsize=6)
ax1.set_xticks(range(len(vals))); ax1.set_xticklabels(labels, fontsize=6, rotation=28, ha="right")
ax1.set_ylabel("MAE (points, linear)"); ax1.set_ylim(0, 5.2)
ax1.set_title("(a) Identity check vs forecast ($n$=21)", fontsize=7)
ax1.axvline(1.5, color="black", lw=0.7, ls="--")
ax1.spines[["top", "right"]].set_visible(False)
naive = [32.69, 65.63]
ax2.bar(range(2), naive, color=["#d9d9d9", "#f0f0f0"], edgecolor="black", linewidth=0.5)
for i, v in enumerate(naive):
    ax2.text(i, v + 1.5, f"{v:g}", ha="center", fontsize=6)
ax2.set_xticks(range(2)); ax2.set_xticklabels(["Metrics", "Export"], fontsize=6)
ax2.set_ylim(0, 76); ax2.set_title("(b) Naive 100%\n$n$=21", fontsize=7)
ax2.spines[["top", "right"]].set_visible(False)
save(fig, "fig-estimator-v5")
print("v5 figures written to", OUT)
print("regimes:", summary)
print("backlog max:", bsummary)
