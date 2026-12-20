"""E8: more real insiders. Rebuild the logon-window features for a CERT release from its raw
logon.csv, retrain the paper's V6 recipe (HDBSCAN per shift x role group + global Isolation Forest)
and the V3 recipe from scratch, add the simple rules, and score everything against the official
CERT answers for that release.

Usage: e8_more_insiders.py RELEASE DATA_DIR ANSWERS_DIR V4_PIPELINE OUT_DIR
  RELEASE      4.2, 5.2 or 6.2
  DATA_DIR     folder with logon.csv(.gz) and either LDAP/*.csv or users.csv
  ANSWERS_DIR  the extracted answers/ folder (insiders.csv and per-insider event files)
  V4_PIPELINE  path to the project's notebooks/v4_pipeline.py (V3 recipe, read only)
  OUT_DIR      results folder

Labels (all from the answers file):
  y_win_logon  user-hour window that holds a malicious logon/logoff event (as in E1)
  y_win_any    user-hour window that holds any malicious event (logon, device, file, email, http)
               and also exists as a logon window
  y_day        user-day with any malicious event (day score = max window score of that day)
  y_user       the insider (user score = several per-user aggregates, see below)
"""
import sys, os, glob, csv, json, time, importlib.util
import numpy as np, pandas as pd
import hdbscan
from sklearn.preprocessing import RobustScaler
from sklearn.ensemble import IsolationForest
from sklearn.metrics import roc_auc_score, average_precision_score
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from features_v5 import build_features, FEATURES
from common import window_metrics, flag_metrics

REL, DATA, ANS, V4P, OUT = sys.argv[1:6]
os.makedirs(OUT, exist_ok=True)
tag = "r" + REL.replace(".", "")
t0 = time.time()
def log(*a): print(f"[{round(time.time() - t0)}s]", *a, flush=True)

# ---------- windows and raw counts (same aggregation as E2b)
lfs = [DATA + "/logon.csv"] if os.path.exists(DATA + "/logon.csv") else \
      [DATA + "/logon.csv.gz"] if os.path.exists(DATA + "/logon.csv.gz") else sorted(glob.glob(DATA + "/logon_part*.csv.gz"))
lg = pd.concat([pd.read_csv(f, usecols=["date", "user", "pc", "activity"]) for f in lfs], ignore_index=True)
lg["ts"] = pd.to_datetime(lg["date"], format="%m/%d/%Y %H:%M:%S")
lg["window"] = lg["ts"].dt.floor("h")
lg["on"] = (lg["activity"] == "Logon").astype(int); lg["off"] = 1 - lg["on"]
df = lg.groupby(["user", "window"]).agg(logon_count=("on", "sum"), logoff_count=("off", "sum"),
                                         unique_pcs=("pc", "nunique")).reset_index()
df["hour"] = df["window"].dt.hour
log(tag, "logon events", len(lg), "windows", len(df), "users", df.user.nunique())

# ---------- new PC / someone else's PC (as prep_newpc.py)
on = lg[lg["activity"] == "Logon"].sort_values("ts").copy()
on["first_pc_use"] = ~on.duplicated(["user", "pc"])
on["new_pc"] = on["first_pc_use"] & (on["ts"] > on.groupby("user")["ts"].transform("min") + pd.Timedelta(days=30))
owner = on.groupby(["pc", "user"]).size().reset_index(name="n").sort_values("n").drop_duplicates("pc", keep="last")
on = on.merge(owner[["pc", "user"]].rename(columns={"user": "owner"}), on="pc", how="left")
on["others_pc"] = on["owner"] != on["user"]
npc = on.groupby(["user", "window"]).agg(new_pc_logons=("new_pc", "sum"), others_pc_logons=("others_pc", "sum")).reset_index()
df = df.merge(npc, on=["user", "window"], how="left").fillna({"new_pc_logons": 0, "others_pc_logons": 0})
del on, npc

