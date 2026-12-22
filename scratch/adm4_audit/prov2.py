import json,pickle,numpy as np
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']
te=villages['test']; tr=villages['train']
Y=np.array([[tgt[t].get(v,0.0) for v in te] for t in eligible]).T
P=np.load('scratch/adm4_audit/preds_test.npy').reshape(269,112)
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
tab_log=np.array([m[t]['mae_log1p_dnn'] for t in eligible])
trmax=np.array([max([tgt[t].get(v,0.0) for v in tr]+[0.0]) for t in eligible])
e=np.mean(np.abs(Y-np.expm1(P)),axis=0)
rel=np.abs(e-tab_log)/np.maximum(tab_log,1e-9)
bad=np.where(rel>=1e-3)[0]
print("mismatch n:",len(bad))
for j in bad:
    t=eligible[j]
    print(f"{t[:55]:55s} mine={e[j]:.6g} table={tab_log[j]:.6g} rel={rel[j]:.2f} trainmax={trmax[j]:.6g} Pmax={P[:,j].max():.3f} ymax={Y[:,j].max():.6g}")
# For mismatches, which cap reproduces table?
for j in bad:
    best=min(((abs(np.mean(np.abs(Y[:,j]-np.expm1(np.clip(P[:,j],0,c))))-tab_log[j]),c) for c in np.linspace(0,30,6001)))
    print(f"  cap*={best[1]:.4f} -> raw {np.expm1(best[1]):.6g}; trainmax {trmax[j]:.6g}; log1p(trainmax)={np.log1p(trmax[j]):.4f}")
