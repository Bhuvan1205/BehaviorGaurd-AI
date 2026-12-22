"""Cut every r4.2 log at a date, rebuild the features, and compare with the full build on the days before the cut.
Any difference means a feature used the future. Usage: e10_lookahead_test.py ROOT CUT(YYYY-MM-DD)"""
import sys, subprocess, os, polars as pl
from datetime import datetime
R, CUT = sys.argv[1:3]; c = datetime.fromisoformat(CUT); T = "/tmp/lookahead"; os.makedirs(T, exist_ok=True); ch = int((c - datetime(1970, 1, 1)).total_seconds() // 3600)
for a in ("r42", "s42"): d = pl.read_parquet(f"{R}/work/{a}.parquet"); d.filter(pl.col("window") < c).write_parquet(f"{T}/{a}.parquet")
w = pl.read_parquet(f"{R}/logs/t42_web.parquet").filter(pl.col("hour") < ch); w.write_parquet(f"{T}/l_web.parquet")
pl.read_parquet(f"{R}/logs/t42_web_users.parquet").filter(pl.col("code").is_in(w["user"].unique().implode())).write_parquet(f"{T}/l_web_users.parquet")
for a in ("email", "file"): pl.read_parquet(f"{R}/logs/t42_{a}.parquet").filter(pl.col("hour") < c).write_parquet(f"{T}/l_{a}.parquet")
l = pl.read_csv(f"{R}/d42/logon.csv.gz"); l.filter(pl.col("date").str.to_datetime("%m/%d/%Y %H:%M:%S") < c).write_csv(f"{T}/logon.csv")
subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "e10_features.py"), "4.2", f"{T}/r42.parquet", f"{T}/s42.parquet", f"{T}/l", f"{T}/logon.csv", f"{R}/d42/L", f"{R}/ans/answers", f"{T}/d.parquet"], check=True)
a = pl.read_parquet(f"{T}/d.parquet").sort("user", "day"); b = pl.read_parquet(f"{R}/work/d42.parquet").filter(pl.col("day") < c).sort("user", "day"); print("user-days", a.height, b.height)
for x in a.columns:
    if a[x].dtype.is_numeric() and x != "scenario":
        m = (a[x].cast(pl.Float64) - b[x].cast(pl.Float64)).abs(); n = int((m > 1e-6).sum())
        if n: print("DIFFERS", x, "rows", n, "max", m.max())
print("done")
