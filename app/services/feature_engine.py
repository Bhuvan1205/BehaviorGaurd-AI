import logging
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# ── Feature column order (must match training) ────────────────────────────────
IF_FEATURES = [
    "z_logon", "z_pcs", "logon_deviation", "device_deviation",
    "device_ratio", "burst_score", "hour_deviation", "session_gap",
    "logon_logoff_ratio", "night_activity_flag",
]

HISTORY_WINDOW = 20


def _compute_features_for_window(
    row: pd.Series,
    user_history: dict,
) -> dict:
    """Compute the 10-feature vector for one user-hour window."""
    logon_hist  = user_history.get("logon_counts", [])
    pcs_hist    = user_history.get("unique_pcs_history", [])
    ts_hist     = user_history.get("past_timestamps", [])

    logon_count  = int(row.get("logon_count",  0) or 0)
    logoff_count = int(row.get("logoff_count", 0))
    unique_pcs   = int(row.get("unique_pcs",   0) or 0)
    hour         = int(row["hour"])

    # Baselines use only earlier windows. For a user's first window, use the
    # current value as a neutral baseline so the first observation is not
    # automatically treated as anomalous.
    avg_logon = float(np.mean(logon_hist)) if logon_hist else float(logon_count)
    avg_pcs = float(np.mean(pcs_hist)) if pcs_hist else float(unique_pcs)
    std_logon = float(np.std(logon_hist, ddof=1)) if len(logon_hist) > 1 else 0.0
    std_pcs = float(np.std(pcs_hist, ddof=1)) if len(pcs_hist) > 1 else 0.0

    if ts_hist:
        hours_hist = [pd.Timestamp(t).hour for t in ts_hist if pd.notnull(t)]
        mean_activity_hour = float(np.mean(hours_hist)) if hours_hist else float(hour)
    else:
        mean_activity_hour = float(hour)

    logon_deviation = logon_count - avg_logon
    device_deviation = unique_pcs - avg_pcs
    z_logon = logon_deviation / std_logon if std_logon > 0 else 0.0
    z_pcs = device_deviation / std_pcs if std_pcs > 0 else 0.0
    device_ratio = unique_pcs / (avg_pcs + 1.0)
    burst_score = logon_count / (avg_logon + 1.0)
    hour_deviation = abs(hour - mean_activity_hour)

    # Time since the previous active window, in hours.
    session_gap = 0.0
    if ts_hist:
        last_ts = pd.Timestamp(ts_hist[-1])
        cur_ts = pd.Timestamp(row["window_start"])
        session_gap = max(0.0, (cur_ts - last_ts).total_seconds() / 3600.0)

    logon_logoff_ratio  = logon_count / (logoff_count + 1)
    night_activity_flag = bool(hour >= 22 or hour <= 6)

    return {
        "z_logon":            float(z_logon),
        "z_pcs":              float(z_pcs),
        "logon_deviation":    float(logon_deviation),
        "device_deviation":   float(device_deviation),
        "device_ratio":       float(device_ratio),
        "burst_score":        float(burst_score),
        "hour_deviation":     float(hour_deviation),
        "session_gap":        float(session_gap),
        "logon_logoff_ratio": float(logon_logoff_ratio),
        "night_activity_flag": night_activity_flag,
    }


