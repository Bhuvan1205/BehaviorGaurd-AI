"""E2b: rebuilt synthetic injection with graded severity, scored with the full V6 recipe,
the V3 recipe and simple rules. Injections go into 2011 windows only, all features are
recomputed afterwards, and each injected row is checked to differ from its original.
Usage: e2b_rebuilt_injection.py SEED"""
import sys, json, time, importlib.util
import numpy as np, pandas as pd
import hdbscan
from sklearn.preprocessing import RobustScaler
from sklearn.ensemble import IsolationForest
sys.path.insert(0, "/tmp/claude-0/eval/scripts")
from features_v5 import build_features, FEATURES
from common import window_metrics
SEED = int(sys.argv[1]); W = "/tmp/claude-0/eval/work"; R = "/tmp/claude-0/eval/results"
rng = np.random.default_rng(SEED); t0 = time.time()
base = pd.read_parquet(f"{W}/base.parquet", columns=["user", "window", "role_group"])
lg = pd.read_csv("/mnt/user-data/uploads/BehaviorGaurd-AI/eval/staging/logon.csv.gz", usecols=["date", "user", "pc", "activity"])
lg["window"] = pd.to_datetime(lg["date"], format="%m/%d/%Y %H:%M:%S").dt.floor("h")
lg["on"] = (lg["activity"] == "Logon").astype(int); lg["off"] = 1 - lg["on"]
raw = lg.groupby(["user", "window"]).agg(logon_count=("on", "sum"), logoff_count=("off", "sum"), unique_pcs=("pc", "nunique")).reset_index()
df = base.merge(raw, on=["user", "window"], how="left")       # clean counts: V4 tampering undone
df["hour"] = df["window"].dt.hour
df["inj_type"] = "normal"; df["severity"] = 0.0
st = df.groupby("user").agg(a=("logon_count", "mean"), s=("logon_count", "std"), ap=("unique_pcs", "mean"),
                            sp=("unique_pcs", "std"), mh=("hour", "mean")).fillna(0)
cand = df.index[(df["window"] >= "2011-01-01")].to_numpy(); rng.shuffle(cand)
pos = 0
def take(n):
    global pos; idx = cand[pos:pos + n]; pos += n; return idx
SEV = [1.5, 2, 3, 5, 8]
orig = df[["logon_count", "logoff_count", "unique_pcs", "hour"]].copy()
for k in SEV:
    i = take(800); u = df.loc[i, "user"]
    df.loc[i, "logon_count"] = np.maximum(df.loc[i, "logon_count"] + 1, np.ceil(st.a[u].values + k * np.maximum(st.s[u].values, 0.5))).astype(int)
    df.loc[i, ["inj_type", "severity"]] = ["login_burst", k]
    i = take(800); u = df.loc[i, "user"]
    df.loc[i, "unique_pcs"] = np.maximum(df.loc[i, "unique_pcs"] + 1, np.ceil(st.ap[u].values + k * np.maximum(st.sp[u].values, 0.3))).astype(int)
    df.loc[i, ["inj_type", "severity"]] = ["device_explosion", k]
    i = take(400); u = df.loc[i, "user"]
    df.loc[i, "logon_count"] = np.maximum(df.loc[i, "logon_count"] + 1, np.ceil(st.a[u].values + k * np.maximum(st.s[u].values, 0.5))).astype(int)
    df.loc[i, "unique_pcs"] = np.maximum(df.loc[i, "unique_pcs"] + 1, np.ceil(st.ap[u].values + k * np.maximum(st.sp[u].values, 0.3))).astype(int)
    df.loc[i, "hour"] = rng.integers(1, 5, len(i)).astype("int32")
    df.loc[i, ["inj_type", "severity"]] = ["combined", k]
# off-hours: a daytime user's window moved to 01:00-04:00
day_users = st.index[(st.mh >= 9) & (st.mh <= 16)]
dus = set(day_users); i = [j for j in take(6000) if df.at[j, "user"] in dus][:2000]
df.loc[i, "hour"] = rng.integers(1, 5, len(i)).astype("int32"); df.loc[i, ["inj_type", "severity"]] = ["off_hours", 1]
# slow drift: 20 consecutive windows of 100 users, logon counts ramp x1 -> x3
drift_users = rng.choice(df.loc[df.window >= "2011-01-01", "user"].unique(), 100, replace=False)
for u in drift_users:
    w = df.index[(df.user == u) & (df.window >= "2011-01-01") & (df.inj_type == "normal")][:20]
    f = np.linspace(1, 3, len(w))
    df.loc[w, "logon_count"] = np.ceil(np.maximum(df.loc[w, "logon_count"], 1) * f).astype(int)
    df.loc[w, ["inj_type", "severity"]] = ["slow_drift", 1]
# multi-day after-hours: 5 new 02:00 windows on consecutive days for 100 daytime users
new = []
for u in rng.choice(day_users, 100, replace=False):
    d0 = pd.Timestamp("2011-02-01") + pd.Timedelta(days=int(rng.integers(0, 90)))
    rg = df.loc[df.user == u, "role_group"].iloc[0]
    for dd in range(5):
        new.append({"user": u, "window": d0 + pd.Timedelta(days=dd, hours=2), "role_group": rg, "logon_count": 1,
                    "logoff_count": 1, "unique_pcs": 1, "hour": 2, "inj_type": "after_hours_multiday", "severity": 1})
