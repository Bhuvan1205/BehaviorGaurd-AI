"""E9c step 3: compare streaming scores with batch scores for the same windows, and the resulting recall.
Usage: e9c_parity.py RELEASE_DIR WORK_DIR [SPLIT]"""
import sys, json, numpy as np, pandas as pd, joblib
from sklearn.metrics import roc_auc_score
REL, W = sys.argv[1:3]; SPLIT = sys.argv[3] if len(sys.argv) > 3 else "test"
thr = joblib.load(f"{REL}/e9_release.joblib")["userday_thresholds"]
r5 = pd.read_parquet(f"{W}/r52.parquet"); part = r5.user.map(pd.read_csv(f"{W}/e9_split_r52.csv").set_index("user").part)
d = r5[part.values == SPLIT].reset_index(drop=True)[["user", "window", "day", "y_obs", "y_day", "scn_user"]]
d["batch"] = np.load(f"{W}/e9c_batch_scores_{SPLIT}.npy")
st = pd.read_parquet(f"{W}/e9c_stream_{SPLIT}.parquet")
m = d.merge(st, on=["user", "window"], how="outer", indicator=True)
res = {"windows_batch": len(d), "windows_stream": len(st), "matched": int((m._merge == "both").sum())}
m = m[m._merge == "both"]
diff = (m.stream_score - m.batch).abs()
res.update({"max_abs_diff": float(diff.max()), "share_identical_1e-9": float((diff < 1e-9).mean()), "share_within_0.01": float((diff < 0.01).mean()),
            "pearson": float(np.corrcoef(m.stream_score, m.batch)[0, 1]),
            "window_auc_batch": roc_auc_score(m.y_obs, m.batch), "window_auc_stream": roc_auc_score(m.y_obs, m.stream_score)})
first60 = m.window < m.groupby("user").window.transform("min") + pd.Timedelta(days=60)
res["share_identical_after_first_60_days"] = float((diff[~first60] < 1e-9).mean())
res["share_identical_first_60_days"] = float((diff[first60] < 1e-9).mean())
ud = m.groupby(["user", "day"]).agg(b=("batch", "max"), s=("stream_score", "max"), y=("y_obs", "any"), alert=("stream_alert", "any")).reset_index()
days, nu = ud.day.nunique(), ud.user.nunique()
for b, t in thr.items():
    fb, fs = ud.b > t, ud.s > t
    res[f"userday@{b}"] = {"recall_batch": round(float(fb[ud.y].mean()), 4), "recall_stream": round(float(fs[ud.y].mean()), 4),
                            "alerts_per_day_per_1000_batch": round(fb.sum() / days / nu * 1000, 2), "alerts_per_day_per_1000_stream": round(fs.sum() / days / nu * 1000, 2),
                            "insiders_batch": int(ud[fb & ud.y].user.nunique()), "insiders_stream": int(ud[fs & ud.y].user.nunique()),
                            "userdays_flag_disagree": int((fb != fs).sum())}
res["live_alert_flags_match_userday_rule_at_50"] = bool((ud.alert == (ud.s > thr["50"])).all())
json.dump(res, open(f"{W}/e9c_parity_{SPLIT}.json", "w"), indent=1, default=float)
print(json.dumps(res, indent=1, default=float))