# ---------- role groups (V5 notebook mapping)
RG = {"softwareengineer": "software_engineering", "softwaredeveloper": "software_engineering", "webdeveloper": "software_engineering",
      "softwarequalityengineer": "software_engineering", "testengineer": "software_engineering", "computerprogrammer": "software_engineering",
      "computerscientist": "software_engineering", "electricalengineer": "industrial_engineering", "mechanicalengineer": "industrial_engineering",
      "materialsengineer": "industrial_engineering", "industrialengineer": "industrial_engineering", "fieldserviceengineer": "industrial_engineering",
      "systemsengineer": "industrial_engineering", "chiefengineer": "industrial_engineering", "engineer": "industrial_engineering",
      "hardwareengineer": "industrial_engineering", "healthsafetyengineer": "industrial_engineering", "scientist": "scientific_research",
      "physicist": "scientific_research", "statistician": "scientific_research", "mathematician": "scientific_research",
      "economist": "scientific_research", "productionlineworker": "operations", "technician": "operations", "labmanager": "operations",
      "supervisor": "operations", "salesman": "sales", "itadmin": "it_admin", "securityguard": "it_admin", "stockroomclerk": "logistics",
      "purchasingclerk": "logistics", "manager": "management", "projectmanager": "management", "director": "management",
      "vicepresident": "management", "president": "management", "administrativeassistant": "admin_staff",
      "administrativestaff": "admin_staff", "humanresourcespecialist": "admin_staff", "instructionalcoordinator": "admin_staff",
      "technicalwriter": "admin_staff", "accountant": "admin_staff", "financialanalyst": "admin_staff", "attorney": "admin_staff",
      "nurse": "admin_staff", "nursepractitioner": "admin_staff"}
ldap_files = sorted(glob.glob(DATA + "/LDAP/*.csv"))
if ldap_files:
    L = pd.concat([pd.read_csv(f, usecols=["user_id", "role"]) for f in ldap_files]).drop_duplicates("user_id", keep="first")
else:
    L = pd.read_csv(DATA + "/users.csv", usecols=["user_id", "role"])
L["role_group"] = L["role"].astype(str).str.lower().str.replace(r"[^a-z]", "", regex=True).map(RG).fillna("other")
df = df.merge(L[["user_id", "role_group"]].rename(columns={"user_id": "user"}), on="user", how="left").fillna({"role_group": "other"})
log("role groups", df.drop_duplicates("user").role_group.value_counts().to_dict())

# ---------- features (research formulas) and shifts
df = build_features(df)
df["shift"] = np.select([df.hour.between(9, 16), df.hour.between(17, 21)], ["day", "evening"], "night")

# ---------- V6 recipe
df["cluster"] = 0; df["prob"] = 1.0
for (s, r), g in df.groupby(["shift", "role_group"]):
    if len(g) < 60:
        df.loc[g.index, "cluster"] = -1; df.loc[g.index, "prob"] = 0.0; continue
    X = RobustScaler().fit_transform(g[FEATURES].values)
    c = hdbscan.HDBSCAN(min_cluster_size=50, min_samples=10, core_dist_n_jobs=4).fit(X)
    df.loc[g.index, "cluster"] = c.labels_; df.loc[g.index, "prob"] = c.probabilities_
df["s_hdb"] = ((df.cluster == -1) * 0.6 + (1 - df.prob) * 0.4).clip(0, 1)
iso = IsolationForest(n_estimators=200, contamination=0.06, random_state=42, n_jobs=-1).fit(df[FEATURES])
df["s_if"] = -iso.decision_function(df[FEATURES])
df["f_hdb"] = df.cluster == -1
df["f_if"] = iso.predict(df[FEATURES]) == -1
log("V6 done: HDBSCAN noise", round(df.f_hdb.mean() * 100, 2), "% IF", round(df.f_if.mean() * 100, 2), "%")

# ---------- V3 recipe (project's own code, unchanged)
spec = importlib.util.spec_from_file_location("v4p", V4P)
v4p = importlib.util.module_from_spec(spec); spec.loader.exec_module(v4p)
v3 = v4p.run_v3_pipeline(df[["user", "window", "hour", "logon_count", "logoff_count", "unique_pcs", "z_logon", "z_pcs"]])
df = df.merge(v3[["user", "window", "cluster_if_score", "is_anomaly_final"]], on=["user", "window"], how="left")
df["s_v3"] = -df["cluster_if_score"]; df["f_v3"] = df["is_anomaly_final"] == 1
log("V3 done: flag", round(df.f_v3.mean() * 100, 2), "%")

# ---------- simple rules and hybrids
df["s_z"] = df[["z_logon", "z_pcs"]].max(axis=1)
df["s_rank"] = (df.s_hdb.rank(pct=True) + df.s_if.rank(pct=True)) / 2
df["f_or"] = df.f_hdb | df.f_if
df["s_or"] = df.f_or.astype(float) + 1e-6 * df.s_if.rank(pct=True)
df["s_newpc"] = df.new_pc_logons + df.others_pc_logons + 1e-3 * df.night_activity_flag
df["s_night"] = df.night_activity_flag + 1e-3 * df.hour_deviation
df["s_random"] = np.random.default_rng(0).random(len(df))

