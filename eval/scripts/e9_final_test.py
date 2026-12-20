"""E9 step 4: the chosen model, frozen, evaluated ONCE on the sealed r5.2 test half.
Usage: e9_final_test.py WORK_DIR

Chosen on validation (e9_experiments.py) before this script was run:
  unsupervised hybrid  U = rank(0.3 * rank(IF_ext) + 0.7 * rank(V3_ext))
  learned combiner     G = rank(HistGradientBoosting depth 3, trained on r4.2 labels only, insider-balanced weights)
  final score          max(U, G)    (an alert fires if either part ranks the window highly)
Ranks are relative to the r4.2 training scores; alert thresholds are r4.2 score quantiles for 1/2/5/10% budgets.
"""
import sys, os, json, numpy as np, pandas as pd
from sklearn.metrics import roc_auc_score, average_precision_score
from sklearn.ensemble import HistGradientBoostingClassifier
W = sys.argv[1]
OUTJ = f"{W}/e9_test_report.json"
assert not os.path.exists(OUTJ), "the sealed test has already been evaluated once"
APP = ["z_logon", "z_pcs", "logon_deviation", "device_deviation", "device_ratio", "burst_score",
       "hour_deviation", "session_gap", "logon_logoff_ratio", "night_activity_flag"]
NEW = ["new_pc_logons", "foreign_pc", "hour_rarity", "weekend_rarity", "usb_connects", "usb_rarity", "usb_day_burst", "usb_offhours"]
BUD = [0.01, 0.02, 0.05, 0.10]
tr = pd.read_parquet(f"{W}/r42.parquet"); r5 = pd.read_parquet(f"{W}/r52.parquet")
part = r5.user.map(pd.read_csv(f"{W}/e9_split_r52.csv").set_index("user").part)
sets = {"val": r5[part.values == "val"].reset_index(drop=True), "test": r5[part.values == "test"].reset_index(drop=True)}
del r5
S = {k: dict(np.load(f"{W}/e9_scores_{k}.npz")) for k in ["train", "val", "test"]}
def ecdf(ref):
    srt = np.sort(ref); return lambda x: np.searchsorted(srt, x, side="right") / len(srt)
R = {k: {} for k in S}
for m in ["IF_ext", "HDB_ext", "V3_ext"]:
    F = ecdf(S["train"][m])
    for k in S: R[k][m] = F(S[k][m])
def X(d, k): return np.column_stack([R[k]["IF_ext"], R[k]["HDB_ext"], R[k]["V3_ext"]] + [d[f].values for f in NEW + APP])
ytr = tr.y_obs.values; wpos = tr.groupby("user").y_obs.transform("sum").values
sw = np.where(ytr, 1.0 / np.maximum(wpos, 1), 0.0)
sw[ytr] *= (~ytr).sum() / ytr.sum() / 50 * (ytr.sum() / sw[ytr].sum()); sw[~ytr] = 1.0
gb = HistGradientBoostingClassifier(max_depth=3, max_iter=200, learning_rate=0.05, l2_regularization=1.0,
                                    min_samples_leaf=200, random_state=42).fit(X(tr, "train"), ytr, sample_weight=sw)
g = {k: gb.predict_proba(X(d, k))[:, 1] for k, d in [("train", tr), ("val", sets["val"]), ("test", sets["test"])]}
Fg = ecdf(g["train"]); u = {k: 0.3 * R[k]["IF_ext"] + 0.7 * R[k]["V3_ext"] for k in S}; Fu = ecdf(u["train"])
for k in S:
    S[k]["final_E9"] = np.maximum(Fg(g[k]), Fu(u[k]))
    S[k]["unsupervised_IF_V3_E9"] = Fu(u[k])
    S[k]["paper_OR_maxrank"] = None
# paper OR flag (IF top 6% OR HDBSCAN noise) with the frozen r6.2 IF and the frozen HDBSCAN, as a reference score
for k in S:
    S[k]["paper_OR_maxrank"] = np.maximum(ecdf(S["train"]["IF_app"])(S[k]["IF_app"]), ecdf(S["train"]["HDB_app"])(S[k]["HDB_app"]))

def evaluate(d, s, s_train, boot):
    th = {b: float(np.quantile(s_train, 1 - b)) for b in BUD}
    y = d.y_obs.values; r = {"roc_auc": roc_auc_score(y, s), "pr_auc": average_precision_score(y, s), "prevalence": y.mean()}
    days = d.day.nunique(); nu = d.user.nunique(); ins = set(d.user[d.scn_user.notna()])
    for b, t in th.items():
        f = s > t; B = f"{b:.0%}"
        r[f"recall@{B}"] = f[y].mean(); r[f"flag_rate@{B}"] = f.mean(); r[f"precision@{B}"] = y[f].mean() if f.any() else 0.0
        r[f"alerts_per_day_per_1000_users@{B}"] = f.sum() / days / nu * 1000
        pos = pd.Series(f[y]).groupby(d.user.values[y]).any(); r[f"insiders_with_a_flagged_malicious_window@{B}"] = f"{int(pos.sum())}/{len(pos)}"
        dd = pd.DataFrame({"u": d.user.values, "day": d.day.values, "f": f, "y": d.y_day.values}).groupby(["u", "day"]).max()
        r[f"malicious_userday_recall@{B}"] = dd.f[dd.y].mean()
        r[f"users_ever_flagged@{B}"] = f"{d.user[f].nunique()}/{nu}"
        sc = d.scn_obs.values
        r[f"per_scenario_recall@{B}"] = {int(k): round(float(f[y & (sc == k)].mean()), 3) for k in sorted(d.scn_obs.dropna().unique())}
    top3 = pd.Series(s).groupby(d.user.values).apply(lambda x: np.sort(x.values)[-3:].mean()).sort_values(ascending=False)
    for k in [0.05, 0.10]: r[f"insiders_in_top{k:.0%}_users"] = f"{len(ins & set(top3.index[:int(k * nu)]))}/{len(ins)}"
    if boot:
        rng = np.random.default_rng(2026); gi = d.groupby("user").indices; users = np.array(list(gi)); bs = {}
        for _ in range(boot):
            ix = np.concatenate([gi[x] for x in rng.choice(users, len(users))]); yy = y[ix]; ss = s[ix]
            bs.setdefault("roc_auc", []).append(roc_auc_score(yy, ss))
            for b, t in th.items(): bs.setdefault(f"recall@{b:.0%}", []).append((ss[yy] > t).mean())
        for k2, v in bs.items(): r[k2 + "_ci95"] = [round(float(x), 3) for x in np.percentile(v, [2.5, 97.5])]
    return r

MODELS = ["final_E9", "unsupervised_IF_V3_E9", "IF_ext", "V3_ext", "IF_app", "V3_app", "HDB_ext", "paper_OR_maxrank", "frozen_IF_r62", "night_rule", "random"]
rep = {"val": {}, "test": {}}
for k in ["val", "test"]:
    for m in MODELS:
        rep[k][m] = evaluate(sets[k], S[k][m], S["train"][m], boot=300 if k == "test" else 0)
        print(k, m, "AUC", round(rep[k][m]["roc_auc"], 3), "recall@5%", round(rep[k][m]["recall@5%"], 3), "recall@10%", round(rep[k][m]["recall@10%"], 3), flush=True)
json.dump(rep, open(OUTJ, "w"), indent=1, default=float)
print("saved", OUTJ)
