"""E9b: group window scores into one alert per user-day, to cut analyst workload.
Usage: e9b_userday.py WORK_DIR val     # compare grouping rules on validation (choices only)
       e9b_userday.py WORK_DIR test    # score the chosen rule once on the test half (refuses a second run)

The window model is the frozen E9 final model (e9_final_test.py), rebuilt exactly (same data, seeds and settings).
A user-day is positive when it holds a malicious logon or USB event (observable); "any" also counts email/web/file days.
Alert budget = user-day alerts per day per 1,000 users; the threshold for each budget is set on r4.2 training user-days.
"""
import sys, os, json, numpy as np, pandas as pd
from sklearn.metrics import roc_auc_score, average_precision_score
from sklearn.ensemble import HistGradientBoostingClassifier
W, MODE = sys.argv[1:3]
APP = ["z_logon", "z_pcs", "logon_deviation", "device_deviation", "device_ratio", "burst_score",
       "hour_deviation", "session_gap", "logon_logoff_ratio", "night_activity_flag"]
NEW = ["new_pc_logons", "foreign_pc", "hour_rarity", "weekend_rarity", "usb_connects", "usb_rarity", "usb_day_burst", "usb_offhours"]
BUDGETS = [2, 5, 10, 20, 50, 100]  # user-day alerts per day per 1,000 users
CHOICE = f"{W}/e9b_choice.json"; OUTJ = f"{W}/e9b_test_report.json"

tr = pd.read_parquet(f"{W}/r42.parquet"); r5 = pd.read_parquet(f"{W}/r52.parquet")
part = r5.user.map(pd.read_csv(f"{W}/e9_split_r52.csv").set_index("user").part)
D = {"train": tr, "val": r5[part.values == "val"].reset_index(drop=True), "test": r5[part.values == "test"].reset_index(drop=True)}
del r5
S = {k: dict(np.load(f"{W}/e9_scores_{k}.npz")) for k in D}
def ecdf(ref):
    srt = np.sort(ref); return lambda x: np.searchsorted(srt, x, side="right") / len(srt)
R = {k: {} for k in S}
for m in ["IF_ext", "HDB_ext", "V3_ext"]:
    F = ecdf(S["train"][m])
    for k in S: R[k][m] = F(S[k][m])
def X(k): return np.column_stack([R[k]["IF_ext"], R[k]["HDB_ext"], R[k]["V3_ext"]] + [D[k][f].values for f in NEW + APP])
ytr = tr.y_obs.values; wpos = tr.groupby("user").y_obs.transform("sum").values
sw = np.where(ytr, 1.0 / np.maximum(wpos, 1), 0.0)
sw[ytr] *= (~ytr).sum() / ytr.sum() / 50 * (ytr.sum() / sw[ytr].sum()); sw[~ytr] = 1.0
gb = HistGradientBoostingClassifier(max_depth=3, max_iter=200, learning_rate=0.05, l2_regularization=1.0,
                                    min_samples_leaf=200, random_state=42).fit(X("train"), ytr, sample_weight=sw)
evalsets = ["train", MODE]
g = {k: gb.predict_proba(X(k))[:, 1] for k in evalsets}
Fg = ecdf(g["train"]); u = {k: 0.3 * R[k]["IF_ext"] + 0.7 * R[k]["V3_ext"] for k in evalsets}; Fu = ecdf(u["train"])
for k in evalsets:
    S[k]["final_E9"] = np.maximum(Fg(g[k]), Fu(u[k])); S[k]["unsupervised_IF_V3_E9"] = Fu(u[k])

