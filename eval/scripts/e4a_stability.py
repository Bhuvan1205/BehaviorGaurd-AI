"""E4a: drift and stability on the stored research data (injected-tag rows removed).
(1) monthly flag rates; (2) Isolation Forest seed stability (5 seeds, V6 config);
(3) frozen-2010 IF vs IF refit on everything: 2011 flag agreement;
(4) HDBSCAN bootstrap stability on 3 contexts (two 80% user subsamples, flags compared on shared rows)."""
import sys, json
import numpy as np, pandas as pd, hdbscan
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import RobustScaler
sys.path.insert(0, "/tmp/claude-0/eval/scripts"); from features_v5 import FEATURES
W = "/tmp/claude-0/eval/work"; R = "/tmp/claude-0/eval/results"
df = pd.read_parquet(f"{W}/base.parquet"); df = df[df.is_injected != 1].reset_index(drop=True)
X = df[FEATURES].astype(float)
df["month"] = df.window.dt.to_period("M").astype(str)
m = df.groupby("month").agg(windows=("user", "size"), hdb_pct=("anomaly_flag", "mean"), if_pct=("if_anomaly", "mean"),
                            v3_pct=("is_anomaly_final", "mean"))
m[["hdb_pct", "if_pct", "v3_pct"]] *= 100; m = m.round(3); m.to_csv(f"{R}/e4_monthly_flag_rates.csv")
out = {}
flags = []; scores = []
for s in [0, 1, 2, 3, 4]:
    iso = IsolationForest(n_estimators=200, contamination=0.06, random_state=s, n_jobs=-1).fit(X)
    sc = iso.decision_function(X); scores.append(sc); flags.append(sc < 0)
J = [[(flags[i] & flags[j]).sum() / (flags[i] | flags[j]).sum() for j in range(5)] for i in range(5)]
from scipy.stats import spearmanr
out["if_seed_jaccard_min"] = round(float(np.min(J)), 4); out["if_seed_jaccard_mean_offdiag"] = round(float((np.sum(J) - 5) / 20), 4)
out["if_seed_spearman_min"] = round(float(min(spearmanr(scores[0], scores[k]).correlation for k in range(1, 5))), 4)
tr = df.window < "2011-01-01"; te = ~tr
iso_f = IsolationForest(n_estimators=200, contamination=0.06, random_state=42, n_jobs=-1).fit(X[tr])
ff = iso_f.decision_function(X[te]) < 0; fa = df.loc[te, "if_anomaly"].values
out["frozen2010_flag_rate_2011_pct"] = round(100 * ff.mean(), 3); out["refit_all_flag_rate_2011_pct"] = round(100 * fa.mean(), 3)
out["frozen_vs_refit_jaccard_2011"] = round(float((ff & fa).sum() / (ff | fa).sum()), 4)
rng = np.random.default_rng(0); hs = []
for (s, r) in [("day", "management"), ("evening", "admin_staff"), ("night", "it_admin")]:
    g = df[(df["shift"] == s) & (df.role_group == r)]
    users = g.user.unique(); res = []
    for b in range(2):
        keep = rng.choice(users, int(0.8 * len(users)), replace=False)
        sub = g[g.user.isin(keep)]
        lab = hdbscan.HDBSCAN(min_cluster_size=50, min_samples=10, core_dist_n_jobs=4).fit_predict(RobustScaler().fit_transform(sub[FEATURES].values))
        res.append(pd.Series(lab == -1, index=sub.index))
    common = res[0].index.intersection(res[1].index)
    a, b2 = res[0][common], res[1][common]
    hs.append({"context": f"{s}/{r}", "rows_shared": int(len(common)), "noise_rate_run1_pct": round(100 * a.mean(), 2),
               "noise_rate_run2_pct": round(100 * b2.mean(), 2), "jaccard": round(float((a & b2).sum() / max(1, (a | b2).sum())), 4)})
out["hdbscan_bootstrap"] = hs
json.dump(out, open(f"{R}/e4_stability.json", "w"), indent=2)
print(m.to_string()); print(json.dumps(out, indent=1))
