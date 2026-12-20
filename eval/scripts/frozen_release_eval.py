"""Score CERT r4.2/r5.2 with frozen r6.2 causal IF artifacts and app inference."""
from __future__ import annotations
import csv, gzip, io, json, tarfile, uuid
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score

ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT))
from tools.train_causal_iforest import build_causal_features
from app.services.inference import IF_FEATURES, run_inference

LABEL_ARCHIVE = ROOT / "eval/data_labels/cert_answers/answers.tar.bz2"
ARTIFACT_DIR = ROOT / "notebooks/models"
OUT = ROOT / "eval/results/frozen_release"
OUT.mkdir(parents=True, exist_ok=True)
model = joblib.load(ARTIFACT_DIR / "causal_isolation_forest_model.pkl")
scaler = joblib.load(ARTIFACT_DIR / "causal_feature_scaler.pkl")
features_saved = json.loads((ARTIFACT_DIR / "causal_feature_list.json").read_text())
assert features_saved == IF_FEATURES

ROLE_MAP = {"softwareengineer":"software_engineering","softwaredeveloper":"software_engineering","webdeveloper":"software_engineering","softwarequalityengineer":"software_engineering","testengineer":"software_engineering","computerprogrammer":"software_engineering","computerscientist":"software_engineering","electricalengineer":"industrial_engineering","mechanicalengineer":"industrial_engineering","materialsengineer":"industrial_engineering","industrialengineer":"industrial_engineering","fieldserviceengineer":"industrial_engineering","systemsengineer":"industrial_engineering","chiefengineer":"industrial_engineering","engineer":"industrial_engineering","hardwareengineer":"industrial_engineering","healthsafetyengineer":"industrial_engineering","scientist":"scientific_research","physicist":"scientific_research","statistician":"scientific_research","mathematician":"scientific_research","economist":"scientific_research","productionlineworker":"operations","technician":"operations","labmanager":"operations","supervisor":"operations","salesman":"sales","itadmin":"it_admin","securityguard":"it_admin","stockroomclerk":"logistics","purchasingclerk":"logistics","manager":"management","projectmanager":"management","director":"management","vicepresident":"management","president":"management","administrativeassistant":"admin_staff","administrativestaff":"admin_staff","humanresourcespecialist":"admin_staff","instructionalcoordinator":"admin_staff","technicalwriter":"admin_staff","accountant":"admin_staff","financialanalyst":"admin_staff","attorney":"admin_staff","nurse":"admin_staff","nursepractitioner":"admin_staff"}

class RoleCursor:
    def __init__(self, mapping): self.mapping=mapping
    def execute(self, query, params=None): self.params=params or []
    def fetchall(self): return [{"user_id":u,"role_name":self.mapping.get(u,"general")} for u in self.params]

def load_roles(release_dir: Path) -> dict[str,str]:
    rows=[]
    with tarfile.open(release_dir / "LDAP.tar.gz", "r:gz") as tf:
        for member in tf.getmembers():
            if member.name.lower().endswith(".csv"):
                fh=tf.extractfile(member)
                if fh: rows.append(pd.read_csv(fh, usecols=["user_id","role"]))
    if not rows: return {}
    users=pd.concat(rows,ignore_index=True).drop_duplicates("user_id",keep="first")
    role=users.role.fillna("general").astype(str).str.lower().str.replace(r"[^a-z]","",regex=True)
    return {str(u):ROLE_MAP.get(r,"other") for u,r in zip(users.user_id,role)}

def answer_labels(release: str):
    with tarfile.open(LABEL_ARCHIVE,"r:bz2") as tf:
        members={Path(m.name).name:m for m in tf.getmembers() if m.isfile()}
        raw=tf.extractfile(members["insiders.csv"])
        insiders=pd.read_csv(raw,dtype={"dataset":str})
        insiders=insiders[insiders.dataset==release]
        labels=set(); total=0
        for row in insiders.itertuples(index=False):
            name=Path(row.details).name
            member=members.get(name)
            if member is None: raise FileNotFoundError(f"Answer detail missing: {name}")
            f=io.TextIOWrapper(tf.extractfile(member),encoding="latin-1")
            for event in csv.reader(f):
                if len(event)<5 or event[0].lower()!="logon": continue
                ts=pd.to_datetime(event[2],format="%m/%d/%Y %H:%M:%S",errors="coerce")
                if pd.notna(ts): labels.add((event[3],ts.floor("h"))); total+=1
        return labels,total,int(insiders.scenario.nunique())

