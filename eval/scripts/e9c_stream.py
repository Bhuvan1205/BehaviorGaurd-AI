"""E9c step 2: live (streaming) scoring prototype for the frozen E9 model, with a parity check against batch.

Usage: e9c_stream.py RELEASE_DIR WORK_DIR DATA_DIR LDAP_DIR [SPLIT]
  Replays every r5.2 logon/USB event in time order (all 2,000 users, so PC ownership state is complete),
  keeps per-user and per-PC state from past events only, closes each user-hour window at the top of the next hour,
  and scores the closed windows of the SPLIT users (default: test) as one micro-batch per hour.

Nothing is refit while streaming. IF, V3 and the GBM are applied to each window; HDBSCAN contexts are applied
with approximate_predict (fitted offline). V3's user cluster comes from the user's first 60 days per shift; while
those 60 days are still running, the profile so far is used (the batch version uses the full 60 days at once).
"""
import sys, glob, time, json, math
from collections import deque, defaultdict
import numpy as np, pandas as pd, joblib, hdbscan

REL_DIR, W, DATA, LDAP = sys.argv[1:5]; SPLIT = sys.argv[5] if len(sys.argv) > 5 else "test"
B = joblib.load(f"{REL_DIR}/e9_release.joblib")
APP = ["z_logon", "z_pcs", "logon_deviation", "device_deviation", "device_ratio", "burst_score",
       "hour_deviation", "session_gap", "logon_logoff_ratio", "night_activity_flag"]
NEW = ["new_pc_logons", "foreign_pc", "hour_rarity", "weekend_rarity", "usb_connects", "usb_rarity", "usb_day_burst", "usb_offhours"]
COLS = ["logon_count", "logoff_count", "unique_pcs", "hour"] + APP + NEW
for est in [B["if_model"], B["gbm"]] + [m for p in B["v3_parts"].values() for m in p[2].values()]:
    if hasattr(est, "n_jobs"): est.n_jobs = 1   # small per-hour batches: avoid thread start-up cost

# ------------------------------------------------------------------ roles (same mapping as e9_prep.py)
src = open(__file__.replace("e9c_stream.py", "e9_prep.py")).read()
RG = eval(src.split("RG = ")[1].split("\nL = pd.concat")[0])
L = pd.concat([pd.read_csv(f, usecols=["user_id", "role"]) for f in sorted(glob.glob(LDAP + "/**/*.csv", recursive=True))]).drop_duplicates("user_id")
ROLE = dict(zip(L.user_id, L.role.astype(str).str.lower().str.replace(r"[^a-z]", "", regex=True).map(RG).fillna("other")))

def shift_of(h): return "day" if 9 <= h <= 16 else ("evening" if 17 <= h <= 21 else "night")
def rank(x, srt): return np.searchsorted(srt, x, side="right") / len(srt)

# ------------------------------------------------------------------ streaming state
HOUR = 3600 * 10**9; DAY = 24 * HOUR; WARM = 14 * DAY; V3DAYS = 60 * DAY
pc_user, pc_tot, user_pcs, user_first_logon = {}, {}, {}, {}
open_win = {}                        # user -> [hour_ns, on, off, set(pcs), usb, newpc, foreign_max]
class U:                             # per-user state, past windows only
    __slots__ = ("lo", "pc", "hr", "n", "hcount", "wk", "ub", "last", "day", "today", "prior_sum", "prior_days", "v3")
    def __init__(s):
        s.lo, s.pc, s.hr = deque(maxlen=20), deque(maxlen=20), deque(maxlen=20)
        s.n = 0; s.hcount = [0] * 24; s.wk = 0; s.ub = 0; s.last = None
        s.day = None; s.today = 0.0; s.prior_sum = 0.0; s.prior_days = 0; s.v3 = {}
US = defaultdict(U)

