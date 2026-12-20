"""E1: score the V6 outputs against CERT r6.2 ground truth (5 insiders)."""
import sys, json
import numpy as np, pandas as pd
sys.path.insert(0, "/tmp/claude-0/eval/scripts")
from common import window_metrics, flag_metrics
W = "/tmp/claude-0/eval/work"; R = "/tmp/claude-0/eval/results"
df = pd.read_parquet(f"{W}/base.parquet")
df = df.merge(pd.read_parquet(f"{W}/newpc.parquet"), on=["user", "window"], how="left").fillna({"new_pc_logons": 0, "others_pc_logons": 0})
clean = df["is_injected"] != 1
df = df[clean].reset_index(drop=True)
rng = np.random.default_rng(0)
df["s_hdb"] = df["hdb_risk"]; df["s_if"] = -df["if_score"]
r1 = df["s_hdb"].rank(pct=True); r2 = df["s_if"].rank(pct=True)
df["s_hybrid_rankavg"] = (r1 + r2) / 2
df["s_union_flag"] = (df["anomaly_flag"] | df["if_anomaly"]).astype(float) + 1e-6 * df["s_if"].rank(pct=True)
df["s_random"] = rng.random(len(df))
df["s_zrule"] = df[["z_logon", "z_pcs"]].max(axis=1)
df["s_night"] = df["night_activity_flag"] + 1e-3 * df["hour_deviation"]
df["s_newpc"] = df["new_pc_logons"] + df["others_pc_logons"] + 1e-3 * df["night_activity_flag"]
df["s_v3_cluster_if"] = -df["cluster_if_score"]
S = {"Random": "s_random", "HDBSCAN risk (paper)": "s_hdb", "Isolation Forest (paper)": "s_if",
     "Hybrid rank-average": "s_hybrid_rankavg", "Hybrid OR flag (paper Table 1)": "s_union_flag",
     "V3 KMeans + per-cluster IF": "s_v3_cluster_if", "Rule: max(z_logon, z_pcs)": "s_zrule",
     "Rule: night activity": "s_night", "Rule: logon to new or someone else's PC": "s_newpc"}
win = [window_metrics(df["y_window"], df[c], n) for n, c in S.items()]
pd.DataFrame(win).to_csv(f"{R}/e1_window_level.csv", index=False)
# day level (max score per user-day), all scenario days incl. non-logon activity
day = df.groupby(["user", "day"]).agg(**{c: (c, "max") for c in S.values()}, y=("y_day", "max")).reset_index()
dl = [window_metrics(day["y"], day[c], n) for n, c in S.items()]
pd.DataFrame(dl).to_csv(f"{R}/e1_day_level.csv", index=False)
flags = {"HDBSCAN flag": df["anomaly_flag"], "IF flag": df["if_anomaly"], "OR flag": df["anomaly_flag"] | df["if_anomaly"],
         "AND flag": df["anomaly_flag"] & df["if_anomaly"], "V3 calibrated flag": df["is_anomaly_final"] == 1}
fl = [flag_metrics(df["y_window"], f, n) for n, f in flags.items()]
pd.DataFrame(fl).to_csv(f"{R}/e1_flag_level.csv", index=False)
# user level per scenario: rank of the insider among users active in the scenario span (min 7 days)
ins = pd.read_csv("/tmp/claude-0/cert/answers/insiders.csv"); ins = ins[ins["dataset"].astype(str) == "6.2"]
ev = pd.read_csv(f"{W}/cert_r62_malicious_events.csv", parse_dates=["ts"])
df["or_flag"] = flags["OR flag"]
rows = []
for _, r in ins.iterrows():
    e = ev[ev["user"] == r["user"]]
    t0, t1 = e["ts"].min().normalize(), e["ts"].max().normalize() + pd.Timedelta(days=1)
    if t1 - t0 < pd.Timedelta(days=7): t1 = t0 + pd.Timedelta(days=7)
    sub = df[(df["window"] >= t0) & (df["window"] < t1)]
    g = sub.groupby("user").agg(n=("or_flag", "size"), or_cnt=("or_flag", "sum"), hdb_cnt=("anomaly_flag", "sum"),
                                if_cnt=("if_anomaly", "sum"), max_if=("s_if", "max"), max_hdb=("s_hdb", "max"),
                                newpc=("s_newpc", "sum"), z=("s_zrule", "max"))
    g["or_rate"] = g["or_cnt"] / g["n"]
    u = r["user"]; nu = len(g)
    def rk(col): return int(g[col].rank(ascending=False, method="max")[u]) if u in g.index else None
    top5 = g["or_rate"] >= g["or_rate"].quantile(0.95)
    rows.append({"scenario": int(r["scenario"]), "user": u, "span": f"{t0.date()}..{(t1 - pd.Timedelta(days=1)).date()}",
                 "users_active": nu, "insider_windows": int(g.loc[u, "n"]) if u in g.index else 0,
                 "insider_or_flags": int(g.loc[u, "or_cnt"]) if u in g.index else 0,
                 "rank_by_OR_flag_rate (app email gate)": rk("or_rate"), "rank_by_OR_flag_count": rk("or_cnt"),
                 "rank_by_max_IF_score": rk("max_if"), "rank_by_max_HDB_risk": rk("max_hdb"),
                 "rank_by_newPC_rule": rk("newpc"), "rank_by_max_z_rule": rk("z"),
                 "selected_by_top5pct_email_gate": bool(top5.get(u, False)) and g.loc[u, "or_cnt"] > 0,
                 "logon_visible": int(r["scenario"]) in (1, 3, 4)})
pd.DataFrame(rows).to_csv(f"{R}/e1_user_level_by_scenario.csv", index=False)
# whole-period user ranking
g = df.groupby("user").agg(rate=("or_flag", "mean"), cnt=("or_flag", "sum"))
allu = [{"user": u, "scenario": int(s), "rank_by_OR_rate_of_4000": int(g["rate"].rank(ascending=False, method="max")[u]),
         "OR_rate_pct": round(100 * g.loc[u, "rate"], 2)} for u, s in zip(ins["user"], ins["scenario"])]
pd.DataFrame(allu).to_csv(f"{R}/e1_user_level_whole_period.csv", index=False)
print(pd.DataFrame(win).to_string()); print(pd.DataFrame(dl).to_string()); print(pd.DataFrame(fl).to_string())
print(pd.DataFrame(rows).T.to_string()); print(pd.DataFrame(allu).to_string())
print("median OR rate all users", round(100 * g["rate"].median(), 2))
