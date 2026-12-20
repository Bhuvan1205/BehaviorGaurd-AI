"""Demo end-to-end check without a database: the app's own feature_engine, inference and email
filter code run in-process, with a fake cursor that answers their SQL from in-memory tables.
History = the 60 demo users' seeded windows (seed_demo_data.py, Mar 14-27 2026)."""
import sys, types, json
from collections import defaultdict
from datetime import date, timedelta
import numpy as np, pandas as pd, joblib
U = "/mnt/user-data/uploads/BehaviorGaurd-AI"; R = "/tmp/claude-0/eval/results"
def stub(name, **attrs):
    m = types.ModuleType(name); m.__dict__.update(attrs); sys.modules[name] = m; return m
stub("psycopg2", connect=None); stub("psycopg2.extras", execute_values=None); stub("dotenv", load_dotenv=lambda *a, **k: None)
stub("app"); stub("app.config", RISK_THRESHOLD=0.75, ANOMALY_FLAG_THRESHOLD=0.68); stub("app.core")
iso = joblib.load(f"{U}/notebooks/models/isolation_forest_model.pkl"); sc = joblib.load(f"{U}/notebooks/models/feature_scaler.pkl")
stub("app.core.model_loader", get_model=lambda: iso, get_scaler=lambda: sc, get_feature_list=lambda: list(iso.feature_names_in_))
stub("langchain_openai", ChatOpenAI=object); stub("app.api"); stub("app.api.db", get_cursor=None)
import importlib.util
def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m; spec.loader.exec_module(m); return vars(m)
seed = load(f"{U}/seed_demo_data.py", "seed"); fe = load(f"{U}/app/services/feature_engine.py", "fe")
inf = load(f"{U}/app/services/inference.py", "inf"); ep = load(f"{U}/app/services/email_pipeline.py", "ep")
profiles = seed["build_user_profiles"](); by_emp = {p.employee_id: p for p in profiles}; by_uid = {p.user_id: p for p in profiles}
hist = defaultdict(list); anomaly_dates = defaultdict(set); seeded_pattern = {}
for p in profiles:
    uh = []
    for d in seed["workdays_between"](seed["DEMO_START"], seed["DEMO_END"]):
        for w in seed["build_user_windows"](p, d):
            t = w["timestamp"]
            hp = {"logon_counts": [r["logons"] for r in uh], "unique_pcs_history": [r["devices"] for r in uh],
                  "past_logins": [r["timestamp"] for r in uh], "current_logon_count": w["logons"],
                  "current_unique_pcs": w["devices"], "current_logoff_count": 0}
            f = seed["_compute_seed_features"]({"timestamp": t.isoformat(), "logons": w["logons"], "devices": w["devices"]}, hp)
            _, s = seed["predict"](f); flag, risk = seed["derive_demo_risk"](p, w, f, s)
            if flag: anomaly_dates[p.user_id].add(t.date())
            uh.append({"timestamp": t.isoformat(), "logons": w["logons"], "devices": w["devices"]})
            hist[p.user_id].append({"user_id": p.user_id, "window_start": t, "logon_count": w["logons"], "unique_pcs": w["devices"]})
    seeded_pattern[p.employee_id] = p.anomaly_pattern
class Cur:
    def execute(self, sql, params=None): self.sql = sql
    def fetchall(self):
        if "user_behavior_features" in self.sql:
            out = []
            for u, rows in hist.items(): out += sorted(rows, key=lambda r: r["window_start"], reverse=True)[:20]
            return out
        if "core.roles" in self.sql:
            return [{"user_id": p.user_id, "role_name": p.role} for p in profiles]
        return []
