import json,collections,numpy as np,hashlib
d=json.load(open('backend/integration_store/published/fact_needs.json'))
rows=[r for r in d['rows'] if r.get('granularity')=='adm4']
def bucket(adm):
    h=hashlib.sha256(adm.strip().encode()).hexdigest(); v=int(h[:8],16)%100
    return 'train' if v<70 else ('val' if v<85 else 'test')
def tid(r):
    return "::".join([str(r.get('category_code') or '').strip().lower(),str(r.get('subgroup_code') or '').strip().lower(),
        str(r.get('section') or '').strip().lower(),str(r.get('horizon') or '').strip().lower(),
        str(r.get('calc_unit') or r.get('item_unit') or r.get('unit') or '').strip().lower()])
T='air_minum::umum::estimasi::need_7d::liter'
def stats(rs,label):
    te=np.array([float(x['value']) for x in rs if bucket(x['admin_code'])=='test'])
    tr=np.array([float(x['value']) for x in rs if bucket(x['admin_code'])=='train'])
    med=np.median(tr) if len(tr) else np.nan
    print(f"{label}: ntest={len(te)} ntrain={len(tr)} nz={(te!=0).sum()} med={med} mae_med={np.mean(np.abs(te-med)):.4f}")
sub=[r for r in rows if tid(r)==T]
stats(sub,"no dedup, key incl source")
def dedup(keyfn, order='last'):
    best={}
    for r in rows:
        k=keyfn(r); cur=best.get(k)
        if cur is None or (str(r.get('fetched_at',''))>str(cur.get('fetched_at','')) if order=='last' else str(r.get('fetched_at',''))<str(cur.get('fetched_at',''))): best[k]=r
    return [r for r in best.values() if tid(r)==T]
for name,keyfn in [
  ("key w/o source",lambda r:(r.get('admin_code'),r.get('category_code'),r.get('subgroup_code'),r.get('section'),r.get('horizon'))),
  ("key + unit",lambda r:(r.get('admin_code'),r.get('category_code'),r.get('subgroup_code'),r.get('section'),r.get('horizon'),r.get('calc_unit'))),
]:
    for order in ['last','first']:
        stats(dedup(keyfn,order),f"{name} {order}")
# how many dup rows in this target
print("rows this target:",len(sub))
print(collections.Counter(r.get('source') for r in sub))