print("window-level check, final_E9 ROC-AUC on", MODE, round(roc_auc_score(D[MODE].y_obs, S[MODE]["final_E9"]), 4), flush=True)
def userdays(k, model):
    d = D[k]; s = ecdf(S["train"][model])(S[k][model])  # window score as a training rank (0..1)
    hi = s > 0.95
    t = pd.DataFrame({"user": d.user.values, "day": d.day.values, "s": s, "hi": hi, "y_obs": d.y_obs.values,
                      "y_any": d.y_day.values, "scn": d.scn_user.values})
    a = t.groupby(["user", "day"]).agg(mx=("s", "max"), n_hi=("hi", "sum"), y_obs=("y_obs", "any"), y_any=("y_any", "any"), scn=("scn", "first"))
    top2 = t.sort_values("s", ascending=False).groupby(["user", "day"]).s.apply(lambda x: x.iloc[:2].mean())
    a["top2"] = top2.reindex(a.index).values
    a = a.reset_index()
    if model == "final_E9":  # day-level aggregates for the learned day combiner
        t2 = pd.DataFrame({"user": d.user.values, "day": d.day.values, "ifr": R[k]["IF_ext"], "v3r": R[k]["V3_ext"],
                           "usb": d.usb_connects.values, "burst": d.usb_day_burst.values, "usbr": d.usb_rarity.values,
                           "frn": d.foreign_pc.values, "npc": d.new_pc_logons.values, "hr": d.hour_rarity.values, "lo": d.logon_count.values})
        ag = t2.groupby(["user", "day"]).agg(ifr=("ifr", "max"), v3r=("v3r", "max"), usb=("usb", "sum"), burst=("burst", "max"),
                                             usbr=("usbr", "max"), frn=("frn", "max"), npc=("npc", "sum"), hr=("hr", "max"),
                                             lo=("lo", "sum"), nwin=("lo", "size")).reset_index()
        a = a.merge(ag, on=["user", "day"], how="left")
    # grouping rules (one score per user-day)
    a["rule_max"] = a.mx
    a["rule_top2"] = a.top2
    a["rule_max_plus_count"] = a.mx + 0.02 * np.log1p(a.n_hi)
    return a

RULES = ["rule_max", "rule_top2", "rule_max_plus_count", "rule_daymodel"]
DAYF = ["mx", "top2", "n_hi", "ifr", "v3r", "usb", "burst", "usbr", "frn", "npc", "hr", "lo", "nwin"]
_daymodel = {}
def add_daymodel(a_train, a_other):
    """Learned day combiner (trained on r4.2 user-day labels, insider-balanced) maxed with rule_max ranks."""
    if "m" not in _daymodel:
        y = a_train.y_obs.values; n = a_train.groupby("user").y_obs.transform("sum").values
        w = np.where(y, 1.0 / np.maximum(n, 1), 1.0); w[y] *= (~y).sum() / 50 / w[y].sum()
        _daymodel["m"] = HistGradientBoostingClassifier(max_depth=3, max_iter=200, learning_rate=0.05, l2_regularization=1.0,
                                                        min_samples_leaf=100, random_state=42).fit(a_train[DAYF].values, y, sample_weight=w)
        ptr = _daymodel["m"].predict_proba(a_train[DAYF].values)[:, 1]
        _daymodel["Fp"] = ecdf(ptr); _daymodel["Fm"] = ecdf(a_train.rule_max.values)
    for a in (a_train, a_other):
        a["rule_daymodel"] = np.maximum(_daymodel["Fp"](_daymodel["m"].predict_proba(a[DAYF].values)[:, 1]), _daymodel["Fm"](a.rule_max.values))
def thresholds(a_train, col):
    days = a_train.day.nunique(); nu = a_train.user.nunique(); s = np.sort(a_train[col].values)[::-1]
    return {b: float(s[min(len(s) - 1, int(b * days * nu / 1000))]) for b in BUDGETS}

