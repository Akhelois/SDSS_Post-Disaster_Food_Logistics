import json,pickle,numpy as np
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']
p=np.load('scratch/adm4_audit/preds_test.npy').reshape(269,112)
te=villages['test']
Y=np.array([[tgt[t].get(v,0.0) for v in te] for t in eligible])
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
def mae_against(P): return np.mean(np.abs(Y-P),axis=1)
# clip at per-target train max
mx=np.array([max([tgt[t].get(v,0.0) for v in villages['train']]+[0.0]) for t in eligible])
preds=p.T
for name,P in [('raw',preds),('clip0',np.clip(preds,0,None)),('clip-trainmax',np.clip(preds,0,mx[:,None])),('expm1',np.expm1(preds)),('expm1clip',np.clip(np.expm1(preds),0,mx[:,None]))]:
    e=mae_against(P)
    for col in ['mae_raw_dnn','mae_log1p_dnn']:
        tab=np.array([m[t][col] for t in eligible])
        rel=np.abs(e-tab)/np.maximum(tab,1e-9)
        print(f"{name:14s} {col:14s} within1%={int((rel<0.01).sum()):3d} within0.1%={int((rel<0.001).sum()):3d} med={np.median(rel):.3f}")
# permutation search: for each target, which head best matches raw MAE
e=mae_against(preds)
tab=np.array([m[t]['mae_raw_dnn'] for t in eligible])
rel=np.abs(e[:,None]-tab[None,:])/np.maximum(tab[None,:],1e-9)
best=rel.argmin(1); bv=rel.min(1)
print("heads matching raw<1%:",int((bv<0.01).sum()),"identity:",int((best==np.arange(112)).sum()))
print("first 10 best idx",best[:10],np.round(bv[:10],3))
