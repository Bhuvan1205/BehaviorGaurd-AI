"""E9c step 1: freeze the E9 model (window scorer + user-day alert thresholds) as a release bundle of plain
scikit-learn / hdbscan objects and reference arrays. No labels other than the r4.2 training labels are used.
Usage: e9c_freeze.py WORK_DIR OUT_DIR
Writes OUT_DIR/e9_release.joblib (+ metadata.json) and WORK_DIR/e9c_batch_scores_{val,test}.npy (batch final scores for parity checks).
"""
import sys, os, json, pickle, importlib.util, __main__, hashlib, numpy as np, pandas as pd, joblib, sklearn, hdbscan
from sklearn.ensemble import HistGradientBoostingClassifier
W, OUT = sys.argv[1:3]; os.makedirs(OUT, exist_ok=True)
here = os.path.dirname(os.path.abspath(__file__))
sys.argv = ["x", "none", W]
spec = importlib.util.spec_from_file_location("e9", os.path.join(here, "e9_train_eval.py"))
e9 = importlib.util.module_from_spec(spec); spec.loader.exec_module(e9)
for c in ["IFModel", "HDBModel", "V3Model"]: setattr(__main__, c, getattr(e9, c))
M = pickle.load(open(f"{W}/e9_models.pkl", "rb"))
APP, NEW = e9.APP, e9.NEW
S = {k: dict(np.load(f"{W}/e9_scores_{k}.npz")) for k in ["train", "val", "test"]}
D = {"train": e9.tr, "val": e9.va, "test": e9.te}
ref = {m: np.sort(S["train"][m]).astype(np.float64) for m in ["IF_ext", "HDB_ext", "V3_ext"]}
def rank(x, srt): return np.searchsorted(srt, x, side="right") / len(srt)
R = {k: {m: rank(S[k][m], ref[m]) for m in ref} for k in S}
def X(k): return np.column_stack([R[k]["IF_ext"], R[k]["HDB_ext"], R[k]["V3_ext"]] + [D[k][f].values for f in NEW + APP])
tr = D["train"]; ytr = tr.y_obs.values; wpos = tr.groupby("user").y_obs.transform("sum").values
sw = np.where(ytr, 1.0 / np.maximum(wpos, 1), 0.0)
sw[ytr] *= (~ytr).sum() / ytr.sum() / 50 * (ytr.sum() / sw[ytr].sum()); sw[~ytr] = 1.0
gb = HistGradientBoostingClassifier(max_depth=3, max_iter=200, learning_rate=0.05, l2_regularization=1.0,
                                    min_samples_leaf=200, random_state=42).fit(X("train"), ytr, sample_weight=sw)
g = {k: gb.predict_proba(X(k))[:, 1] for k in S}; u = {k: 0.3 * R[k]["IF_ext"] + 0.7 * R[k]["V3_ext"] for k in S}
ref["gbm"] = np.sort(g["train"]); ref["unsup"] = np.sort(u["train"])
final = {k: np.maximum(rank(g[k], ref["gbm"]), rank(u[k], ref["unsup"])) for k in S}
for k in ["val", "test"]: np.save(f"{W}/e9c_batch_scores_{k}.npy", final[k])
# alert thresholds from r4.2 training data only
days, nu = tr.day.nunique(), tr.user.nunique()
ud = pd.Series(final["train"]).groupby([tr.user.values, tr.day.values]).max().sort_values(ascending=False).values
userday_thr = {str(b): float(ud[min(len(ud) - 1, int(b * days * nu / 1000))]) for b in [2, 5, 10, 20, 50, 100]}
window_thr = {f"{b:.0%}": float(np.quantile(final["train"], 1 - b)) for b in [0.01, 0.02, 0.05, 0.10]}
bundle = {
    "if_scaler": M["IF_ext"].sc, "if_model": M["IF_ext"].m, "if_features": M["IF_ext"].f,
    "hdb_contexts": M["HDB_ext"].ctx, "hdb_features": M["HDB_ext"].f,
    "v3_parts": M["V3_ext"].parts, "v3_features": M["V3_ext"].f,
    "gbm": gb, "gbm_features": ["IF_rank", "HDB_rank", "V3_rank"] + NEW + APP,
    "ref": ref,
    "userday_thresholds": userday_thr, "window_thresholds": window_thr,
}
joblib.dump(bundle, f"{OUT}/e9_release.joblib", compress=3)
meta = {
    "name": "BehaviorGuard E9 window scorer", "frozen": "2026-12-20",
    "trained_on": "CERT r4.2 (1,000 users, 70 insiders), logon + device logs; labels used only by the GBM combiner",
    "selected_on": "CERT r5.2 validation half (e9_split_r52.csv)",
    "features_app": APP, "features_new": NEW, "history_window": 20,
    "score": "max(rank(GBM), rank(0.3*rank(IF) + 0.7*rank(V3))), ranks relative to r4.2 training scores",
    "userday_thresholds_alerts_per_day_per_1000_users": userday_thr, "recommended_userday_budget": 50,
    "window_thresholds_flag_rate": window_thr,
    "sklearn_version": sklearn.__version__, "hdbscan_version": getattr(hdbscan, "__version__", "unknown"),
    "sha256": hashlib.sha256(open(f"{OUT}/e9_release.joblib", "rb").read()).hexdigest(),
    "size_mb": round(os.path.getsize(f"{OUT}/e9_release.joblib") / 1e6, 1),
}
json.dump(meta, open(f"{OUT}/metadata.json", "w"), indent=1)
print(json.dumps(meta, indent=1))
