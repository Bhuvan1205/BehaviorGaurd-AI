"""E10 reference: the V6 Isolation Forest under the same metrics and budgets as E10. Usage: e10_v6_eval.py WORK_DIR 42 52 41 51 62"""
import sys, os, json; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e10_lib import *
W = sys.argv[1]; R = {}
for r in sys.argv[2:]:
    d = load(f"{W}/d{r}.parquet"); v = pd.read_parquet(f"{W}/v6_{r}.parquet"); v["day"] = v.day.astype(d.day.dtype)
    d = d.merge(v, on=["user", "day"], how="left"); d["v6"] = d.v6.fillna(d.v6.min())
    if r == "52":
        t = d[d.user.map(pd.read_csv(f"{W}/e9_split_r52.csv").set_index("user").part).values == "test"].reset_index(drop=True)
        R["A"] = {k: evaluate(t, t.v6.values, l, 2000) for k, l in (("any", "y_any"), ("logon_usb", "y_obs"))}; print(line("held-out r5.2", R["A"]["any"])); print(line("  logon/USB days", R["A"]["logon_usb"]))
    y = d.y_any.values; e = evaluate(d, d.v6.values); print(line(r, e))
    R[r] = {**e, "counts": {b: [int((flags(d, d.v6.values, b) & y).sum()), n_alerts(d, b), int(y.sum())] for b in BUDGETS}}
json.dump(R, open(f"{W}/e10_v6_report.json", "w"), indent=1, default=float)
