"""E2a: the V4 injection changed 16,807 rows that are NOT the rows tagged is_injected.
Recover them by comparing every window with counts rebuilt from raw logon.csv, infer the
injection type from what changed, and score the stored V6/V3 outputs on these true labels."""
import sys
import numpy as np, pandas as pd
sys.path.insert(0, "/tmp/claude-0/eval/scripts")
from common import window_metrics, flag_metrics
W = "/tmp/claude-0/eval/work"; R = "/tmp/claude-0/eval/results"
df = pd.read_parquet(f"{W}/base.parquet")
lg = pd.read_csv("/mnt/user-data/uploads/BehaviorGaurd-AI/eval/staging/logon.csv.gz", usecols=["date", "user", "pc", "activity"])
lg["window"] = pd.to_datetime(lg["date"], format="%m/%d/%Y %H:%M:%S").dt.floor("h")
r = lg.groupby(["user", "window"]).agg(rl=("activity", lambda a: (a == "Logon").sum()),
                                       ro=("activity", lambda a: (a == "Logoff").sum()), rp=("pc", "nunique")).reset_index()
df = df.merge(r, on=["user", "window"], how="left")
dl = (df.logon_count != df.rl) | (df.logoff_count != df.ro); dp = df.unique_pcs != df.rp; dh = df.hour != df.window.dt.hour
df["tampered"] = dl | dp | dh
df["true_type"] = np.select([dl & dp & dh, dl & ~dp & ~dh, dp & ~dl & ~dh, dh & ~dl & ~dp], ["combined", "login_burst", "device_explosion", "cross_shift"], "other")
df.loc[~df.tampered, "true_type"] = "normal"
df[["user", "window", "tampered", "true_type"]].to_parquet(f"{W}/recovered_v4_labels.parquet")
counts = df["true_type"].value_counts().to_dict(); print(counts)
y = df["tampered"].values
S = {"HDBSCAN risk (paper)": df["hdb_risk"], "Isolation Forest (paper)": -df["if_score"],
     "V3 KMeans + per-cluster IF": -df["cluster_if_score"], "Rule: max(z_logon, z_pcs)": df[["z_logon", "z_pcs"]].max(axis=1)}
out = [window_metrics(y, s, n) for n, s in S.items()]
fl = [flag_metrics(y, f, n) for n, f in {"HDBSCAN flag": df.anomaly_flag, "IF flag": df.if_anomaly,
      "OR flag (paper)": df.anomaly_flag | df.if_anomaly, "V3 calibrated flag": df.is_anomaly_final == 1,
      "Stored is_injected tag (sanity)": df.is_injected == 1}.items()]
bytype = []
for t in ["login_burst", "device_explosion", "cross_shift", "combined"]:
    m = df.true_type == t
    bytype.append({"type": t, "rows": int(m.sum()), "HDBSCAN_recall": round(df.anomaly_flag[m].mean(), 4),
                   "IF_recall": round(df.if_anomaly[m].mean(), 4), "OR_recall": round((df.anomaly_flag | df.if_anomaly)[m].mean(), 4),
                   "V3_recall": round((df.is_anomaly_final == 1)[m].mean(), 4),
                   "mean_logon_count": round(df.logon_count[m].mean(), 2), "mean_unique_pcs": round(df.unique_pcs[m].mean(), 2)})
pd.DataFrame(out).to_csv(f"{R}/e2a_recovered_window_metrics.csv", index=False)
pd.DataFrame(fl).to_csv(f"{R}/e2a_recovered_flag_metrics.csv", index=False)
pd.DataFrame(bytype).to_csv(f"{R}/e2a_recovered_by_type.csv", index=False)
print(pd.DataFrame(out).to_string()); print(pd.DataFrame(fl).to_string()); print(pd.DataFrame(bytype).to_string())
