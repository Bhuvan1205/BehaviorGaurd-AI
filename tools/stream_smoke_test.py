"""Replay data/demo_raw_events.csv through POST /stream/events (200 events per call), then flush.
Needs the API on :8002 with BEHAVIORGUARD_MODEL=e9 and the demo admin account."""
import httpx, pandas as pd, time
b="http://127.0.0.1:8002"; c=httpx.Client(timeout=300)
h={"Authorization":"Bearer "+c.post(b+"/auth/login",json={"username":"analyst","password":"Admin@123"}).json()["token"]}
df=pd.read_csv("data/demo_raw_events.csv"); df["date"]=pd.to_datetime(df["date"],format="%m/%d/%Y %H:%M:%S")
ev=[{"user_id":r.user,"timestamp":r.date.isoformat(),"pc":r.pc,"activity":r.activity} for r in df.itertuples()]
t=time.time(); alerts=0; flagged=[]; lat=[]
for i in range(0,len(ev),200):
    t0=time.time(); r=c.post(b+"/stream/events",headers=h,json={"events":ev[i:i+200]}); lat.append(time.time()-t0)
    assert r.status_code==200, r.text; j=r.json(); alerts+=j["new_alerts_created"]; flagged+=j["flagged_user_days"]
r=c.post(b+"/stream/flush",headers=h).json(); alerts+=r["new_alerts_created"]; flagged+=r["flagged_user_days"]
print("posts",len(lat),"median s %.3f max %.3f total %.1f"%(sorted(lat)[len(lat)//2],max(lat),time.time()-t))
print("alerts created",alerts,"flagged user-days",len(flagged))
print([f for f in flagged if f["employee_id"]=="DEMO-1007"] or "attacker not flagged")
print(c.get(b+"/stream/status",headers=h).json())
# late / duplicate event is ignored
print(c.post(b+"/stream/events",headers=h,json={"events":ev[:5]}).json()["windows_closed"])
