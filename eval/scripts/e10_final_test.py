"""E10 step 5: the chosen ranker, evaluated once. Usage: e10_final_test.py WORK_DIR AC | B   (each part refuses a second run)

A. held-out users   train r4.2 -> r5.2 half B (the E9 test half: E10 makes no choice on it, but E9 has already been scored on it)
B. new organizations  train r4.2 + r5.2 -> r4.1, r5.1, r6.2 (releases that no E9 or E10 fit or choice has used; 12 insiders)
C. cross-validation  5 folds by user over r4.2 + r5.2 (169 insiders), same settings in every fold, out-of-fold scores
Every model gets the same number of alerts: the top user-days that fit the budget.
"""
import sys, os, json; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e10_lib import *
W, PART = sys.argv[1:3]; OUT = f"{W}/e10_test_report_{PART}.json"; assert not os.path.exists(OUT), "E10 has already been tested"
ch = json.load(open(f"{W}/e10_choice.json")); P = ch["params"]
def fuse(s, u):
    s, u = pct(s), pct(u); f = ch["fusion"]
    if f == "ranker only": return s
    if f.startswith("max"): return np.maximum(s, u)
    a = float(f.split("+ ")[1].split()[0]); return (1 - a) * s + a * u
tr = load(f"{W}/d42.parquet"); r5 = load(f"{W}/d52.parquet"); part = r5.user.map(pd.read_csv(f"{W}/e9_split_r52.csv").set_index("user").part).values
te = r5[part == "test"].reset_index(drop=True); va = r5[part == "val"].reset_index(drop=True); R = {"choice": ch}; NB = 2000

def compare(d, S, boot=NB):
    o = {}
    for n, s in S.items():
        o[n] = {"any": evaluate(d, s, "y_any", boot), "logon_usb": evaluate(d, s, "y_obs", boot)}; print(line(n, o[n]["any"]), flush=True)
        print(line("   (logon/USB days only)", o[n]["logon_usb"]), flush=True)
    y = d.y_any.values; A, B = (boot_draws(boot_table(d, S[k], y, {b: flags(d, S[k], b) for b in BUDGETS}), boot) for k in ("E10", "E9"))  # same seed = paired
    o["E10_minus_E9"] = {f"recall@{b}": [round(float(x), 4) for x in np.percentile(A[f"tp{b}"] / A.y - B[f"tp{b}"] / B.y, [2.5, 50, 97.5])] for b in BUDGETS}
    return o
def base(d): return {"E9": d.e9_final.values, "E9 unsupervised": d.e9_unsup.values, "Random": np.random.default_rng(1).random(len(d))}
def curve(d, s):
    f = np.unique(np.round(np.geomspace(0.5, 150, 40), 2)); y = d.y_any.values
    return {"budget": f.tolist(), "recall": [float(flags(d, s, b)[y].mean()) for b in f], "precision": [float(y[flags(d, s, b)].mean()) for b in f]}

D = pd.concat([tr, r5], ignore_index=True); m = fit(tr, ALL, **P)  # the r4.2-only ranker

