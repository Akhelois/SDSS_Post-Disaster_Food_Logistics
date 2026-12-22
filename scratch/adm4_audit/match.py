import json,pickle,numpy as np
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']
p=np.load('scratch/adm4_audit/preds_test.npy').reshape(269,112)
te=villages['test']
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
Y=np.array([[tgt[t].get(v,0.0) for v in te] for t in eligible])  # 112x269
def mae(P): return np.mean(np.abs(Y-P),axis=1)
cands={
 'raw p':p.T,
 'expm1(p)':np.expm1(p).T,
 'exp(p)':np.exp(p).T,
 'log-space vs log1p y':None,
}
for name,P in cands.items():
    if P is None: continue
    e=mae(P)
    for col in ['mae_raw_dnn','mae_log1p_dnn']:
        tab=np.array([m[t][col] for t in eligible])
        rel=np.abs(e-tab)/np.maximum(np.abs(tab),1e-9)
        print(f"{name:12s} vs {col:14s}: within1%={int((rel<0.01).sum()):3d} within0.1%={int((rel<0.001).sum()):3d} median_rel={np.median(rel):.4f}")
    print()
# log-space MAE against log1p transformed y
e=np.mean(np.abs(np.log1p(Y)-p.T),axis=1)
print("logspace mae sample",np.round(e[:5],4))
tab=np.array([m[t]['mae_log1p_dnn'] for t in eligible])
print("table log1p sample",tab[:5])
# count exact row repeats: table mae_raw==mae_log1p
print("rows raw==log1p",sum(1 for t in eligible if m[t]['mae_raw_dnn']==m[t]['mae_log1p_dnn']))
