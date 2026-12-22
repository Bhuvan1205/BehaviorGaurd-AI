"""Build the E10 README charts from the saved reports.
Usage: python make_e10_charts.py eval/results/e10 docs/images/charts   (needs matplotlib; uses the Inter font if installed)"""
import json, sys, os, csv
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.ticker import PercentFormatter, FixedLocator, FixedFormatter, NullLocator
RES, OUT = sys.argv[1:3]; os.makedirs(OUT, exist_ok=True)
for f in font_manager.findSystemFonts():
    if os.path.basename(f).startswith("Inter-"): font_manager.fontManager.addfont(f)
fam = "Inter" if any(f.name == "Inter" for f in font_manager.fontManager.ttflist) else "DejaVu Sans"
TXT, TXT2, GRID, BASE = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
E10, E9, V6 = "#00b894", "#257de0", "#f47230"   # one color per model, the same in every chart of this repository
NAME = {"E10": "E10 (new)", "E9": "E9", "V6": "V6 Isolation Forest (original)"}; COL = {"E10": E10, "E9": E9, "V6": V6}
plt.rcParams.update({"font.family": fam, "font.size": 11, "axes.edgecolor": BASE, "axes.labelcolor": TXT2, "xtick.color": TXT2, "ytick.color": TXT2,
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False, "ytick.left": False, "figure.dpi": 160, "savefig.facecolor": "white"})
AC, B, V = (json.load(open(f"{RES}/{n}.json")) for n in ("e10_test_report_AC", "e10_test_report_B", "e10_v6_report"))
A = {"E10": AC["A"]["E10"], "E9": AC["A"]["E9"], "V6": V["A"]}
pc = PercentFormatter(1.0, decimals=0)

def head(fig, title, sub, top=0.86):
    fig.subplots_adjust(top=top); fig.text(0.012, 0.975, title, fontsize=15, fontweight="semibold", color=TXT, va="top"); fig.text(0.012, 0.975 - 0.36 / fig.get_figheight(), sub, fontsize=10.5, color=TXT2, va="top")
def legend(fig, keys, y): fig.legend(handles=[plt.Line2D([], [], color=COL[k], marker="o", lw=2, ms=6) for k in keys], labels=[NAME[k] for k in keys], loc="upper left", bbox_to_anchor=(0.004, y), ncol=3, frameon=False, fontsize=10.5, labelcolor=TXT)

# 1. recall and precision against workload
bs = [1, 2, 5, 10, 20, 50, 100]
fig, ax = plt.subplots(1, 2, figsize=(11, 5.2))
for a, m, lab in ((ax[0], "recall", "Malicious days caught"), (ax[1], "precision", "Alerts that are real")):
    for k in ("V6", "E9", "E10"):
        r = A[k]["any"]; y = [r[f"{m}@{b}"] for b in bs]
        a.fill_between(bs, [r[f"{m}@{b}_ci95"][0] for b in bs], [r[f"{m}@{b}_ci95"][1] for b in bs], color=COL[k], alpha=0.12, lw=0)
        a.plot(bs, y, color=COL[k], lw=2, marker="o", ms=7, mec="white", mew=1.5, zorder=3)
    a.set_xscale("log"); a.xaxis.set_major_locator(FixedLocator(bs)); a.xaxis.set_major_formatter(FixedFormatter([str(b) for b in bs])); a.xaxis.set_minor_locator(NullLocator())
    a.yaxis.grid(True, color=GRID, lw=1); a.set_axisbelow(True); a.yaxis.set_major_formatter(pc); a.set_title(lab, loc="left", fontsize=12, color=TXT); a.set_xlabel("Alerts per day per 1,000 users")
    r = A["E10"]["any"]; b = 5; a.annotate(f"{r[f'{m}@{b}']:.0%}", (b, r[f"{m}@{b}"]), xytext=(-6, 9) if m == "recall" else (8, 6), textcoords="offset points", ha="right" if m == "recall" else "left", color=TXT, fontweight="semibold")
    r = A["E9"]["any"]; a.annotate(f"{r[f'{m}@{b}']:.0%}", (b, r[f"{m}@{b}"]), xytext=(0, 9), textcoords="offset points", ha="center", color=TXT)
ax[0].set_ylim(0, 1.02); ax[1].set_ylim(0, None); fig.subplots_adjust(left=0.055, right=0.985, bottom=0.12, wspace=0.16)
head(fig, "More real threats caught, for the same analyst workload", "Held-out CERT r5.2 users (1,000 users, 649 malicious days). Models trained on a different company, r4.2. Bands: 95% CI", 0.74); legend(fig, ("E10", "E9", "V6"), 0.885)
fig.savefig(f"{OUT}/fig_e10_workload.png"); plt.close(fig)

