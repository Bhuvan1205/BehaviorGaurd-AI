"""E6: explanation quality.
(1) Random Forest 'explainer' (rf_validation_model.pkl): what it actually predicts, and how well.
(2) Feature importance: RF importances vs permutation importance of the saved Isolation Forest.
(3) Reason accuracy on E2b injections: does the top-ranked feature match what was injected?"""
import sys, json
import numpy as np, pandas as pd, joblib
from scipy.stats import spearmanr
from sklearn.metrics import roc_auc_score, average_precision_score
from sklearn.ensemble import IsolationForest
sys.path.insert(0, "/tmp/claude-0/eval/scripts"); from features_v5 import FEATURES
U = "/mnt/user-data/uploads/BehaviorGaurd-AI"; W = "/tmp/claude-0/eval/work"; R = "/tmp/claude-0/eval/results"
rf = joblib.load(f"{U}/notebooks/models/rf_validation_model.pkl"); thr = json.load(open(f"{U}/notebooks/artifacts/rf_threshold.json"))["threshold"]
iso = joblib.load(f"{U}/notebooks/models/isolation_forest_model.pkl"); sc = joblib.load(f"{U}/notebooks/models/feature_scaler.pkl")
b = pd.read_parquet(f"{W}/base.parquet")
X = b[FEATURES].astype(float)
ylab = ((b.cluster == -1) & b.if_anomaly).values
p = rf.predict_proba(X)[:, 1]
out = {"rf_target": "HDBSCAN noise AND IF flag (pseudo-label built from the same 10 features)",
       "rf_auc_on_its_own_label_all_rows": round(roc_auc_score(ylab, p), 4), "rf_pr_auc_own_label": round(average_precision_score(ylab, p), 4),
       "rf_precision_at_saved_threshold": round(ylab[p > thr].mean(), 4), "rf_recall_at_saved_threshold": round((p > thr)[ylab].mean(), 4)}
# CERT ground truth: does the RF add anything as a detector?
yw = b.y_window.values; m = b.is_injected != 1
out["rf_as_detector_cert_roc_auc"] = round(roc_auc_score(yw[m], p[m]), 4)
rfi = pd.Series(rf.feature_importances_, index=FEATURES)
rng = np.random.default_rng(0); idx = rng.choice(len(X), 200000, replace=False); Xs = X.iloc[idx].values
base_s = iso.decision_function(pd.DataFrame(sc.transform(Xs), columns=FEATURES))
pi = {}
for j, f in enumerate(FEATURES):
    Xp = Xs.copy(); Xp[:, j] = rng.permutation(Xp[:, j])
    pi[f] = float(np.mean(np.abs(iso.decision_function(pd.DataFrame(sc.transform(Xp), columns=FEATURES)) - base_s)))
pi = pd.Series(pi)
imp = pd.DataFrame({"rf_importance": rfi.round(4), "if_permutation_importance": pi.round(5),
                    "rf_rank": rfi.rank(ascending=False).astype(int), "if_rank": pi.rank(ascending=False).astype(int)}).sort_values("if_rank")
imp.to_csv(f"{R}/e6_feature_importance.csv")
out["rank_correlation_rf_vs_if_importance"] = round(float(spearmanr(rfi, pi).correlation), 4)
# reason accuracy on E2b injections (IF refit as in V6, attribution = score drop when a feature is set to its context median)
d = pd.read_parquet(f"{W}/e2b_seed1.parquet")
Xd = d[FEATURES].astype(float).values
iso2 = IsolationForest(n_estimators=200, contamination=0.06, random_state=42, n_jobs=-1).fit(Xd)
med = d.groupby(["shift", "role_group"])[FEATURES].transform("median").astype(float).values
q1 = d.groupby(["shift", "role_group"])[FEATURES].transform(lambda s: s.quantile(0.25)).astype(float).values
q3 = d.groupby(["shift", "role_group"])[FEATURES].transform(lambda s: s.quantile(0.75)).astype(float).values
inj = d.inj_type.values != "normal"; flagged = d.f_if.values
sel = np.where(inj & flagged)[0]
s0 = -iso2.decision_function(Xd[sel])
drops = np.zeros((len(sel), len(FEATURES)))
for j in range(len(FEATURES)):
    Xm = Xd[sel].copy(); Xm[:, j] = med[sel, j]; drops[:, j] = s0 - (-iso2.decision_function(Xm))
robz = np.abs(Xd[sel] - med[sel]) / np.maximum(q3[sel] - q1[sel], 1e-3)
EXP = {"login_burst": {"z_logon", "logon_deviation", "burst_score", "logon_logoff_ratio"},
       "slow_drift": {"z_logon", "logon_deviation", "burst_score", "logon_logoff_ratio"},
       "device_explosion": {"z_pcs", "device_deviation", "device_ratio"},
       "off_hours": {"hour_deviation", "night_activity_flag", "session_gap"},
       "after_hours_multiday": {"hour_deviation", "night_activity_flag", "session_gap"},
       "combined": {"z_logon", "logon_deviation", "burst_score", "logon_logoff_ratio", "z_pcs", "device_deviation", "device_ratio", "hour_deviation", "night_activity_flag"}}
rows = []
types = d.inj_type.values[sel]
for name, A in [("IF score-drop attribution", drops), ("Largest robust deviation from peer median", robz)]:
    top = np.argsort(-A, axis=1)
    for t in EXP:
        mm = types == t
        if mm.sum() == 0: continue
        t1 = np.mean([FEATURES[top[i, 0]] in EXP[t] for i in np.where(mm)[0]])
        t3 = np.mean([any(FEATURES[k] in EXP[t] for k in top[i, :3]) for i in np.where(mm)[0]])
        rows.append({"method": name, "type": t, "flagged_injected_rows": int(mm.sum()), "top1_correct": round(t1, 4), "top3_correct": round(t3, 4)})
pd.DataFrame(rows).to_csv(f"{R}/e6_reason_accuracy.csv", index=False)
json.dump(out, open(f"{R}/e6_summary.json", "w"), indent=2)
print(json.dumps(out, indent=1)); print(imp.to_string()); print(pd.DataFrame(rows).to_string())
