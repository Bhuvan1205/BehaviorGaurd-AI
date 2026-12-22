"""
BehaviorGuard-AI — E9 scorer (logon and USB windows)
====================================================
Scores raw events on its own when ``BEHAVIORGUARD_MODEL=e9`` is set. The default model, E10
(``e10_scorer.py``), also uses it as its first stage.

What it does
------------
* Consumes **raw events** (logon/logoff and USB connect/disconnect), not pre-aggregated windows.
* Keeps per-user and per-PC state built from past events only, and closes each user-hour window
  at the top of the next hour (streaming) or at the end of an upload (batch).
* Computes the app's 10 causal features plus 8 new ones (new / someone else's PC, personal hour and
  weekend rarity, USB rarity, USB daily burst, USB at unusual hours).
* Scores each closed window with the frozen E9 bundle: global Isolation Forest, V3 (KMeans peer groups
  per shift + IF per group), HDBSCAN per shift x role (fitted offline, applied with approximate_predict),
  and a gradient-boosted combiner. Window score = max(rank(GBM), rank(0.3*rank(IF) + 0.7*rank(V3))).
* Alerting: at most one alert per user per day, when a window's score passes the user-day threshold for the
  configured budget (default 50 alerts per day per 1,000 users).

Evaluation (CERT r5.2 sealed test, see eval/RESULTS_E9.md): ROC-AUC 0.93; at ~57 user-day alerts per day per
1,000 users it caught 88% of malicious user-days and 49/49 insiders.

Configuration (environment variables)
-------------------------------------
BEHAVIORGUARD_MODEL          e10 (default) | e9 | v6
BEHAVIORGUARD_E9_BUNDLE      path to e9_release.joblib (default notebooks/models/e9_release/e9_release.joblib;
                             rebuilt automatically from e9_release.joblib.part* if only the parts exist)
BEHAVIORGUARD_E9_BUDGET      user-day alert budget: 2, 5, 10, 20, 50 (default) or 100
BEHAVIORGUARD_E9_STATE       path of the persisted scorer state (default data/e9_state/state.pkl)
"""
from __future__ import annotations

import glob
import hashlib
import json
import logging
import math
import os
import pickle
import threading
from collections import deque

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

APP_FEATURES = ["z_logon", "z_pcs", "logon_deviation", "device_deviation", "device_ratio", "burst_score",
                "hour_deviation", "session_gap", "logon_logoff_ratio", "night_activity_flag"]
NEW_FEATURES = ["new_pc_logons", "foreign_pc", "hour_rarity", "weekend_rarity", "usb_connects", "usb_rarity",
                "usb_day_burst", "usb_offhours"]
WINDOW_COLS = ["logon_count", "logoff_count", "unique_pcs", "hour"] + APP_FEATURES + NEW_FEATURES

HISTORY_WINDOW = 20
_HOUR = 3600 * 10**9
_DAY = 24 * _HOUR
_NEW_PC_WARMUP = 14 * _DAY
_V3_PROFILE_DAYS = 60 * _DAY

# Role groups used when the models were trained (V5 notebook mapping) + the app's demo role names.
_ROLE_GROUPS = {
    "softwareengineer": "software_engineering", "softwaredeveloper": "software_engineering",
    "webdeveloper": "software_engineering", "softwarequalityengineer": "software_engineering",
    "testengineer": "software_engineering", "computerprogrammer": "software_engineering",
    "computerscientist": "software_engineering", "electricalengineer": "industrial_engineering",
    "mechanicalengineer": "industrial_engineering", "materialsengineer": "industrial_engineering",
    "industrialengineer": "industrial_engineering", "fieldserviceengineer": "industrial_engineering",
    "systemsengineer": "industrial_engineering", "chiefengineer": "industrial_engineering",
    "engineer": "industrial_engineering", "hardwareengineer": "industrial_engineering",
    "healthsafetyengineer": "industrial_engineering", "scientist": "scientific_research",
    "physicist": "scientific_research", "statistician": "scientific_research", "mathematician": "scientific_research",
    "economist": "scientific_research", "productionlineworker": "operations", "technician": "operations",
    "labmanager": "operations", "supervisor": "operations", "salesman": "sales", "itadmin": "it_admin",
    "securityguard": "it_admin", "stockroomclerk": "logistics", "purchasingclerk": "logistics",
    "manager": "management", "projectmanager": "management", "director": "management",
    "vicepresident": "management", "president": "management", "administrativeassistant": "admin_staff",
    "administrativestaff": "admin_staff", "humanresourcespecialist": "admin_staff",
    "instructionalcoordinator": "admin_staff", "technicalwriter": "admin_staff", "accountant": "admin_staff",
    "financialanalyst": "admin_staff", "attorney": "admin_staff", "nurse": "admin_staff",
    "nursepractitioner": "admin_staff",
    # app demo roles (seed_demo_data.py)
    "securityanalyst": "it_admin", "itadministrator": "it_admin", "salesexecutive": "sales",
    "financemanager": "management", "operationsmanager": "management", "hrspecialist": "admin_staff",
    "legalcounsel": "admin_staff",
}