# 2. recall by attack scenario
fig, a = plt.subplots(figsize=(11, 4.9)); sc = ["1", "2", "3", "4"]; w = 0.24
lab = ["1. Works after hours,\nuploads data, leaves", "2. Job hunting, then\nUSB data theft", "3. Admin installs a keylogger,\nposes as the boss", "4. Uses colleagues' PCs,\nemails files home"]
for i, k in enumerate(("E10", "E9", "V6")):
    for j, s in enumerate(sc):
        v = A[k]["any"]["scenario_recall@10"][s]; x = j + (i - 1) * (w + 0.02)
        a.bar(x, v, w, color=COL[k], zorder=2); a.text(x, v + 0.015, f"{v:.0%}", ha="center", color=TXT, fontsize=10.5)
a.set_xticks(range(4), lab, color=TXT); a.tick_params(axis="x", length=0); a.set_ylim(0, 1.08); a.yaxis.grid(True, color=GRID); a.set_axisbelow(True); a.yaxis.set_major_formatter(pc)
fig.subplots_adjust(left=0.055, right=0.985, bottom=0.14); head(fig, "Which attacks are caught", "Malicious days caught at 10 alerts a day per 1,000 users, held-out r5.2 users. Scenario 4 never appears in the training company", 0.76); legend(fig, ("E10", "E9", "V6"), 0.875)
fig.savefig(f"{OUT}/fig_e10_scenarios.png"); plt.close(fig)

# 3. what each data source adds (validation users)
rows = {r["name"]: r for r in csv.DictReader(open(f"{RES}/e10_val_experiments.csv")) if r["stage"] == "features"}
steps = [("+logon_usb", "Logon + USB"), ("+history", "+ personal history and trends"), ("+file", "+ file copies to USB"), ("+email", "+ email metadata"), ("+web", "+ web browsing"), ("+peer", "+ peer-group comparison"), ("+sequence", "+ event sequences")]
fig, a = plt.subplots(figsize=(11, 4.4)); ys = list(range(len(steps)))[::-1]
for y, (n, l) in zip(ys, steps):
    v = float(rows[n]["recall@10"]); a.barh(y, v, 0.56, color=E10 if n == "+web" else "#b3b3b3", zorder=2); a.text(v + 0.01, y, f"{v:.0%}", va="center", color=TXT, fontweight="semibold" if n == "+web" else "normal")
a.set_yticks(ys, [l for _, l in steps], color=TXT); a.set_xlim(0, 1); a.xaxis.grid(True, color=GRID); a.set_axisbelow(True); a.xaxis.set_major_formatter(pc); a.spines["left"].set_visible(True); a.spines["bottom"].set_visible(False); a.tick_params(axis="x", length=0)
fig.subplots_adjust(left=0.24, right=0.97, bottom=0.08); head(fig, "Web browsing data makes the biggest difference", "Malicious days caught at 10 alerts a day per 1,000 users as data sources are added in turn. Validation users, ranker only", 0.81)
fig.savefig(f"{OUT}/fig_e10_data_sources.png"); plt.close(fig)

# 4. three separate evaluations
p = B["B"]["pooled"]; C = AC["C"]["pooled"]
S = [("New company, held-out users\n(train r4.2, test r5.2 half B)", {k: (A[k]["any"]["recall@10"], A[k]["any"]["recall@10_ci95"]) for k in ("E10", "E9")}),
     ("Three releases not used to build E9 or E10\n(r4.1, r5.1, r6.2: 12 insiders)", {k: (p[k]["10"]["recall"], None) for k in ("E10", "E9")}),
     ("Known company, new users\n(5-fold cross-validation, 169 insiders)", {k: (C[k]["recall@10"], C[k]["recall@10_ci95"]) for k in ("E10", "E9")})]
fig, a = plt.subplots(figsize=(11, 4.4))
for j, (l, d) in enumerate(S):
    for i, k in enumerate(("E10", "E9")):
        y = (len(S) - 1 - j) + (0.17 if i == 0 else -0.17); v, ci = d[k]; a.barh(y, v, 0.3, color=COL[k], zorder=2); hi = v
        if ci: a.plot(ci, [y, y], color=TXT, lw=1.2, zorder=3); hi = ci[1]; [a.plot([c, c], [y - 0.06, y + 0.06], color=TXT, lw=1.2, zorder=3) for c in ci]
        a.text(max(hi, v) + 0.012, y, f"{v:.0%}", va="center", color=TXT, fontweight="semibold" if k == "E10" else "normal")
a.set_yticks(range(len(S)), [l for l, _ in S][::-1], color=TXT); a.set_xlim(0, 1.08); a.xaxis.set_major_locator(FixedLocator([0, .2, .4, .6, .8, 1])); a.xaxis.grid(True, color=GRID); a.set_axisbelow(True); a.xaxis.set_major_formatter(pc); a.spines["left"].set_visible(True); a.spines["bottom"].set_visible(False); a.tick_params(axis="x", length=0)
fig.subplots_adjust(left=0.31, right=0.97, bottom=0.08); head(fig, "The gain holds in three separate tests", "Malicious days caught at 10 alerts a day per 1,000 users. Whiskers: 95% CI (none for the 12-insider test, which is too small)", 0.75); legend(fig, ("E10", "E9"), 0.86)
fig.savefig(f"{OUT}/fig_e10_three_tests.png"); plt.close(fig); print("charts written to", OUT)