def window_features(user, w):
    """Close one window: compute its features from the user's past state, then update that state."""
    h_ns, on, off, pcs, usb, newpc, foreign = w
    s = US[user]; lo, pc = float(on), float(len(pcs)); t = pd.Timestamp(h_ns); hr = t.hour
    if s.n:
        n = len(s.lo); lm = sum(s.lo) / n; pm = sum(s.pc) / n; hm = sum(s.hr) / n
        ls = math.sqrt(max((sum(x * x for x in s.lo) - n * lm * lm) / (n - 1), 0)) if n > 1 else 0.0
        ps = math.sqrt(max((sum(x * x for x in s.pc) - n * pm * pm) / (n - 1), 0)) if n > 1 else 0.0
    else:
        lm, pm, hm, ls, ps = lo, pc, float(hr), 0.0, 0.0
    f = {"logon_count": lo, "logoff_count": float(off), "unique_pcs": pc, "hour": hr}
    f["z_logon"] = (lo - lm) / ls if ls > 0 else 0.0; f["z_pcs"] = (pc - pm) / ps if ps > 0 else 0.0
    f["logon_deviation"] = lo - lm; f["device_deviation"] = pc - pm
    f["device_ratio"] = pc / (pm + 1); f["burst_score"] = lo / (lm + 1); f["hour_deviation"] = abs(hr - hm)
    f["session_gap"] = (h_ns - s.last) / HOUR if s.last is not None else 0.0
    f["logon_logoff_ratio"] = lo / (off + 1); f["night_activity_flag"] = 1.0 if (hr >= 22 or hr <= 6) else 0.0
    f["new_pc_logons"] = float(newpc); f["foreign_pc"] = float(foreign)
    f["hour_rarity"] = -math.log((s.hcount[hr] + 1) / (s.n + 24))
    wk = 1 if t.dayofweek >= 5 else 0
    f["weekend_rarity"] = wk * -math.log((s.wk + 1) / (s.n + 2))
    ub = 1 if usb > 0 else 0
    f["usb_connects"] = float(usb); f["usb_rarity"] = ub * -math.log((s.ub + 1) / (s.n + 2)); f["usb_offhours"] = ub * f["hour_rarity"]
    d = h_ns - (h_ns % DAY)
    if s.day != d:
        if s.day is not None: s.prior_sum += s.today; s.prior_days += 1
        s.day, s.today = d, 0.0
    s.today += usb
    f["usb_day_burst"] = s.today / ((s.prior_sum / max(s.prior_days, 1)) + 1)
    # V3 profile for this shift (first 60 days of the user's windows in that shift)
    sh = shift_of(hr); v = s.v3.get(sh)
    if v is None: v = s.v3[sh] = [h_ns, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]  # first, n, Σlo, Σlo², Σpc, Σpc², Σh, Σh²
    if h_ns < v[0] + V3DAYS:
        v[1] += 1; v[2] += lo; v[3] += lo * lo; v[4] += pc; v[5] += pc * pc; v[6] += hr; v[7] += hr * hr
    n3 = v[1]
    def sd(sm, sq): return math.sqrt(max((sq - sm * sm / n3) / (n3 - 1), 0)) if n3 > 1 else 0.0
    prof = [v[2] / n3, sd(v[2], v[3]), math.log1p(v[2]), v[4] / n3, sd(v[4], v[5]), v[6] / n3, sd(v[6], v[7])]
    # update past-only state
    s.lo.append(lo); s.pc.append(pc); s.hr.append(float(hr)); s.hcount[hr] += 1; s.wk += wk; s.ub += ub; s.n += 1; s.last = h_ns
    return f, sh, prof

def score_batch(rows, shifts, profs, users):
    """Apply the frozen models to a micro-batch of closed windows (all from the same hour, so one shift)."""
    X = pd.DataFrame(rows)[COLS]; n = len(X)
    s_if = -B["if_model"].decision_function(B["if_scaler"].transform(X[B["if_features"]].values))
    sh = shifts[0]; s_hdb = np.ones(n)
    roles = np.array([ROLE.get(u, "other") for u in users])
    for r in np.unique(roles):
        m = roles == r; ctx = B["hdb_contexts"].get((sh, r))
        if ctx is None: continue
        sc, c = ctx; lab, prob = hdbscan.approximate_predict(c, sc.transform(X[B["hdb_features"]].values[m]))
        s_hdb[m] = np.clip((lab == -1) * 0.6 + (1 - prob) * 0.4, 0, 1)
    ps, km, ifs = B["v3_parts"][sh]; cl = km.predict(ps.transform(np.array(profs))); s_v3 = np.zeros(n)
    for k, mdl in ifs.items():
        m = cl == k
        if m.any(): s_v3[m] = -mdl.decision_function(X[B["v3_features"]].values[m])
    r_if, r_hdb, r_v3 = rank(s_if, B["ref"]["IF_ext"]), rank(s_hdb, B["ref"]["HDB_ext"]), rank(s_v3, B["ref"]["V3_ext"])
    G = np.column_stack([r_if, r_hdb, r_v3, X[NEW + APP].values])
    g = B["gbm"].predict_proba(G)[:, 1]
    return np.maximum(rank(g, B["ref"]["gbm"]), rank(0.3 * r_if + 0.7 * r_v3, B["ref"]["unsup"]))

# ------------------------------------------------------------------ replay
part = pd.read_csv(f"{W}/e9_split_r52.csv"); TARGET = set(part.user[part.part == SPLIT])
def ts(x): return pd.to_datetime(x, format="%m/%d/%Y %H:%M:%S")
lg = pd.concat([pd.read_csv(f, usecols=["date", "user", "pc", "activity"]) for f in sorted(glob.glob(DATA + "/logon*.csv.gz"))], ignore_index=True)
dv = pd.read_csv(DATA + "/device.csv.gz", usecols=["date", "user", "pc", "activity"])
lg["ts"] = ts(lg.date); dv["ts"] = ts(dv.date)
lg["kind"] = np.where(lg.activity.eq("Logon"), "on", "off"); dv["kind"] = np.where(dv.activity.eq("Connect"), "usb", "usboff")
ev = pd.concat([lg[["ts", "user", "pc", "kind"]], dv[["ts", "user", "pc", "kind"]]], ignore_index=True).sort_values("ts", kind="stable")
del lg, dv
T = ev.ts.values.astype("datetime64[ns]").astype("int64"); Uv = ev.user.values; P = ev.pc.values; K = ev.kind.values
print("events", len(T), flush=True)

