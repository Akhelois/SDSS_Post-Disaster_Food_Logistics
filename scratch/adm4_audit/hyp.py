import json,collections,numpy as np,hashlib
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
tests=sorted(villages['test']); trains=sorted(villages['train'])
print("test villages",len(tests),"train",len(trains))
T='air_minum::umum::estimasi::need_7d::liter'
vals={}
for r in clean:
    if tid(r)!=T: continue
    vals.setdefault(r['admin_code'].strip().upper(),[]).append(float(r['value']))
# dedup already one per admin
ytest=np.array([vals.get(v,[0.0])[0] for v in tests])
ytr=np.array([vals.get(v,[0.0])[0] for v in trains])
print("test nonzero",(ytest>0).sum(),"train med",np.median(ytr),"med-present",np.median(ytr[ytr>0]))
print("mae padded-all",np.mean(np.abs(ytest-np.median(ytr))))
print("mae padded-presentmed",np.mean(np.abs(ytest-np.median(ytr[ytr>0]))))
print("table mae_median",202802.75,"mae_zero",300456.1562,"mae_zero calc",np.mean(np.abs(ytest)))
