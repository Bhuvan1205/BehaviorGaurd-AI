"""E10 as the app runs it: the app's own E9 build (scikit-learn 1.3.2), frozen percentile references and a fixed alert line,
instead of ranks over the whole test period. Usage: e10_app_eval.py WORK_DIR OUT_DIR
WORK_DIR needs d??.parquet (user-days) and a??.parquet (app E9 window scores).
Writes OUT_DIR/e10_ranker.npz (plain arrays, no pickle), metadata.json and WORK_DIR/e10_app_report.json."""
import sys, os, json, hashlib; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e10_lib import *
W, OUT = sys.argv[1:3]; os.makedirs(OUT, exist_ok=True); ch = json.load(open(f"{W}/e10_choice.json"))
Q = np.r_[np.linspace(0, 0.95, 951), np.linspace(0.95, 1, 5001)[1:]]  # finer grid where the alert line sits

def app_load(k):
    d = load(f"{W}/d{k}.parquet"); a = pd.read_parquet(f"{W}/a{k}.parquet"); a["day"] = a.window.dt.floor("D")
    m = a.groupby(["user", "day"])[["if_r", "v3_r", "e9_unsup"]].max()
    d = d.drop(columns=["if_r", "v3_r", "e9_unsup"]).join(m, on=["user", "day"]); d[["if_r", "v3_r", "e9_unsup"]] = d[["if_r", "v3_r", "e9_unsup"]].fillna(0)
    p = d.groupby("user").e9_unsup.shift(1); g = p.groupby(d.user)
    d["prev7_max_unsup"] = g.rolling(7, min_periods=1).max().droplevel(0).fillna(0)
    d["prev14_high_days"] = (d.e9_unsup > 0.99).astype(float).groupby(d.user).shift(1).groupby(d.user).rolling(14, min_periods=1).sum().droplevel(0).fillna(0)
    return d
ref = lambda v: np.quantile(v, Q)
rank = lambda v, r: Q[np.clip(np.searchsorted(r, v, side="right") - 1, 0, len(Q) - 1)]
fuse = lambda r, u, R, U: np.maximum(rank(r, R), rank(u, U))
def line_for(s, d, b): return float(np.sort(s)[::-1][n_alerts(d, b)])  # alert when score > this
def at_line(d, s, t):
    y = d.y_any.values; f = s > t; c = pd.Series(f[y]).groupby(d.incident.values[y]).any(); D, U = d.day.nunique(), d.user.nunique()
    o = dict(alerts=int(f.sum()), alerts_per_day_per_1000=f.sum() / D / U * 1000, real=int((f & y).sum()), false=int((f & ~y).sum()), recall=float(f[y].mean()),
             precision=float(y[f].mean()), false_alarm_share=float(1 - y[f].mean()), false_positive_rate=float(f[~y].mean()), insiders=f"{int(c.sum())}/{len(c)}")
    B = boot_draws(boot_table(d, s, y, {0: f}), 2000); o["recall_ci95"] = np.nanpercentile(B.tp0 / B.y, [2.5, 97.5]).round(4).tolist(); o["precision_ci95"] = np.nanpercentile(B.tp0 / B.f0, [2.5, 97.5]).round(4).tolist()
    return o
show = lambda n, o: print(f"{n:22s} alerts/day/1000 {o['alerts_per_day_per_1000']:6.1f} recall {o['recall']:.3f} {o['recall_ci95']} precision {o['precision']:.4f} false share {o['false_alarm_share']:.4f} fpr {o['false_positive_rate']:.5f} insiders {o['insiders']}", flush=True)

