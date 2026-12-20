"""Add the shipped frozen r6.2 causal IF score (notebooks/models, sklearn 1.3.2) to the E9 window tables.
Run with scikit-learn 1.3.2. Usage: e9_frozen_scores.py MODEL_DIR WORK_DIR"""
import sys, joblib, pandas as pd
M, W = sys.argv[1:3]
APP = ["z_logon", "z_pcs", "logon_deviation", "device_deviation", "device_ratio", "burst_score",
       "hour_deviation", "session_gap", "logon_logoff_ratio", "night_activity_flag"]
m = joblib.load(f"{M}/causal_isolation_forest_model.pkl"); s = joblib.load(f"{M}/causal_feature_scaler.pkl")
for r in ["r42", "r52"]:
    d = pd.read_parquet(f"{W}/{r}.parquet")
    d["frozen_IF_r62"] = -m.decision_function(pd.DataFrame(s.transform(d[APP].values), columns=APP))
    d.to_parquet(f"{W}/{r}.parquet", index=False); print(r, "done")
