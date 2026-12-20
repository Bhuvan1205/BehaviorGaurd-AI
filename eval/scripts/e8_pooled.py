"""E8 pooled: all three releases together (5 + 70 + 99 = 174 insiders). Each score is turned into
a within-release percentile first, so a budget of 2% means 2% of each release's windows.
Usage: e8_pooled.py WORK_DIR OUT_DIR"""
import sys, os, glob
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import window_metrics, flag_metrics
W, OUT = sys.argv[1:3]
S = {"Random": "s_random", "HDBSCAN risk (paper)": "s_hdb", "Isolation Forest (paper)": "s_if",
     "Hybrid rank-average": "s_rank", "Hybrid OR flag (paper Table 1)": "s_or", "V3 KMeans + per-cluster IF": "s_v3",
     "Rule: max(z_logon, z_pcs)": "s_z", "Rule: night activity": "s_night", "Rule: logon to new or someone else's PC": "s_newpc"}
F = {"HDBSCAN flag": "f_hdb", "IF flag": "f_if", "OR flag (paper)": "f_or", "V3 calibrated flag": "f_v3"}
parts = []
for f in sorted(glob.glob(f"{W}/work_e8_r*.parquet")):
    d = pd.read_parquet(f); d["release"] = f.split("_")[-1].split(".")[0]
    for c in S.values(): d[c] = d[c].rank(pct=True, method="first")
    parts.append(d)
df = pd.concat(parts, ignore_index=True)
rows = []
for lab in ["y_win_logon", "y_win_any"]:
    for n, c in S.items():
        r = window_metrics(df[lab], df[c], n); r["label"] = lab; rows.append(r)
win = pd.DataFrame(rows); win.to_csv(f"{OUT}/e8_pooled_window_level.csv", index=False)
fl = [dict(flag_metrics(df[lab], df[c], n), label=lab) for lab in ["y_win_logon", "y_win_any"] for n, c in F.items()]
pd.DataFrame(fl).to_csv(f"{OUT}/e8_pooled_flag_level.csv", index=False)
day = df.groupby(["release", "user", df.window.dt.normalize()]).agg(**{c: (c, "max") for c in S.values()}, y=("y_day", "max")).reset_index()
dl = [window_metrics(day.y, day[c], n) for n, c in S.items()]
pd.DataFrame(dl).to_csv(f"{OUT}/e8_pooled_day_level.csv", index=False)
print("windows", len(df), "pos logon", df.y_win_logon.sum(), "pos any", df.y_win_any.sum(), "pos days", day.y.sum())
print(win[["label", "detector", "positives", "roc_auc", "pr_auc", "recall@1%", "recall@2%", "recall@6.35%", "median_rank_pct_of_positives"]].to_string())
print(pd.DataFrame(fl).to_string()); print(pd.DataFrame(dl)[["detector", "positives", "roc_auc", "recall@2%", "recall@6.35%"]].to_string())
