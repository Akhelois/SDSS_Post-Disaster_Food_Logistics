import json,pickle,numpy as np
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']
p=np.load('scratch/adm4_audit/preds_test.npy').reshape(269,112)
print("shape",p.shape,"min",p.min(),"max",p.max())
te=villages['test']
for mode in ['raw','inv']:
    P = p if mode=='raw' else np.expm1(p)
    errs=[]
    for i,t in enumerate(eligible):
        y=np.array([tgt[t].get(v,0.0) for v in te])
        errs.append(np.mean(np.abs(y-P[:,i])))
    m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
    tab=np.array([m[t]['mae_log1p_dnn'] for t in eligible])
    rel=np.abs(np.array(errs)-tab)/np.maximum(tab,1e-9)
    print(mode,"median rel err",np.median(rel),"max",rel.max(),"n within 1%",int((rel<0.01).sum()))
    print(" sample", [(round(errs[i],3),tab[i]) for i in range(3)])
