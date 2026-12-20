"""Train the production Isolation Forest on the app's causal rolling features.

The CERT logon CSV is aggregated to active user-hour windows. Every feature for
a window uses only the preceding 20 windows for that user; this deliberately
avoids the full-period look-ahead baselines in the exploratory V5/V6 notebook.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.services.feature_engine import (  # noqa: E402
    HISTORY_WINDOW,
    IF_FEATURES,
    _compute_features_for_window,
)


def _prior_window_stats(values: np.ndarray, window: int) -> tuple[np.ndarray, np.ndarray]:
    """Rolling mean and sample std using only rows before the current row."""
    values = values.astype(np.float64, copy=False)
    n = len(values)
    starts = np.maximum(0, np.arange(n) - window)
    ends = np.arange(n)
    counts = (ends - starts).astype(np.float64)
    sums = np.concatenate(([0.0], np.cumsum(values)))
    sums_sq = np.concatenate(([0.0], np.cumsum(values * values)))
    total = sums[ends] - sums[starts]
    total_sq = sums_sq[ends] - sums_sq[starts]

    # A first observation gets a neutral baseline equal to itself. This gives
    # zero deviation and matches the online feature calculator's cold start.
    mean = np.divide(total, counts, out=values.copy(), where=counts > 0)
    numerator = total_sq - np.divide(total * total, counts, out=np.zeros(n), where=counts > 0)
    variance = np.divide(numerator, counts - 1, out=np.zeros(n), where=counts > 1)
    std = np.sqrt(np.maximum(variance, 0.0))
    return mean, std


def build_causal_features(windows: pd.DataFrame) -> pd.DataFrame:
    """Build the exact rolling features consumed by app inference."""
    windows = windows.sort_values(["user", "window"], kind="stable").reset_index(drop=True)
    n = len(windows)
    output = {name: np.zeros(n, dtype=np.float64) for name in IF_FEATURES}

    for positions in windows.groupby("user", sort=False).indices.values():
        positions = np.asarray(positions, dtype=np.int64)
        group = windows.iloc[positions]
        logons = group["logon_count"].to_numpy(dtype=np.float64)
        pcs = group["unique_pcs"].to_numpy(dtype=np.float64)
        hours = group["hour"].to_numpy(dtype=np.float64)
        logon_mean, logon_std = _prior_window_stats(logons, HISTORY_WINDOW)
        pcs_mean, pcs_std = _prior_window_stats(pcs, HISTORY_WINDOW)
        hour_mean, _ = _prior_window_stats(hours, HISTORY_WINDOW)

        logon_delta = logons - logon_mean
        pcs_delta = pcs - pcs_mean
        output["z_logon"][positions] = np.divide(logon_delta, logon_std, out=np.zeros_like(logon_delta), where=logon_std > 0)
        output["z_pcs"][positions] = np.divide(pcs_delta, pcs_std, out=np.zeros_like(pcs_delta), where=pcs_std > 0)
        output["logon_deviation"][positions] = logon_delta
        output["device_deviation"][positions] = pcs_delta
        output["device_ratio"][positions] = pcs / (pcs_mean + 1.0)
        output["burst_score"][positions] = logons / (logon_mean + 1.0)
        output["hour_deviation"][positions] = np.abs(hours - hour_mean)
        timestamps = group["window"].to_numpy(dtype="datetime64[ns]")
        gaps = np.zeros(len(group), dtype=np.float64)
        if len(group) > 1:
            gaps[1:] = np.diff(timestamps).astype("timedelta64[s]").astype(np.float64) / 3600.0
        output["session_gap"][positions] = gaps
        output["logon_logoff_ratio"][positions] = logons / (group["logoff_count"].to_numpy(dtype=np.float64) + 1.0)
        output["night_activity_flag"][positions] = ((hours >= 22) | (hours <= 6)).astype(np.float64)

    features = pd.DataFrame(output, columns=IF_FEATURES)
    return features.replace([np.inf, -np.inf], np.nan).fillna(0.0)


def verify_online_parity(windows: pd.DataFrame, features: pd.DataFrame) -> None:
    """Fail training if the vectorized builder diverges from the app calculator."""
    rng = np.random.default_rng(713)
    sample = rng.choice(len(windows), size=min(200, len(windows)), replace=False)
    positions_by_user = windows.groupby("user", sort=False).indices
    for index in sample:
        row = windows.iloc[index]
        user_positions = positions_by_user[row["user"]]
        prior_positions = user_positions[user_positions < index][-HISTORY_WINDOW:]
        user_rows = windows.iloc[prior_positions]
        history = {
            "logon_counts": user_rows["logon_count"].astype(int).tolist(),
            "unique_pcs_history": user_rows["unique_pcs"].astype(int).tolist(),
            "past_timestamps": user_rows["window"].astype(str).tolist(),
        }
        online = _compute_features_for_window(
            pd.Series({
                "logon_count": int(row["logon_count"]),
                "logoff_count": int(row["logoff_count"]),
                "unique_pcs": int(row["unique_pcs"]),
                "hour": int(row["hour"]),
                "window_start": row["window"],
            }),
            history,
        )
        expected = features.iloc[index]
        for name in IF_FEATURES:
            if not np.isclose(float(online[name]), float(expected[name]), rtol=1e-6, atol=1e-6):
                raise RuntimeError(f"Feature mismatch at row {index}, {name}: {online[name]} != {expected[name]}")


def main() -> None:
    source = Path(os.environ.get("BEHAVIORGUARD_LOGON_CSV", ROOT / "data/raw/logon.csv"))
    output_dir = Path(os.environ.get("BEHAVIORGUARD_MODEL_DIR", ROOT / "notebooks/models"))
    print(f"Reading raw logon events from {source}", flush=True)
    logon = pd.read_csv(source, usecols=["date", "user", "pc", "activity"])
    logon["window"] = pd.to_datetime(logon["date"], format="%m/%d/%Y %H:%M:%S", errors="coerce").dt.floor("h")
    logon = logon.dropna(subset=["window", "user"])
    logon["is_logon"] = logon["activity"].eq("Logon").astype(np.int8)
    logon["is_logoff"] = logon["activity"].eq("Logoff").astype(np.int8)
    windows = (
        logon.groupby(["user", "window"], sort=True, as_index=False)
        .agg(
            logon_count=("is_logon", "sum"),
            logoff_count=("is_logoff", "sum"),
            unique_pcs=("pc", "nunique"),
        )
    )
    del logon
    windows["hour"] = windows["window"].dt.hour.astype(np.int8)
    print(f"Aggregated {len(windows):,} user-hour windows; building causal features", flush=True)
    features = build_causal_features(windows)
    verify_online_parity(windows, features)
    print("Vectorized training features match the online feature calculator on 200 sampled windows", flush=True)

    scaler = StandardScaler()
    scaled = scaler.fit_transform(features.to_numpy(dtype=np.float32))
    model = IsolationForest(
        n_estimators=200,
        contamination=0.06,
        random_state=42,
        n_jobs=-1,
    )
    model.fit(pd.DataFrame(scaled, columns=IF_FEATURES))

    output_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, output_dir / "causal_isolation_forest_model.pkl")
    joblib.dump(scaler, output_dir / "causal_feature_scaler.pkl")
    with open(output_dir / "causal_feature_list.json", "w", encoding="utf-8") as f:
        json.dump(IF_FEATURES, f, indent=2)
    summary = {
        "model": "IsolationForest",
        "feature_contract": "causal_previous_20_user_windows_v1",
        "history_window": HISTORY_WINDOW,
        "features": IF_FEATURES,
        "training_windows": int(len(windows)),
        "training_users": int(windows["user"].nunique()),
        "first_window": str(windows["window"].min()),
        "last_window": str(windows["window"].max()),
        "contamination": 0.06,
        "random_state": 42,
        "sklearn_version": sklearn.__version__,
        "scaler": type(scaler).__name__,
        "contamination_threshold_isolation_forest_predict": 0.06,
        "primary_alert_rule": "hdbscan_risk_score_gt_0.6",
        "isolation_forest_role": "separate_diagnostic_only",
    }
    with open(output_dir / "causal_model_metadata.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