emails = pd.read_csv(f"{U}/data/dataset3_emails_2026-06-20.csv")
emails["user_id"] = emails["employee_id"].map(lambda e: by_emp[e].user_id if e in by_emp else None)
emails["email_date"] = pd.to_datetime(emails["email_date"])
emails["external_recipient"] = emails["recipient_to"].fillna("").apply(lambda s: any(not x.strip().lower().endswith("@dtaa.com") for x in str(s).split(";") if x.strip()))
report = {}
expected = {"DEMO-1001", "DEMO-1006", "DEMO-1007", "DEMO-1008", "DEMO-1009", "DEMO-1015"}
for path, bd in [("dataset1_login_2026-06-13.csv", "2026-06-13"), ("dataset2_login_2026-06-20.csv", "2026-06-20")]:
    df = pd.read_csv(f"{U}/data/{path}"); emp = df["user_id"].copy()
    df["user_id"] = df["user_id"].map(lambda e: by_emp[e].user_id); df["timestamp"] = pd.to_datetime(df["timestamp"])
    feats = fe["compute_features"](df, bd, Cur())
    scored = inf["run_inference"](feats, Cur())
    for _, r in feats.iterrows():
        hist[r["user_id"]].append({"user_id": r["user_id"], "window_start": r["window_start"], "logon_count": int(r["logon_count"]), "unique_pcs": int(r["unique_pcs"])})
    for u in scored.loc[scored["anomaly_flag"], "user_id"].unique(): anomaly_dates[u].add(date.fromisoformat(bd))
    cutoff = date.fromisoformat(bd) - timedelta(days=120)
    per = scored.groupby("user_id").agg(windows=("anomaly_flag", "size"), hdb_flags=("anomaly_flag", "sum"), if_flags=("if_anomaly", "sum")).reset_index()
    per["employee_id"] = per["user_id"].map(lambda u: by_uid[u].employee_id)
    per["seed_pattern"] = per["employee_id"].map(seeded_pattern)
    per["anomaly_days_120d_incl_seed"] = per["user_id"].map(lambda u: len([d for d in anomaly_dates[u] if d >= cutoff]))
    per["alert_rule_met"] = per["anomaly_days_120d_incl_seed"] >= 3
    top = ep["get_top_anomalous_users"](scored)
    per["email_gate_selected"] = per["user_id"].isin(top)
    sel_emails = []
    for u in top:
        wins = scored.loc[(scored.user_id == u) & scored.anomaly_flag, "window_start"]
        ue = emails[(emails.user_id == u)]
        m = ue[ue.email_date.apply(lambda t: any((t >= w) and (t < w + pd.Timedelta(hours=1)) for w in wins))]
        if len(m):
            kept, _ = ep["filter_interesting_emails"](m.reset_index(drop=True)); sel_emails.append((by_uid[u].employee_id, len(m), len(kept)))
    report[bd] = {"rows": int(len(scored)), "hdb_flag_rate_pct": round(100 * scored.anomaly_flag.mean(), 1),
                  "if_flag_rate_pct": round(100 * scored.if_anomaly.mean(), 1),
                  "users_flagged": sorted(per.loc[per.hdb_flags > 0, "employee_id"].tolist()),
                  "users_meeting_alert_rule": sorted(per.loc[per.alert_rule_met, "employee_id"].tolist()),
                  "email_gate_selected": sorted(per.loc[per.email_gate_selected, "employee_id"].tolist()),
                  "emails_in_anomalous_hours_and_passing_filter": sel_emails}
    per.drop(columns="user_id").to_csv(f"{R}/demo_e2e_{bd}.csv", index=False)
    if bd == "2026-06-20":
        report["expected_anomalous_users"] = sorted(expected)
        report["expected_found_by_hdb_flag"] = sorted(expected & set(report[bd]["users_flagged"]))
        report["expected_selected_by_email_gate"] = sorted(expected & set(report[bd]["email_gate_selected"]))
        report["users_emailing_in_dataset3"] = sorted(emails.employee_id.unique())
json.dump(report, open(f"{R}/demo_e2e_summary.json", "w"), indent=2, default=str)
print(json.dumps(report, indent=1, default=str))