# ---------- labels from the answers file
ins = pd.read_csv(ANS + "/insiders.csv")
ins = ins[ins["dataset"].astype(str) == REL].copy()
ev = []
for _, r in ins.iterrows():
    hits = glob.glob(f"{ANS}/**/{r['details']}", recursive=True)
    if not hits: log("missing answer file", r["details"]); continue
    for row in csv.reader(open(hits[0], encoding="latin-1")):
        if len(row) < 5: continue
        ev.append({"scenario": int(r["scenario"]), "type": row[0], "ts": pd.to_datetime(row[2], format="%m/%d/%Y %H:%M:%S"),
                   "user": row[3], "pc": row[4]})
ev = pd.DataFrame(ev)
ev.to_csv(f"{OUT}/e8_{tag}_malicious_events.csv", index=False)
ev["window"] = ev["ts"].dt.floor("h"); ev["day"] = ev["ts"].dt.normalize()
wl = ev[ev.type == "logon"].groupby(["user", "window"])["scenario"].first().rename("scn_logon")
wa = ev.groupby(["user", "window"])["scenario"].first().rename("scn_any")
dd = ev.groupby(["user", "day"])["scenario"].first().rename("scn_day")
df = df.merge(wl, on=["user", "window"], how="left").merge(wa, on=["user", "window"], how="left")
df["day"] = df["window"].dt.normalize()
df = df.merge(dd, on=["user", "day"], how="left")
imap = dict(zip(ins["user"], ins["scenario"]))
df["scn_user"] = df["user"].map(imap)
df["y_win_logon"] = df.scn_logon.notna(); df["y_win_any"] = df.scn_any.notna()
df["y_day"] = df.scn_day.notna(); df["y_user"] = df.scn_user.notna()

S = {"Random": "s_random", "HDBSCAN risk (paper)": "s_hdb", "Isolation Forest (paper)": "s_if",
     "Hybrid rank-average": "s_rank", "Hybrid OR flag (paper Table 1)": "s_or", "V3 KMeans + per-cluster IF": "s_v3",
     "Rule: max(z_logon, z_pcs)": "s_z", "Rule: night activity": "s_night", "Rule: logon to new or someone else's PC": "s_newpc"}
F = {"HDBSCAN flag": "f_hdb", "IF flag": "f_if", "OR flag (paper)": "f_or", "V3 calibrated flag": "f_v3"}

# label coverage: how many malicious events / days fall where the logon features can see them
cov = []
for (scn, typ), g in ev.groupby(["scenario", "type"]):
    k = g.merge(df[["user", "window"]], on=["user", "window"], how="inner")
    cov.append({"scenario": scn, "event_type": typ, "events": len(g), "insiders": g.user.nunique(),
                "events_inside_a_logon_window": len(k), "user_days": g[["user", "day"]].drop_duplicates().shape[0]})
pd.DataFrame(cov).to_csv(f"{OUT}/e8_{tag}_label_coverage.csv", index=False)

rows = []
for lab in ["y_win_logon", "y_win_any"]:
    for scn in [None] + sorted(ins.scenario.unique().tolist()):
        y = df[lab] if scn is None else (df[lab] & (df[lab.replace("y_win_", "scn_")] == scn))
        sel = y | ~df[lab]
        if y.sum() == 0: continue
        for n, c in S.items():
            r = window_metrics(y[sel], df.loc[sel, c], n); r.update({"label": lab, "scenario": scn or "all"}); rows.append(r)
win = pd.DataFrame(rows); win.to_csv(f"{OUT}/e8_{tag}_window_level.csv", index=False)

fl = []
for lab in ["y_win_logon", "y_win_any"]:
    for n, c in F.items():
        r = flag_metrics(df[lab], df[c], n); r["label"] = lab; fl.append(r)
pd.DataFrame(fl).to_csv(f"{OUT}/e8_{tag}_flag_level.csv", index=False)

day = df.groupby(["user", "day"]).agg(**{c: (c, "max") for c in S.values()}, y=("y_day", "max"), scn=("scn_day", "first")).reset_index()
dl = []
for scn in [None] + sorted(ins.scenario.unique().tolist()):
    y = day.y if scn is None else (day.y & (day.scn == scn)); sel = y | ~day.y
    if y.sum() == 0: continue
    for n, c in S.items():
        r = window_metrics(y[sel], day.loc[sel, c], n); r.update({"scenario": scn or "all"}); dl.append(r)
