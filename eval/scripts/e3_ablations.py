"""E3: baselines and ablations on a 500-user subset of the E2b injected data (seed 1),
all compared at the same alert budgets. Also adds ECOD to the CERT (E1) comparison."""
import sys, json, time
import numpy as np, pandas as pd, hdbscan
from sklearn.preprocessing import RobustScaler, StandardScaler
from sklearn.ensemble import IsolationForest
from sklearn.neighbors import LocalOutlierFactor
from sklearn.neural_network import MLPRegressor
from pyod.models.ecod import ECOD
sys.path.insert(0, "/tmp/claude-0/eval/scripts")
from features_v5 import FEATURES
from common import window_metrics
W = "/tmp/claude-0/eval/work"; R = "/tmp/claude-0/eval/results"; t0 = time.time()
full = pd.read_parquet(f"{W}/e2b_seed1.parquet")
rng = np.random.default_rng(7)
inj_users = full.loc[full.inj_type != "normal", "user"].unique()
users = rng.choice(full.user.unique(), 500, replace=False)
d = full[full.user.isin(users)].reset_index(drop=True)
y = (d.inj_type != "normal").values
print("subset rows", len(d), "injected", y.sum(), flush=True)
X = d[FEATURES].astype(float).values
S = {}
def hdb_score(groups, mcs=50, ms=10):
    s = np.zeros(len(d))
    for _, g in d.groupby(groups) if groups else [(None, d)]:
        c = hdbscan.HDBSCAN(min_cluster_size=mcs, min_samples=ms, core_dist_n_jobs=4).fit(RobustScaler().fit_transform(g[FEATURES].values))
        s[g.index] = ((c.labels_ == -1) * 0.6 + (1 - c.probabilities_) * 0.4)
    return s
S["HDBSCAN: shift x role (paper)"] = hdb_score(["shift", "role_group"])
S["HDBSCAN: shift only"] = hdb_score(["shift"])
S["HDBSCAN: role only"] = hdb_score(["role_group"])
S["HDBSCAN: no segmentation"] = hdb_score(None)
print("seg done", round(time.time() - t0), flush=True)
grid = []
for mcs in [25, 50, 100, 200]:
    for ms in [5, 10, 20]:
        s = hdb_score(["shift", "role_group"], mcs, ms)
        r = window_metrics(y, s, f"HDBSCAN mcs={mcs} ms={ms}"); r["noise_rate_pct"] = round(100 * (s >= 0.6).mean(), 2); grid.append(r)
pd.DataFrame(grid).to_csv(f"{R}/e3_hdbscan_param_grid.csv", index=False)
print("grid done", round(time.time() - t0), flush=True)
def iforest(Xm, seed=42): return -IsolationForest(n_estimators=200, contamination=0.06, random_state=seed, n_jobs=-1).fit(Xm).decision_function(Xm)
S["IF global (paper)"] = iforest(X)
s = np.zeros(len(d))
for _, g in d.groupby(["shift", "role_group"]): s[g.index] = iforest(g[FEATURES].values)
S["IF per shift x role"] = s
r1 = pd.Series(S["HDBSCAN: shift x role (paper)"]).rank(pct=True).values; r2 = pd.Series(S["IF global (paper)"]).rank(pct=True).values
S["Hybrid rank-average"] = (r1 + r2) / 2; S["Hybrid max-rank"] = np.maximum(r1, r2)
S["ECOD"] = ECOD().fit(X).decision_scores_
Xs = StandardScaler().fit_transform(X); idx = rng.choice(len(X), 50000, replace=False)
lof = LocalOutlierFactor(n_neighbors=20, novelty=True).fit(Xs[idx]); S["LOF (fit on 50k sample)"] = -lof.score_samples(Xs)
ae = MLPRegressor(hidden_layer_sizes=(16, 4, 16), max_iter=60, random_state=0).fit(Xs[idx], Xs[idx])
S["Autoencoder (MLP 16-4-16)"] = ((ae.predict(Xs) - Xs) ** 2).mean(axis=1)
S["V3 KMeans + per-cluster IF"] = d["s_v3"].values
S["Rule: max(z_logon, z_pcs)"] = d["s_z"].values
S["Rule: night activity"] = d["night_activity_flag"].values + 1e-3 * d["hour_deviation"].values
S["Random"] = rng.random(len(d))
print("detectors done", round(time.time() - t0), flush=True)
rows = []
for n, s in S.items():
    r = window_metrics(y, s, n); rows.append(r)
    for t in ["login_burst", "device_explosion", "combined", "off_hours", "slow_drift", "after_hours_multiday"]:
        m = (d.inj_type == t).values; sel = m | ~y
        if m.sum() >= 10:
            rr = window_metrics(m[sel], s[sel], n); rows[-1][f"pr_auc_{t}"] = rr["pr_auc"]; rows[-1][f"recall@2%_{t}"] = rr["recall@2%"]
pd.DataFrame(rows).sort_values("pr_auc", ascending=False).to_csv(f"{R}/e3_detectors.csv", index=False)
fd = []
base = window_metrics(y, S["IF global (paper)"], "all 10 features")
fd.append(base)
for f in FEATURES:
    keep = [i for i, ff in enumerate(FEATURES) if ff != f]
    fd.append(window_metrics(y, iforest(X[:, keep]), f"drop {f}"))
zi = [FEATURES.index("z_logon"), FEATURES.index("z_pcs")]
fd.append(window_metrics(y, iforest(X[:, zi]), "z_logon + z_pcs only"))
pd.DataFrame(fd).to_csv(f"{R}/e3_if_feature_ablation.csv", index=False)
print(pd.DataFrame(rows)[["detector", "roc_auc", "pr_auc", "recall@1%", "recall@2%", "recall@5%"]].sort_values("pr_auc", ascending=False).to_string())
print(pd.DataFrame(grid)[["detector", "noise_rate_pct", "pr_auc", "recall@2%", "recall@5%"]].to_string())
print(pd.DataFrame(fd)[["detector", "pr_auc", "recall@2%", "recall@5%"]].to_string())
# ECOD / LOF on the CERT ground truth (full clean base)
b = pd.read_parquet(f"{W}/base.parquet"); b = b[b.is_injected != 1].reset_index(drop=True)
Xb = b[FEATURES].astype(float).values
cert = [window_metrics(b.y_window, ECOD().fit(Xb).decision_scores_, "ECOD")]
pd.DataFrame(cert).to_csv(f"{R}/e3_cert_extra_detectors.csv", index=False); print(pd.DataFrame(cert).to_string())
