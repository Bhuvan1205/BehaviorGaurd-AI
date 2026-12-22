"""
BehaviorGuard-AI — Batch Processing Pipeline
=============================================
Processes a single week's log file through the full ML pipeline:

  Step 1  — Load & validate log CSV or Excel, map employee_id → UUID
  Step 2  — Feature engineering (feature_engine.py)
  Step 3  — Run V6 clustering and anomaly scoring (inference.py)
  Step 4  — Bulk insert risk scores & feature vectors to security.risk_scores
  Step 5  — Alert threshold check (N anomalous weeks in Y-day window)
  Step 6  — Return summary dict
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta
import pandas as pd

from app.api.db import get_cursor
from app.services.feature_engine import compute_features, write_features_to_db, IF_FEATURES
from app.services.inference import run_inference
from app.services import e9_scorer, e10_scorer

logger = logging.getLogger(__name__)

# ── Paths ─────────────────────────────────────────────────────────────────────
_BASE_DIR = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)

# ── Constants ─────────────────────────────────────────────────────────────────
ALERT_ANOMALY_DAYS  = 3    # N anomalous weeks/runs required
ALERT_WINDOW_DAYS   = 120  # Y-day lookback window — extended to 120 days so that
                           # seeded March data and June demo uploads fall inside
                           # the same rolling window and can jointly trigger alerts.


# ─────────────────────────────────────────────────────────────────────────────
# Step 1 — Load & validate log CSV or Excel
# ─────────────────────────────────────────────────────────────────────────────

def _step1_load_log(log_file_path: str, cur) -> pd.DataFrame:
    logger.info("Step 1 — Loading log file: %s", log_file_path)

    # Detect extension and parse accordingly
    ext = os.path.splitext(log_file_path.lower())[1]
    if ext in [".xlsx", ".xls"]:
        df = pd.read_excel(log_file_path)
    else:
        df = pd.read_csv(log_file_path)

    original_count = len(df)

    required_cols = {"user_id", "timestamp", "logon_count", "logoff_count", "unique_pcs"}
    missing = required_cols - set(df.columns)
    if missing:
        raise ValueError(f"Log file missing required columns: {missing}")

    # Map alphanumeric employee_id → UUID user_id
    employee_ids = df["user_id"].dropna().unique().tolist()
    if not employee_ids:
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
        logger.info("Log file has no employee IDs; keeping 0 of %d rows", original_count)
        return df.iloc[0:0].copy()

    placeholders = ",".join(["%s"] * len(employee_ids))
    cur.execute(
        f"SELECT user_id, employee_id FROM core.users WHERE employee_id = ANY(ARRAY[{placeholders}])",
        employee_ids,
    )
    id_map = {row["employee_id"]: str(row["user_id"]) for row in cur.fetchall()}

    df["uuid"] = df["user_id"].map(id_map)
    dropped = df["uuid"].isna().sum()
    df = df.dropna(subset=["uuid"]).copy()
    df["user_id"] = df["uuid"]
    df = df.drop(columns=["uuid"])

    # Parse timestamps
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    bad_ts = df["timestamp"].isna().sum()
    df = df.dropna(subset=["timestamp"])

    logger.info(
        "Step 1 — Loaded %d rows | dropped %d unmapped users | dropped %d bad timestamps | kept %d",
        original_count, dropped, bad_ts, len(df),
    )
    return df


# ─────────────────────────────────────────────────────────────────────────────
# Step 4 — Bulk insert risk scores with V6 columns
# ─────────────────────────────────────────────────────────────────────────────

def _write_risk_scores(df: pd.DataFrame, batch_date: str, conn, cur, features: list | None = None) -> None:
    logger.info("Step 4 — Writing %d risk scores to DB ...", len(df))

    records = []
    for _, row in df.iterrows():
        fv = {f: (bool(row[f]) if f == "night_activity_flag" else float(row.get(f, 0)))
              for f in (features or IF_FEATURES)}
        records.append((
            str(row["user_id"]),
            batch_date,
            row["window_start"].isoformat() if hasattr(row["window_start"], "isoformat") else str(row["window_start"]),
            str(row["shift"]),
            str(row["role_group"]),
            int(row["hdbscan_label"]), # cluster_id backward compatibility
            int(row["hdbscan_label"]),
            bool(row["is_noise"]),
            float(row["if_score"]),
            float(row["risk_score"]),
            str(row["risk_level"]),
            bool(row["anomaly_flag"]),
            False,                          # alert_flag — set in step 5
            json.dumps(fv),
            float(row["cluster_probability"]),
            bool(row["if_anomaly"]),
        ))

    from psycopg2.extras import execute_values
    execute_values(
        cur,
        """
        INSERT INTO security.risk_scores
          (user_id, batch_date, window_start, shift, role_group,
           cluster_id, hdbscan_label, is_noise, if_score, risk_score,
           risk_level, anomaly_flag, alert_flag, feature_vector,
           cluster_probability, if_anomaly)
        VALUES %s
        """,
        records,
        page_size=2000
    )
    logger.info("Step 4 — Inserted %d rows into security.risk_scores", len(records))


# ─────────────────────────────────────────────────────────────────────────────
# Step 5 — Alert threshold check
# ─────────────────────────────────────────────────────────────────────────────

def _alert_check(df: pd.DataFrame, batch_date: str, conn, cur) -> int:
    logger.info("Step 5 — Alert threshold check ...")

    alerts_generated = 0
    cutoff_date = (
        datetime.strptime(batch_date, "%Y-%m-%d") - timedelta(days=ALERT_WINDOW_DAYS)
    ).strftime("%Y-%m-%d")

    user_ids = df["user_id"].unique().tolist()

    # Query distinct weeks with >=1 anomaly in the rolling window for all users in one batch
    anomaly_days_map = {}
    if user_ids:
        cur.execute(
            """
            SELECT user_id::text, COUNT(DISTINCT batch_date) AS anomaly_days
            FROM security.risk_scores
            WHERE user_id = ANY(%s::uuid[])
              AND batch_date >= %s
              AND batch_date <= %s
              AND anomaly_flag = TRUE
            GROUP BY user_id
            """,
            (user_ids, cutoff_date, batch_date),
        )
        rows = cur.fetchall()
        anomaly_days_map = {row["user_id"]: int(row["anomaly_days"]) for row in rows}

    for user_id in user_ids:
        anomaly_days = anomaly_days_map.get(user_id, 0)

        if anomaly_days >= ALERT_ANOMALY_DAYS:
            # Flip alert_flag on all records for this user/batch_date
            cur.execute(
                """
                UPDATE security.risk_scores
                SET alert_flag = TRUE
                WHERE user_id = %s::uuid AND batch_date = %s
                """,
                (user_id, batch_date),
            )

            # Insert alert only if no OPEN alert already exists
            cur.execute(
                """
                INSERT INTO security.alerts
                  (user_id, batch_date, anomaly_count, window_days, severity, status)
                SELECT %s::uuid, %s, %s, %s, 'HIGH', 'OPEN'
                WHERE NOT EXISTS (
                    SELECT 1 FROM security.alerts
                    WHERE user_id = %s::uuid AND status = 'OPEN'
                )
                """,
                (user_id, batch_date, anomaly_days, ALERT_WINDOW_DAYS, user_id),
            )
            if cur.rowcount > 0:
                alerts_generated += 1
                logger.info(
                    "  ALERT raised for user_id=%s | anomaly_weeks=%d",
                    user_id, anomaly_days,
                )

    logger.info("Step 5 — %d new alerts generated", alerts_generated)
    return alerts_generated


# ─────────────────────────────────────────────────────────────────────────────
# E9 model path (BEHAVIORGUARD_MODEL=e9; see app/services/e9_scorer.py)
# ─────────────────────────────────────────────────────────────────────────────

def _read_log_file(log_file_path: str) -> pd.DataFrame:
    ext = os.path.splitext(log_file_path.lower())[1]
    return pd.read_excel(log_file_path) if ext in [".xlsx", ".xls"] else pd.read_csv(log_file_path)


def _map_employee_ids(df: pd.DataFrame, cur) -> pd.DataFrame:
    """Map employee_id (as uploaded) to the internal UUID; drop unknown users."""
    employee_ids = df["user_id"].dropna().astype(str).unique().tolist()
    if not employee_ids:
        return df.iloc[0:0].copy()
    cur.execute(
        "SELECT user_id::text AS user_id, employee_id FROM core.users WHERE employee_id = ANY(%s)",
        (employee_ids,),
    )
    id_map = {row["employee_id"]: str(row["user_id"]) for row in cur.fetchall()}
    df = df.copy()
    df["user_id"] = df["user_id"].astype(str).map(id_map)
    dropped = int(df["user_id"].isna().sum())
    if dropped:
        logger.info("E9: dropped %d events from unknown employee ids", dropped)
    return df.dropna(subset=["user_id"])


def _role_names(user_ids: list, cur) -> dict:
    if not user_ids:
        return {}
    cur.execute(
        """
        SELECT u.user_id::text AS user_id, r.role_name
        FROM core.users u LEFT JOIN core.roles r ON r.role_id = u.role_id
        WHERE u.user_id = ANY(%s::uuid[])
        """,
        (list(user_ids),),
    )
    return {str(row["user_id"]): row["role_name"] for row in cur.fetchall()}


def persist_e9_windows(df: pd.DataFrame, conn, cur, batch_date: str | None = None) -> int:
    """Write E9-scored windows (features, risk scores) and raise one alert per flagged user-day.
    batch_date=None uses each window's own date (streaming). Returns the number of new alerts."""
    if df.empty:
        return 0
    feats = e9_scorer.APP_FEATURES + e9_scorer.NEW_FEATURES
    df = df.copy()
    df["night_activity_flag"] = df["night_activity_flag"].astype(bool)
    dates = df["window_start"].dt.strftime("%Y-%m-%d") if batch_date is None else pd.Series(batch_date, index=df.index)
    alerts = 0
    for bd, part in df.groupby(dates.values):
        write_features_to_db(part, bd, cur)
        _write_risk_scores(part, bd, conn, cur, features=feats)
        for user_id, rows in part[part["new_userday_alert"]].groupby("user_id"):
            cur.execute(
                "UPDATE security.risk_scores SET alert_flag = TRUE "
                "WHERE user_id = %s::uuid AND batch_date = %s AND anomaly_flag = TRUE",
                (user_id, bd),
            )
            cur.execute(
                """
                INSERT INTO security.alerts (user_id, batch_date, anomaly_count, window_days, severity, status)
                SELECT %s::uuid, %s, %s, 1, 'HIGH', 'OPEN'
                WHERE NOT EXISTS (SELECT 1 FROM security.alerts WHERE user_id = %s::uuid AND status = 'OPEN')
                """,
                (user_id, bd, int(rows["window_start"].dt.normalize().nunique()), user_id),
            )
            alerts += max(cur.rowcount, 0)
    return alerts


