"""Make a synthetic raw logon/USB event file for the 60 seeded demo users (80 days of routine work,
plus one night-time multi-PC USB copying episode by DEMO-1007). Usage: python generate_demo_raw_events.py out.csv"""
import numpy as np, pandas as pd, sys
rng = np.random.default_rng(7)
emp = [f"DEMO-{1001 + i}" for i in range(60)]  # the 60 seeded demo employees
rows = []
days = pd.date_range("2026-09-01", periods=80, freq="D")
for i, u in enumerate(emp):
    pc = f"PC-{1000+i}"
    start_h = 8 + (i % 3)
    for d in days:
        if d.weekday() >= 5: continue
        t = d + pd.Timedelta(hours=start_h, minutes=int(rng.integers(0, 50)))
        rows.append((u, t, pc, "Logon"))
        if i % 4 == 0 and rng.random() < 0.3:
            rows.append((u, t + pd.Timedelta(minutes=int(rng.integers(30, 200))), pc, "Connect"))
            rows.append((u, t + pd.Timedelta(minutes=int(rng.integers(201, 300))), pc, "Disconnect"))
        rows.append((u, t + pd.Timedelta(hours=8, minutes=int(rng.integers(0, 50))), pc, "Logoff"))
# attack: last Saturday night, victim user logs on to other PCs and copies to USB
bad = emp[6]
night = days[-2].normalize() + pd.Timedelta(hours=1)
if night.weekday() < 5: night = days[-3].normalize() + pd.Timedelta(hours=1)
for k, pc in enumerate(["PC-1031", "PC-1042", "PC-1050"]):
    t = night + pd.Timedelta(minutes=15 * k)
    rows.append((bad, t, pc, "Logon"))
    for j in range(4):
        rows.append((bad, t + pd.Timedelta(minutes=2 + 3*j), pc, "Connect"))
        rows.append((bad, t + pd.Timedelta(minutes=3 + 3*j), pc, "Disconnect"))
    rows.append((bad, t + pd.Timedelta(minutes=14), pc, "Logoff"))
df = pd.DataFrame(rows, columns=["user", "date", "pc", "activity"]).sort_values("date")
df["date"] = df["date"].dt.strftime("%m/%d/%Y %H:%M:%S")
df.to_csv(sys.argv[1], index=False)
print(len(df), "events; attacker", bad, "at", night)
