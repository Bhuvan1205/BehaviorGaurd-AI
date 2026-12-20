"""E9 step 1: build user-hour windows with the app's 10 causal features plus new causal features.

Usage: e9_prep.py RELEASE DATA_DIR LDAP_DIR ANSWERS_DIR OUT_PARQUET

Windows are user-hours with any logon, logoff or USB (device) event. Every feature uses only
events at or before the window, and per-user baselines use only earlier windows (no look-ahead).

Kept from the app (feature_engine.py / tools/train_causal_iforest.py, previous 20 windows):
  z_logon, z_pcs, logon_deviation, device_deviation, device_ratio, burst_score,
  hour_deviation, session_gap, logon_logoff_ratio, night_activity_flag
New:
  new_pc_logons     logons to a PC this user never used before (after a 14-day warm-up)
  foreign_pc        max over the window's logon/USB events of 1 - (user's share of that PC's earlier logons),
                    for PCs with at least 5 earlier logons (high = someone else's machine)
  hour_rarity       -log P(this hour) in the user's own earlier windows (Laplace smoothed)
  weekend_rarity    weekend window x -log P(weekend) in the user's own earlier windows
  usb_connects      USB connects in the window
  usb_rarity        USB used in window x -log P(USB window) for this user so far
  usb_day_burst     USB connects so far today / (user's mean daily connects on earlier active days + 1)
  usb_offhours      usb present x hour_rarity
"""
import sys, glob, csv, math
import numpy as np, pandas as pd

REL, DATA, LDAP, ANS, OUTP = sys.argv[1:6]
HISTORY_WINDOW = 20
APP_FEATURES = ["z_logon", "z_pcs", "logon_deviation", "device_deviation", "device_ratio", "burst_score",
                "hour_deviation", "session_gap", "logon_logoff_ratio", "night_activity_flag"]

def ts(s): return pd.to_datetime(s, format="%m/%d/%Y %H:%M:%S")

lfs = sorted(glob.glob(DATA + "/logon*.csv.gz"))
lg = pd.concat([pd.read_csv(f, usecols=["date", "user", "pc", "activity"]) for f in lfs], ignore_index=True)
dv = pd.read_csv(DATA + "/device.csv.gz", usecols=["date", "user", "pc", "activity"])
lg["ts"] = ts(lg.date); dv["ts"] = ts(dv.date)
lg["kind"] = np.where(lg.activity.eq("Logon"), "on", "off"); dv["kind"] = np.where(dv.activity.eq("Connect"), "usb", "usboff")
ev = pd.concat([lg[["ts", "user", "pc", "kind"]], dv[["ts", "user", "pc", "kind"]]], ignore_index=True)
del lg, dv
ev = ev.sort_values("ts", kind="stable").reset_index(drop=True)
ev["window"] = ev.ts.dt.floor("h")
print(REL, "events", len(ev), ev.kind.value_counts().to_dict(), flush=True)

# ---- causal PC ownership / new PC, one pass in time order
pc_user, pc_tot, user_pcs, user_first = {}, {}, {}, {}
warm = pd.Timedelta(days=14).value
newpc = np.zeros(len(ev), np.int8); foreign = np.zeros(len(ev), np.float32)
tsv = ev.ts.values.astype("datetime64[ns]").astype("int64"); us = ev.user.values; pcs = ev.pc.values; kd = ev.kind.values
for i in range(len(ev)):
    k = kd[i]
    if k == "off" or k == "usboff": continue
    u, p, t = us[i], pcs[i], tsv[i]
    tot = pc_tot.get(p, 0)
    if tot >= 5:
        foreign[i] = 1.0 - pc_user[p].get(u, 0) / tot
    if k == "on":
        f0 = user_first.setdefault(u, t)
        s = user_pcs.setdefault(u, set())
        if p not in s:
            if t - f0 > warm: newpc[i] = 1
            s.add(p)
        d = pc_user.setdefault(p, {}); d[u] = d.get(u, 0) + 1; pc_tot[p] = tot + 1
ev["new_pc"] = newpc; ev["foreign"] = foreign
ev["on"] = (ev.kind == "on").astype(np.int16); ev["off"] = (ev.kind == "off").astype(np.int16)
ev["usb"] = (ev.kind == "usb").astype(np.int16)
ev["lpc"] = ev.pc.where(ev.kind.isin(["on", "off"]))
w = ev.groupby(["user", "window"], sort=True).agg(logon_count=("on", "sum"), logoff_count=("off", "sum"),
        unique_pcs=("lpc", "nunique"), usb_connects=("usb", "sum"), new_pc_logons=("new_pc", "sum"),
        foreign_pc=("foreign", "max")).reset_index()
del ev
w["hour"] = w.window.dt.hour
print("windows", len(w), "users", w.user.nunique(), flush=True)

# ---- app causal features (same maths as tools/train_causal_iforest.build_causal_features)
def prior_stats(values, window):
    values = values.astype(np.float64); n = len(values)
    starts = np.maximum(0, np.arange(n) - window); ends = np.arange(n); counts = (ends - starts).astype(np.float64)
    sums = np.concatenate(([0.0], np.cumsum(values))); sq = np.concatenate(([0.0], np.cumsum(values * values)))
    total = sums[ends] - sums[starts]; total_sq = sq[ends] - sq[starts]
    mean = np.divide(total, counts, out=values.copy(), where=counts > 0)
    num = total_sq - np.divide(total * total, counts, out=np.zeros(n), where=counts > 0)
    var = np.divide(num, counts - 1, out=np.zeros(n), where=counts > 1)
    return mean, np.sqrt(np.maximum(var, 0.0))

