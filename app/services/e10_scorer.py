"""
BehaviorGuard-AI: E10 scorer (default model for raw event data)
===============================================================
Scores one user-day at a time from logon, USB, file, email and web events.

How a day is scored
-------------------
1. The E9 scorer (``e9_scorer.py``) turns logon and USB events into user-hour windows and scores them.
2. When the day closes, 73 features are computed for every active user from that day and earlier days only:
   the E9 detector scores, file / email / web counts, the user's own 30-day baseline, 7-day trends, comparison
   with the same role group, and short sequences (for example a USB connection followed by a rarely visited site).
3. A gradient-boosted ranker scores the user-day. The final rank is max(rank of the ranker, rank of the E9
   unsupervised score), so behaviour that the ranker never saw in training can still raise an alert.
4. A user-day above the alert line for the configured budget raises one alert.

A day closes when the first event of a later day arrives, at the end of an upload, or on an explicit flush.
Events for a day that is already closed are ignored, so send a full day before flushing it.

Only metadata is used: mail bodies, page text and file contents are never read.
The ranker is stored as plain numeric arrays (no pickle) and needs only numpy.
Evaluation: eval/RESULTS_E10.md.

Configuration (environment variables)
-------------------------------------
BEHAVIORGUARD_MODEL            e10 (default) | e9 | v6
BEHAVIORGUARD_E10_BUDGET       alerts per day per 1,000 users: 1, 2, 5 (default), 10, 20, 50 or 100
BEHAVIORGUARD_E10_MODEL_DIR    folder with e10_ranker.npz and metadata.json (default notebooks/models/e10_release)
BEHAVIORGUARD_E10_STATE        path of the persisted state (default data/e10_state/state.pkl)
BEHAVIORGUARD_COMPANY_DOMAINS  comma-separated internal mail domains (default dtaa.com,behaviorguard.demo)
The E9 bundle (notebooks/models/e9_release) is also required.
"""
from __future__ import annotations

import json
import logging
import math
import os
import pickle
import threading
from collections import defaultdict, deque

import numpy as np
import pandas as pd

from app.services import e9_scorer
from app.services.e9_scorer import E9Scorer, role_group

logger = logging.getLogger(__name__)

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_HOUR_S = 3600
_DAY_S = 86400

# Columns with a personal baseline and a peer comparison.
_BASE = ["logons", "usb", "off_logons", "files", "mails_ext", "att_ext", "mb_ext", "web", "web_domains",
         "web_new_domains", "web_recent_new_req", "web_off"]
_TREND = ["usb", "files", "web_recent_new_req", "off_logons", "att_ext"]
_HISTORY_ROWS = 66          # 7-day trend compares with the 60 active days before the last 7
_WEB_WARMUP_DAYS = 30       # a site cannot be "new" or "rare" before this many days of web history
_RARE_SITE_SHARE = 0.02     # rare = visited before by fewer than 2% of users
_ODD_HOUR = 4.0             # hour_rarity above this counts as an unusual hour for the user
_OPTIONAL = ["url", "to", "cc", "bcc", "size", "attachments", "filename", "to_removable_media"]


def is_enabled() -> bool:
    return e9_scorer.model_mode() == "e10"


# ─────────────────────────────────────────────────────────────────────────────
# Ranker
# ─────────────────────────────────────────────────────────────────────────────
class Ranker:
    """Gradient-boosted trees stored as flat arrays, with the frozen percentile references."""

    def __init__(self, folder: str):
        with open(os.path.join(folder, "metadata.json"), encoding="utf-8") as fh:
            meta = json.load(fh)
        self.features = meta["features"]
        self.alert_lines = {k: float(v) for k, v in meta["alert_lines"].items()}
        z = np.load(os.path.join(folder, "e10_ranker.npz"), allow_pickle=False)
        self._t = {k: z[k] for k in z.files}

    def raw(self, x: np.ndarray) -> np.ndarray:
        """Mean decision value of the trained models."""
        t = self._t
        x = np.asarray(x, np.float32).astype(np.float64)
        node = np.repeat(t["roots"][None, :], len(x), axis=0)
        row = np.arange(len(x))[:, None]
        while True:
            leaf = t["leaf"][node]
            if leaf.all():
                break
            step = np.where(x[row, t["feature"][node]] <= t["threshold"][node], t["left"][node], t["right"][node])
            node = np.where(leaf, node, step)
        return float(t["baseline"]) + t["value"][node].sum(axis=1) / int(t["n_models"])

    def _rank(self, v, ref):
        q = self._t["ref_q"]
        return q[np.clip(np.searchsorted(ref, v, side="right") - 1, 0, len(q) - 1)]

    def rank(self, df: pd.DataFrame) -> np.ndarray:
        """Final rank of each user-day against the reference days (0 to 1)."""
        r = self._rank(self.raw(df[self.features].values), self._t["ref_ranker"])
        return np.maximum(r, self._rank(df["e9_unsup"].values, self._t["ref_unsup"]))


