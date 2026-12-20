"""Build the README charts from the evaluation results. Usage: python make_readme_charts.py eval/results/e9 docs/images/charts"""
import json, sys, os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

RES, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
for f in font_manager.findSystemFonts():
    if "Inter" in f: font_manager.fontManager.addfont(f)
plt.rcParams.update({"font.family": "Inter", "font.size": 11, "axes.edgecolor": "#cccccc",
    "axes.labelcolor": "#666666", "xtick.color": "#666666", "ytick.color": "#191919",
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": False, "figure.dpi": 150})
BLUE, ORANGE, AQUA, GRAY, TXT, TXT2, GRID = "#257de0", "#f47230", "#00b894", "#b3b3b3", "#191919", "#666666", "#ececec"

t = json.load(open(f"{RES}/e9_test_report.json"))["test"]
u = json.load(open(f"{RES}/e9b_test_report.json"))

def title(ax, main, sub):
    ax.set_title(main, loc="left", fontsize=14, fontweight="semibold", color=TXT, pad=26)
    ax.text(0, 1.02, sub, transform=ax.transAxes, fontsize=10, color=TXT2, va="bottom")

# 1 + 2: model generations on the sealed test (one chart per measure)
models = [("final_E9", "E9 final (combiner + IF/V3)", BLUE),
          ("unsupervised_IF_V3_E9", "E9 unsupervised part only (IF + V3)", GRAY),
          ("IF_ext", "Isolation Forest + 8 new features", GRAY),
          ("frozen_IF_r62", "Causal V6 Isolation Forest (frozen release)", ORANGE),
          ("IF_app", "Isolation Forest, original 10 features", GRAY),
          ("HDB_ext", "HDBSCAN (fitted once, applied to new data)", GRAY),
          ("random", "Random", GRAY)]
for key, fname, label, ref in [("recall@5%", "fig_recall_at_5pct.png", "Recall of malicious windows at a 5% alert budget", None),
                                ("roc_auc", "fig_roc_auc.png", "ROC-AUC", 0.5)]:
    fig, ax = plt.subplots(figsize=(9, 4.4))
    ys = list(range(len(models)))[::-1]
    for y, (m, name, c) in zip(ys, models):
        v = t[m][key]; lo, hi = t[m][key + "_ci95"]
        ax.barh(y, v, height=0.55, color=c, zorder=2)
        ax.plot([lo, hi], [y, y], color=TXT, lw=1.2, zorder=3)
        for x in (lo, hi): ax.plot([x, x], [y - 0.12, y + 0.12], color=TXT, lw=1.2, zorder=3)
        ax.text(max(hi, v) + 0.015, y, f"{v:.2f}", va="center", fontsize=10.5, color=TXT,
                fontweight="semibold" if m == "final_E9" else "normal")
    ax.set_yticks(ys); ax.set_yticklabels([n for _, n, _ in models])
    ax.set_xlim(0, 1.08); ax.xaxis.grid(True, color=GRID, zorder=0); ax.tick_params(axis="y", length=0)
    if ref: ax.axvline(ref, color=TXT2, lw=1, ls=(0, (3, 3)), zorder=1); ax.set_ylim(-1.0, len(models) - 0.5); ax.text(ref + 0.01, -0.8, "chance (0.5)", fontsize=9, color=TXT2, ha="center")
    title(ax, label, "Sealed test: held-out half of CERT r5.2 (1,000 users, 50 insiders). Whiskers: 95% CI")
    fig.tight_layout(); fig.savefig(f"{OUT}/{fname}", facecolor="white"); plt.close(fig)

# 3: user-day alert budget curve
fig, ax = plt.subplots(figsize=(9, 4.6))
budgets = [2, 5, 10, 20, 50, 100]
for m, name, c in [("final_E9", "E9 final", BLUE), ("frozen_IF_r62", "Causal V6 Isolation Forest", ORANGE), ("random", "Random", GRAY)]:
    xs = [u[m][f"alerts_per_day_per_1000@{b}"] for b in budgets]
    ys = [u[m][f"recall_obs@{b}"] for b in budgets]
    lo = [u[m][f"recall_obs@{b}_ci95"][0] for b in budgets]; hi = [u[m][f"recall_obs@{b}_ci95"][1] for b in budgets]
    if m != "random": ax.fill_between(xs, lo, hi, color=c, alpha=0.12, lw=0)
    ax.plot(xs, ys, color=c, lw=2, marker="o", ms=6, mec="white", mew=1.5, zorder=3)
    ax.text(xs[-1] + 2, ys[-1], name, color=TXT, va="center", fontsize=10.5)
e = u["final_E9"]; x50, y50 = e["alerts_per_day_per_1000@50"], e["recall_obs@50"]
ax.annotate(f"{y50:.0%} of malicious days, {e['insiders_caught@50']} insiders\nat ~{x50:.0f} alerts/day per 1,000 users",
            (x50, y50), xytext=(x50 - 45, 0.97), fontsize=9.5, color=TXT, arrowprops=dict(arrowstyle="-", color=TXT2, lw=0.8))
ax.set_xlim(0, 135); ax.set_ylim(0, 1.05); ax.yaxis.grid(True, color=GRID, zorder=0)
ax.set_xlabel("Alerts per day per 1,000 users (one alert per user-day)"); ax.set_ylabel("Malicious user-days caught")
ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
title(ax, "Catches vs. analyst workload", "Sealed test, 312 malicious user-days with observable activity. Bands: 95% CI")
fig.tight_layout(); fig.savefig(f"{OUT}/fig_userday_budget.png", facecolor="white"); plt.close(fig)

# 4: recall by CERT scenario at 5%
fig, ax = plt.subplots(figsize=(9, 4.2))
sc = ["1", "2", "3", "4"]; names = ["1: after-hours logons,\nthen leaves with data", "2: USB data theft\nbefore leaving", "3: admin keylogger,\nlogs in as boss", "4: logs into others'\nPCs, emails files"]
w = 0.36
for i, (m, name, c) in enumerate([("final_E9", "E9 final", BLUE), ("frozen_IF_r62", "Causal V6 Isolation Forest", ORANGE)]):
    vals = [t[m]["per_scenario_recall@5%"][s] for s in sc]
    xs = [j + (i - 0.5) * (w + 0.02) for j in range(4)]
    ax.bar(xs, vals, width=w, color=c, label=name, zorder=2)
    for x, v in zip(xs, vals): ax.text(x, v + 0.02, f"{v:.0%}", ha="center", fontsize=9.5, color=TXT)
ax.set_xticks(range(4)); ax.set_xticklabels(names, fontsize=9.5); ax.tick_params(axis="x", length=0)
ax.set_ylim(0, 1.08); ax.yaxis.grid(True, color=GRID, zorder=0); ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
ax.legend(frameon=False, loc="upper right", ncol=2, fontsize=10)
title(ax, "Recall at a 5% budget, by CERT insider scenario", "Sealed test. Scenario 2 needed USB events, which the original features did not use")
fig.tight_layout(); fig.savefig(f"{OUT}/fig_scenario_recall.png", facecolor="white"); plt.close(fig)

# 5: detector comparison, E8 (174 insiders, pooled)
e8 = [("V3 (KMeans peer groups + IF)", 0.93, BLUE), ("Rank-average of HDBSCAN + IF", 0.92, GRAY), ("Paper's OR hybrid", 0.90, GRAY),
      ("Isolation Forest (paper)", 0.89, GRAY), ("HDBSCAN risk (paper)", 0.78, ORANGE)]
fig, ax = plt.subplots(figsize=(9, 3.4))
ys = list(range(len(e8)))[::-1]
for y, (n, v, c) in zip(ys, e8):
    ax.barh(y, v, height=0.55, color=c, zorder=2); ax.text(v + 0.01, y, f"{v:.2f}", va="center", fontsize=10.5, color=TXT)
ax.set_yticks(ys); ax.set_yticklabels([n for n, _, _ in e8]); ax.tick_params(axis="y", length=0)
ax.set_xlim(0.5, 1.0); ax.xaxis.grid(True, color=GRID, zorder=0)
title(ax, "Which detector carries the signal? (ROC-AUC)", "E8: 174 CERT insiders pooled over r4.2, r5.2 and r6.2 (logon windows)")
fig.tight_layout(); fig.savefig(f"{OUT}/fig_detectors_e8.png", facecolor="white"); plt.close(fig)
print("charts written to", OUT)
