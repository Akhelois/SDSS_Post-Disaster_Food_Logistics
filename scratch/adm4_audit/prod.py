import json,pickle,numpy as np, collections
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']; pop=g['pop']; hh=g['hh']
te=villages['test']
Y=np.array([[tgt[t].get(v,0.0) for v in te] for t in eligible]).T
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
tab_raw=np.array([m[t]['mae_raw_dnn'] for t in eligible]); tab_log=np.array([m[t]['mae_log1p_dnn'] for t in eligible])
reg=json.load(open('backend/integration_store/model_registry/registry.json'))
print("active:",reg['active_version'])
vt=json.load(open('backend/integration_store/model_registry/target_registry.json'))['targets']
order=None
for v,rec in reg['versions'].items():
    if v==reg['active_version']: order=rec['supported_targets']
print("prod heads:",len(order))
idx=[order.index(t) if t in order else None for t in eligible]
print("eligible found:",sum(1 for i in idx if i is not None))
from tensorflow import keras
mod=keras.models.load_model('backend/integration_store/model_registry/dynamic_dnn_v20261209_060357.keras',compile=False)
X=np.array([[pop.get(v,0.0),hh.get(v,0.0),0.0,0.0] for v in te],dtype=np.float32)
out=mod.predict(X,batch_size=256,verbose=0)
print("prod output type", type(out), len(out) if isinstance(out,list) else out.shape)
P=np.array([o.reshape(-1) for o in out]) if isinstance(out,list) else out.T

print("P shape",P.shape)
for nm,sel in [('prod raw',P[max(0,0):])]:
    pass
rows=[]
for i,t in enumerate(eligible):
    j=idx[i]
    if j is None: continue
    pr=P[j]
    rows.append((t,float(np.mean(np.abs(Y[:,i]-pr))),tab_raw[i],tab_log[i],float(pr.min()),float(pr.max()),float(pr.std()),int((pr==0).sum())))
e=np.array([r[1] for r in rows]); tb=np.array([r[2] for r in rows])
rel=np.abs(e-tb)/np.maximum(tb,1e-9)
print("prod vs table raw: within1%",int((rel<0.01).sum()),"within0.1%",int((rel<0.001).sum()),"exact",int((rel<1e-6).sum()),"of",len(rows))
print("spearman",__import__('scipy.stats',fromlist=['spearmanr']).spearmanr(e,tb).statistic)
print("sample prod",np.round(e[:5],4),"table",tb[:5])
print("prod zero-output heads:",sum(1 for r in rows if r[7]==269))
pickle.dump(rows,open('scratch/adm4_audit/prod_rows.pkl','wb'))
