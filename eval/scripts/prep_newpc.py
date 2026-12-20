"""Per user-hour window: number of logons to a PC the user never logged on to before,
and to a PC 'owned' by another user (the PC that user logs on to most). From raw logon.csv."""
import pandas as pd
lg = pd.read_csv("/mnt/user-data/uploads/BehaviorGaurd-AI/eval/staging/logon.csv.gz", usecols=["date","user","pc","activity"])
lg["ts"] = pd.to_datetime(lg["date"], format="%m/%d/%Y %H:%M:%S")
lg = lg[lg["activity"] == "Logon"].sort_values("ts")
lg["first_pc_use"] = ~lg.duplicated(["user", "pc"])
first_ts = lg.groupby("user")["ts"].transform("min")
lg["new_pc"] = lg["first_pc_use"] & (lg["ts"] > first_ts + pd.Timedelta(days=30))  # ignore the warm-up month
owner = lg.groupby(["pc", "user"]).size().reset_index(name="n").sort_values("n").drop_duplicates("pc", keep="last")
lg = lg.merge(owner[["pc", "user"]].rename(columns={"user": "owner"}), on="pc", how="left")
lg["others_pc"] = lg["owner"] != lg["user"]
lg["window"] = lg["ts"].dt.floor("h")
w = lg.groupby(["user", "window"]).agg(new_pc_logons=("new_pc", "sum"), others_pc_logons=("others_pc", "sum")).reset_index()
w.to_parquet("/tmp/claude-0/eval/work/newpc.parquet"); print(w[["new_pc_logons","others_pc_logons"]].describe())