def score_e9_events(events: pd.DataFrame, cur, flush: bool) -> pd.DataFrame:
    """Feed raw events (employee ids) to the shared E9 scorer; return the windows that closed, scored."""
    events = _map_employee_ids(e9_scorer.normalize_event_columns(events), cur)
    scorer = e9_scorer.get_scorer()
    closed = scorer.add_events(events) if not events.empty else []
    if flush:
        closed += scorer.flush()
    roles = _role_names(sorted({r["user_id"] for r in closed}), cur)
    return scorer.score(closed, roles)


def _run_e9_batch(raw: pd.DataFrame, batch_date: str, conn, cur, t_start: float) -> dict:
    logger.info("E9 model: scoring %d raw events (logon/logoff/USB)", len(raw))
    df_scored = score_e9_events(raw, cur, flush=True)
    alerts_generated = persist_e9_windows(df_scored, conn, cur, batch_date=batch_date)
    conn.commit()
    e9_scorer.save_scorer()
    email_summary = {}
    if not df_scored.empty:
        try:
            from app.services.email_pipeline import run_email_pipeline_for_batch
            email_summary = run_email_pipeline_for_batch(batch_date, df_scored)
        except Exception as e:
            logger.error("Failed to run email RAG pipeline in batch: %s", e)
    return {
        "model":                    "e9",
        "batch_date":               batch_date,
        "total_records":            int(len(df_scored)),
        "total_users":              int(df_scored["user_id"].nunique()) if not df_scored.empty else 0,
        "anomalies_detected":       int(df_scored["anomaly_flag"].sum()) if not df_scored.empty else 0,
        "alerts_generated":         alerts_generated,
        "noise_points":             int(df_scored["is_noise"].sum()) if not df_scored.empty else 0,
        "processing_time_seconds":  round(time.perf_counter() - t_start, 2),
        "email_audits_status":      email_summary.get("status", "skipped"),
        "email_audited_count":      email_summary.get("analyzed_users_count", 0),
    }