def process_release(release: str):
    ddir=ROOT/f"eval/data_labels/cert_r{release}"
    files=sorted(ddir.glob("logon*.csv.gz"))
    pieces=[pd.read_csv(p,usecols=["date","user","pc","activity"]) for p in files]
    log=pd.concat(pieces,ignore_index=True)
    log["window"]=pd.to_datetime(log.date,format="%m/%d/%Y %H:%M:%S",errors="coerce").dt.floor("h")
    log=log.dropna(subset=["window","user"])
    log["on"]=log.activity.eq("Logon").astype(np.int8); log["off"]=log.activity.eq("Logoff").astype(np.int8)
    windows=log.groupby(["user","window"],as_index=False,sort=True).agg(logon_count=("on","sum"),logoff_count=("off","sum"),unique_pcs=("pc","nunique"))
    windows["hour"]=windows.window.dt.hour
    x=build_causal_features(windows)
    mapping={u:str(uuid.uuid5(uuid.NAMESPACE_DNS,"CERT:"+release+":"+u)) for u in windows.user.unique()}
    feat=windows.copy(); feat["user_id"]=feat.user.map(mapping); feat["role_group"]=feat.user.map(load_roles(ddir)).fillna("other")
    for f in IF_FEATURES: feat[f]=x[f].to_numpy()
    ifmodel_x=pd.DataFrame(scaler.transform(feat[IF_FEATURES].replace([np.inf,-np.inf],np.nan).fillna(0).to_numpy()),columns=IF_FEATURES)
    feat["if_score"]=-model.decision_function(ifmodel_x)
    feat["if_anomaly"]=model.predict(ifmodel_x)==-1
    # Exercise the actual app HDBSCAN + risk/flag path; the fake cursor supplies LDAP role groups.
    class Cursor:
        def execute(self,q,params=None): self.ids=params or []
        def fetchall(self): return [{"user_id":u,"role_name":feat.loc[feat.user_id.eq(u),"role_group"].iloc[0]} for u in self.ids]
    scored=run_inference(feat,Cursor())
    labels,event_count,scenario_count=answer_labels(release)
    y=np.fromiter(((u,w) in labels for u,w in zip(scored.user,scored.window)),dtype=bool,count=len(scored))
    out={"release":release,"events":len(log),"windows":len(scored),"users":int(scored.user.nunique()),"malicious_logon_events":event_count,"scenarios":scenario_count,"positive_windows":int(y.sum()),"prevalence_pct":round(100*y.mean(),6)}
    for name,score,flag in [("IF",-scored.if_score.to_numpy(),scored.if_anomaly.to_numpy()),("HDBSCAN",scored.risk_score.to_numpy(),scored.anomaly_flag.to_numpy())]:
        out[name.lower()+"_flag_rate_pct"]=round(100*flag.mean(),4)
        out[name.lower()+"_flag_recall"]=round(float(flag[y].mean()),4) if y.any() else None
        out[name.lower()+"_flag_fpr"]=round(float(flag[~y].mean()),4) if (~y).any() else None
        out[name.lower()+"_flag_precision"]=round(float(y[flag].mean()),8) if flag.any() else 0
        out[name.lower()+"_roc_auc"]=round(float(roc_auc_score(y,score)),5) if y.any() and (~y).any() else None
        out[name.lower()+"_pr_auc"]=round(float(average_precision_score(y,score)),8) if y.any() else None
    ref_mean=scaler.mean_; ref_scale=scaler.scale_; mat=feat[IF_FEATURES].to_numpy()
    z=(mat-ref_mean)/ref_scale
    dist={f:{"train_mean":round(float(ref_mean[i]),5),"train_scale":round(float(ref_scale[i]),5),"test_mean":round(float(np.nanmean(mat[:,i])),5),"test_stdscore_mean":round(float(np.nanmean(z[:,i])),4),"pct_abs_z_gt3":round(float(np.nanmean(np.abs(z[:,i])>3)*100),3)} for i,f in enumerate(IF_FEATURES)}
    pd.DataFrame({"user":scored.user,"window":scored.window,"y_logon":y,"risk_score":scored.risk_score,"anomaly_flag":scored.anomaly_flag,"if_score":scored.if_score,"if_anomaly":scored.if_anomaly}).to_csv(OUT/f"r{release}_row_scores.csv",index=False)
    return out,dist

summaries=[]; distributions={}
for rel in ["4.2","5.2"]:
    summary,dist=process_release(rel); summaries.append(summary); distributions[rel]=dist; print(json.dumps(summary),flush=True)
(OUT/"summary.json").write_text(json.dumps(summaries,indent=2))
(OUT/"feature_distribution.json").write_text(json.dumps(distributions,indent=2))
