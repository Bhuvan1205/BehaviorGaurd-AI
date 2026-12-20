"""E9 step 2: train on r4.2, tune on the r5.2 validation half, test once on the sealed r5.2 half.

Usage:
  e9_train_eval.py fit   WORK_DIR           # split, fit models on r4.2, score, tune weights on validation
  e9_train_eval.py test  WORK_DIR                    # evaluate the sealed test half once, with the frozen choices

Architecture kept from the app/paper: global Isolation Forest, HDBSCAN per shift x role group with the
V6 risk formula, V3 (KMeans user profiles per shift + per-cluster IF), and a hybrid of the three.
Changes: new causal features (e9_prep.py), models fitted once and frozen (HDBSCAN uses approximate_predict
instead of refitting per batch), the OR hybrid replaced by a weighted rank-average whose weights are tuned on
validation only, and alert thresholds set as score quantiles of the unlabeled training data (alert budget),
never from test labels.
"""
import sys, os, json, pickle, time, warnings
import numpy as np, pandas as pd
import hdbscan
from sklearn.preprocessing import StandardScaler, RobustScaler
from sklearn.ensemble import IsolationForest
from sklearn.cluster import KMeans
from sklearn.metrics import roc_auc_score, average_precision_score
warnings.filterwarnings("ignore")

MODE, WORK = sys.argv[1], sys.argv[2]
t0 = time.time()
def log(*a): print(f"[{round(time.time() - t0)}s]", *a, flush=True)

APP = ["z_logon", "z_pcs", "logon_deviation", "device_deviation", "device_ratio", "burst_score",
       "hour_deviation", "session_gap", "logon_logoff_ratio", "night_activity_flag"]
NEW = ["new_pc_logons", "foreign_pc", "hour_rarity", "weekend_rarity", "usb_connects", "usb_rarity", "usb_day_burst", "usb_offhours"]
EXT = APP + NEW
V3_BASE = ["logon_count", "logoff_count", "unique_pcs", "z_logon", "z_pcs"]
BUDGETS = [0.01, 0.02, 0.05, 0.10]
SEED = 2026

def shift6(h): return np.select([(h >= 9) & (h <= 16), (h >= 17) & (h <= 21)], ["day", "evening"], "night")
def shift3(h): return np.select([(h >= 9) & (h <= 16), (h >= 17) & (h <= 21)], ["day", "evening"], "night")  # V3 uses 22-8 as night; same cut here

# ---------------------------------------------------------------- models
class IFModel:
    def __init__(s, feats): s.f = feats
    def fit(s, d):
        s.sc = StandardScaler().fit(d[s.f].values)
        s.m = IsolationForest(n_estimators=200, max_samples=256, random_state=42, n_jobs=-1).fit(s.sc.transform(d[s.f].values))
        return s
    def score(s, d): return -s.m.decision_function(s.sc.transform(d[s.f].values))

class HDBModel:
    """V6 recipe per shift x role group (min_cluster_size 50, min_samples 10), fitted once on a sample
    of the training contexts and frozen; new windows get approximate_predict labels/probabilities."""
    def __init__(s, feats, cap=40000): s.f, s.cap, s.ctx = feats, cap, {}
    def fit(s, d):
        rng = np.random.default_rng(SEED)
        for key, g in d.groupby([shift6(d.hour.values), d.role_group.values]):
            if len(g) < 60: continue
            X = g[s.f].values
            if len(X) > s.cap: X = X[rng.choice(len(X), s.cap, replace=False)]
            sc = RobustScaler().fit(X)
            c = hdbscan.HDBSCAN(min_cluster_size=50, min_samples=10, prediction_data=True, core_dist_n_jobs=4).fit(sc.transform(X))
            s.ctx[key] = (sc, c)
        return s
    def score(s, d):
        out = np.ones(len(d))  # unseen context -> treated as noise (risk 1.0), as in the app for tiny groups
        keys = pd.Series(list(zip(shift6(d.hour.values), d.role_group.values)))
        for key, idx in keys.groupby(keys).groups.items():
            if key not in s.ctx: continue
            sc, c = s.ctx[key]; idx = np.asarray(idx)
            for a in range(0, len(idx), 200000):
                part = idx[a:a + 200000]
                lab, prob = hdbscan.approximate_predict(c, sc.transform(d[s.f].values[part]))
                out[part] = np.clip((lab == -1) * 0.6 + (1 - prob) * 0.4, 0, 1)
        return out

