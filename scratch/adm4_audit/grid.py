import json,collections,numpy as np,hashlib,pickle
d=json.load(open('backend/integration_store/published/fact_needs.json'))
rows=[r for r in d['rows'] if r.get('granularity')=='adm4']
best={}
for r in rows:
    k=(str(r.get('admin_code')).strip().upper(),r.get('category_code'),r.get('subgroup_code'),r.get('section'),r.get('horizon'))
    cur=best.get(k)
    if cur is None or str(r.get('fetched_at',''))>=str(cur.get('fetched_at','')): best[k]=r
clean=list(best.values())
def bucket(adm):
    h=hashlib.sha256(adm.strip().encode()).hexdigest(); v=int(h[:8],16)%100
    return 'train' if v<70 else ('val' if v<85 else 'test')
def tid(r):
    return "::".join([str(r.get('category_code') or '').strip().lower(),str(r.get('subgroup_code') or '').strip().lower(),
        str(r.get('section') or '').strip().lower(),str(r.get('horizon') or '').strip().lower(),
        str(r.get('calc_unit') or r.get('item_unit') or r.get('unit') or '').strip().lower()])
villages=collections.defaultdict(set)
for r in clean: villages[bucket(r['admin_code'])].add(r['admin_code'].strip().upper())
for k in villages: villages[k]=sorted(villages[k])
tgt={}
for r in clean:
    tgt.setdefault(tid(r),{})[r['admin_code'].strip().upper()]=float(r['value'])
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
eligible=sorted(m)
# population/households
def load_map(n):
    doc=json.load(open(f'backend/integration_store/published/{n}.json'))
    out={}
    for r in doc['rows']:
        code=str(r.get('admin_code') or '').strip().upper()
        v=r.get('value')
        if code and isinstance(v,(int,float)): out[code]=float(v)
    return out
pop=load_map('fact_population'); hh=load_map('fact_households')
print("pop",len(pop),"hh",len(hh))
tr=villages['train']
X=np.array([[pop.get(v,0.0),hh.get(v,0.0)] for v in tr],dtype=np.float32)
print("train X mean",X.mean(0),"count",len(tr))
X2=np.array([[hh.get(v,0.0),pop.get(v,0.0)] for v in tr],dtype=np.float32)
print("swapped mean",X2.mean(0))
pickle.dump({'villages':villages,'tgt':tgt,'eligible':eligible,'pop':pop,'hh':hh},open('scratch/adm4_audit/grid.pkl','wb'))