new = pd.DataFrame(new)
new = new.merge(df[["user", "window"]], on=["user", "window"], how="left", indicator=True)
new = new[new["_merge"] == "left_only"].drop(columns="_merge")
df = pd.concat([df, new], ignore_index=True)
df["window"] = df["window"].dt.floor("h") + pd.to_timedelta(df["hour"] - df["window"].dt.hour, unit="h") * 0  # window kept; hour may be moved like V4
inj = df["inj_type"] != "normal"
chk = df.loc[inj & df.index.isin(orig.index), ["logon_count", "logoff_count", "unique_pcs", "hour"]]
changed = (chk.values != orig.loc[chk.index].values).any(axis=1)
unchanged = chk.index[~changed]
df.loc[unchanged, ["inj_type", "severity"]] = ["normal", 0.0]   # e.g. first drift window (x1) or a moved hour equal to the old one
print("injected rows left unchanged and relabelled normal:", len(unchanged), flush=True)
inj = df["inj_type"] != "normal"
df = build_features(df)
df["shift"] = np.select([df.hour.between(9, 16), df.hour.between(17, 21)], ["day", "evening"], "night")
print("injected", inj.sum(), "of", len(df), round(time.time() - t0), flush=True)
# ---- V6 recipe
df["cluster"] = 0; df["prob"] = 1.0
for (s, r), g in df.groupby(["shift", "role_group"]):
    X = RobustScaler().fit_transform(g[FEATURES].values)
    c = hdbscan.HDBSCAN(min_cluster_size=50, min_samples=10, core_dist_n_jobs=4).fit(X)
    df.loc[g.index, "cluster"] = c.labels_; df.loc[g.index, "prob"] = c.probabilities_
df["s_hdb"] = ((df.cluster == -1) * 0.6 + (1 - df.prob) * 0.4).clip(0, 1)
iso = IsolationForest(n_estimators=200, contamination=0.06, random_state=42, n_jobs=-1).fit(df[FEATURES])
df["s_if"] = -iso.decision_function(df[FEATURES])
df["f_hdb"] = df.cluster == -1; df["f_if"] = df.s_if > -iso.offset_ * 0 + np.quantile(df.s_if, 0.94)
print("v6 done", round(time.time() - t0), flush=True)
# ---- V3 recipe (from notebooks/v4_pipeline.py, run_v3_pipeline)
spec = importlib.util.spec_from_file_location("v4p", "/mnt/user-data/uploads/BehaviorGaurd-AI/notebooks/v4_pipeline.py")
v4p = importlib.util.module_from_spec(spec); spec.loader.exec_module(v4p)
v3 = v4p.run_v3_pipeline(df[["user", "window", "hour", "logon_count", "logoff_count", "unique_pcs", "z_logon", "z_pcs"]])
df = df.merge(v3[["user", "window", "cluster_if_score", "is_anomaly_final"]], on=["user", "window"], how="left")
df["s_v3"] = -df["cluster_if_score"]; df["f_v3"] = df["is_anomaly_final"] == 1
df["s_z"] = df[["z_logon", "z_pcs"]].max(axis=1)
df["s_rank"] = (df.s_hdb.rank(pct=True) + df.s_if.rank(pct=True)) / 2
df["f_or"] = df.f_hdb | df.f_if
print("v3 done", round(time.time() - t0), flush=True)
keep = ["user", "window", "hour", "shift", "role_group", "inj_type", "severity", "logon_count", "logoff_count", "unique_pcs"] + FEATURES + \
       ["cluster", "prob", "s_hdb", "s_if", "s_v3", "s_z", "s_rank", "f_hdb", "f_if", "f_or", "f_v3"]
df[keep].to_parquet(f"{W}/e2b_seed{SEED}.parquet")
y = df.inj_type != "normal"
S = {"HDBSCAN risk (V6)": "s_hdb", "Isolation Forest (V6)": "s_if", "Hybrid rank-average": "s_rank",
     "V3 KMeans + per-cluster IF": "s_v3", "Rule: max(z_logon, z_pcs)": "s_z"}
rows = []
for t in ["ALL", "login_burst", "device_explosion", "combined", "off_hours", "slow_drift", "after_hours_multiday"]:
    for sev in ([None] + (SEV if t in ("login_burst", "device_explosion", "combined") else [])):
        m = (df.inj_type != "normal") if t == "ALL" else (df.inj_type == t)
        if sev is not None: m &= df.severity == sev
        sel = m | ~y
        for n, c in S.items():
            r = window_metrics(m[sel], df.loc[sel, c], n); r.update({"type": t, "severity": sev if sev else "all"}); rows.append(r)
        for n, f in {"HDBSCAN flag": "f_hdb", "IF flag": "f_if", "OR flag (paper)": "f_or", "V3 calibrated flag": "f_v3"}.items():
            rows.append({"detector": n, "type": t, "severity": sev if sev else "all", "positives": int(m.sum()),
                         "flag_recall": round(df.loc[m, f].mean(), 4), "flag_fpr": round(df.loc[~y, f].mean(), 4)})
out = pd.DataFrame(rows); out.to_csv(f"{R}/e2b_seed{SEED}_metrics.csv", index=False)
print(out[out.severity.astype(str) == "all"].to_string())
