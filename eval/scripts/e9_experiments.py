"""E9 step 3: compare combiners on validation using cached scores (train = r4.2, val = r5.2 half A).
Usage: e9_experiments.py WORK_DIR
Combiners (all thresholds = training-score quantiles at fixed alert budgets):
  - single detectors, the frozen r6.2 IF, night rule, random
  - unsupervised rank-average of IF/HDBSCAN/V3 (weights tuned on validation)
  - learned combiner ("stacker"): trained on r4.2 labels only over the detector ranks + causal features,
    each insider's malicious windows weighted to sum to 1 so no single insider dominates; tuned on validation.
"""
import sys, json, numpy as np, pandas as pd
from sklearn.metrics import roc_auc_score, average_precision_score
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.preprocessing import StandardScaler
W = sys.argv[1]
APP = ["z_logon", "z_pcs", "logon_deviation", "device_deviation", "device_ratio", "burst_score",
       "hour_deviation", "session_gap", "logon_logoff_ratio", "night_activity_flag"]
NEW = ["new_pc_logons", "foreign_pc", "hour_rarity", "weekend_rarity", "usb_connects", "usb_rarity", "usb_day_burst", "usb_offhours"]
BUD = [0.01, 0.02, 0.05, 0.10]
tr = pd.read_parquet(f"{W}/r42.parquet"); r5 = pd.read_parquet(f"{W}/r52.parquet")
part = r5.user.map(pd.read_csv(f"{W}/e9_split_r52.csv").set_index("user").part)
va = r5[part.values == "val"].reset_index(drop=True); del r5
S = {"train": dict(np.load(f"{W}/e9_scores_train.npz")), "val": dict(np.load(f"{W}/e9_scores_val.npz"))}

def ecdf(ref):
    srt = np.sort(ref); return lambda x: np.searchsorted(srt, x, side="right") / len(srt)
def thr(train_s): return {b: float(np.quantile(train_s, 1 - b)) for b in BUD}
def summary(d, s, th):
    y = d.y_obs.values; r = {"auc": roc_auc_score(y, s), "ap": average_precision_score(y, s)}
    for b, t in th.items():
        f = s > t; r[f"r{b:.0%}"] = f[y].mean()
        pos = pd.Series(f[y]).groupby(d.user.values[y]).any(); r[f"ins{b:.0%}"] = f"{pos.sum()}/{len(pos)}"
    # user level: rank users by their 3 highest window scores (mean); insiders among the top 5% / 10% of users
    top3 = pd.Series(s).groupby(d.user.values).apply(lambda x: np.sort(x.values)[-3:].mean())
    ins = set(d.user[d.scn_user.notna()]); ranked = top3.sort_values(ascending=False).index
    for k in [0.05, 0.10]: r[f"usertop{k:.0%}"] = f"{len(ins & set(ranked[:int(k * len(ranked))]))}/{len(ins)}"
    f = s > th[0.05]
    r["scn@5%"] = {int(k): round(float(f[y & (d.scn_obs.values == k)].mean()), 2) for k in sorted(d.scn_obs.dropna().unique())}
    return r

rows = {}
for name in S["val"]:
    if name in ("HDB_app", "HDB_ext"): continue
    rows[name] = summary(va, S["val"][name], thr(S["train"][name]))

# rank features relative to training distribution
R = {k: {} for k in S}
for m in ["IF_ext", "HDB_ext", "V3_ext", "IF_app", "V3_app"]:
    F = ecdf(S["train"][m])
    for k in S: R[k][m] = F(S[k][m])
for w in [(0.5, 0, 0.5), (0.7, 0, 0.3), (0.3, 0, 0.7), (0.4, 0.2, 0.4)]:
    h = {k: w[0] * R[k]["IF_ext"] + w[1] * R[k]["HDB_ext"] + w[2] * R[k]["V3_ext"] for k in S}
    rows[f"rankavg_ext {w}"] = summary(va, h["val"], thr(h["train"]))

# learned combiner trained on r4.2 labels
def X(d, k):
    return np.column_stack([R[k]["IF_ext"], R[k]["HDB_ext"], R[k]["V3_ext"]] + [d[f].values for f in NEW + APP])
ytr = tr.y_obs.values
wpos = tr.groupby("user").y_obs.transform("sum").values
sw = np.where(ytr, 1.0 / np.maximum(wpos, 1), 0.0)
sw[ytr] *= (~ytr).sum() / ytr.sum() / 50 * (ytr.sum() / sw[ytr].sum())  # positives total weight ~ negatives/50
sw[~ytr] = 1.0
Xtr, Xva = X(tr, "train"), X(va, "val")
stk = {}
sc = StandardScaler().fit(Xtr)
lr = LogisticRegression(C=0.1, max_iter=2000).fit(sc.transform(Xtr), ytr, sample_weight=sw)
stk["stack_logreg"] = (lr.decision_function(sc.transform(Xtr)), lr.decision_function(sc.transform(Xva)))
for depth, it in [(3, 200), (4, 300)]:
    gb = HistGradientBoostingClassifier(max_depth=depth, max_iter=it, learning_rate=0.05, l2_regularization=1.0,
                                        min_samples_leaf=200, random_state=42).fit(Xtr, ytr, sample_weight=sw)
    stk[f"stack_gbm_d{depth}"] = (gb.predict_proba(Xtr)[:, 1], gb.predict_proba(Xva)[:, 1])
# unsupervised + learned blend: guards scenarios absent from training (r5.2 scenario 4)
for name in list(stk):
    a_tr, a_va = stk[name]; F = ecdf(a_tr)
    stk[name + "+IF_ext"] = (0.5 * F(a_tr) + 0.5 * R["train"]["IF_ext"], 0.5 * F(a_va) + 0.5 * R["val"]["IF_ext"])
# blends of the learned combiner with the unsupervised hybrid (covers attack types missing from training)
F1 = ecdf(stk["stack_gbm_d3"][0]); g_tr, g_va = F1(stk["stack_gbm_d3"][0]), F1(stk["stack_gbm_d3"][1])
u_tr = 0.3 * R["train"]["IF_ext"] + 0.7 * R["train"]["V3_ext"]; u_va = 0.3 * R["val"]["IF_ext"] + 0.7 * R["val"]["V3_ext"]
F2 = ecdf(u_tr); u_tr, u_va = F2(u_tr), F2(u_va)
for a in [0.5, 0.7]:
    stk[f"gbm_d3 {a} + unsup {1 - a:.1f}"] = (a * g_tr + (1 - a) * u_tr, a * g_va + (1 - a) * u_va)
stk["max(gbm_d3, unsup)"] = (np.maximum(g_tr, u_tr), np.maximum(g_va, u_va))
for name, (a_tr, a_va) in stk.items(): rows[name] = summary(va, a_va, thr(a_tr))
rng = np.random.default_rng(0)
hj = {k: S[k]["HDB_ext"] + 1e-6 * rng.random(len(S[k]["HDB_ext"])) for k in S}
rows["HDB_ext (random tie-break)"] = summary(va, hj["val"], thr(hj["train"]))
if "coef" not in rows: print("logreg coefs", dict(zip(["IF", "HDB", "V3"] + NEW + APP, np.round(lr.coef_[0], 2))))

df = pd.DataFrame(rows).T
print(df.to_string())
df.to_csv(f"{W}/e9_val_experiments.csv")
