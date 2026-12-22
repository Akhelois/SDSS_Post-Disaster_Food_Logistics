import json,pickle,numpy as np
d=pickle.load(open('scratch/adm4_audit/final.pkl','rb'))
P,Y,eligible,tab_log,tab_raw,medmae=d['P'],d['Y'],d['eligible'],d['tab_log'],d['tab_raw'],d['medmae']
def rep(nm,arr):
    r=np.abs(arr-tab_log)/np.maximum(tab_log,1e-9)
    print(f"{nm:22s} exact={int((r<1e-6).sum()):3d} <1%={int((r<0.01).sum()):3d}")
    return r
rep('expm1 no clip',np.expm1(P))
rep('expm1 clip60',np.expm1(np.clip(P,0,60)))
rep('expm1 clip30',np.expm1(np.clip(P,0,30)))
rep('P as raw',P)
# look for the exact-matching targets under no-clip, and check air_minum separately
e=np.mean(np.abs(Y-np.expm1(P)),axis=0)
i=eligible.index('air_minum::umum::estimasi::need_7d::liter')
print("air_minum: P range",float(P[:,i].min()),float(P[:,i].max()),"MAE expm1",float(e[i]),"table",tab_log[i])
print("air_minum preds expm1 p50/p95/max",[float(np.percentile(np.expm1(P[:,i]),q)) for q in (50,95,100)])
ex=np.where(np.abs(e-tab_log)/np.maximum(tab_log,1e-9)<1e-6)[0]
print("exact targets sample:",[(eligible[j][:40],round(float(e[j]),4),round(float(tab_log[j]),4)) for j in ex[:6]])
# those exact ones: are they all zero-heads / zero-valued?
print("exact: all P==0?",int((np.all(P[:,ex]==0,axis=0)).sum()),"of",len(ex))
print("exact: mae==mae_median too?",int((np.abs(e[ex]-medmae[ex])<1e-9).sum()))
