"""E10 step 1: score user-hour windows of any CERT release with the frozen E9 bundle (nothing is refit).
Usage: e10_e9scores.py E9_BUNDLE.joblib WINDOWS.parquet OUT.parquet
Output: one row per window with the IF / HDBSCAN / V3 ranks, the E9 unsupervised hybrid and the E9 final score.
"""
import sys, importlib.util, os, joblib, numpy as np, pandas as pd, hdbscan
B, IN, OUT = sys.argv[1:4]
b = joblib.load(B); d = pd.read_parquet(IN)
APP = ["z_logon", "z_pcs", "logon_deviation", "device_deviation", "device_ratio", "burst_score",
       "hour_deviation", "session_gap", "logon_logoff_ratio", "night_activity_flag"]
NEW = ["new_pc_logons", "foreign_pc", "hour_rarity", "weekend_rarity", "usb_connects", "usb_rarity", "usb_day_burst", "usb_offhours"]
shift = lambda h: np.select([(h >= 9) & (h <= 16), (h >= 17) & (h <= 21)], ["day", "evening"], "night")
rank = lambda x, k: np.searchsorted(b["ref"][k], x, side="right") / len(b["ref"][k])
sh = shift(d.hour.values)

s_if = -b["if_model"].decision_function(b["if_scaler"].transform(d[b["if_features"]].values))

s_hdb = np.ones(len(d)); keys = pd.Series(list(zip(sh, d.role_group.values)))
for key, idx in keys.groupby(keys).groups.items():
    if key not in b["hdb_contexts"]: continue
    sc, c = b["hdb_contexts"][key]; idx = np.asarray(idx)
    for a in range(0, len(idx), 200000):
        p = idx[a:a + 200000]; lab, pr = hdbscan.approximate_predict(c, sc.transform(d[b["hdb_features"]].values[p]))
        s_hdb[p] = np.clip((lab == -1) * 0.6 + (1 - pr) * 0.4, 0, 1)

def profiles(g):
    g = g[g.window < g.groupby("user").window.transform("min") + pd.Timedelta(days=60)]
    p = g.groupby("user").agg(a=("logon_count", "mean"), b=("logon_count", "std"), c=("logon_count", "sum"), d=("unique_pcs", "mean"),
                              e=("unique_pcs", "std"), f=("hour", "mean"), h=("hour", "std")).fillna(0)
    p["c"] = np.log1p(p["c"]); return p
s_v3 = np.zeros(len(d))
for name, (ps, km, ifs) in b["v3_parts"].items():
    m = sh == name; g = d[m]; p = profiles(g)
    cl = g.user.map(pd.Series(km.predict(ps.transform(p.values)), index=p.index)).values; sc = np.zeros(len(g))
    for k, mdl in ifs.items():
        mk = cl == k
        if mk.any(): sc[mk] = -mdl.decision_function(g[b["v3_features"]].values[mk])
    s_v3[np.where(m)[0]] = sc

out = d[["user", "window"]].copy()
out["if_r"], out["hdb_r"], out["v3_r"] = rank(s_if, "IF_ext"), rank(s_hdb, "HDB_ext"), rank(s_v3, "V3_ext")
X = np.column_stack([out.if_r, out.hdb_r, out.v3_r] + [d[f].values for f in NEW + APP])
out["e9_unsup"] = rank(0.3 * out.if_r + 0.7 * out.v3_r, "unsup")
out["e9_final"] = np.maximum(rank(b["gbm"].predict_proba(X)[:, 1], "gbm"), out.e9_unsup)
out.to_parquet(OUT, index=False)
from sklearn.metrics import roc_auc_score
if d.y_obs.any(): print(IN, "E9 window ROC-AUC", round(roc_auc_score(d.y_obs, out.e9_final), 4))
