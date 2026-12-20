"""Build eval/work/base.parquet: one row per user-hour window (same order as
behavior_dataset_v6_clusters.csv) with features, stored model outputs and CERT r6.2 labels."""
import sys, glob, csv
import numpy as np, pandas as pd
U = "/mnt/user-data/uploads/BehaviorGaurd-AI"
A = "/tmp/claude-0/cert/answers"
df = pd.read_csv(f"{U}/eval/staging/v6_compact.csv.gz")
ex = pd.read_csv(f"{U}/eval/staging/v6_extra.csv.gz")
df = pd.concat([df, ex], axis=1)
df["window"] = pd.to_datetime(df["window"])
df["anomaly_flag"] = df["cluster"] == -1
df["if_anomaly"] = df["if_anomaly"].astype(str) == "True"
df["hdb_risk"] = ((df["cluster"] == -1).astype(int) * 0.6 + (1 - df["cluster_probability"]) * 0.4).clip(0, 1)
# CERT r6.2 answers: malicious events per insider
ins = pd.read_csv(f"{A}/insiders.csv")
ins = ins[ins["dataset"].astype(str) == "6.2"]
ev = []
for _, r in ins.iterrows():
    for row in csv.reader(open(f"{A}/{r['details']}")):
        ev.append({"scenario": int(r["scenario"]), "type": row[0], "ts": pd.to_datetime(row[2]), "user": row[3], "pc": row[4],
                   "activity": row[-1] if row[0] == "logon" else row[0]})
ev = pd.DataFrame(ev)
ev.to_csv("/tmp/claude-0/eval/work/cert_r62_malicious_events.csv", index=False)
lg = ev[ev["type"] == "logon"].copy(); lg["window"] = lg["ts"].dt.floor("h")
mw = lg.groupby(["user", "window"])["scenario"].first().reset_index()
df = df.merge(mw.rename(columns={"scenario": "mal_window_scn"}), on=["user", "window"], how="left")
ev["day"] = ev["ts"].dt.normalize()
md = ev.groupby(["user", "day"])["scenario"].first().reset_index()
df["day"] = df["window"].dt.normalize()
df = df.merge(md.rename(columns={"scenario": "mal_day_scn"}), on=["user", "day"], how="left")
insider_map = dict(zip(ins["user"], ins["scenario"]))
df["insider_scn"] = df["user"].map(insider_map)
df["y_window"] = df["mal_window_scn"].notna()
df["y_day"] = df["mal_day_scn"].notna()
df["y_user"] = df["insider_scn"].notna()
df.to_parquet("/tmp/claude-0/eval/work/base.parquet")
print(len(df), df["y_window"].sum(), df["y_day"].sum(), df["y_user"].sum())
print(ev.groupby(["scenario", "type"]).size())
print(df[df.y_window].groupby("mal_window_scn").size())