class V3Model:
    """V3 recipe: per shift, KMeans(4) on user profiles, then an IF per user cluster.
    Profiles use only each user's first 60 days, so new users are assigned without look-ahead."""
    def __init__(s, feats): s.f, s.parts = feats, {}
    @staticmethod
    def profiles(g):
        first = g.groupby("user").window.transform("min")
        g = g[g.window < first + pd.Timedelta(days=60)]
        p = g.groupby("user").agg(a=("logon_count", "mean"), b=("logon_count", "std"), c=("logon_count", "sum"),
                                  d=("unique_pcs", "mean"), e=("unique_pcs", "std"), f=("hour", "mean"), h=("hour", "std")).fillna(0)
        p["c"] = np.log1p(p["c"]); return p
    def fit(s, d):
        for sh, g in d.groupby(shift3(d.hour.values)):
            p = s.profiles(g); ps = StandardScaler().fit(p.values)
            km = KMeans(4, random_state=42, n_init=10).fit(ps.transform(p.values))
            cl = g.user.map(pd.Series(km.labels_, index=p.index)).fillna(-1).values
            ifs = {}
            for k in range(4):
                X = g[s.f].values[cl == k]
                if len(X) >= 10: ifs[k] = IsolationForest(n_estimators=100, random_state=42, n_jobs=-1).fit(X)
            s.parts[sh] = (ps, km, ifs)
        return s
    def score(s, d):
        out = np.zeros(len(d)); sh = shift3(d.hour.values)
        for name, (ps, km, ifs) in s.parts.items():
            m = sh == name; g = d[m]
            p = s.profiles(g); lab = pd.Series(km.predict(ps.transform(p.values)), index=p.index)
            cl = g.user.map(lab).values; sc = np.zeros(len(g))
            for k, mdl in ifs.items():
                mk = cl == k
                if mk.any(): sc[mk] = -mdl.decision_function(g[s.f].values[mk])
            out[np.where(m)[0]] = sc
        return out

def ecdf(train_scores):
    srt = np.sort(train_scores)
    return lambda x: np.searchsorted(srt, x, side="right") / len(srt)

# ---------------------------------------------------------------- metrics
def recall_at(y, s, thr): f = s > thr; return f[y].mean() if y.any() else np.nan, f.mean(), (y[f].mean() if f.any() else 0)

def evaluate(d, s, thr_by_b, label="y_obs", boot=0):
    y = d[label].values; r = {"roc_auc": roc_auc_score(y, s), "pr_auc": average_precision_score(y, s)}
    ndays = d.day.nunique()
    for b, t in thr_by_b.items():
        rec, fr, prec = recall_at(y, s, t)
        r[f"recall@{b:.0%}"] = rec; r[f"flagrate@{b:.0%}"] = fr; r[f"precision@{b:.0%}"] = prec
        r[f"alerts_per_day_per_1000_users@{b:.0%}"] = (s > t).sum() / ndays / d.user.nunique() * 1000
        f = s > t
        pos = pd.DataFrame({"u": d.user.values[y], "f": f[y]}).groupby("u").f.any()
        r[f"insiders_caught@{b:.0%}"] = f"{int(pos.sum())}/{len(pos)}"
        dd = pd.DataFrame({"u": d.user.values, "day": d.day.values, "f": f, "y": d.y_day.values}).groupby(["u", "day"]).agg(f=("f", "any"), y=("y", "any"))
        r[f"userday_recall@{b:.0%}"] = dd.f[dd.y].mean()
    if boot:
        rng = np.random.default_rng(SEED); g = d.groupby("user").indices; users = np.array(list(g))
        bs = {k: [] for k in ["roc_auc"] + [f"recall@{b:.0%}" for b in thr_by_b]}
        for _ in range(boot):
            ix = np.concatenate([g[u] for u in rng.choice(users, len(users))]); yy = y[ix]; ss = s[ix]
            if not yy.any(): continue
            bs["roc_auc"].append(roc_auc_score(yy, ss))
            for b, t in thr_by_b.items(): bs[f"recall@{b:.0%}"].append((ss[yy] > t).mean())
        for k, v in bs.items(): r[k + "_ci95"] = [round(float(x), 3) for x in np.percentile(v, [2.5, 97.5])]
    return r