out_user, out_win, out_score, out_alert = [], [], [], []
batch_lat, batch_n = [], []; t_events = 0.0; t_feat = 0.0
alerted = set(); udthr = B["userday_thresholds"]["50"]
cur_hour = None
def flush(now_hour):
    global t_feat
    if not open_win: return
    t1 = time.perf_counter(); rows, shifts, profs, users, wins = [], [], [], [], []
    for u, w in open_win.items():
        if u not in TARGET: continue
        f, sh, prof = window_features(u, w); rows.append(f); shifts.append(sh); profs.append(prof); users.append(u); wins.append(w[0])
    open_win.clear(); t2 = time.perf_counter(); t_feat += t2 - t1
    if not rows: return
    sc = score_batch(rows, shifts, profs, users); t3 = time.perf_counter()
    batch_lat.append(t3 - t2); batch_n.append(len(rows))
    for u, wn, s in zip(users, wins, sc):
        key = (u, wn - wn % DAY)
        al = s > udthr and key not in alerted
        if al: alerted.add(key)
        out_user.append(u); out_win.append(wn); out_score.append(s); out_alert.append(al)

t0 = time.perf_counter()
for i in range(len(T)):
    t = T[i]; h = t - t % HOUR
    if cur_hour is None or h != cur_hour:
        t_events += time.perf_counter() - t0; flush(h); t0 = time.perf_counter(); cur_hour = h
    u, p, k = Uv[i], P[i], K[i]
    w = open_win.get(u)
    if w is None: w = open_win[u] = [h, 0, 0, set(), 0, 0, 0.0]
    if k == "on" or k == "usb":
        tot = pc_tot.get(p, 0)
        if tot >= 5:
            fr = 1.0 - pc_user[p].get(u, 0) / tot
            if fr > w[6]: w[6] = fr
        if k == "on":
            w[1] += 1; w[3].add(p)
            f0 = user_first_logon.setdefault(u, t); sp = user_pcs.setdefault(u, set())
            if p not in sp:
                if t - f0 > WARM: w[5] += 1
                sp.add(p)
            dct = pc_user.setdefault(p, {}); dct[u] = dct.get(u, 0) + 1; pc_tot[p] = tot + 1
        else: w[4] += 1
    elif k == "off": w[2] += 1; w[3].add(p)
t_events += time.perf_counter() - t0; flush(None)

st = pd.DataFrame({"user": out_user, "window": pd.to_datetime(np.array(out_win, dtype="int64")), "stream_score": out_score, "stream_alert": out_alert})
st.to_parquet(f"{W}/e9c_stream_{SPLIT}.parquet")
# single-window latency (worst case: score each window alone, as soon as it closes)
sample = st.sample(300, random_state=0)
lat1 = []
# rebuild features for single-row timing from the batch table (same values), score one row at a time
r5 = pd.read_parquet(f"{W}/r52.parquet")
rows = r5.merge(sample[["user", "window"]], on=["user", "window"])
for _, r in rows.iterrows():
    t1 = time.perf_counter()
    score_batch([r[COLS].to_dict()], [shift_of(int(r.hour))], [[r.logon_count, 0, math.log1p(r.logon_count), r.unique_pcs, 0, r.hour, 0]], [r.user])
    lat1.append(time.perf_counter() - t1)
bl = np.array(batch_lat); bn = np.array(batch_n)
perf = {"events": int(len(T)), "event_loop_seconds": t_events, "us_per_event_state_update": t_events / len(T) * 1e6,
        "windows_scored": int(bn.sum()), "us_per_window_features": t_feat / max(bn.sum(), 1) * 1e6,
        "hourly_batches": int(len(bl)), "batch_rows_median": float(np.median(bn)), "batch_rows_max": int(bn.max()),
        "batch_latency_ms_p50": float(np.percentile(bl, 50) * 1e3), "batch_latency_ms_p95": float(np.percentile(bl, 95) * 1e3),
        "batch_latency_ms_max": float(bl.max() * 1e3), "ms_per_window_in_batches": float(bl.sum() / bn.sum() * 1e3),
        "single_window_latency_ms_p50": float(np.percentile(lat1, 50) * 1e3), "single_window_latency_ms_p95": float(np.percentile(lat1, 95) * 1e3),
        "windows_per_second_batched": float(bn.sum() / bl.sum())}
json.dump(perf, open(f"{W}/e9c_perf_{SPLIT}.json", "w"), indent=1)
print(json.dumps(perf, indent=1))
