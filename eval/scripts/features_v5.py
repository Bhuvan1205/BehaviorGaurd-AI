"""Re-implementation of the research feature pipeline (V1 z-scores + V5 generate_v5_features)."""
import numpy as np, pandas as pd
FEATURES = ["z_logon","z_pcs","logon_deviation","device_deviation","device_ratio","burst_score",
            "hour_deviation","session_gap","logon_logoff_ratio","night_activity_flag"]
def build_features(d):
    d = d.copy()
    st = d.groupby("user").agg(avg_logon=("logon_count", "mean"), std_logon=("logon_count", "std"),
                               avg_pcs=("unique_pcs", "mean"), std_pcs=("unique_pcs", "std"),
                               mean_activity_hour=("hour", "mean"))
    d = d.drop(columns=[c for c in st.columns if c in d.columns]).merge(st, left_on="user", right_index=True, how="left")
    d["z_logon"] = ((d.logon_count - d.avg_logon) / d.std_logon).replace([np.inf, -np.inf], 0).fillna(0)
    d["z_pcs"] = ((d.unique_pcs - d.avg_pcs) / d.std_pcs).replace([np.inf, -np.inf], 0).fillna(0)
    d["logon_deviation"] = d.logon_count - d.avg_logon
    d["device_deviation"] = d.unique_pcs - d.avg_pcs
    d["logon_logoff_ratio"] = d.logon_count / (d.logoff_count + 1)
    d["burst_score"] = d.logon_count / (d.avg_logon + 1)
    d["device_ratio"] = d.unique_pcs / (d.avg_pcs + 1)
    d["hour_deviation"] = (d.hour - d.mean_activity_hour).abs()
    d = d.sort_values(["user", "window"])
    d["session_gap"] = d.groupby("user")["window"].diff().dt.total_seconds().div(3600).fillna(0)
    d["night_activity_flag"] = ((d.hour >= 22) | (d.hour <= 6)).astype(int)
    return d.sort_index()