# ─────────────────────────────────────────────────────────────────────────────
# E10 model path (default for raw event files; see app/services/e10_scorer.py)
# ─────────────────────────────────────────────────────────────────────────────

ALL_DAY = "All day"   # value of risk_scores.shift for E10 rows, which cover a whole user-day


def _directory(cur) -> tuple[dict, dict]:
    """Role name and full name of every user, keyed by UUID."""
    cur.execute("SELECT u.user_id::text AS user_id, u.full_name, r.role_name "
                "FROM core.users u LEFT JOIN core.roles r ON r.role_id = u.role_id")
    rows = cur.fetchall()
    return {r["user_id"]: r["role_name"] for r in rows}, {r["user_id"]: r["full_name"] for r in rows}


def score_e10_events(events: pd.DataFrame, cur, flush: bool) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Feed raw events (employee ids) to the shared E10 scorer. Returns (scored user-days, their logon/USB windows)."""
    scorer = e10_scorer.get_scorer()
    roles, names = _directory(cur)
    parts = []
    if not events.empty:
        events = _map_employee_ids(e10_scorer.normalize_event_columns(events), cur)
        parts.append(scorer.add_events(events, roles, names))
    if flush:
        parts.append(scorer.flush(roles, names))
    join = lambda i: pd.concat([p[i] for p in parts if not p[i].empty], ignore_index=True) \
        if any(not p[i].empty for p in parts) else pd.DataFrame()
    return join(0), join(1)


def persist_e10_days(days: pd.DataFrame, windows: pd.DataFrame, cur, batch_date: str | None = None) -> int:
    """Write one risk score per user-day (window_start = midnight, shift = "All day") and the hourly logon features,
    and raise an alert for each flagged user without an open one. batch_date=None uses each day's own date."""
    if days.empty:
        return 0
    from psycopg2.extras import execute_values
    if not windows.empty:
        windows = windows.assign(night_activity_flag=windows["night_activity_flag"].astype(bool))
        dates = windows["window_start"].dt.strftime("%Y-%m-%d") if batch_date is None else pd.Series(batch_date, index=windows.index)
        for bd, part in windows.groupby(dates.values):
            write_features_to_db(part, bd, cur)
        # detector details shown for the day come from its most unusual hour
        top = windows.assign(day=windows["window_start"].dt.normalize()).sort_values("e9_unsup").groupby(["user_id", "day"]).tail(1)
        top = {(r["user_id"], r["day"]): r for r in top.to_dict("records")}
    else:
        top = {}

    feats = e10_scorer.get_ranker().features
    records = []
    for r in days.to_dict("records"):
        w = top.get((r["user_id"], r["day"]), {})
        vector = {f: round(float(r[f]), 6) for f in feats}
        vector.update({f: round(float(w[f]), 6) for f in e9_scorer.APP_FEATURES if f in w and f != "night_activity_flag"})
        vector.update(model="e10", e10_rank=round(float(r["e10_rank"]), 6), reasons=r["reasons"],
                      night_activity_flag=bool(w.get("night_activity_flag", False)))
        label = int(w.get("hdbscan_label", -1))
        records.append((
            r["user_id"], batch_date or r["day"].strftime("%Y-%m-%d"), r["day"].isoformat(), ALL_DAY, r["role_group"],
            label, label, bool(w.get("is_noise", False)), float(w.get("if_score", 0.0)), float(r["risk_score"]), r["risk_level"],
            bool(r["anomaly_flag"]), bool(r["anomaly_flag"]), json.dumps(vector),
            float(w.get("cluster_probability", 0.0)), bool(w.get("if_anomaly", False)),
        ))
    execute_values(
        cur,
        """
        INSERT INTO security.risk_scores
          (user_id, batch_date, window_start, shift, role_group,
           cluster_id, hdbscan_label, is_noise, if_score, risk_score,
           risk_level, anomaly_flag, alert_flag, feature_vector,
           cluster_probability, if_anomaly)
        VALUES %s
        """,
        records,
        page_size=2000,
    )
    alerts = 0
    for user_id, rows in days[days["anomaly_flag"]].groupby("user_id"):
        cur.execute(
            """
            INSERT INTO security.alerts (user_id, batch_date, anomaly_count, window_days, severity, status)
            SELECT %s::uuid, %s, %s, 1, 'HIGH', 'OPEN'
            WHERE NOT EXISTS (SELECT 1 FROM security.alerts WHERE user_id = %s::uuid AND status = 'OPEN')
            """,
            (user_id, batch_date or rows["day"].max().strftime("%Y-%m-%d"), len(rows), user_id),
        )
        alerts += max(cur.rowcount, 0)
    return alerts