def evaluate(a, col, th, boot=0):
    y = a.y_obs.values; s = a[col].values; days = a.day.nunique(); nu = a.user.nunique()
    r = {"roc_auc": roc_auc_score(y, s), "pr_auc": average_precision_score(y, s), "malicious_userdays": int(y.sum())}
    ins = a[a.y_obs].groupby("user")
    first_mal = ins.day.min()
    for b, t in th.items():
        f = s > t; B = str(b)
        r[f"alerts_per_day_per_1000@{B}"] = f.sum() / days / nu * 1000
        r[f"recall_obs@{B}"] = f[y].mean(); r[f"recall_any@{B}"] = f[a.y_any.values].mean()
        r[f"precision@{B}"] = y[f].mean() if f.any() else 0.0
        caught = a[f & y].groupby("user").day.min()
        r[f"insiders_caught@{B}"] = f"{len(caught)}/{len(first_mal)}"
        delay = (caught - first_mal.reindex(caught.index)).dt.days
        r[f"median_days_to_first_alert@{B}"] = float(delay.median()) if len(delay) else None
        r[f"users_ever_alerted@{B}"] = f"{a.user[f].nunique()}/{nu}"
        r[f"scenario_recall@{B}"] = {int(k): round(float(f[y & (a.scn.values == k)].mean()), 3) for k in sorted(a.scn[a.y_obs].dropna().unique())}
    if boot:
        rng = np.random.default_rng(2026); gi = a.groupby("user").indices; users = np.array(list(gi)); bs = {}
        for _ in range(boot):
            ix = np.concatenate([gi[x] for x in rng.choice(users, len(users))]); yy = y[ix]; ss = s[ix]
            bs.setdefault("roc_auc", []).append(roc_auc_score(yy, ss))
            for b, t in th.items():
                bs.setdefault(f"recall_obs@{b}", []).append((ss[yy] > t).mean())
                bs.setdefault(f"precision@{b}", []).append(yy[ss > t].mean() if (ss > t).any() else 0)
        for k2, v in bs.items(): r[k2 + "_ci95"] = [round(float(x), 3) for x in np.percentile(v, [2.5, 97.5])]
    return r

MODELS = ["final_E9", "unsupervised_IF_V3_E9", "IF_ext", "IF_app", "frozen_IF_r62", "night_rule", "random"]
if MODE == "val":
    res = {}
    for m in MODELS:
        atr, ava = userdays("train", m), userdays("val", m)
        if m == "final_E9": add_daymodel(atr, ava)
        for rule in (RULES if m == "final_E9" else ["rule_max"]):
            th = thresholds(atr, rule); res[f"{m}|{rule}"] = evaluate(ava, rule, th)
            v = res[f"{m}|{rule}"]
            print(f"{m:24s} {rule:20s} AUC {v['roc_auc']:.3f} " + " ".join(f"@{b}:{v[f'recall_obs@{b}']:.2f}/{v[f'alerts_per_day_per_1000@{b}']:.1f}" for b in BUDGETS), flush=True)
    best = max(RULES, key=lambda r: np.mean([res[f"final_E9|{r}"][f"recall_obs@{b}"] for b in BUDGETS]))
    json.dump({"rule": best}, open(CHOICE, "w")); json.dump(res, open(f"{W}/e9b_val_report.json", "w"), indent=1, default=float)
    print("chosen rule", best)
if MODE == "test":
    assert not os.path.exists(OUTJ), "the test half has already been scored for E9b"
    rule = json.load(open(CHOICE))["rule"]; res = {}
    for m in MODELS:
        atr, ate = userdays("train", m), userdays("test", m)
        if m == "final_E9": add_daymodel(atr, ate)
        col = rule if m == "final_E9" else "rule_max"
        res[m] = evaluate(ate, col, thresholds(atr, col), boot=300); res[m]["rule"] = col
        v = res[m]; print(f"{m:24s} AUC {v['roc_auc']:.3f} " + " ".join(f"@{b}:{v[f'recall_obs@{b}']:.2f}" for b in BUDGETS), flush=True)
    json.dump(res, open(OUTJ, "w"), indent=1, default=float)
