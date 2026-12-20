import logging
import numpy as np
import pandas as pd
from sklearn.preprocessing import RobustScaler

# Use sklearn's HDBSCAN (available in scikit-learn >= 1.3)
from sklearn.cluster import HDBSCAN as _HDBSCAN

from app.core.model_loader import get_feature_list, get_model, get_scaler

logger = logging.getLogger(__name__)

IF_FEATURES = [
    "z_logon", "z_pcs", "logon_deviation", "device_deviation",
    "device_ratio", "burst_score", "hour_deviation", "session_gap",
    "logon_logoff_ratio", "night_activity_flag",
]

def _determine_shift(hour: int) -> str:
    if 9 <= hour <= 16:
        return "Day"
    if 17 <= hour <= 21:
        return "Evening"
    return "Night"


def _resolve_risk_level(risk_score: float) -> str:
    if risk_score >= 0.80:
        return "HIGH"
    if risk_score >= 0.68:
        return "ELEVATED"
    if risk_score >= 0.50:
        return "GUARDED"
    return "LOW"


def run_inference(df: pd.DataFrame, cur) -> pd.DataFrame:
    """
    Executes V6 clustering and anomaly scoring:
      1. Contextual segmentation (Shift × Role Group).
      2. HDBSCAN diagnostics per context (labels and probabilities).
      3. HDBSCAN risk scoring and the V6 HDBSCAN anomaly flag.
      4. Isolation Forest scoring as a separate comparison signal.
    """
    logger.info("Starting ML Inference (V6 Pipeline)...")
    df = df.copy()
    model_features = get_feature_list()
    if model_features != IF_FEATURES:
        raise ValueError(
            "Isolation Forest feature artifact does not match inference feature order: "
            f"artifact={model_features}, runtime={IF_FEATURES}"
        )

    # ── 1. Shift & Role Group Segmentation ────────────────────────────────────
    df["shift"] = df["hour"].apply(_determine_shift)

    # Fetch role groups from the database for the batch users
    user_ids = df["user_id"].unique().tolist()
    role_map = {}
    if user_ids:
        placeholders = ",".join(["%s"] * len(user_ids))
        cur.execute(
            f"""
            SELECT u.user_id::text, r.role_name
            FROM core.users u
            LEFT JOIN core.roles r ON r.role_id = u.role_id
            WHERE u.user_id = ANY(ARRAY[{placeholders}]::uuid[])
            """,
            user_ids,
        )
        for row in cur.fetchall():
            # Map role names to lowercase clean role groups
            role_name = (row["role_name"] or "general").lower().strip()
            role_map[str(row["user_id"])] = role_name

    df["role_group"] = df["user_id"].apply(lambda uid: role_map.get(str(uid), "general"))

    # ── 2. HDBSCAN diagnostic clustering ──────────────────────────────────────
    df["hdbscan_label"] = 0
    df["cluster_probability"] = 1.0
    df["is_noise"] = False

    groups = df.groupby(["shift", "role_group"])
    for (shift, rg), subset in groups:
        idx = subset.index

        # Minimum group size for HDBSCAN clustering.
        # The V6 notebook used 100 for large historical datasets; for live weekly
        # batches (~60 users × a few shifts/roles) we lower this to 15 so that
        # realistic segment sizes still undergo density-based anomaly detection.
        if len(subset) < 15:
            df.loc[idx, "hdbscan_label"] = 0
            df.loc[idx, "cluster_probability"] = 1.0
            df.loc[idx, "is_noise"] = False
            continue

        # Extract features and handle inf/nan values
        X = (
            subset[IF_FEATURES]
            .replace([np.inf, -np.inf], np.nan)
            .fillna(0)
        )
        # Convert bool to int/float for scikit-learn compatibility
        if "night_activity_flag" in X.columns:
            X = X.copy()
            X["night_activity_flag"] = X["night_activity_flag"].astype(int)

        scaler = RobustScaler()
        X_scaled = scaler.fit_transform(X.values)

        # Compute dynamic parameters for small weekly batches (V6 notebook parameters for large groups)
        min_cluster_size = min(50, max(5, int(len(subset) * 0.05)))
        min_samples = max(2, int(min_cluster_size * 0.2))

        # Fit HDBSCAN (V6 notebook exact parameters)
        clusterer = _HDBSCAN(
            min_cluster_size=min_cluster_size,
            min_samples=min_samples,
            metric="euclidean",
            cluster_selection_method="eom"
        )
        labels = clusterer.fit_predict(X_scaled)
        probabilities = clusterer.probabilities_

        df.loc[idx, "hdbscan_label"] = labels
        df.loc[idx, "cluster_probability"] = probabilities
        df.loc[idx, "is_noise"] = (labels == -1)

        n_clusters = len(set(labels)) - (1 if -1 in labels else 0)
        n_noise    = (labels == -1).sum()
        logger.info(
            "  HDBSCAN  %s | %-25s  %d records  →  %d clusters  %d noise (min_sz=%d, min_samp=%d)",
            shift, rg, len(subset), n_clusters, n_noise, min_cluster_size, min_samples
        )

    # ── 3. V6 HDBSCAN risk and anomaly flag ────────────────────────────────────
    df["risk_score"] = (
        (df["hdbscan_label"] == -1).astype(int) * 0.6
        + (1.0 - df["cluster_probability"]) * 0.4
    ).clip(0.0, 1.0)
    df["hdbscan_anomaly"] = df["risk_score"] > 0.6
    # V6 defines anomaly_flag from HDBSCAN risk alone. IF is retained below as
    # a separate comparison signal; combining it here changes the paper model.
    df["anomaly_flag"] = df["hdbscan_anomaly"]
    df["risk_level"] = df["risk_score"].apply(_resolve_risk_level)

    logger.info("Executing Global Isolation Forest Scoring...")
    iso = get_model()
    global_scaler = get_scaler()

    # Extract all features for the entire batch
    X_global = (
        df[model_features]
        .replace([np.inf, -np.inf], np.nan)
        .fillna(0)
    )
    if "night_activity_flag" in X_global.columns:
        X_global = X_global.copy()
        X_global["night_activity_flag"] = X_global["night_activity_flag"].astype(int)

    X_global_scaled = global_scaler.transform(X_global.values)
    X_global_scaled_df = pd.DataFrame(X_global_scaled, columns=model_features)
    df["if_score"] = iso.decision_function(X_global_scaled_df)
    df["if_anomaly"] = iso.predict(X_global_scaled_df) == -1

    anomaly_count = df["anomaly_flag"].sum()
    logger.info(
        "Scoring complete | %d V6 HDBSCAN flags | %d separate IF diagnostic flags",
        anomaly_count, df["if_anomaly"].sum(),
    )
    return df
