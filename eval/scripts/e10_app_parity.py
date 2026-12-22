"""Feed raw CERT r4.2 events through the app's E10 scorer and compare every feature and score with the evaluation table.
Usage: e10_app_parity.py APP_ROOT RAW_DIR WORK_DIR LAST_DAY (needs the app's scikit-learn 1.3.2 environment)"""
import sys, os, glob, time, subprocess, io
APP, RAW, W, LAST = sys.argv[1:5]; sys.path.insert(0, APP); sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, pandas as pd, pyarrow as pa, pyarrow.csv as pc
from app.services import e10_scorer as E
from e10_lib import ALL
lim = pd.Timestamp(LAST) + pd.Timedelta(days=1); t0 = time.time(); ev = []
for f, act in (("logon", None), ("device", None), ("file", "File Copy"), ("email", "Email Send"), ("http", "WWW Visit")):
    r = pc.open_csv(pa.input_stream(f"{RAW}/{f}.csv.zst", compression="zstd"), read_options=pc.ReadOptions(block_size=1 << 25))
    for b in r:
        d = b.to_pandas(); d["timestamp"] = pd.to_datetime(d.pop("date"), format="%m/%d/%Y %H:%M:%S"); stop = d.timestamp.max() >= lim
        d = d[d.timestamp < lim].rename(columns={"user": "user_id"}); d["activity"] = act or d.activity; ev.append(d.drop(columns=["from", "file_tree"], errors="ignore"))
        if stop: break
ev = pd.concat(ev, ignore_index=True).sort_values("timestamp", kind="stable"); print("events", len(ev), "loaded in", round(time.time() - t0), "s", flush=True)
L = pd.concat([pd.read_csv(x) for x in sorted(glob.glob(f"{RAW}/LDAP/**/*.csv", recursive=True))]).drop_duplicates("user_id"); names = dict(zip(L.user_id, L.employee_name)); roles = dict(zip(L.user_id, L.role))
s = E.E10Scorer(); out = []; t0 = time.time(); cut = np.linspace(0, len(ev), 41).astype(int)  # calls that end in the middle of a day
for a, b in zip(cut[:-1], cut[1:]):
    out.append(s.add_events(ev.iloc[a:b], roles, names)[0])
    if a == cut[20]: import pickle; s = pickle.loads(pickle.dumps(s))  # restart from saved state half way
out.append(s.flush(roles, names)[0]); mine = pd.concat([o for o in out if len(o)], ignore_index=True)
dt = time.time() - t0; print("scored", len(mine), "user-days in", round(dt), "s:", round(dt / len(ev) * 1e6, 1), "us per event", flush=True)
ref = pd.read_parquet(f"{W}/d42.parquet"); ref = ref[ref.day < lim]; a = pd.read_parquet(f"{W}/a42.parquet"); a["day"] = a.window.dt.floor("D")
m = a.groupby(["user", "day"])[["if_r", "v3_r", "e9_unsup"]].max(); ref = ref.drop(columns=["if_r", "v3_r", "e9_unsup"]).join(m, on=["user", "day"]).fillna({"if_r": 0, "v3_r": 0, "e9_unsup": 0})
j = mine.merge(ref, left_on=["user_id", "day"], right_on=["user", "day"], how="outer", suffixes=("", "_ref"), indicator=True); print("user-days in both", (j._merge == "both").sum(), "only app", (j._merge == "left_only").sum(), "only evaluation", (j._merge == "right_only").sum())
j = j[j._merge == "both"]; late = j.history_days >= 60; worst = []
for f in ALL:
    if f in ("prev7_max_unsup", "prev14_high_days"): continue
    x = (j[f].astype(float) - j[f + "_ref"].astype(float)).abs(); worst.append((float((x > 1e-3 * (1 + j[f + "_ref"].abs())).mean()), float(x.max()), f))
worst.sort(reverse=True); print("features compared", len(worst), "| exactly alike (0.1% tolerance):", sum(w[0] == 0 for w in worst)); [print("  differs", f, "share", round(sh, 5), "max", round(mx, 4)) for sh, mx, f in worst if sh > 0]
R = E.get_ranker(); q = j[[f + "_ref" if f not in ("prev7_max_unsup", "prev14_high_days") else f for f in ALL]].copy(); q.columns = ALL
rk = R.rank(q); ln = R.alert_lines["5"]; print("same alert decision at 5/day:", ((rk > ln) == j.anomaly_flag).mean(), "alerts", int(j.anomaly_flag.sum()), "| max rank difference", float(np.abs(rk - j.e10_rank).max()), "| rank within 0.001:", float((np.abs(rk - j.e10_rank) < 1e-3).mean()))
x = pd.read_parquet(f"{W}/e10_app_sample.parquet"); print("exported trees vs scikit-learn: max difference", float(np.abs(R.raw(x[ALL].values) - x.expected).max()), "| fused rank", float(np.abs(R.rank(x) - x.final).max()))
y = j.y_any.values; f = j.anomaly_flag.values; print("malicious days in this period", int(y.sum()), "flagged", int(f[y].sum()))