_ranker = None
_ranker_lock = threading.Lock()


def get_ranker() -> Ranker:
    global _ranker
    if _ranker is None:
        with _ranker_lock:
            if _ranker is None:
                folder = os.getenv("BEHAVIORGUARD_E10_MODEL_DIR",
                                   os.path.join(_ROOT, "notebooks", "models", "e10_release"))
                _ranker = Ranker(folder)
                logger.info("E10 ranker loaded from %s", folder)
    return _ranker


def alert_budget() -> str:
    budget = os.getenv("BEHAVIORGUARD_E10_BUDGET", "5").strip()
    lines = get_ranker().alert_lines
    if budget not in lines:
        raise ValueError(f"BEHAVIORGUARD_E10_BUDGET must be one of {sorted(lines, key=int)}, got {budget!r}")
    return budget


def _display_score(rank: np.ndarray, line: float) -> np.ndarray:
    """Spread ranks over the dashboard's 0-1 risk scale without changing their order.
    The alert line sits at 0.75 (High); Elevated starts at 0.50 and Guarded at 0.25, as on the dashboard."""
    return np.interp(rank, [0.0, 0.8 * line, 0.97 * line, line, 1.0], [0.0, 0.25, 0.5, 0.75, 1.0])


# ─────────────────────────────────────────────────────────────────────────────
# Event parsing
# ─────────────────────────────────────────────────────────────────────────────
_KINDS = {
    "logon": "logon", "logoff": "logon", "connect": "logon", "disconnect": "logon",
    "file": "file", "file copy": "file", "file write": "file",
    "send": "email", "email": "email", "email send": "email", "mail": "email",
    "web": "web", "http": "web", "visit": "web",
    "www visit": "web", "www download": "web", "www upload": "web",
}


def company_domains() -> tuple:
    raw = os.getenv("BEHAVIORGUARD_COMPANY_DOMAINS", "dtaa.com,behaviorguard.demo")
    return tuple("@" + d.strip().lower().lstrip("@") for d in raw.split(",") if d.strip())