NEW = ["hour_rarity", "weekend_rarity", "usb_rarity", "usb_day_burst", "usb_offhours"]
out = {k: np.zeros(len(w)) for k in APP_FEATURES + NEW}
day = w.window.dt.normalize().values
wkd = (w.window.dt.dayofweek >= 5).values
for pos in w.groupby("user", sort=False).indices.values():
    g = w.iloc[pos]
    lo = g.logon_count.to_numpy(float); pc = g.unique_pcs.to_numpy(float); hr = g.hour.to_numpy()
    lm, ls = prior_stats(lo, HISTORY_WINDOW); pm, ps = prior_stats(pc, HISTORY_WINDOW); hm, _ = prior_stats(hr.astype(float), HISTORY_WINDOW)
    out["z_logon"][pos] = np.divide(lo - lm, ls, out=np.zeros(len(pos)), where=ls > 0)
    out["z_pcs"][pos] = np.divide(pc - pm, ps, out=np.zeros(len(pos)), where=ps > 0)
    out["logon_deviation"][pos] = lo - lm; out["device_deviation"][pos] = pc - pm
    out["device_ratio"][pos] = pc / (pm + 1); out["burst_score"][pos] = lo / (lm + 1)
    out["hour_deviation"][pos] = np.abs(hr - hm)
    t = g.window.to_numpy("datetime64[ns]"); gap = np.zeros(len(pos))
    if len(pos) > 1: gap[1:] = np.diff(t).astype("timedelta64[s]").astype(float) / 3600
    out["session_gap"][pos] = gap
    out["logon_logoff_ratio"][pos] = lo / (g.logoff_count.to_numpy(float) + 1)
    out["night_activity_flag"][pos] = ((hr >= 22) | (hr <= 6)).astype(float)
    # new: personal hour / weekend / USB rarity from all earlier windows
    n_prior = np.arange(len(pos), dtype=float)
    oh = np.zeros((len(pos), 24)); oh[np.arange(len(pos)), hr] = 1
    prior_h = (np.cumsum(oh, 0) - oh)[np.arange(len(pos)), hr]
    out["hour_rarity"][pos] = -np.log((prior_h + 1) / (n_prior + 24))
    wk = wkd[pos].astype(float); prior_wk = np.cumsum(wk) - wk
    out["weekend_rarity"][pos] = wk * -np.log((prior_wk + 1) / (n_prior + 2))
    ub = (g.usb_connects.to_numpy() > 0).astype(float); prior_ub = np.cumsum(ub) - ub
    out["usb_rarity"][pos] = ub * -np.log((prior_ub + 1) / (n_prior + 2))
    out["usb_offhours"][pos] = ub * out["hour_rarity"][pos]
    # USB connects so far today vs mean daily connects on earlier active days
    dd = pd.DataFrame({"d": day[pos], "c": g.usb_connects.to_numpy(float)})
    today = dd.groupby("d").c.cumsum().to_numpy()
    daily = dd.groupby("d").c.sum(); prior_sum = daily.cumsum() - daily; prior_days = np.arange(len(daily))
    mean_prior = (prior_sum / np.maximum(prior_days, 1)).reindex(dd.d).to_numpy()
    out["usb_day_burst"][pos] = today / (mean_prior + 1)
for k, v in out.items(): w[k] = v

# ---- role groups (V5 mapping, as in E8)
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
L = pd.concat([pd.read_csv(f, usecols=["user_id", "role"]) for f in sorted(glob.glob(LDAP + "/**/*.csv", recursive=True))]).drop_duplicates("user_id")
L["role_group"] = L.role.astype(str).str.lower().str.replace(r"[^a-z]", "", regex=True).map(RG).fillna("other")
w = w.merge(L[["user_id", "role_group"]].rename(columns={"user_id": "user"}), on="user", how="left").fillna({"role_group": "other"})

# ---- labels from the official answers
ins = pd.read_csv(ANS + "/insiders.csv"); ins = ins[ins.dataset.astype(str) == REL]
rows = []
for r in ins.itertuples():
    for e in csv.reader(open(f"{ANS}/{r.details}" if glob.glob(f"{ANS}/{r.details}") else glob.glob(f"{ANS}/**/{r.details}", recursive=True)[0], encoding="latin-1")):
        if len(e) >= 5: rows.append((int(r.scenario), e[0], e[2], e[3]))
m = pd.DataFrame(rows, columns=["scenario", "type", "date", "user"]); m["window"] = ts(m.date).dt.floor("h")
obs = m[m.type.isin(["logon", "device"])].groupby(["user", "window"]).scenario.first().rename("scn_obs")
anyw = m.groupby(["user", "window"]).scenario.first().rename("scn_any")
m["day"] = m.window.dt.normalize(); dl = m.groupby(["user", "day"]).scenario.first().rename("scn_day")
w = w.merge(obs, on=["user", "window"], how="left").merge(anyw, on=["user", "window"], how="left")
w["day"] = w.window.dt.normalize(); w = w.merge(dl, on=["user", "day"], how="left")
w["scn_user"] = w.user.map(dict(zip(ins.user, ins.scenario)))
w["y_obs"] = w.scn_obs.notna(); w["y_any"] = w.scn_any.notna(); w["y_day"] = w.scn_day.notna()
w["release"] = REL
print("labels: obs windows", int(w.y_obs.sum()), "of", int(m[m.type.isin(["logon", "device"])].groupby(["user", "window"]).ngroups),
      "| any-activity windows present", int(w.y_any.sum()), "| insiders", ins.user.nunique(), flush=True)
w.to_parquet(OUTP, index=False)
