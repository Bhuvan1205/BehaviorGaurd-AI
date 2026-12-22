"""E10 step 4: every modeling choice, made on the r5.2 validation half only (trained on r4.2). The test half is not loaded.
Usage: e10_select.py WORK_DIR  -> e10_val_experiments.csv, e10_choice.json
"""
import sys, os, json; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e10_lib import *
W = sys.argv[1]; tr = load(f"{W}/d42.parquet"); r5 = load(f"{W}/d52.parquet")
va = r5[r5.user.map(pd.read_csv(f"{W}/e9_split_r52.csv").set_index("user").part).values == "val"].reset_index(drop=True); del r5
rows = []; crit = lambda r: np.mean([r[f"recall@{b}"] for b in (2, 5, 10, 20)])
def add(kind, name, s):
    r, o = evaluate(va, s), evaluate(va, s, "y_obs"); rows.append({"stage": kind, "name": name, "criterion": crit(r), "roc_auc": r["roc_auc"], "pr_auc": r["pr_auc"],
        **{f"recall@{b}": r[f"recall@{b}"] for b in BUDGETS}, **{f"precision@{b}": r[f"precision@{b}"] for b in BUDGETS}, **{f"obs_recall@{b}": o[f"recall@{b}"] for b in BUDGETS},
        **{f"insiders@{b}": r[f"insiders@{b}"] for b in BUDGETS}, "scenario_recall@10": json.dumps({k: round(v, 2) for k, v in r["scenario_recall@10"].items()})})
    print(f"{crit(r):.3f}", line(f"{kind}: {name}", r), rows[-1]["scenario_recall@10"], flush=True); return crit(r)
add("reference", "E9 final (window max)", va.e9_final.values); add("reference", "E9 unsupervised", va.e9_unsup.values)
# 1. feature groups, added one at a time
feats = []; best = None
for g in G: feats = feats + G[g]; add("features", "+" + g, fit(tr, feats)(va))
add("features", "all minus rare web domains", fit(tr, [f for f in ALL if f not in RARE_WEB])(va))
# 2. model size
P = {"d2_i200": dict(depth=2), "d3_i200": dict(depth=3), "d4_i200": dict(), "d4_i100": dict(iters=100), "d4_i400": dict(iters=400), "d6_i200": dict(depth=6), "d3_i200_leaf400_l2_10": dict(depth=3, leaf=400, l2=10.0)}
S = {n: fit(tr, ALL, **p)(va) for n, p in P.items()}; C = {n: add("size", n, s) for n, s in S.items()}; bp = max(C, key=C.get)
# 3. keep an unsupervised safety net for attack types missing from training?
u = pct(va.e9_unsup.values); s = pct(S[bp]); F = {"ranker only": s, "max(ranker, E9 unsupervised)": np.maximum(s, u)}
for a in (0.05, 0.2): F[f"{1 - a:.2f} ranker + {a:.2f} unsupervised"] = (1 - a) * s + a * u
CF = {n: add("fusion", n, x) for n, x in F.items()}
json.dump({"params": P[bp], "size": bp, "fusion": max(CF, key=CF.get)}, open(f"{W}/e10_choice.json", "w"), indent=1)
pd.DataFrame(rows).to_csv(f"{W}/e10_val_experiments.csv", index=False); print(open(f"{W}/e10_choice.json").read())