def normalize_event_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Accept CERT-style (date, user, ...) or app-style (timestamp, user_id, ...) names; add missing optional columns."""
    df = df.rename(columns={c: str(c).strip().lower() for c in df.columns})
    if "timestamp" not in df.columns and "date" in df.columns:
        df = df.rename(columns={"date": "timestamp"})
    if "user_id" not in df.columns and "user" in df.columns:
        df = df.rename(columns={"user": "user_id"})
    for c in _OPTIONAL:
        if c not in df.columns:
            df[c] = None
    return df[["user_id", "timestamp", "pc", "activity"] + _OPTIONAL]


def _text(s: pd.Series) -> pd.Series:
    return s.fillna("").astype(str).str.strip()


def _count_attachments(v: str) -> int:
    v = v[:-2] if v.endswith(".0") else v  # pandas reads an integer column with gaps as floats
    if not v or v.lower() == "nan":
        return 0
    return int(v) if v.isdigit() else v.count(";") + 1


def _off_hours(hour_of_day: int, weekday: int) -> bool:
    return hour_of_day < 7 or hour_of_day >= 19 or weekday >= 5


def _weekday(day: int) -> int:
    return (day + 3) % 7  # day 0 (1970-01-01) was a Thursday


# ─────────────────────────────────────────────────────────────────────────────
# Scorer
# ─────────────────────────────────────────────────────────────────────────────
class E10Scorer:
    """Keeps per-user history and scores each day when it closes. State can be saved to and loaded from disk."""

    def __init__(self):
        self.windows = E9Scorer()          # logon / USB windows
        self.day = None                    # open day (days since 1970-01-01)
        self.closed_through = None         # latest closed day
        # history from closed days
        self.pc_user: dict = {}            # pc -> {user: logons}
        self.pc_total: dict = {}
        self.site_first: dict = {}         # user -> {site: first day}
        self.web_first: dict = {}          # user -> first day with web traffic
        self.site_users: dict = {}         # site -> number of users who visited before the open day
        self.web_start = None
        self.recipients: dict = {}         # user -> external addresses already written to
        self.history: dict = {}            # user -> deque of (_BASE values..., e9_unsup)
        self.days_seen: dict = {}
        self.late_hours: dict = {}         # user -> (usb hours, unusual hours) from the last two hours of the previous day
        self._new_day()
        self.lock = threading.RLock()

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

    def _new_day(self):
        self.t_windows: list = []                      # E9 windows closed so far today
        self.t_logons: dict = defaultdict(int)         # (user, pc) -> logons
        self.t_files: dict = defaultdict(int)          # (user, pc, hour, is_exe) -> files
        self.t_mails: list = []                        # (user, pc, hour, external recipients, attachments, size)
        self.t_web: dict = defaultdict(int)            # (user, site, hour) -> requests

    # ── events ───────────────────────────────────────────────────────────────
    def add_events(self, events: pd.DataFrame, roles: dict, names: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Add raw events (any order within the call). roles / names: user_id -> role name / full name.
        Returns (user-days, windows) for the days that closed."""
        ev = normalize_event_columns(events)
        ev["timestamp"] = pd.to_datetime(ev["timestamp"], errors="coerce")
        ev = ev.dropna(subset=["timestamp", "user_id"]).sort_values("timestamp", kind="stable")
        kind = _text(ev["activity"]).str.lower().map(_KINDS)
        # CERT's r4 web, mail and file logs have no activity column: fall back to the column that is filled
        blank = _text(ev["activity"]).eq("")
        for col, k in (("url", "web"), ("to", "email"), ("filename", "file")):
            kind = kind.mask(blank & _text(ev[col]).ne(""), k)
        removable = _text(ev["to_removable_media"]).str.lower()
        flagged = removable.isin(["true", "1", "1.0", "yes"])
        kind = kind.mask(_text(ev["filename"]).ne("") & flagged, "file")
        kind = kind.mask(kind.eq("file") & removable.ne("") & ~flagged, None)  # only copies to removable media count
        ev["_kind"] = kind
        ev = ev.dropna(subset=["_kind"])
        ev["_hour"] = ev["timestamp"].values.astype("datetime64[s]").astype("int64") // _HOUR_S
        ev["_day"] = ev["_hour"] // 24
        done = []
        with self.lock:
            late = 0
            for day, part in ev.groupby("_day", sort=True):
                day = int(day)
                if (self.closed_through is not None and day <= self.closed_through) or (self.day is not None and day < self.day):
                    late += len(part)
                    continue
                if self.day is not None and day > self.day:
                    done.append(self._close_day(roles, names))
                self.day = day
                self._add_day_events(part)
        if late:
            logger.warning("E10: ignored %d events for days that are already closed", late)
        return self._combine(done)

    def flush(self, roles: dict, names: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Close and score the open day now."""
        with self.lock:
            return self._combine([self._close_day(roles, names)] if self.day is not None else [])

    @staticmethod
    def _combine(done: list) -> tuple[pd.DataFrame, pd.DataFrame]:
        days = [d for d, _ in done if not d.empty]
        wins = [w for _, w in done if not w.empty]
        return (pd.concat(days, ignore_index=True) if days else pd.DataFrame(),
                pd.concat(wins, ignore_index=True) if wins else pd.DataFrame())

    def _add_day_events(self, ev: pd.DataFrame) -> None:
        lg = ev[ev["_kind"] == "logon"]
        if len(lg):
            self.t_windows += self.windows.add_events(lg[["user_id", "timestamp", "pc", "activity"]])
            on = lg[_text(lg["activity"]).str.lower().eq("logon")]
            for (u, p), n in on.groupby([on["user_id"].astype(str), on["pc"].astype(str)]).size().items():
                self.t_logons[(u, p)] += int(n)
        f = ev[ev["_kind"] == "file"]
        if len(f):
            exe = _text(f["filename"]).str.lower().str.endswith(".exe")
            for u, p, h, x in zip(f["user_id"].astype(str), f["pc"].astype(str), f["_hour"], exe):
                self.t_files[(u, p, int(h), bool(x))] += 1
        w = ev[ev["_kind"] == "web"]
        if len(w):
            site = _text(w["url"]).str.extract(r"^(?:https?://)?([^/]+)", expand=False).fillna("").str.lower()
            for key, n in pd.Series(1, index=w.index).groupby([w["user_id"].astype(str), site, w["_hour"]]).size().items():
                self.t_web[(key[0], key[1], int(key[2]))] += int(n)
        m = ev[ev["_kind"] == "email"]
        if len(m):
            inside = company_domains()
            size = pd.to_numeric(m["size"], errors="coerce").fillna(0.0)
            to = _text(m["to"]).str.cat([_text(m["cc"]), _text(m["bcc"])], sep=";").str.lower()
            for u, p, h, rcpt, att, sz in zip(m["user_id"].astype(str), m["pc"].astype(str), m["_hour"], to, _text(m["attachments"]), size):
                ext = [a.strip() for a in rcpt.split(";")]
                ext = [a for a in ext if len(a) > 3 and not a.endswith(inside)]
                self.t_mails.append((u, p, int(h), ext, _count_attachments(att), float(sz)))

    # ── one closed day ───────────────────────────────────────────────────────
    def _close_day(self, roles: dict, names: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
        day = self.day
        wins = self.windows.score(self.t_windows + self.windows.flush(), roles)
        rows: dict = defaultdict(lambda: defaultdict(float))
        usb_hours, odd_hours = defaultdict(set), defaultdict(set)
        for u, (a, b) in self.late_hours.items():
            usb_hours[u] |= a
            odd_hours[u] |= b
        self._window_features(day, wins, rows, usb_hours, odd_hours)
        # what counts as "within three hours" of a USB connection or a logon at an unusual hour
        near = lambda hours: {h + k for h in hours for k in range(3)}
        near_usb = {u: near(h) for u, h in usb_hours.items()}
        near_odd = {u: near(h) for u, h in odd_hours.items()}
        self._file_features(day, rows, near_odd)
        self._mail_features(rows, names, near_usb)
        self._web_features(day, rows, near_usb, near_odd)
        first_hour = day * 24
        for u, hours in usb_hours.items():
            n = sum(1 for h in hours if h >= first_hour and h in near_odd.get(u, ()))
            if n:
                rows[u]["seq_odd_usb"] = n
        if not rows:
            self._finish_day(day, usb_hours, odd_hours)
            return pd.DataFrame(), wins

        ranker = get_ranker()
        df = pd.DataFrame.from_dict(rows, orient="index")
        df.index.name = "user_id"
        for c in ranker.features + ["e9_unsup"]:
            if c not in df.columns:
                df[c] = 0.0
        df = df.fillna(0.0).reset_index()
        df["role_group"] = [role_group(roles.get(u)) for u in df["user_id"]]
        self._history_features(df)
        for c in _BASE:
            g = df.groupby("role_group")[c]
            df[f"{c}_peer"] = ((df[c] - g.transform("mean")) / (g.transform("std").fillna(0) + 0.5)).clip(-20, 50)

        rank, line = ranker.rank(df), ranker.alert_lines[alert_budget()]
        df["e10_rank"] = rank
        df["risk_score"] = _display_score(rank, line)
        df["anomaly_flag"] = rank > line
        df["risk_level"] = np.select([rank > line, df["risk_score"] >= 0.5, df["risk_score"] >= 0.25],
                                     ["HIGH", "ELEVATED", "GUARDED"], "LOW")
        df["day"] = pd.Timestamp(day * _DAY_S, unit="s")
        df["reasons"] = [reasons(r) for r in df.to_dict("records")]
        self._finish_day(day, usb_hours, odd_hours)
        return df, wins

    def _window_features(self, day, wins, rows, usb_hours, odd_hours) -> None:
        if wins.empty:
            return
        for r in wins.to_dict("records"):
            d, h = rows[r["user_id"]], int(r["window_start"].timestamp()) // _HOUR_S
            for src, dst in (("e9_rank_if", "if_r"), ("e9_rank_v3", "v3_r"), ("e9_unsup", "e9_unsup"), ("foreign_pc", "foreign_pc"),
                             ("hour_rarity", "hour_rarity"), ("weekend_rarity", "weekend_rarity"), ("usb_rarity", "usb_rarity"),
                             ("usb_day_burst", "usb_day_burst"), ("usb_offhours", "usb_offhours")):
                d[dst] = max(d[dst], float(r[src]))
            d["logons"] += r["logon_count"]
            d["usb"] += r["usb_connects"]
            d["new_pc"] += r["new_pc_logons"]
            d["n_windows"] += 1
            if _off_hours(h % 24, _weekday(day)):
                d["off_logons"] += r["logon_count"]
            if r["usb_connects"] > 0:
                usb_hours[r["user_id"]].add(h)
            if r["logon_count"] > 0 and r["hour_rarity"] > _ODD_HOUR:
                odd_hours[r["user_id"]].add(h)

    def _others_pc(self, user, pc) -> bool:
        """Logged on today to a PC that has belonged almost entirely to other people until now."""
        total = self.pc_total.get(pc, 0)
        return (user, pc) in self.t_logons and total >= 5 and self.pc_user[pc].get(user, 0) / total < 0.05

    def _file_features(self, day, rows, near_odd) -> None:
        for (u, p, h, exe), n in self.t_files.items():
            d = rows[u]
            d["files"] += n
            d["files_exe"] += n * exe
            d["files_off"] += n * _off_hours(h % 24, _weekday(day))
            d["files_others_pc"] += n * self._others_pc(u, p)
            d["seq_odd_files"] += n * (h in near_odd.get(u, ()))

    def _mail_features(self, rows, names, near_usb) -> None:
        written_today = defaultdict(set)
        for u, p, h, ext, att, size in self.t_mails:
            d = rows[u]
            d["mails"] += 1
            other = self._others_pc(u, p)
            d["mails_others_pc"] += other
            if not ext:
                continue
            known = self.recipients.setdefault(u, set())
            surname = (str(names.get(u) or "").strip().lower().split(" ") or [""])[-1] or "~"
            own = any(surname in a.split("@")[0] for a in ext)
            d["mails_ext"] += 1
            d["mail_new_rcpt"] += sum(a not in known for a in ext)
            d["att_ext"] += att
            d["mb_ext"] += size / 1e6
            d["max_ext_size"] = max(d["max_ext_size"], size)
            d["mails_own_addr"] += own
            d["att_to_own_addr"] += own and att > 0
            d["att_ext_others_pc"] += other and att > 0
            d["seq_usb_extmail"] += att > 0 and h in near_usb.get(u, ())
            written_today[u].update(ext)
        for u, a in written_today.items():
            self.recipients[u] |= a

    def _web_features(self, day, rows, near_usb, near_odd) -> None:
        if not self.t_web:
            return
        if self.web_start is None:
            self.web_start = day
        visits, by_hour = defaultdict(int), defaultdict(list)
        for (u, site, h), n in self.t_web.items():
            visits[(u, site)] += n
            by_hour[(u, site)].append((h, n))
            if _off_hours(h % 24, _weekday(day)):
                rows[u]["web_off"] += n
        users = len(self.site_first.keys() | {u for u, _ in visits})
        warm = day >= self.web_start + _WEB_WARMUP_DAYS
        new = []
        for (u, site), n in visits.items():
            d, seen = rows[u], self.site_first.setdefault(u, {})
            start = self.web_first.get(u, day)
            first = seen.get(site, day)
            d["web"] += n
            d["web_domains"] += 1
            if site not in seen:
                new.append((u, site))
                d["web_new_domains"] += day - start >= _WEB_WARMUP_DAYS
            if day - first <= 60 and first > start + _WEB_WARMUP_DAYS:
                d["web_recent_new_req"] += n
            before = self.site_users.get(site, 0)
            if warm:
                d["web_max_rarity"] = max(d["web_max_rarity"], -math.log((before + 1) / (users + 1)))
                if before < _RARE_SITE_SHARE * users:
                    d["web_rare_domains"] += 1
                    d["web_rare_req"] += n
                    for h, k in by_hour[(u, site)]:
                        d["seq_usb_rareweb"] += k * (h in near_usb.get(u, ()))
                        d["seq_odd_rareweb"] += k * (h in near_odd.get(u, ()))
        for u, site in new:
            self.web_first.setdefault(u, day)
            self.site_first[u][site] = day
            self.site_users[site] = self.site_users.get(site, 0) + 1

    def _history_features(self, df: pd.DataFrame) -> None:
        out = defaultdict(list)
        today = df[_BASE + ["e9_unsup"]].values.astype(float)
        trend_at = [_BASE.index(c) for c in _TREND]
        for u, now in zip(df["user_id"], today):
            past = self.history.setdefault(u, deque(maxlen=_HISTORY_ROWS))
            h = np.array(past, dtype=float).reshape(-1, len(now))
            last30 = h[-30:, :-1]
            if len(last30) >= 5:
                z = (now[:-1] - last30.mean(0)) / (last30.std(0, ddof=1) + 0.5)
            else:
                z = np.zeros(len(_BASE))
            for c, v in zip(_BASE, np.clip(z, -20, 50)):
                out[f"{c}_self"].append(v)
            seq = np.vstack([h, now])
            week, before = seq[-7:].mean(0), seq[:-7].mean(0) if len(seq) > 7 else np.zeros(len(now))
            for c, i in zip(_TREND, trend_at):
                out[f"{c}_trend"].append(min(max(week[i] / (before[i] + 0.5), 0.0), 100.0))
            out["prev7_max_unsup"].append(h[-7:, -1].max() if len(h) else 0.0)
            out["prev14_high_days"].append(float((h[-14:, -1] > 0.99).sum()))
            out["history_days"].append(float(self.days_seen.get(u, 0)))
            past.append(tuple(now))
            self.days_seen[u] = self.days_seen.get(u, 0) + 1
        for c, v in out.items():
            df[c] = v

    def _finish_day(self, day, usb_hours, odd_hours) -> None:
        for (u, p), n in self.t_logons.items():
            owners = self.pc_user.setdefault(p, {})
            owners[u] = owners.get(u, 0) + n
            self.pc_total[p] = self.pc_total.get(p, 0) + n
        cut = (day + 1) * 24 - 2
        keep = lambda hours: {h for h in hours if h >= cut}
        self.late_hours = {u: (keep(usb_hours.get(u, ())), keep(odd_hours.get(u, ()))) for u in usb_hours.keys() | odd_hours.keys()}
        self.late_hours = {u: v for u, v in self.late_hours.items() if v[0] or v[1]}
        self.closed_through, self.day = day, None
        self._new_day()


def reasons(r: dict) -> list[str]:
    """Plain statements about what stood out that day (facts from the features, not a model attribution)."""
    n = lambda k: int(r.get(k, 0))
    out = []
    if n("seq_usb_rareweb"):
        out.append("Visited a rarely used site within three hours of connecting a USB drive")
    if n("web_rare_domains"):
        out.append(f"Visited {n('web_rare_domains')} site(s) that almost nobody else in the company uses")
    if n("files"):
        out.append(f"Copied {n('files')} file(s) to a USB drive" + (f", {n('files_exe')} of them programs" if n("files_exe") else ""))
    if n("usb") and r.get("usb_rarity", 0) > 3:
        out.append(f"Connected a USB drive {n('usb')} time(s), which is unusual for this person")
    if r.get("att_ext_self", 0) > 3:
        out.append(f"Sent {n('att_ext')} attachment(s) outside the company, far above this person's normal level")
    if n("att_ext_others_pc") or n("files_others_pc"):
        out.append("Sent attachments or copied files from a colleague's PC")
    elif n("new_pc"):
        out.append(f"Logged on to {n('new_pc')} new PC(s)")
    if n("off_logons") and r.get("hour_rarity", 0) > _ODD_HOUR:
        out.append("Logged on at an hour that is unusual for this person")
    return out[:4]


# ─────────────────────────────────────────────────────────────────────────────
# Process-wide scorer (shared by uploads and the streaming endpoints)
# ─────────────────────────────────────────────────────────────────────────────
_scorer = None
_scorer_lock = threading.Lock()


def _state_path() -> str:
    return os.getenv("BEHAVIORGUARD_E10_STATE", os.path.join(_ROOT, "data", "e10_state", "state.pkl"))


def get_scorer() -> E10Scorer:
    global _scorer
    if _scorer is None:
        with _scorer_lock:
            if _scorer is None:
                path = _state_path()
                if os.path.exists(path):
                    with open(path, "rb") as fh:
                        _scorer = pickle.load(fh)
                    logger.info("E10 scorer state loaded from %s", path)
                else:
                    _scorer = E10Scorer()
    return _scorer


def save_scorer() -> None:
    if _scorer is not None:
        _scorer.save(_state_path())


def discard_unsaved() -> None:
    """Drop in-memory changes after a failed write, so the next call restarts from the last saved state."""
    global _scorer
    with _scorer_lock:
        _scorer = None
