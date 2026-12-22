"""Independent check of the E10 test A and cross-validation numbers. Shares only the feature table and the fit() call with the
evaluation; labels are rebuilt from the raw answer files and every metric is recounted from alert lists.
Usage: e10_verify.py WORK_DIR ANSWERS_DIR"""
import sys, os, json, glob, csv, datetime as dt; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e10_lib import load, fit, ALL
import numpy as np, pandas as pd
W, ANS = sys.argv[1:3]; ch = json.load(open(f"{W}/e10_choice.json")); rep = json.load(open(f"{W}/e10_test_report_AC.json"))
def labels(rel):
    s = set()
    for r in csv.DictReader(open(f"{ANS}/insiders.csv")):
        if r["dataset"] != rel: continue
        for e in csv.reader(open(glob.glob(f"{ANS}/**/{r['details']}", recursive=True)[0], encoding="latin-1")):
            if len(e) >= 5: s.add((e[3], dt.datetime.strptime(e[2], "%m/%d/%Y %H:%M:%S").date()))
    return s
tr = load(f"{W}/d42.parquet"); r5 = load(f"{W}/d52.parquet")
for d, rel in ((tr, "4.2"), (r5, "5.2")):
    L = labels(rel); mine = np.array([k in L for k in zip(d.user, d.day.dt.date)]); print(rel, "labels rebuilt from answers:", mine.sum(), "| mismatches with the table:", int((mine != d.y_any.values).sum()), "| malicious days without a row:", len(L) - mine.sum())
part = r5.user.map(pd.read_csv(f"{W}/e9_split_r52.csv").set_index("user").part)
te, va = r5[part.values == "test"].reset_index(drop=True), r5[part.values == "val"].reset_index(drop=True)
print("users shared by train/val/test:", len(set(tr.user) & set(r5.user)), len(set(va.user) & set(te.user)))
m = fit(tr, ALL, **ch["params"])
np.save(f"{W}/sA_test.npy", m(te)); np.save(f"{W}/sA_val.npy", m(va)); np.save(f"{W}/sA_train.npy", m(tr))
s = np.maximum(pd.Series(m(te)).rank(pct=True), te.e9_unsup.rank(pct=True)).values
L = labels("5.2"); y = np.array([k in L for k in zip(te.user, te.day.dt.date)]); out = {}
nd, nu = te.day.nunique(), te.user.nunique(); print("test user-days", len(te), "users", nu, "days", nd)
for name, sc, key in (("E10", s, "E10"), ("E9", te.e9_final.values, "E9")):
    for b in (1, 2, 5, 10, 20, 50, 100):
        k = round(b * nd * nu / 1000); tie = np.random.default_rng(0).random(len(sc)); top = sorted(range(len(sc)), key=lambda i: (-sc[i], tie[i]))[:k]
        tp = int(y[top].sum()); fp = k - tp; q = rep["A"][key]["any"]
        assert abs(tp / y.sum() - q[f"recall@{b}"]) < 1e-9 and abs(tp / k - q[f"precision@{b}"]) < 1e-9, (name, b)
        out[f"{name}@{b}"] = dict(alerts=k, real=tp, false=fp, false_alarm_share=fp / k, false_positive_rate=fp / int((~y).sum()), false_per_day=fp / nd, recall=tp / int(y.sum()))
        print(name, b, {a: round(v, 5) if isinstance(v, float) else v for a, v in out[f"{name}@{b}"].items()}, "matches report")
json.dump({"test_user_days": len(te), "normal_user_days": int((~y).sum()), "malicious_user_days": int(y.sum()), "days": nd, "users": nu, "counts": out}, open(f"{W}/e10_false_alarms.json", "w"), indent=1)
