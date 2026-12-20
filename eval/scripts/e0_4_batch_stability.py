"""E0.4 How much the app's HDBSCAN flags depend on how users are batched.

Re-implements the HDBSCAN block of app/services/inference.py line for line
(groups under 15 rows skipped, min_cluster_size = min(50, max(5, 5% of group)),
min_samples = max(2, 20% of that), sklearn HDBSCAN, RobustScaler, flag = risk > 0.6)
and runs it on one week of research features, with users split into batches of different sizes.
"""
import sys, json
import numpy as np, pandas as pd
from sklearn.cluster import HDBSCAN
from sklearn.preprocessing import RobustScaler

SRC, OUT = sys.argv[1], sys.argv[2]
F = ["z_logon","z_pcs","logon_deviation","device_deviation","device_ratio","burst_score",
     "hour_deviation","session_gap","logon_logoff_ratio","night_activity_flag"]
def shift(h): return "Day" if 9 <= h <= 16 else ("Evening" if 17 <= h <= 21 else "Night")

def app_flags(df):
    df = df.copy(); df["shift_app"] = df["hour"].apply(shift)
    lab = pd.Series(0, index=df.index); prob = pd.Series(1.0, index=df.index)
    for _, g in df.groupby(["shift_app", "role_group"]):
        if len(g) < 15: continue
        X = RobustScaler().fit_transform(g[F].replace([np.inf, -np.inf], np.nan).fillna(0).values)
        mcs = min(50, max(5, int(len(g) * 0.05))); ms = max(2, int(mcs * 0.2))
        c = HDBSCAN(min_cluster_size=mcs, min_samples=ms, metric="euclidean", cluster_selection_method="eom")
        l = c.fit_predict(X); lab.loc[g.index] = l; prob.loc[g.index] = c.probabilities_
    risk = ((lab == -1).astype(int) * 0.6 + (1 - prob) * 0.4).clip(0, 1)
    return risk > 0.6

df = pd.read_csv(SRC)
df = df[(df["is_injected"] != 1)]
df["window"] = pd.to_datetime(df["window"])
wk = df[(df["window"] >= "2011-03-07") & (df["window"] < "2011-03-14")].copy()
users = wk["user"].unique()
def run(batch_size, seed):
    rng = np.random.default_rng(seed); perm = rng.permutation(users)
    flags = pd.Series(False, index=wk.index)
    for i in range(0, len(perm), batch_size):
        part = wk[wk["user"].isin(perm[i:i + batch_size])]
        flags.loc[part.index] = app_flags(part)
    return flags
ref = run(len(users), 0)  # all users in one batch
out = {"week": "2011-03-07..2011-03-13", "users": int(len(users)), "rows": int(len(wk)),
       "all_users_one_batch_flag_rate_pct": round(100 * ref.mean(), 2), "runs": []}
for bs in [60, 500, 2000]:
    for seed in [1, 2, 3]:
        f = run(bs, seed)
        j = (f & ref).sum() / max(1, (f | ref).sum())
        out["runs"].append({"batch_size": bs, "seed": seed, "flag_rate_pct": round(100 * f.mean(), 2),
                            "jaccard_vs_one_batch": round(float(j), 4),
                            "row_agreement_pct": round(100 * (f == ref).mean(), 2)})
        print(out["runs"][-1], flush=True)
f1, f2 = run(60, 1), run(60, 2)
out["jaccard_two_different_60_user_splits"] = round(float((f1 & f2).sum() / max(1, (f1 | f2).sum())), 4)
json.dump(out, open(OUT + ".json", "w"), indent=2); print(json.dumps(out, indent=2))
