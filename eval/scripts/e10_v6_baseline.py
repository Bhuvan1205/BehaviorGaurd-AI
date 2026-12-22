"""E10 reference: day scores of the original causal V6 Isolation Forest (trained on r6.2). A baseline only, no choice depends on it.
Run with scikit-learn 1.3.2 (the version the app model was saved with). Usage: e10_v6_baseline.py MODEL_DIR WORK_DIR 42 52 ..."""
import sys, joblib, pandas as pd
M, W = sys.argv[1:3]
APP = ["z_logon", "z_pcs", "logon_deviation", "device_deviation", "device_ratio", "burst_score",
       "hour_deviation", "session_gap", "logon_logoff_ratio", "night_activity_flag"]
m = joblib.load(f"{M}/causal_isolation_forest_model.pkl"); s = joblib.load(f"{M}/causal_feature_scaler.pkl")
for r in sys.argv[3:]:
    d = pd.read_parquet(f"{W}/r{r}.parquet")
    d["v6"] = -m.decision_function(pd.DataFrame(s.transform(d[APP].values), columns=APP))
    d.groupby(["user", "day"]).v6.max().reset_index().to_parquet(f"{W}/v6_{r}.parquet", index=False); print(r, "done")