def compute_features(df: pd.DataFrame, batch_date: str, cur) -> pd.DataFrame:
    """Group by user-hour, fetch baselines, and compute 10 behavioral features."""
    logger.info("Computing features for weekly batch...")
    
    # Build hourly windows
    df["hour"]         = df["timestamp"].dt.hour
    df["window_start"] = df["timestamp"].dt.floor("h")

    # Aggregate to user-hour level
    agg = (
        df.groupby(["user_id", "window_start", "hour"], as_index=False)
        .agg(
            logon_count  = ("logon_count",  "sum"),
            logoff_count = ("logoff_count", "sum"),
            unique_pcs   = ("unique_pcs",   "max"),
        )
    )
    agg["batch_date"] = batch_date

    # Fetch each user's 20 most recent windows before this upload. The SQL
    # cutoff prevents a backfilled upload from using future records as history.
    user_ids = agg["user_id"].unique().tolist()
    history_map: dict[str, dict] = {}

    if user_ids:
        placeholders = ",".join(["%s"] * len(user_ids))
        cur.execute(
            f"""
            SELECT user_id, window_start, logon_count, unique_pcs
            FROM (
                SELECT
                    user_id, window_start, logon_count, unique_pcs,
                    ROW_NUMBER() OVER (
                        PARTITION BY user_id
                    ORDER BY window_start DESC
                    ) AS rn
                FROM features.user_behavior_features
                WHERE user_id = ANY(ARRAY[{placeholders}]::uuid[])
                  AND window_start < %s
            ) ranked
            WHERE rn <= 20
            ORDER BY user_id, window_start DESC
            """,
            [*user_ids, agg["window_start"].min()],
        )
        rows = cur.fetchall()
        for row in rows:
            uid = str(row["user_id"])
            if uid not in history_map:
                history_map[uid] = {
                    "logon_counts":        [],
                    "unique_pcs_history":  [],
                    "past_timestamps":     [],
                }
            history_map[uid]["logon_counts"].append(int(row["logon_count"] or 0))
            history_map[uid]["unique_pcs_history"].append(int(row["unique_pcs"] or 0))
            history_map[uid]["past_timestamps"].append(str(row["window_start"]))

    # Process chronologically and add each current window to history so later
    # windows in this upload receive the same causal rolling baseline as training.
    feature_rows = []
    for uid, user_windows in agg.sort_values(["user_id", "window_start"]).groupby("user_id", sort=False):
        uid = str(uid)
        hist = history_map.setdefault(uid, {
            "logon_counts": [], "unique_pcs_history": [], "past_timestamps": [],
        })
        # The database query is descending for an efficient top-20 lookup;
        # reverse its values before appending new windows.
        for key in ("logon_counts", "unique_pcs_history", "past_timestamps"):
            hist[key].reverse()
        for _, row in user_windows.iterrows():
            feats = _compute_features_for_window(row, hist)
            feature_rows.append({**row.to_dict(), **feats})
            hist["logon_counts"].append(int(row["logon_count"] or 0))
            hist["unique_pcs_history"].append(int(row["unique_pcs"] or 0))
            hist["past_timestamps"].append(str(row["window_start"]))
            for key in ("logon_counts", "unique_pcs_history", "past_timestamps"):
                hist[key] = hist[key][-HISTORY_WINDOW:]

    result = pd.DataFrame(feature_rows)
    logger.info("Computed %d hourly windows for %d users",
                len(result), result["user_id"].nunique())
    return result


def write_features_to_db(df: pd.DataFrame, batch_date: str, cur) -> None:
    """Save computed feature vectors into features.user_behavior_features."""
    logger.info("Writing %d rows to features.user_behavior_features ...", len(df))
    records = []
    for _, row in df.iterrows():
        records.append((
            str(row["user_id"]),
            batch_date,
            row["window_start"].isoformat() if hasattr(row["window_start"], "isoformat") else str(row["window_start"]),
            int(row.get("logon_count",  0) or 0),
            int(row.get("logoff_count", 0) or 0),
            int(row.get("unique_pcs",   1) or 1),
            int(row.get("hour",         0) or 0),
            float(row.get("z_logon",           0) or 0),
            float(row.get("z_pcs",             0) or 0),
            float(row.get("logon_deviation",   0) or 0),
            float(row.get("device_deviation",  0) or 0),
            float(row.get("device_ratio",      0) or 0),
            float(row.get("burst_score",       0) or 0),
            float(row.get("hour_deviation",    0) or 0),
            float(row.get("session_gap",       0) or 0),
            float(row.get("logon_logoff_ratio",0) or 0),
            bool(row.get("night_activity_flag", False)),
        ))

    from psycopg2.extras import execute_values
    execute_values(
        cur,
        """
        INSERT INTO features.user_behavior_features
          (user_id, batch_date, window_start,
           logon_count, logoff_count, unique_pcs, hour,
           z_logon, z_pcs, logon_deviation, device_deviation,
           device_ratio, burst_score, hour_deviation, session_gap,
           logon_logoff_ratio, night_activity_flag)
        VALUES %s
        """,
        records,
        page_size=2000
    )