def per_scenario(d, s, thr):
    f = s > thr; y = d.y_obs.values
    return {int(k): round(float(f[y & (d.scn_obs.values == k)].mean()), 3) for k in sorted(d.scn_obs.dropna().unique())}

# ---------------------------------------------------------------- data and split
tr = pd.read_parquet(f"{WORK}/r42.parquet"); r5 = pd.read_parquet(f"{WORK}/r52.parquet")
split_path = f"{WORK}/e9_split_r52.csv"
if not os.path.exists(split_path):
    rng = np.random.default_rng(SEED)
    u = r5.drop_duplicates("user")[["user", "scn_user"]].fillna({"scn_user": 0}).sample(frac=1, random_state=SEED)
    u["part"] = ""
    for k, g in u.groupby("scn_user"):
        idx = g.index.values; half = len(idx) // 2 + (len(idx) % 2) * int(rng.integers(0, 2))
        u.loc[idx[:half], "part"] = "val"; u.loc[idx[half:], "part"] = "test"
    u[["user", "part"]].to_csv(split_path, index=False)
part = r5.user.map(pd.read_csv(split_path).set_index("user").part)
va = r5[part.values == "val"].reset_index(drop=True); te = r5[part.values == "test"].reset_index(drop=True)
del r5
for n, d in [("train r4.2", tr), ("val r5.2", va), ("test r5.2", te)]:
    log(n, "users", d.user.nunique(), "insiders", d[d.scn_user.notna()].user.nunique(), "windows", len(d), "positive windows", int(d.y_obs.sum()))

MODELS = {"IF_app": (IFModel, APP), "IF_ext": (IFModel, EXT), "HDB_app": (HDBModel, APP), "HDB_ext": (HDBModel, EXT),
          "V3_app": (V3Model, V3_BASE), "V3_ext": (V3Model, V3_BASE + NEW)}