pd.DataFrame(dl).to_csv(f"{OUT}/e8_{tag}_day_level.csv", index=False)

# user level: whole data period, every user ranked; several per-user aggregates
U = df.groupby("user").agg(y=("y_user", "max"), scn=("scn_user", "first"), n=("f_or", "size"),
                           or_rate=("f_or", "mean"), or_cnt=("f_or", "sum"), if_rate=("f_if", "mean"),
                           hdb_rate=("f_hdb", "mean"), v3_cnt=("f_v3", "sum"), max_if=("s_if", "max"),
                           max_hdb=("s_hdb", "max"), newpc=("s_newpc", "sum"), max_z=("s_z", "max"))
U["max_if_top5_mean"] = df.groupby("user")["s_if"].apply(lambda s: s.nlargest(5).mean())
U["random"] = np.random.default_rng(1).random(len(U))
US = {"Random": "random", "OR flag rate (app email gate)": "or_rate", "OR flag count": "or_cnt", "IF flag rate": "if_rate",
      "HDBSCAN flag rate": "hdb_rate", "V3 flag count": "v3_cnt", "Max IF score": "max_if", "Mean of top-5 IF scores": "max_if_top5_mean",
      "Max HDBSCAN risk": "max_hdb", "New / others' PC logons": "newpc", "Max z rule": "max_z"}
ul = []
nu = len(U); k5 = int(np.ceil(0.05 * nu))
for scn in [None] + sorted(ins.scenario.unique().tolist()):
    y = U.y.astype(bool) if scn is None else (U.y.astype(bool) & (U.scn == scn)); sel = y | ~U.y.astype(bool)
    for n, c in US.items():
        s = U.loc[sel, c]; yy = y[sel]
        rk = s.rank(ascending=False, method="max")
        ul.append({"detector": n, "scenario": scn or "all", "insiders": int(yy.sum()), "users": int(sel.sum()),
                   "roc_auc": round(roc_auc_score(yy, s), 4), "pr_auc": round(average_precision_score(yy, s), 4),
                   "insiders_in_top5pct": int((rk[yy] <= k5).sum()), "median_insider_rank": float(rk[yy].median())})
pd.DataFrame(ul).to_csv(f"{OUT}/e8_{tag}_user_level.csv", index=False)

summ = {"release": REL, "logon_events": int(len(lg)), "windows": int(len(df)), "users": int(df.user.nunique()),
        "insiders": int(len(ins)), "insiders_by_scenario": {int(k): int(v) for k, v in ins.scenario.value_counts().sort_index().items()},
        "malicious_events": int(len(ev)), "malicious_events_by_type": ev.type.value_counts().to_dict(),
        "pos_windows_logon": int(df.y_win_logon.sum()), "pos_windows_any": int(df.y_win_any.sum()),
        "pos_user_days": int(day.y.sum()), "pos_user_days_total_in_answers": int(ev[["user", "day"]].drop_duplicates().shape[0]),
        "hdbscan_noise_pct": round(100 * df.f_hdb.mean(), 3), "if_flag_pct": round(100 * df.f_if.mean(), 3),
        "or_flag_pct": round(100 * df.f_or.mean(), 3), "v3_flag_pct": round(100 * df.f_v3.mean(), 3),
        "runtime_s": round(time.time() - t0)}
json.dump(summ, open(f"{OUT}/e8_{tag}_summary.json", "w"), indent=1)
keep = ["user", "window", "role_group", "shift", "logon_count", "logoff_count", "unique_pcs"] + list(S.values()) + list(F.values()) + \
       ["y_win_logon", "y_win_any", "y_day", "y_user", "scn_user"]
df[keep].to_parquet(f"{OUT}/../work_e8_{tag}.parquet")
log(json.dumps(summ))
pd.set_option("display.width", 250)
print(win[win.scenario == "all"][["label", "detector", "positives", "roc_auc", "pr_auc", "recall@2%", "recall@6.35%", "median_rank_pct_of_positives"]].to_string())
print(pd.DataFrame(fl).to_string())
print(pd.DataFrame(dl).query("scenario=='all'")[["detector", "positives", "roc_auc", "recall@2%", "recall@6.35%"]].to_string())
print(pd.DataFrame(ul).query("scenario=='all'").to_string())
