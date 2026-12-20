"""E5: analyst workload. (a) flagged windows per day for each detector; (b) the app's user-level
alert rule (>= N anomalous weekly batches within Y days, one OPEN alert per user) simulated on
weekly batches over the whole dataset, swept over N and Y, with insider coverage."""
import json
import numpy as np, pandas as pd
W = "/tmp/claude-0/eval/work"; R = "/tmp/claude-0/eval/results"
df = pd.read_parquet(f"{W}/base.parquet", columns=["user", "window", "day", "anomaly_flag", "if_anomaly", "is_anomaly_final", "is_injected", "insider_scn"])
df = df[df.is_injected != 1]
df["or_flag"] = df.anomaly_flag | df.if_anomaly; df["v3"] = df.is_anomaly_final == 1
per_day = df.groupby("day")[["anomaly_flag", "if_anomaly", "or_flag", "v3"]].sum()
wd = per_day[per_day.index.dayofweek < 5]
a = {c: {"mean_per_weekday": round(wd[c].mean(), 1), "median": float(wd[c].median()), "p95": float(wd[c].quantile(0.95))} for c in wd}
users_per_day = df[df.or_flag].groupby("day")["user"].nunique()
a["distinct_users_with_OR_flag_per_weekday"] = round(users_per_day[users_per_day.index.dayofweek < 5].mean(), 1)
# weekly batches (Monday start), anomaly week = >=1 flagged window in that week
df["week"] = df["window"].dt.to_period("W-SUN").dt.start_time
ins = pd.read_csv("/tmp/claude-0/cert/answers/insiders.csv"); ins = ins[ins.dataset.astype(str) == "6.2"]
ev = pd.read_csv(f"{W}/cert_r62_malicious_events.csv", parse_dates=["ts"])
spans = {u: (g.ts.min(), g.ts.max()) for u, g in ev.groupby("user")}
rows = []
for det in ["or_flag", "anomaly_flag", "if_anomaly", "v3"]:
    wk = df.groupby(["user", "week"])[det].any().unstack(fill_value=False).sort_index(axis=1)
    weeks = wk.columns
    for N in [1, 2, 3, 4, 6, 8]:
        for Y in [30, 60, 120]:
            span = max(1, Y // 7)
            cnt = wk.T.rolling(span, min_periods=1).sum().T  # anomalous weeks within lookback
            hit = cnt >= N
            first = hit.idxmax(axis=1).where(hit.any(axis=1))
            alerted = first.notna()
            # new alerts per week (one OPEN alert per user, never closed - as the app behaves)
            per_week = first.value_counts().reindex(weeks, fill_value=0)
            ins_cov = []
            for u in ins.user:
                t0, t1 = spans[u]
                ok = bool(hit.loc[u, (weeks >= t0.normalize() - pd.Timedelta(days=6)) & (weeks <= t1)].any()) if u in hit.index else False
                ins_cov.append(ok)
            weeks_to_half = int(np.argmax(per_week.cumsum().values >= 0.5 * len(wk))) + 1 if alerted.mean() >= 0.5 else None
            rows.append({"detector": det, "N_weeks": N, "Y_days": Y, "users_ever_alerted_pct": round(100 * alerted.mean(), 1),
                         "new_alerts_first_4_weeks": int(per_week.iloc[:4].sum()), "weeks_until_half_of_users_alerted": weeks_to_half,
                         "insiders_hit_during_scenario (of 5)": int(sum(ins_cov)),
                         "logon_visible_insiders_hit (of 3)": int(sum(c for c, s in zip(ins_cov, ins.scenario) if s in (1, 3, 4)))})
out = pd.DataFrame(rows); out.to_csv(f"{R}/e5_alert_rule_sweep.csv", index=False)
json.dump(a, open(f"{R}/e5_daily_load.json", "w"), indent=2)
print(json.dumps(a, indent=1)); print(out[out.detector == "or_flag"].to_string()); print(out[(out.N_weeks == 3) & (out.Y_days == 120)].to_string())
