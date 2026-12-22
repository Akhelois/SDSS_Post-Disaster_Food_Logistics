import json,pickle,numpy as np
d=pickle.load(open('scratch/adm4_audit/final.pkl','rb'))
P,Y,eligible,tab_log,tab_raw,medmae=d['P'],d['Y'],d['eligible'],d['tab_log'],d['tab_raw'],d['medmae']
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb')); tgt=g['tgt']; tr=g['villages']['train']
trmax=np.array([max([tgt[t].get(v,0.0) for v in tr]+[0.0]) for t in eligible])
def rep(nm,arr):
    r=np.abs(arr-tab_log)/np.maximum(tab_log,1e-9)
    print(f"{nm:26s} exact={int((r<1e-6).sum()):3d} <0.1%={int((r<0.001).sum()):3d} <1%={int((r<0.01).sum()):3d} med={np.median(r):.4f}")
    return r
print("== log1p MAE candidate definitions vs table log col ==")
rep('log-space mean|log1p(y)-p|',np.mean(np.abs(np.log1p(Y)-P),axis=0))
rep('raw: expm1(P) unclipped',np.mean(np.abs(Y-np.expm1(P)),axis=0))
rep('raw: expm1(clip trainmax)',np.mean(np.abs(Y-np.expm1(np.clip(P,0,np.log1p(trmax)[None,:]))),axis=0))
rep('raw: expm1(clip log1p(trainmax))',np.mean(np.abs(Y-np.expm1(np.clip(P,0,np.log1p(trmax))[None,:])),axis=0))
print("== raw DNN col vs table ==")
rep2=lambda nm,arr: print(f"{nm:26s} exact={int((np.abs(arr-tab_raw)/np.maximum(tab_raw,1e-9)<1e-6).sum()):3d} <1%={int((np.abs(arr-tab_raw)/np.maximum(tab_raw,1e-9)<0.01).sum()):3d}")
rep2('P as raw (identity)',np.mean(np.abs(Y-P),axis=0))
rep2('expm1(P)',np.mean(np.abs(Y-np.expm1(P)),axis=0))
i=eligible.index('air_minum::umum::estimasi::need_7d::liter')
for nm,arr in [('logspace',np.mean(np.abs(np.log1p(Y[:,i])-P[:,i]))),('expm1',np.mean(np.abs(Y[:,i]-np.expm1(P[:,i])))),('expm1clipped',np.mean(np.abs(Y[:,i]-np.expm1(np.clip(P[:,i],0,np.log1p(trmax[i]))))))]:
    print(f"air_minum {nm:12s} = {arr:.4g}  (table log {tab_log[i]:.4g}, table raw {tab_raw[i]:.4g})")
