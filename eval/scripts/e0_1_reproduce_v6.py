"""E0.1 Reproduce V6 HDBSCAN + global Isolation Forest from the saved V5 features.

Mode 'with_injected'  : exact V6 recipe on all 3,366,264 rows (checks reproducibility).
Mode 'clean'          : same recipe with the 16,887 rows tagged is_injected removed.
Reads the compact extract of behavior_dataset_v6_clusters.csv (same row order).
"""
import sys, json, time
import numpy as np, pandas as pd
import hdbscan
from sklearn.preprocessing import RobustScaler
from sklearn.ensemble import IsolationForest

SRC, MODE, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
FEATURES = ["z_logon","z_pcs","logon_deviation","device_deviation","device_ratio",
            "burst_score","hour_deviation","session_gap","logon_logoff_ratio","night_activity_flag"]
df = pd.read_csv(SRC)
if MODE == "clean":
    df = df[df["is_injected"] != 1].reset_index(drop=True)
t0 = time.time()
labels = pd.Series(np.nan, index=df.index); probs = pd.Series(np.nan, index=df.index)
per_ctx = []
for (shift, role), g in df.groupby(["shift", "role_group"]):
    if len(g) < 100:
        continue
    X = RobustScaler().fit_transform(g[FEATURES].values)
    cl = hdbscan.HDBSCAN(min_cluster_size=50, min_samples=10, metric="euclidean",
                         cluster_selection_method="eom", core_dist_n_jobs=4)
    lab = cl.fit_predict(X)
    labels.loc[g.index] = lab; probs.loc[g.index] = cl.probabilities_
    per_ctx.append({"shift": shift, "role_group": role, "rows": len(g),
                    "clusters": int(lab.max() + 1), "noise": int((lab == -1).sum())})
    print(shift, role, len(g), int(lab.max() + 1), round(time.time() - t0), flush=True)
df["cluster_new"] = labels.astype(int); df["prob_new"] = probs
risk = (df["cluster_new"] == -1).astype(int) * 0.6 + (1 - df["prob_new"]) * 0.4
df["flag_new"] = risk.clip(0, 1) > 0.6
iso = IsolationForest(n_estimators=200, contamination=0.06, random_state=42, n_jobs=-1)
iso.fit(df[FEATURES])
df["if_score_new"] = iso.decision_function(df[FEATURES])
df["if_anom_new"] = iso.predict(df[FEATURES]) == -1
ctx = pd.DataFrame(per_ctx)
summary = {
    "mode": MODE, "rows": int(len(df)), "contexts": int(len(ctx)),
    "clusters_total_true": int(ctx["clusters"].sum()),
    "clusters_as_reported_nunique_minus_noise": int(df["cluster_new"].nunique() - 1),
    "largest_context_clusters": int(ctx["clusters"].max()),
    "hdbscan_noise_rate_pct": round(100 * df["flag_new"].mean(), 4),
    "if_rate_pct": round(100 * df["if_anom_new"].mean(), 4),
    "union_rate_pct": round(100 * (df["flag_new"] | df["if_anom_new"]).mean(), 4),
    "both_count": int((df["flag_new"] & df["if_anom_new"]).sum()),
    "union_count": int((df["flag_new"] | df["if_anom_new"]).sum()),
    "runtime_s": round(time.time() - t0),
}
if MODE == "with_injected":
    old_flag = df["cluster"] == -1
    old_if = df["if_anomaly"].astype(str) == "True"
    summary.update({
        "label_exact_match_pct": round(100 * (df["cluster_new"] == df["cluster"]).mean(), 4),
        "hdbscan_flag_agreement_pct": round(100 * (df["flag_new"] == old_flag).mean(), 4),
        "if_flag_agreement_pct": round(100 * (df["if_anom_new"] == old_if).mean(), 4),
        "if_score_max_abs_diff": float((df["if_score_new"] - df["if_score"]).abs().max()),
    })
ctx.to_csv(OUT + "_per_context.csv", index=False)
json.dump(summary, open(OUT + "_summary.json", "w"), indent=2)
print(json.dumps(summary, indent=2))
