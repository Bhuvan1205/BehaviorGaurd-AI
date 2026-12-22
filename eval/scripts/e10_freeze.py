"""E10 step 6: train the ranker on r4.2 + r5.2 with the chosen settings and save it (the model tested on r4.1, r5.1 and r6.2).
Usage: e10_freeze.py WORK_DIR OUT_DIR -> e10_ranker.joblib, metadata.json"""
import sys, os, json, hashlib; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e10_lib import *
import joblib, sklearn
W, OUT = sys.argv[1:3]; os.makedirs(OUT, exist_ok=True); ch = json.load(open(f"{W}/e10_choice.json"))
D = pd.concat([load(f"{W}/d42.parquet"), load(f"{W}/d52.parquet")], ignore_index=True)
f = fit(D, ALL, **ch["params"]); ms = [c.cell_contents for c in f.__closure__ if isinstance(c.cell_contents, list) and hasattr(c.cell_contents[0], "predict")][0]
joblib.dump({"models": ms, "features": ALL, "fusion": ch["fusion"]}, f"{OUT}/e10_ranker.joblib", compress=3)
d = D.sample(20000, random_state=0); assert np.allclose(f(d), np.mean([m.decision_function(d[ALL].values.astype(np.float32)) for m in ms], 0))
json.dump({"name": "BehaviorGuard E10 user-day ranker", "frozen": "2026-12-22", "trained_on": "CERT r4.2 + r5.2 user-days (169 insiders)", "selected_on": "CERT r5.2 validation half, trained on r4.2",
  "score": "max(percentile rank of the ranker, percentile rank of the E9 unsupervised score); ranker = mean decision function of the models", "needs": "E9 bundle for if_r, v3_r, e9_unsup; features from e10_features.py",
  "choice": ch, "features": ALL, "sklearn_version": sklearn.__version__, "sha256": hashlib.sha256(open(f"{OUT}/e10_ranker.joblib", "rb").read()).hexdigest()}, open(f"{OUT}/metadata.json", "w"), indent=1)
print(os.path.getsize(f"{OUT}/e10_ranker.joblib") // 1024, "KB")
