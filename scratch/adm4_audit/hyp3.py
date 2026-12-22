import json,pickle,numpy as np
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']
p=np.load('scratch/adm4_audit/preds_test.npy').reshape(269,112)
te=villages['test']; tr=villages['train']
Y=np.array([[tgt[t].get(v,0.0) for v in te] for t in eligible]).T
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
tab_log=np.array([m[t]['mae_log1p_dnn'] for t in eligible]); tab_raw=np.array([m[t]['mae_raw_dnn'] for t in eligible])
tr_max=np.array([max([tgt[t].get(v,0.0) for v in tr]+[0.0]) for t in eligible])
tr_mean=np.array([np.mean([tgt[t].get(v,0.0) for v in tr]+[0.0]) for t in eligible])
tests={
 'expm1 clip log->log1p(trmax)': np.expm1(np.clip(p,0,np.log1p(tr_max))),
 'expm1 clip raw->trmax': np.clip(np.expm1(p),0,tr_max),
 'expm1 clip log->log1p(3sd)': np.expm1(np.clip(p,0,np.log1p(tr_mean+3*tr_max))),
 'expm1 clip to p95': np.expm1(np.minimum(p,np.log1p(np.percentile(Y,95,axis=0)))),
}
for nm,arr in tests.items():
    e=np.mean(np.abs(Y-arr),axis=0); r=np.abs(e-tab_log)/np.maximum(tab_log,1e-9)
    print(f"{nm:34s} exact={int((r<1e-6).sum()):3d} <1%={int((r<0.01).sum()):3d} med={np.median(r):.3f}")
# what is table raw relative to zero?
zero=np.mean(np.abs(Y),axis=0)
print("table_raw < zero count:",int((tab_raw<zero-1e-9).sum())," == zero:",int((np.abs(tab_raw-zero)<1e-3).sum()))
print("ratio table_raw/zero median",float(np.median(tab_raw/np.maximum(zero,1e-9))))
print("table_log/zero median",float(np.median(tab_log/np.maximum(zero,1e-9))))
print("table_log<table_raw count",int((tab_log<tab_raw).sum()))