if MODE == "fit":
    scores = {"train": {}, "val": {}}
    fitted = {}
    for name, (cls, feats) in MODELS.items():
        m = cls(feats).fit(tr); fitted[name] = m
        scores["train"][name] = m.score(tr); scores["val"][name] = m.score(va)
        log("fitted", name, "val AUC", round(roc_auc_score(va.y_obs, scores["val"][name]), 4))
    # the frozen release model (r6.2 causal IF, app features), as shipped
    for k, d in [("train", tr), ("val", va)]:
        scores[k]["frozen_IF_r62"] = d.frozen_IF_r62.values  # added by e9_frozen_scores.py (sklearn 1.3.2)
        scores[k]["night_rule"] = d.night_activity_flag.values + 1e-3 * d.hour_deviation.values
        scores[k]["random"] = np.random.default_rng(1).random(len(d))
    with open(f"{WORK}/e9_models.pkl", "wb") as fh: pickle.dump(fitted, fh)

    # feature-group ablation for the IF on validation
    abl = {}
    for gname, drop in {"no_pc": ["new_pc_logons", "foreign_pc"], "no_rarity": ["hour_rarity", "weekend_rarity"],
                        "no_usb": ["usb_connects", "usb_rarity", "usb_day_burst", "usb_offhours"]}.items():
        m = IFModel([f for f in EXT if f not in drop]).fit(tr); abl[gname] = roc_auc_score(va.y_obs, m.score(va))
    abl["all_new"] = roc_auc_score(va.y_obs, scores["val"]["IF_ext"]); abl["app_only"] = roc_auc_score(va.y_obs, scores["val"]["IF_app"])
    log("IF ablation (val ROC-AUC)", {k: round(v, 4) for k, v in abl.items()})

    # hybrid weights tuned on validation: maximise mean window recall over the alert budgets
    E = {k: {} for k in scores}
    for name in MODELS:
        F = ecdf(scores["train"][name])
        for k in scores: E[k][name] = F(scores[k][name])
    def hybrid(split, w, fam):
        return sum(wi * E[split][f"{m}_{fam}"] for wi, m in zip(w, ["IF", "HDB", "V3"]))
    def thr_for(train_s): return {b: float(np.quantile(train_s, 1 - b)) for b in BUDGETS}
    grid = [(a / 10, b / 10, round(1 - a / 10 - b / 10, 1)) for a in range(11) for b in range(11 - a)]
    best = {}
    for fam in ["app", "ext"]:
        res = []
        for w in grid:
            th = thr_for(hybrid("train", w, fam)); sv = hybrid("val", w, fam)
            res.append((np.mean([(sv[va.y_obs.values] > t).mean() for t in th.values()]), w))
        res.sort(reverse=True); best[fam] = res[0][1]
        log("hybrid", fam, "best weights IF/HDB/V3", res[0][1], "mean val recall", round(res[0][0], 4), "| equal weights:",
            round([r for r in res if r[1] == (0.3, 0.3, 0.4)][0][0], 4))
    # the paper's OR flag, for reference (IF top 6% OR HDBSCAN noise), applied with training thresholds
    choices = {"weights": best, "budgets": BUDGETS, "ifow": {}}
    for fam in ["app", "ext"]:
        for k in ["train", "val"]: scores[k][f"hybrid_{fam}"] = hybrid(k, best[fam], fam)
    report = {}
    for name in scores["val"]:
        th = thr_for(scores["train"][name])
        choices["ifow"][name] = th
        report[name] = evaluate(va, scores["val"][name], th, boot=100)
        report[name]["per_scenario@5%"] = per_scenario(va, scores["val"][name], th[0.05])
    json.dump(choices, open(f"{WORK}/e9_choices.json", "w"), indent=1)
    json.dump({"validation": report, "if_ablation_val_auc": abl}, open(f"{WORK}/e9_val_report.json", "w"), indent=1, default=float)
    log("saved validation report")

if MODE == "test":
    assert not os.path.exists(f"{WORK}/e9_test_report.json"), "the sealed test has already been run once"
    ch = json.load(open(f"{WORK}/e9_choices.json")); fitted = pickle.load(open(f"{WORK}/e9_models.pkl", "rb"))
    st, ss = {}, {}
    for name, m in fitted.items(): st[name] = m.score(tr); ss[name] = m.score(te)
    for k, d, dst in [("train", tr, st), ("test", te, ss)]:
        dst["frozen_IF_r62"] = d.frozen_IF_r62.values
        dst["night_rule"] = d.night_activity_flag.values + 1e-3 * d.hour_deviation.values
        dst["random"] = np.random.default_rng(1).random(len(d))
    for fam in ["app", "ext"]:
        w = ch["weights"][fam]
        st[f"hybrid_{fam}"] = sum(wi * ecdf(st[f"{m}_{fam}"])(st[f"{m}_{fam}"]) for wi, m in zip(w, ["IF", "HDB", "V3"]))
        ss[f"hybrid_{fam}"] = sum(wi * ecdf(st[f"{m}_{fam}"])(ss[f"{m}_{fam}"]) for wi, m in zip(w, ["IF", "HDB", "V3"]))
    report = {}
    for name in ss:
        th = {float(b): t for b, t in ch["ifow"][name].items()}
        report[name] = evaluate(te, ss[name], th, boot=300)
        report[name]["per_scenario@5%"] = per_scenario(te, ss[name], th[0.05])
        log(name, "test AUC", round(report[name]["roc_auc"], 4), "recall@5%", round(report[name]["recall@5%"], 3))
    json.dump({"test": report}, open(f"{WORK}/e9_test_report.json", "w"), indent=1, default=float)
    pd.DataFrame({"user": te.user, "window": te.window, "y_obs": te.y_obs, "hybrid_ext": ss["hybrid_ext"],
                  "IF_ext": ss["IF_ext"], "HDB_ext": ss["HDB_ext"], "V3_ext": ss["V3_ext"]}).to_parquet(f"{WORK}/e9_test_scores.parquet")
    log("sealed test done")