def model_mode() -> str:
    mode = os.getenv("BEHAVIORGUARD_MODEL", "").strip().lower() or "e10"
    if mode not in ("e10", "e9", "v6"):
        raise ValueError(f"BEHAVIORGUARD_MODEL must be e10, e9 or v6, got {mode!r}")
    return mode


def is_enabled() -> bool:
    return model_mode() == "e9"


def role_group(role_name: str | None) -> str:
    key = "".join(ch for ch in str(role_name or "").lower() if ch.isalpha())
    return _ROLE_GROUPS.get(key, "other")


def _shift(hour: int) -> str:
    return "day" if 9 <= hour <= 16 else ("evening" if 17 <= hour <= 21 else "night")


def _app_shift(hour: int) -> str:
    return {"day": "Day", "evening": "Evening", "night": "Night"}[_shift(hour)]


def _risk_level(score: float) -> str:
    # Score is a rank against training windows: 0.99+ is the top 1%.
    if score >= 0.995:
        return "HIGH"
    if score >= 0.98:
        return "ELEVATED"
    if score >= 0.95:
        return "GUARDED"
    return "LOW"


def _rank(x, ref):
    return np.searchsorted(ref, x, side="right") / len(ref)


# ─────────────────────────────────────────────────────────────────────────────
# Bundle loading
# ─────────────────────────────────────────────────────────────────────────────
_bundle = None
_bundle_lock = threading.Lock()


def _bundle_path() -> str:
    return os.getenv("BEHAVIORGUARD_E9_BUNDLE",
                     os.path.join(_ROOT, "notebooks", "models", "e9_release", "e9_release.joblib"))


def _reassemble(path: str) -> None:
    parts = sorted(glob.glob(path + ".part*"))
    if not parts:
        raise FileNotFoundError(f"E9 bundle not found: {path} (and no {path}.part* files)")
    data = b"".join(open(p, "rb").read() for p in parts)
    meta_path = os.path.join(os.path.dirname(path), "metadata.json")
    if os.path.exists(meta_path):
        want = json.load(open(meta_path)).get("sha256")
        if want and hashlib.sha256(data).hexdigest() != want:
            raise ValueError("E9 bundle parts do not match the sha256 in metadata.json")
    with open(path, "wb") as fh:
        fh.write(data)
    logger.info("E9 bundle reassembled from %d parts", len(parts))


def get_bundle() -> dict:
    global _bundle
    if _bundle is None:
        with _bundle_lock:
            if _bundle is None:
                import joblib
                path = _bundle_path()
                if not os.path.exists(path):
                    _reassemble(path)
                b = joblib.load(path)
                for est in [b["if_model"], b["gbm"]] + [m for p in b["v3_parts"].values() for m in p[2].values()]:
                    if hasattr(est, "n_jobs"):
                        est.n_jobs = 1
                _bundle = b
                logger.info("E9 bundle loaded from %s", path)
    return _bundle


def userday_threshold() -> float:
    budget = os.getenv("BEHAVIORGUARD_E9_BUDGET", "50")
    thr = get_bundle()["userday_thresholds"]
    if budget not in thr:
        raise ValueError(f"BEHAVIORGUARD_E9_BUDGET must be one of {sorted(thr, key=int)}, got {budget!r}")
    return float(thr[budget])


