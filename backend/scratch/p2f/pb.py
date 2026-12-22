import sys, os as _o
sys.path.insert(0,_o.getcwd())
from services.petabencana import fetch_petabencana_reports
import json, hashlib
runs=[]
for i in range(3):
    df=fetch_petabencana_reports(hours=72)
    n=0 if df is None or df.empty else len(df)
    keys=[] if df is None or df.empty else sorted(
        (str(r.get('event_date')), round(float(r.get('lon')),5), round(float(r.get('lat')),5))
        for _,r in df.iterrows())
    runs.append((n, hashlib.sha256(json.dumps(keys).encode()).hexdigest()[:16]))
    print(f"run {i+1}: rows={n} keys_sha={runs[-1][1]}")
print("stable across 3 calls:", len({r[0] for r in runs})==1 and len({r[1] for r in runs})==1)
