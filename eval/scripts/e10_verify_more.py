"""Recount every other published E10, E9 and V6 number (tests A to C, both label definitions, cases caught, ROC-AUC) with separate code
and compare with the saved reports. Usage: e10_verify_more.py WORK_DIR"""
import sys, os, json; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e10_lib import load, fit, ALL
import numpy as np, pandas as pd
from scipy.stats import rankdata
W = sys.argv[1]; J = lambda f: json.load(open(f"{W}/{f}.json")); AC, B, V = J("e10_test_report_AC"), J("e10_test_report_B"), J("e10_v6_report"); n = 0; bad = []
def same(name, got, want):
    global n; n += 1
    if (got != want) if isinstance(want, str) else abs(got - want) > 1e-6: bad.append((name, got, want))
def recount(d, s, label="y_any"):
    y = d[label].to_numpy(bool); days, users = d.day.nunique(), d.user.nunique(); order = sorted(range(len(d)), key=lambda i, t=np.random.default_rng(0).random(len(d)): (-s[i], t[i]))[:100 * days * users // 1000 + 1]
    out = {"auc": (rankdata(s)[y].sum() - y.sum() * (y.sum() + 1) / 2) / (y.sum() * (~y).sum()), "y": int(y.sum())}; inc = d.incident.to_numpy(object); cases = set(inc[y])
    for b in (1, 2, 5, 10, 20, 50, 100):
        k = round(b * days * users / 1000); top = np.array(order[:k]); hit = top[y[top]]; out[b] = (len(hit), k, len(set(inc[hit])), len(cases))
    return out
def check(name, got, rep):
    same(name + " auc", got["auc"], rep["roc_auc"])
    for b in (1, 2, 5, 10, 20, 50, 100):
        tp, k, c, C = got[b]; same(f"{name} recall@{b}", tp / got["y"], rep[f"recall@{b}"]); same(f"{name} precision@{b}", tp / k, rep[f"precision@{b}"]); same(f"{name} cases@{b}", f"{c}/{C}", rep[f"insiders@{b}"])
def pooled(name, parts, rep):
    for b in (1, 2, 5, 10, 20, 50):
        tp, k, c, C = (sum(p[b][i] for p in parts) for i in range(4)); y = sum(p["y"] for p in parts); q = rep.get(str(b), rep); r = q.get("recall", q.get(f"recall@{b}")); p_ = q.get("precision", q.get(f"precision@{b}")); same(f"{name} pooled recall@{b}", tp / y, r); same(f"{name} pooled precision@{b}", tp / k, p_)
        print(f"  {name} pooled @{b}: caught {tp}/{y} = {tp / y:.1%}, false alarms {k - tp}/{k} = {1 - tp / k:.2%}, cases {c}/{C}")
rk = lambda v: rankdata(v) / len(v); fuse = lambda a, u: np.maximum(rk(a), rk(u))
r4, r5 = load(f"{W}/d42.parquet"), load(f"{W}/d52.parquet"); te = r5[r5.user.map(pd.read_csv(f"{W}/e9_split_r52.csv").set_index("user").part).values == "test"].reset_index(drop=True)
def v6(d, k):
    v = pd.read_parquet(f"{W}/v6_{k}.parquet").set_index(["user", "day"]).v6; s = v.reindex(pd.MultiIndex.from_arrays([d.user, d.day])).to_numpy(); return np.where(np.isnan(s), np.nanmin(s), s)
S = {"E10": fuse(np.load(f"{W}/sA_test.npy"), te.e9_unsup), "E9": te.e9_final.to_numpy()}
for l, c in (("any", "y_any"), ("logon_usb", "y_obs")):
    for k, s in S.items(): check(f"A {k} {l}", recount(te, s, c), AC["A"][k][l])
d = te.merge(pd.read_parquet(f"{W}/v6_52.parquet"), on=["user", "day"], how="left").v6; x = d.fillna(d.min()).to_numpy()
allmin = v6(r5, 52); m5 = np.nanmin(allmin); x = d.fillna(m5).to_numpy()
for l, c in (("any", "y_any"), ("logon_usb", "y_obs")): check(f"A V6 {l}", recount(te, x, c), V["A"][l])
o = pd.read_parquet(f"{W}/e10_oof.parquet"); P = {"E10": [], "E9": []}
for rel, d in (("4.2", r4), ("5.2", r5)):
    q = o[o.release == rel].set_index(["user", "day"]).oof.reindex(pd.MultiIndex.from_arrays([d.user, d.day])).to_numpy()
    for k, s in (("E10", fuse(q, d.e9_unsup)), ("E9", d.e9_final.to_numpy())): g = recount(d, s); check(f"C r{rel} {k}", g, AC["C"][rel][k]["any"]); P[k].append(g)
for k in P: pooled("C " + k, P[k], AC["C"]["pooled"][k])
f = fit(pd.concat([r4, r5], ignore_index=True), ALL, iters=100); del r4, r5; P = {"E10": [], "E9": []}
for k in ("41", "51", "62"):
    d = load(f"{W}/d{k}.parquet")
    for a, s in (("E10", fuse(f(d), d.e9_unsup)), ("E9", d.e9_final.to_numpy())): g = recount(d, s); check(f"B {k} {a}", g, B["B"][k][a]); P[a].append(g)
for k in P: pooled("B " + k, P[k], B["B"]["pooled"][k])
print("numbers recounted:", n, "| mismatches:", len(bad)); [print("  ", b) for b in bad[:20]]
