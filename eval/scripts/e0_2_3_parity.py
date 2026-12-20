"""E0.2 feature parity and E0.3 score parity between the V6 research model and the app.

Uses the app's own _compute_features_for_window (app/services/feature_engine.py) with each
row's previous 20 windows as history, exactly as the app's DB query supplies it.
"""
import sys, json, importlib.util
import numpy as np, pandas as pd, joblib
from scipy.stats import spearmanr

SRC, APPDIR, MODELDIR, OUT = sys.argv[1:5]
spec = importlib.util.spec_from_file_location("fe", f"{APPDIR}/feature_engine.py")
fe = importlib.util.module_from_spec(spec); spec.loader.exec_module(fe)
F = fe.IF_FEATURES

df = pd.read_csv(SRC)
df = df[df["is_injected"] != 1]
rng = np.random.default_rng(42)
users = rng.choice(df["user"].unique(), 150, replace=False)
s = df[df["user"].isin(users)].copy()
s["window"] = pd.to_datetime(s["window"])
s = s.sort_values(["user", "window"]).reset_index(drop=True)

rows = []
for u, g in s.groupby("user"):
    lc, pcs, ts = g["logon_count"].tolist(), g["unique_pcs"].tolist(), g["window"].tolist()
    for i in range(len(g)):
        lo = max(0, i - 20)
        hist = {"logon_counts": [int(x or 1) for x in lc[lo:i]],
                "unique_pcs_history": [int(x or 1) for x in pcs[lo:i]],
                "past_timestamps": [str(t) for t in ts[lo:i]]}
        r = g.iloc[i]
        row = {"logon_count": r["logon_count"], "logoff_count": r["logoff_count"],
               "unique_pcs": r["unique_pcs"], "hour": r["hour"], "window_start": r["window"]}
        rows.append(fe._compute_features_for_window(pd.Series(row), hist))
app = pd.DataFrame(rows)
app["night_activity_flag"] = app["night_activity_flag"].astype(int)
res = s[F].astype(float).reset_index(drop=True)

feat = []
for f in F:
    a, b = res[f].values, app[f].values
    rho = spearmanr(a, b).correlation if np.std(a) > 0 and np.std(b) > 0 else float("nan")
    feat.append({"feature": f, "research_mean": round(a.mean(), 4), "app_mean": round(b.mean(), 4),
                 "research_min": round(a.min(), 4), "app_min": round(b.min(), 4),
                 "pct_equal_within_1e-6": round(100 * np.mean(np.abs(a - b) < 1e-6), 2),
                 "spearman": round(float(rho), 4)})
pd.DataFrame(feat).to_csv(OUT + "_features.csv", index=False)

iso = joblib.load(f"{MODELDIR}/isolation_forest_model.pkl")
sc = joblib.load(f"{MODELDIR}/feature_scaler.pkl")
Xr = pd.DataFrame(res.values, columns=F)
stored = s["if_score"].values
stored_flag = (s["if_anomaly"].astype(str) == "True").values
a_raw = iso.decision_function(Xr)                                   # research path
b_scaled = iso.decision_function(pd.DataFrame(sc.transform(res.values), columns=F))  # app scaler on research features
c_app = iso.decision_function(pd.DataFrame(sc.transform(app[F].values), columns=F))  # full app path
thr = iso.offset_  # decision_function < 0 => anomaly
def cmp(x):
    flag = x < 0
    return {"spearman_vs_stored": round(float(spearmanr(x, stored).correlation), 4),
            "max_abs_diff_vs_stored": round(float(np.abs(x - stored).max()), 6),
            "flag_rate_pct": round(100 * flag.mean(), 2),
            "flag_agreement_with_stored_pct": round(100 * (flag == stored_flag).mean(), 2),
            "jaccard_with_stored_flags": round(float((flag & stored_flag).sum() / max(1, (flag | stored_flag).sum())), 4)}
zero = iso.predict(pd.DataFrame(sc.transform(np.zeros((1, len(F)))), columns=F))[0]
summary = {"sample_users": int(len(users)), "sample_rows": int(len(s)),
           "stored_flag_rate_pct": round(100 * stored_flag.mean(), 2),
           "A_research_path_raw_features": cmp(a_raw),
           "B_app_scaler_on_research_features": cmp(b_scaled),
           "C_full_app_path_app_features_plus_scaler": cmp(c_app),
           "app_scaler_type": type(sc).__name__, "app_scaler_n_samples_seen": int(sc.n_samples_seen_) if hasattr(sc,"n_samples_seen_") else None, "app_scaler_mean": [round(float(v), 4) for v in getattr(sc, "mean_", getattr(sc, "center_", []))],
           "app_scaler_scale": [round(float(v), 4) for v in sc.scale_],
           "app_path_prediction_for_all_zero_row": int(zero)}
json.dump(summary, open(OUT + "_scores.json", "w"), indent=2)
print(pd.DataFrame(feat).to_string()); print(json.dumps(summary, indent=2))