if PART == "AC":
    print("== A. held-out r5.2 users"); sA = {"E10": fuse(m(te), te.e9_unsup.values), **base(te)}
    nr = [f for f in ALL if f not in RARE_WEB]; sA["E10 without rare-domain features"] = fuse(fit(tr, nr, **P)(te), te.e9_unsup.values)
    lu = G["logon_usb"] + G["history"]; sA["E10 with logon + USB only"] = fuse(fit(tr, lu, **P)(te), te.e9_unsup.values)
    R["A"] = compare(te, sA); R["A_curves"] = {k: curve(te, s) for k, s in sA.items()}
    # threshold set on the validation users' scores (no labels), applied unchanged to the test users
    sv, st = m(va), m(te); R["A_threshold_transfer"] = {}
    for b in BUDGETS:
        t = np.sort(sv)[-n_alerts(va, b)]; f = st >= t; y = te.y_any.values
        R["A_threshold_transfer"][b] = {"alerts_per_day_per_1000": float(f.sum() / te.day.nunique() / te.user.nunique() * 1000), "recall": float(f[y].mean()), "precision": float(y[f].mean())}
    print(R["A_threshold_transfer"])

    print("== C. 5-fold cross-validation"); rg = np.random.default_rng(2026)
    u = D.drop_duplicates(["release", "user"])[["release", "user", "scenario"]].copy(); u["fold"] = -1
    for _, g in u.groupby(["release", u.scenario.fillna(0)]): u.loc[g.index, "fold"] = (rg.permutation(len(g)) + rg.integers(5)) % 5
    fold = D[["release", "user"]].merge(u, on=["release", "user"], how="left").fold.values; oof = np.zeros(len(D))
    for k in range(5): oof[fold == k] = fit(D[fold != k].reset_index(drop=True), ALL, **P)(D[fold == k]); print("fold", k, flush=True)
    R["C"] = {}
    for rel in ["4.2", "5.2"]:
        k = (D.release == rel).values; d = D[k].reset_index(drop=True); print(rel); S = {"E10": fuse(oof[k], d.e9_unsup.values), **base(d)}
        R["C"][rel] = compare(d, S); R[f"C_curves_{rel}"] = {n: curve(d, s) for n, s in S.items()}
    # pooled over both releases (each release fills its own budget)
    R["C"]["pooled"] = {}
    for n in ["E10", "E9", "E9 unsupervised", "Random"]:
        T = []; fr = []
        for rel in ["4.2", "5.2"]:
            k = (D.release == rel).values; d = D[k].reset_index(drop=True); s = fuse(oof[k], d.e9_unsup.values) if n == "E10" else base(d)[n]
            F = {b: flags(d, s, b) for b in BUDGETS}; T.append(boot_table(d, s, d.y_any.values, F).rename(index=lambda x: f"{rel}/{x}"))
            fr.append(pd.DataFrame({**{b: f for b, f in F.items()}, "y": d.y_any.values, "inc": d.incident.values, "scn": d.scenario.values}))
        T = pd.concat(T); fr = pd.concat(fr); p = fr[fr.y]; r = {"malicious_days": int(fr.y.sum()), "insiders": int(p.inc.nunique())}
        for b in BUDGETS:
            c = p.groupby("inc")[b].any(); r.update({f"recall@{b}": float(p[b].mean()), f"precision@{b}": float(fr.y[fr[b]].mean()), f"insiders@{b}": f"{int(c.sum())}/{len(c)}",
                f"scenario_recall@{b}": {int(q): float(g[b].mean()) for q, g in p.groupby("scn")}})
        for k2, v in boot_ci(T, NB).items(): r[k2 + "_ci95"] = v
        R["C"]["pooled"][n] = r; print(n, {k2: v for k2, v in r.items() if k2.endswith(("@5", "@10", "@20", "@10_ci95"))}, flush=True)

    pd.DataFrame({"release": D.release, "user": D.user, "day": D.day, "y": D.y_any, "oof": oof}).to_parquet(f"{W}/e10_oof.parquet")

if PART == "B":
    print("== B. releases not used to build E9 or E10"); mall = fit(D, ALL, **P); R["B"] = {}; pool = {}
    for k in ["41", "51", "62"]:
        d = load(f"{W}/d{k}.parquet"); S = {"E10": fuse(mall(d), d.e9_unsup.values), "E10 (trained on r4.2 only)": fuse(m(d), d.e9_unsup.values), **base(d)}
        R["B"][k] = {}; y = d.y_any.values; print("release", k)
        for n, s in S.items():
            R["B"][k][n] = evaluate(d, s); print(line(n, R["B"][k][n]), flush=True)
            for b in BUDGETS:
                f = flags(d, s, b); q = pool.setdefault(n, {}).setdefault(b, []); q.append((int((f & y).sum()), int(f.sum()), int(y.sum()), sorted(set(d.incident[f & y])), int(d.incident[y].nunique())))
    R["B"]["pooled"] = {n: {b: {"recall": sum(x[0] for x in q) / sum(x[2] for x in q), "precision": sum(x[0] for x in q) / sum(x[1] for x in q),
        "insiders": f"{sum(len(x[3]) for x in q)}/{sum(x[4] for x in q)}", "malicious_days": sum(x[2] for x in q)} for b, q in v.items()} for n, v in pool.items()}
    for n, v in R["B"]["pooled"].items(): print("pooled", n, {b: (round(x["recall"], 2), round(x["precision"], 3), x["insiders"]) for b, x in v.items()})

json.dump(R, open(OUT, "w"), indent=1, default=float)
