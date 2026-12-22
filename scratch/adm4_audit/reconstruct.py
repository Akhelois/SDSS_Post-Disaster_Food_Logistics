import json, hashlib, collections, numpy as np
ROOT='.'
d=json.load(open('backend/integration_store/published/fact_needs.json'))
rows=[r for r in d['rows'] if r.get('granularity')=='adm4']
best={}
for r in rows:
    k=(str(r.get('admin_code') or '').strip().upper(),str(r.get('category_code') or '').strip(),
       str(r.get('subgroup_code') or '').strip(),str(r.get('section') or '').strip(),
       str(r.get('horizon') or '').strip(),str(r.get('source') or '').strip())
    cur=best.get(k)
    if cur is None or str(r.get('fetched_at',''))>=str(cur.get('fetched_at','')): best[k]=r
clean=list(best.values())
def bucket(key):
    h=hashlib.sha256(key.encode()).hexdigest(); v=int(h[:8],16)%100
    return 'train' if v<70 else ('val' if v<85 else 'test')
def tid(r):
    return "::".join([str(r.get('category_code') or '').strip().lower(),str(r.get('subgroup_code') or '').strip().lower(),
        str(r.get('section') or '').strip().lower(),str(r.get('horizon') or '').strip().lower(),
        str(r.get('calc_unit') or r.get('item_unit') or r.get('unit') or '').strip().lower()])
targets=collections.defaultdict(lambda:{'train':[],'val':[],'test':[]})
for r in clean:
    adm=str(r.get('admin_code') or '').strip().upper()
    targets[tid(r)][bucket(adm)].append((adm,float(r['value'])))
print("n targets",len(targets))
elig=[]
for t,v in targets.items():
    nz=sum(1 for x in v['test'] if x[1]!=0)
    if len(v['train'])>=30 and nz>=30 and len(v['test'])>0: elig.append(t)
print("eligible",len(elig))
# compare with metric table
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
print("table targets",len(m))
print("set equal?", set(elig)==set(m))
print("missing in mine:",list(set(m)-set(elig))[:5])
print("extra in mine:",list(set(elig)-set(m))[:5])
np.save('scratch/adm4_audit/targets.npy',np.array([0]))
import pickle
pickle.dump({'targets':dict(targets),'eligible':elig,'clean':clean},open('scratch/adm4_audit/recon.pkl','wb'))
# quick medians / mae median as sanity
nbad=0
for t in elig[:112]:
    tr=[x[1] for x in targets[t]['train']]; te=[x[1] for x in targets[t]['test']]
    med=float(np.median(tr)); mae=float(np.mean(np.abs(np.array(te)-med)))
    if abs(mae-m[t]['mae_median'])>1e-3*max(1,abs(m[t]['mae_median'])): nbad+=1
print("median MAE mismatches (>0.1% rel):",nbad)