rep = {}; d42, d52 = app_load(42), app_load(52)
part = d52.user.map(pd.read_csv(f"{W}/e9_split_r52.csv").set_index("user").part).values
va, te = d52[part == "val"].reset_index(drop=True), d52[part == "test"].reset_index(drop=True)
# A: train r4.2, references and alert lines from the validation half, test on the held-out half
m = fit(d42, ALL, **ch["params"]); rv, rt = m(va), m(te); R, U = ref(rv), ref(va.e9_unsup); sv, st = fuse(rv, va.e9_unsup, R, U), fuse(rt, te.e9_unsup, R, U)
e = evaluate(te, np.maximum(pct(rt), pct(te.e9_unsup)), budgets=[5, 10]); rep["A_ranked_like_published"] = {k: v for k, v in e.items() if "scenario" not in k}
print("ranked over the test period: recall@5", round(e["recall@5"], 4), "precision@5", round(e["precision@5"], 4), "AUC", round(e["roc_auc"], 4))
rep["A_fixed_line"] = {}
for b in (1, 2, 5, 10, 20, 50): rep["A_fixed_line"][b] = o = at_line(te, st, line_for(sv, va, b)); show(f"A fixed line, {b}/day", o)
# release model: r4.2 + r5.2, references from 5-fold out-of-fold scores
D = pd.concat([d42, d52], ignore_index=True); D["u"] = D.release.astype(str) + D.user; us = np.random.default_rng(5).permutation(D.u.unique()); fold = D.u.map({u: i % 5 for i, u in enumerate(us)}).values
o = np.zeros(len(D))
for k in range(5): o[fold == k] = fit(D[fold != k].reset_index(drop=True), ALL, **ch["params"])(D[fold == k])
R, U = ref(o), ref(D.e9_unsup); s = fuse(o, D.e9_unsup, R, U)
nd = d42.day.nunique() * d42.user.nunique() + d52.day.nunique() * d52.user.nunique()
lines = {str(b): float(np.sort(s)[::-1][round(b * nd / 1000)]) for b in BUDGETS}; print("alert lines", lines)
f = fit(D, ALL, **ch["params"]); ms = [c.cell_contents for c in f.__closure__ if isinstance(c.cell_contents, list) and hasattr(c.cell_contents[0], "predict")][0]
rep["B_fixed_line"] = {}; P = {b: [] for b in ("1", "2", "5", "10", "20", "50")}
for k in (41, 51, 62):
    d = app_load(k); d["incident"] = d.release.astype(str) + d.incident.astype(str); d["user"] = d.release.astype(str) + d.user; t = fuse(f(d), d.e9_unsup, R, U)
    for b in P:
        x = t > lines[b]; y = d.y_any.values; P[b].append((d.day.nunique() * d.user.nunique(), x.sum(), (x & y).sum(), y.sum(), (~y).sum(), set(d.incident[x & y]), set(d.incident[y])))
        if b in ("5", "10"): z = at_line(d, t, lines[b]); rep["B_fixed_line"][f"r{k/10}@{b}"] = z; show(f"B r{k/10}, {b}/day", z)
    del d
for b, v in P.items():
    n, a, tp, y, neg = (sum(q[i] for q in v) for i in range(5)); z = dict(alerts_per_day_per_1000=a / n * 1000, alerts=int(a), real=int(tp), recall=tp / y, precision=tp / a, false_alarm_share=1 - tp / a, false_positive_rate=(a - tp) / neg, insiders=f"{sum(len(q[5]) for q in v)}/{sum(len(q[6]) for q in v)}")
    rep["B_fixed_line"][f"pooled@{b}"] = z; print("B pooled", b, {i: round(j, 5) if isinstance(j, float) else j for i, j in z.items()})
# export the trees as plain arrays
A = {"feature": [], "threshold": [], "left": [], "right": [], "leaf": [], "value": []}; roots = []; base = []; n = 0
for m in ms:
    base.append(float(m._baseline_prediction.ravel()[0]))
    for it in m._predictors:
        nd_ = it[0].nodes; roots.append(n); A["feature"].append(nd_["feature_idx"]); A["threshold"].append(nd_["num_threshold"]); A["left"].append(nd_["left"].astype(np.int32) + n); A["right"].append(nd_["right"].astype(np.int32) + n)
        A["leaf"].append(nd_["is_leaf"].astype(bool)); A["value"].append(nd_["value"]); n += len(nd_)
arr = {k: np.concatenate(v) for k, v in A.items()}; arr["feature"] = arr["feature"].astype(np.int32)
np.savez_compressed(f"{OUT}/e10_ranker.npz", roots=np.array(roots, np.int32), baseline=np.array(base).mean(), n_models=len(ms), ref_q=Q, ref_ranker=R, ref_unsup=U, **arr)
json.dump({"name": "BehaviorGuard E10 user-day ranker (app build)", "frozen": "2026-12-22", "trained_on": "CERT r4.2 + r5.2 user-days, with the app's E9 build (scikit-learn 1.3.2)", "features": ALL,
  "score": "max(rank of ranker, rank of E9 unsupervised day score), ranks against frozen references", "alert_lines": lines, "budget_unit": "user-day alerts per day per 1,000 users",
  "sha256": hashlib.sha256(open(f"{OUT}/e10_ranker.npz", "rb").read()).hexdigest()}, open(f"{OUT}/metadata.json", "w"), indent=1)
x = D.sample(3000, random_state=1); x.assign(expected=f(x), final=fuse(f(x), x.e9_unsup, R, U)).to_parquet(f"{W}/e10_app_sample.parquet")
json.dump(rep, open(f"{W}/e10_app_report.json", "w"), indent=1, default=float); print(os.path.getsize(f"{OUT}/e10_ranker.npz") // 1024, "KB")
