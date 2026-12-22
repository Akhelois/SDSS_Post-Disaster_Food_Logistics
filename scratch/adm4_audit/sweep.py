import json,pickle,numpy as np
from tensorflow import keras
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']; pop=g['pop']; hh=g['hh']
te=villages['test']; tr=villages['train']
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
tab_raw=np.array([m[t]['mae_raw_dnn'] for t in eligible]); tab_log=np.array([m[t]['mae_log1p_dnn'] for t in eligible])
def Yof(vset): return np.array([[tgt[t].get(v,0.0) for v in vset] for t in eligible]).T
Yte=Yof(te)
mod=keras.models.load_model('backend/integration_store/experiments/adm4_dnn_log1p.keras',compile=False)
feats={
 'A [hh,pop]': lambda v: [hh.get(v,0.0),pop.get(v,0.0)],
 'B [pop,hh]': lambda v: [pop.get(v,0.0),hh.get(v,0.0)],
 'C [pop,0]': lambda v: [pop.get(v,0.0),0.0],
 'D [0,pop]': lambda v: [0.0,pop.get(v,0.0)],
}
for nm,fn in feats.items():
    X=np.array([fn(v) for v in te],dtype=np.float32)
    out=mod.predict(X,batch_size=256,verbose=0)
    P=np.array([o.reshape(-1) for o in out])
    if P.shape[0]==len(te): P=P.T
    # column order: heads correspond to target_ids sorted? unknown; assume sorted eligible
    pr=P.T
    for tr_name,arr in [('raw',pr),('expm1',np.expm1(np.clip(pr,0,60)))]:
        e=np.mean(np.abs(Yte-arr),axis=0)
        for col,tab in [('raw',tab_raw),('log',tab_log)]:
            r=np.abs(e-tab)/np.maximum(tab,1e-9)
            print(f"{nm} {tr_name:6s} vs {col}: exact={int((r<1e-6).sum()):3d} <1%={int((r<0.01).sum()):3d}")