def _run_e10_batch(raw: pd.DataFrame, batch_date: str, conn, cur, t_start: float) -> dict:
    logger.info("E10 model: scoring %d raw events", len(raw))
    try:
        days, windows = score_e10_events(raw, cur, flush=True)
        alerts_generated = persist_e10_days(days, windows, cur, batch_date=batch_date)
        conn.commit()
    except Exception:
        e10_scorer.discard_unsaved()
        raise
    e10_scorer.save_scorer()
    email_summary = {}
    if not days.empty:
        try:
            from app.services.email_pipeline import run_email_pipeline_for_batch
            email_summary = run_email_pipeline_for_batch(batch_date, days.assign(window_start=days["day"]))
        except Exception as e:
            logger.error("Failed to run email RAG pipeline in batch: %s", e)
    return {
        "model":                    "e10",
        "batch_date":               batch_date,
        "total_records":            int(len(days)),
        "total_users":              int(days["user_id"].nunique()) if not days.empty else 0,
        "anomalies_detected":       int(days["anomaly_flag"].sum()) if not days.empty else 0,
        "alerts_generated":         alerts_generated,
        "noise_points":             int(windows["is_noise"].sum()) if not windows.empty else 0,
        "processing_time_seconds":  round(time.perf_counter() - t_start, 2),
        "email_audits_status":      email_summary.get("status", "skipped"),
        "email_audited_count":      email_summary.get("analyzed_users_count", 0),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────────────────────────────────────

def run_batch_pipeline(log_file_path: str, batch_date: str) -> dict:
    """
    Execute the full batch pipeline for a weekly log file.

    Parameters
    ----------
    log_file_path : str
        Absolute or relative path to the CSV/Excel log file.
    batch_date : str
        ISO date string, e.g. "2026-06-05". Used as the partition key.

    Returns
    -------
    dict
        Summary of the run.
    """
    t_start = time.perf_counter()
    logger.info("=" * 70)
    logger.info("Weekly Batch pipeline starting  |  batch_date=%s  |  file=%s",
                batch_date, log_file_path)
    logger.info("=" * 70)

    conn, cur = get_cursor()
    try:
        # Raw event files (user_id, timestamp, pc, activity, ...) go to E10 (default) or E9.
        # Pre-aggregated window files do not hold enough detail for them and always use the V6 pipeline below.
        mode = e9_scorer.model_mode()
        if mode != "v6":
            raw = _read_log_file(log_file_path)
            if e9_scorer.is_raw_event_file(raw):
                run = _run_e10_batch if mode == "e10" else _run_e9_batch
                return run(raw, batch_date, conn, cur, t_start)
            logger.warning("This upload has no pc/activity columns (pre-aggregated windows), so it is scored "
                           "with the V6 pipeline instead of %s.", mode.upper())

        # Step 1: Load Log Data
        df = _step1_load_log(log_file_path, cur)
        if df.empty:
            logger.warning("No valid rows after Step 1 — aborting pipeline.")
            return {
                "batch_date": batch_date,
                "total_records": 0,
                "total_users": 0,
                "anomalies_detected": 0,
                "alerts_generated": 0,
                "noise_points": 0,
                "processing_time_seconds": round(time.perf_counter() - t_start, 2),
            }

        # Step 2: Feature Engineering
        df_features = compute_features(df, batch_date, cur)

        # Save features to DB
        write_features_to_db(df_features, batch_date, cur)

        # Step 3: Run ML Inference (V6 Clustering & Anomaly detection)
        df_scored = run_inference(df_features, cur)

        # Step 4: Write Risk Scores to DB
        _write_risk_scores(df_scored, batch_date, conn, cur)

        # Step 5: Check Alert Thresholds
        alerts_generated = _alert_check(df_scored, batch_date, conn, cur)

        # Commit transaction
        conn.commit()

        # Step 6: Run RAG-based email pipeline on top 5% anomalous users
        email_summary = {}
        try:
            from app.services.email_pipeline import run_email_pipeline_for_batch
            email_summary = run_email_pipeline_for_batch(batch_date, df_scored)
            logger.info("Email pipeline executed: %s", email_summary)
        except Exception as e:
            logger.error("Failed to run email RAG pipeline in batch: %s", e)

        elapsed = round(time.perf_counter() - t_start, 2)
        summary = {
            "batch_date":               batch_date,
            "total_records":            int(len(df_scored)),
            "total_users":              int(df_scored["user_id"].nunique()),
            "anomalies_detected":       int(df_scored["anomaly_flag"].sum()),
            "alerts_generated":         alerts_generated,
            "noise_points":             int(df_scored["is_noise"].sum()),
            "processing_time_seconds":  elapsed,
            "email_audits_status":      email_summary.get("status", "failed"),
            "email_audited_count":      email_summary.get("analyzed_users_count", 0),
        }
        logger.info("=" * 70)
        logger.info("Weekly Pipeline complete: %s", summary)
        logger.info("=" * 70)
        return summary

    except Exception:
        conn.rollback()
        logger.exception("Batch pipeline failed — rolled back.")
        raise
    finally:
        cur.close()
        conn.close()
