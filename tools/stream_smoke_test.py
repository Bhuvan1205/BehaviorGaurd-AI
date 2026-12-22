"""Replay data/demo_raw_events.csv through POST /stream/events (500 events per call), then flush.
Needs the API with BEHAVIORGUARD_MODEL=e10 (default) or e9, the demo admin account, and no earlier scorer state.
Usage: python tools/stream_smoke_test.py [http://127.0.0.1:8000]"""
import sys
import time

import httpx
import pandas as pd

base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
c = httpx.Client(base_url=base, timeout=300)
login = c.post("/auth/login", json={"username": "analyst", "password": "Admin@123"})
login.raise_for_status()
c.headers["Authorization"] = "Bearer " + login.json()["token"]
model = c.get("/stream/status").json()["model"]

df = pd.read_csv("data/demo_raw_events.csv").rename(columns={"user": "user_id", "date": "timestamp"})
df["timestamp"] = pd.to_datetime(df["timestamp"], format="%m/%d/%Y %H:%M:%S").dt.strftime("%Y-%m-%dT%H:%M:%S")
events = [{k: v for k, v in r.items() if pd.notna(v)} for r in df.to_dict("records")]

alerts, flagged, seconds = 0, [], []
for i in range(0, len(events) + 1, 500):
    t = time.time()
    last = i + 500 > len(events)
    r = c.post("/stream/events", json={"events": events[i:i + 500]})
    if last and r.status_code == 200:
        done = c.post("/stream/flush")
        done.raise_for_status()
        alerts += done.json()["new_alerts_created"]
        flagged += done.json()["flagged_user_days"]
    assert r.status_code == 200, r.text
    seconds.append(time.time() - t)
    alerts += r.json()["new_alerts_created"]
    flagged += r.json()["flagged_user_days"]
print(f"{model}: {len(events)} events in {len(seconds)} calls, median {sorted(seconds)[len(seconds) // 2]:.3f} s, slowest {max(seconds):.3f} s")
print("alerts created", alerts, "| flagged user-days", len(flagged))
night = [f for f in flagged if f["employee_id"] == "DEMO-1007"]
print("DEMO-1007:", night[-1] if night else "NOT FLAGGED")
print(c.get("/stream/status").json())
again = c.post("/stream/events", json={"events": events[:5]}).json()
assert again["windows_closed"] == 0 and again["new_alerts_created"] == 0, "old events must be ignored"
sys.exit(0 if night else 1)