# ─────────────────────────────────────────────────────────────────────────────
# Streaming state
# ─────────────────────────────────────────────────────────────────────────────
class _UserState:
    __slots__ = ("lo", "pc", "hr", "n", "hcount", "wk", "ub", "last", "day", "today",
                 "prior_sum", "prior_days", "v3")

    def __init__(self):
        self.lo, self.pc, self.hr = deque(maxlen=HISTORY_WINDOW), deque(maxlen=HISTORY_WINDOW), deque(maxlen=HISTORY_WINDOW)
        self.n = 0
        self.hcount = [0] * 24
        self.wk = 0
        self.ub = 0
        self.last = None
        self.day = None
        self.today = 0.0
        self.prior_sum = 0.0
        self.prior_days = 0
        self.v3 = {}


class E9Scorer:
    """Event-driven scorer. Thread-safe; state can be saved to / loaded from disk."""

    def __init__(self):
        self.pc_user: dict = {}
        self.pc_tot: dict = {}
        self.user_pcs: dict = {}
        self.user_first_logon: dict = {}
        self.users: dict = {}
        self.open: dict = {}          # user -> [hour_ns, on, off, set(pcs), usb, new_pc, foreign_max]
        self.watermark = None         # start of the latest hour seen
        self.alerted: set = set()     # (user, day_ns) already alerted
        self.lock = threading.RLock()

    # ── persistence ──────────────────────────────────────────────────────────
    def __getstate__(self):
        d = self.__dict__.copy()
        d.pop("lock", None)
        return d

    def __setstate__(self, d):
        self.__dict__.update(d)
        self.lock = threading.RLock()

    def save(self, path: str) -> None:
        with self.lock:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "wb") as fh:
                pickle.dump(self, fh)
            os.replace(tmp, path)

    # ── events ───────────────────────────────────────────────────────────────
    def add_events(self, events: pd.DataFrame) -> list[dict]:
        """Add events (columns user_id, timestamp, pc, activity) in time order.
        Returns the windows that closed because time moved past their hour."""
        closed = []
        ev = events.copy()
        ev["timestamp"] = pd.to_datetime(ev["timestamp"], errors="coerce")
        ev = ev.dropna(subset=["timestamp", "user_id", "pc", "activity"]).sort_values("timestamp", kind="stable")
        act = ev["activity"].astype(str).str.strip().str.lower()
        kinds = np.select([act.eq("logon"), act.eq("logoff"), act.eq("connect"), act.eq("disconnect")],
                          ["on", "off", "usb", "usboff"], "")
        ts = ev["timestamp"].values.astype("datetime64[ns]").astype("int64")
        with self.lock:
            late = 0
            for t, u, p, k in zip(ts, ev["user_id"].astype(str).values, ev["pc"].astype(str).values, kinds):
                if not k:
                    continue
                h = int(t - t % _HOUR)
                if self.watermark is not None and h < self.watermark:
                    late += 1           # older than an hour that was already closed: ignored
                    continue
                if self.watermark is None or h > self.watermark:
                    closed.extend(self._close_all())
                    self.watermark = h
                self._event(int(t), h, u, p, k)
            if late:
                logger.warning("E9: ignored %d events older than the current hour", late)
        return closed

    def flush(self) -> list[dict]:
        """Close all open windows now (end of an upload, or an explicit flush)."""
        with self.lock:
            return self._close_all()

    def _event(self, t, h, u, p, k):
        w = self.open.get(u)
        if w is None:
            w = self.open[u] = [h, 0, 0, set(), 0, 0, 0.0]
        if k in ("on", "usb"):
            tot = self.pc_tot.get(p, 0)
            if tot >= 5:
                fr = 1.0 - self.pc_user[p].get(u, 0) / tot
                if fr > w[6]:
                    w[6] = fr
            if k == "on":
                w[1] += 1
                w[3].add(p)
                f0 = self.user_first_logon.setdefault(u, t)
                seen = self.user_pcs.setdefault(u, set())
                if p not in seen:
                    if t - f0 > _NEW_PC_WARMUP:
                        w[5] += 1
                    seen.add(p)
                d = self.pc_user.setdefault(p, {})
                d[u] = d.get(u, 0) + 1
                self.pc_tot[p] = tot + 1
            else:
                w[4] += 1
        elif k == "off":
            w[2] += 1
            w[3].add(p)

    def _close_all(self) -> list[dict]:
        rows = [self._features(u, w) for u, w in self.open.items()]
        self.open.clear()
        return rows

    def _features(self, user, w) -> dict:
        h_ns, on, off, pcs, usb, newpc, foreign = w
        s = self.users.get(user)
        if s is None:
            s = self.users[user] = _UserState()
        lo, pc = float(on), float(len(pcs))
        t = pd.Timestamp(h_ns)
        hr = t.hour
        if s.n:
            n = len(s.lo)
            lm, pm, hm = sum(s.lo) / n, sum(s.pc) / n, sum(s.hr) / n
            ls = math.sqrt(max((sum(x * x for x in s.lo) - n * lm * lm) / (n - 1), 0)) if n > 1 else 0.0
            ps = math.sqrt(max((sum(x * x for x in s.pc) - n * pm * pm) / (n - 1), 0)) if n > 1 else 0.0
        else:
            lm, pm, hm, ls, ps = lo, pc, float(hr), 0.0, 0.0
        f = {"user_id": user, "window_start": t, "logon_count": lo, "logoff_count": float(off),
             "unique_pcs": pc, "hour": hr}
        f["z_logon"] = (lo - lm) / ls if ls > 0 else 0.0
        f["z_pcs"] = (pc - pm) / ps if ps > 0 else 0.0
        f["logon_deviation"] = lo - lm
        f["device_deviation"] = pc - pm
        f["device_ratio"] = pc / (pm + 1)
        f["burst_score"] = lo / (lm + 1)
        f["hour_deviation"] = abs(hr - hm)
        f["session_gap"] = (h_ns - s.last) / _HOUR if s.last is not None else 0.0
        f["logon_logoff_ratio"] = lo / (off + 1)
        f["night_activity_flag"] = 1.0 if (hr >= 22 or hr <= 6) else 0.0
        f["new_pc_logons"] = float(newpc)
        f["foreign_pc"] = float(foreign)
        f["hour_rarity"] = -math.log((s.hcount[hr] + 1) / (s.n + 24))
        wk = 1 if t.dayofweek >= 5 else 0
        f["weekend_rarity"] = wk * -math.log((s.wk + 1) / (s.n + 2))
        ub = 1 if usb > 0 else 0
        f["usb_connects"] = float(usb)
        f["usb_rarity"] = ub * -math.log((s.ub + 1) / (s.n + 2))
        f["usb_offhours"] = ub * f["hour_rarity"]
        d = h_ns - (h_ns % _DAY)
        if s.day != d:
            if s.day is not None:
                s.prior_sum += s.today
                s.prior_days += 1
            s.day, s.today = d, 0.0
        s.today += usb
        f["usb_day_burst"] = s.today / ((s.prior_sum / max(s.prior_days, 1)) + 1)
        sh = _shift(hr)
        v = s.v3.get(sh)
        if v is None:
            v = s.v3[sh] = [h_ns, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        if h_ns < v[0] + _V3_PROFILE_DAYS:
            v[1] += 1; v[2] += lo; v[3] += lo * lo; v[4] += pc; v[5] += pc * pc; v[6] += hr; v[7] += hr * hr
        n3 = v[1]

        def sd(sm, sq):
            return math.sqrt(max((sq - sm * sm / n3) / (n3 - 1), 0)) if n3 > 1 else 0.0

        f["_v3_profile"] = [v[2] / n3, sd(v[2], v[3]), math.log1p(v[2]), v[4] / n3, sd(v[4], v[5]), v[6] / n3, sd(v[6], v[7])]
        s.lo.append(lo); s.pc.append(pc); s.hr.append(float(hr)); s.hcount[hr] += 1
        s.wk += wk; s.ub += ub; s.n += 1; s.last = h_ns
        return f

    # ── scoring ──────────────────────────────────────────────────────────────
    def score(self, rows: list[dict], role_map: dict[str, str]) -> pd.DataFrame:
        """Score closed windows. role_map: user_id -> app role name. Returns one row per window."""
        if not rows:
            return pd.DataFrame()
        B = get_bundle()
        df = pd.DataFrame(rows)
        df["role_group"] = df["user_id"].map(lambda u: role_group(role_map.get(u)))
        df["_shift"] = df["hour"].map(_shift)
        n = len(df)
        X = df[WINDOW_COLS]
        if_raw = B["if_model"].decision_function(B["if_scaler"].transform(X[B["if_features"]].values))
        s_if = -if_raw
        s_hdb, labels, probs = np.ones(n), np.full(n, -1), np.zeros(n)
        s_v3 = np.zeros(n)
        import hdbscan  # only needed in E9 mode
        for (sh, rg), idx in df.groupby(["_shift", "role_group"]).indices.items():
            ctx = B["hdb_contexts"].get((sh, rg))
            if ctx is None:
                continue
            sc, c = ctx
            lab, prob = hdbscan.approximate_predict(c, sc.transform(X[B["hdb_features"]].values[idx]))
            labels[idx], probs[idx] = lab, prob
            s_hdb[idx] = np.clip((lab == -1) * 0.6 + (1 - prob) * 0.4, 0, 1)
        for sh, idx in df.groupby("_shift").indices.items():
            ps, km, ifs = B["v3_parts"][sh]
            cl = km.predict(ps.transform(np.array(df["_v3_profile"].values[idx].tolist())))
            for k, mdl in ifs.items():
                m = cl == k
                if m.any():
                    s_v3[idx[m]] = -mdl.decision_function(X[B["v3_features"]].values[idx[m]])
        r_if, r_hdb, r_v3 = _rank(s_if, B["ref"]["IF_ext"]), _rank(s_hdb, B["ref"]["HDB_ext"]), _rank(s_v3, B["ref"]["V3_ext"])
        G = np.column_stack([r_if, r_hdb, r_v3, X[NEW_FEATURES + APP_FEATURES].values])
        g = B["gbm"].predict_proba(G)[:, 1]
        unsup = _rank(0.3 * r_if + 0.7 * r_v3, B["ref"]["unsup"])
        final = np.maximum(_rank(g, B["ref"]["gbm"]), unsup)

        thr = userday_threshold()
        out = df.drop(columns=["_v3_profile", "_shift"]).copy()
        out["shift"] = out["hour"].map(_app_shift)
        out["risk_score"] = final
        out["risk_level"] = [_risk_level(x) for x in final]
        out["if_score"] = if_raw
        out["if_anomaly"] = r_if > 0.95
        out["hdbscan_label"] = labels
        out["cluster_probability"] = probs
        out["is_noise"] = labels == -1
        out["e9_rank_if"], out["e9_rank_hdbscan"], out["e9_rank_v3"], out["e9_gbm"] = r_if, r_hdb, r_v3, g
        out["e9_unsup"] = unsup
        # user-day alert rule: the first window of a user-day above the threshold raises the (single) alert
        flags, new_alert = [], []
        with self.lock:
            for u, ws, sc in zip(out["user_id"], out["window_start"], final):
                key = (u, ws.normalize().value)
                hit = bool(sc > thr)
                flags.append(hit)
                new_alert.append(hit and key not in self.alerted)
                if hit:
                    self.alerted.add(key)
        out["anomaly_flag"] = flags                 # window is above the user-day alert threshold
        out["new_userday_alert"] = new_alert        # first such window of that user-day -> raise one alert
        return out


# ─────────────────────────────────────────────────────────────────────────────
# Process-wide scorer (shared by batch uploads and the streaming endpoints)
# ─────────────────────────────────────────────────────────────────────────────
_scorer = None
_scorer_lock = threading.Lock()


def _state_path() -> str:
    return os.getenv("BEHAVIORGUARD_E9_STATE", os.path.join(_ROOT, "data", "e9_state", "state.pkl"))


def get_scorer() -> E9Scorer:
    global _scorer
    if _scorer is None:
        with _scorer_lock:
            if _scorer is None:
                path = _state_path()
                if os.path.exists(path):
                    with open(path, "rb") as fh:
                        _scorer = pickle.load(fh)
                    logger.info("E9 scorer state loaded from %s", path)
                else:
                    _scorer = E9Scorer()
    return _scorer


def save_scorer() -> None:
    if _scorer is not None:
        _scorer.save(_state_path())


def is_raw_event_file(df: pd.DataFrame) -> bool:
    cols = {c.lower() for c in df.columns}
    return {"pc", "activity"} <= cols and ("timestamp" in cols or "date" in cols)


def normalize_event_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Accept CERT-style (date, user, pc, activity) or app-style (timestamp, user_id, pc, activity) columns."""
    df = df.rename(columns={c: c.lower() for c in df.columns})
    if "timestamp" not in df.columns and "date" in df.columns:
        df = df.rename(columns={"date": "timestamp"})
    if "user_id" not in df.columns and "user" in df.columns:
        df = df.rename(columns={"user": "user_id"})
    return df[["user_id", "timestamp", "pc", "activity"]]
