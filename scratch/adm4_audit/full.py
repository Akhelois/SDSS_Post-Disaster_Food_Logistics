import json,pickle,numpy as np, collections
from scipy.stats import spearmanr
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']
p=np.load('scratch/adm4_audit/preds_test.npy').reshape(269,112)
te=villages['test']; tr=villages['train']
Y=np.array([[tgt[t].get(v,0.0) for v in te] for t in eligible]); Y=Y.T  # 269x112
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
te_med=np.array([np.median([tgt[t].get(v,0.0) for v in tr]) for t in eligible])
med_mae=np.mean(np.abs(Y-te_med[None,:]),axis=0)
zero_mae=np.mean(np.abs(Y),axis=0)
tab_med=np.array([m[t]['mae_median'] for t in eligible]); tab_zero=np.array([m[t]['mae_zero'] for t in eligible])
print("recomputed median MAE vs table maxabsdiff:",float(np.abs(med_mae-tab_med).max()))
print("recomputed zero MAE vs table maxabsdiff:",float(np.abs(zero_mae-tab_zero).max()))
# per-head artifact stats
rows=[]
for i,t in enumerate(eligible):
    x=p[:,i]; inv=np.expm1(x)
    rows.append(dict(tid=t,uniq=int(len(np.unique(np.round(x,6)))),mn=float(x.min()),md=float(np.median(x)),
      p95=float(np.percentile(x,95)),mx=float(x.max()),std=float(x.std()),
      nan=int((~np.isfinite(x)).sum()),neg=int((x<0).sum()),zero_pred=int((x==0).sum()),
      inv_max=float(inv.max()), inv_finite=bool(np.isfinite(inv).all()),
      mae_art=float(np.mean(np.abs(Y[:,i]-x))), mae_art_inv=float(np.mean(np.abs(Y[:,i]-inv))),
      mae_med=float(med_mae[i]),mae_zero=float(zero_mae[i]),
      tab_raw=m[t]['mae_raw_dnn'],tab_log=m[t]['mae_log1p_dnn'],best=m[t]['best']))
print("constant heads (all preds equal):",sum(1 for r in rows if r['uniq']==1))
print("all-zero heads:",sum(1 for r in rows if r['zero_pred']==269))
print("heads with <5 unique:",sum(1 for r in rows if r['uniq']<5))
print("nonfinite heads:",sum(1 for r in rows if r['nan']>0),"neg heads:",sum(1 for r in rows if r['neg']>0))
print("heads whose inverse overflows >1e12:",sum(1 for r in rows if r['inv_max']>1e12))
# table-vs-artifact
for name,col in [('artifact raw',[r['mae_art'] for r in rows]),('table raw',[r['tab_raw'] for r in rows])]:
    pass
rel=np.abs(np.array([r['mae_art'] for r in rows])-np.array([r['tab_raw'] for r in rows]))/np.maximum(np.array([r['tab_raw'] for r in rows]),1e-9)
print("artifact-vs-table raw: exact(<1e-6)=",int((rel<1e-6).sum())," <1%=",int((rel<0.01).sum())," <10%=",int((rel<0.1).sum()))
print("spearman:",spearmanr([r['mae_art'] for r in rows],[r['tab_raw'] for r in rows]).statistic)
pickle.dump(rows,open('scratch/adm4_audit/rows.pkl','wb'))
# strict against recomputed baseline using artifact
tol=1e-6
for nm,arr in [('artifact_raw',np.array([r['mae_art'] for r in rows])),('artifact_inv_log',np.array([r['mae_art_inv'] for r in rows])),('table_raw',np.array([r['tab_raw'] for r in rows])),('table_log',np.array([r['tab_log'] for r in rows]))]:
    w=int((arr<med_mae-tol).sum()); t=int((np.abs(arr-med_mae)<=tol).sum()); l=int((arr>med_mae+tol).sum())
    print(f"{nm}: WIN={w} TIE={t} LOSS={l}")
print("baseline median==0 for",int((te_med==0).sum()),"targets; baseline==zero predictor for",int((np.abs(med_mae-zero_mae)<1e-9).sum()))
print("table ties with zero:",sum(1 for r in rows if r['tab_raw']==r['mae_zero']), sum(1 for r in rows if r['tab_log']==r['mae_zero']))
