import json,pickle,numpy as np,h5py
from tensorflow import keras
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']; pop=g['pop']; hh=g['hh']
te=villages['test']; tr=villages['train']
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
tab_log=np.array([m[t]['mae_log1p_dnn'] for t in eligible]); tab_raw=np.array([m[t]['mae_raw_dnn'] for t in eligible])
Y=np.array([[tgt[t].get(v,0.0) for v in te] for t in eligible]).T
f=h5py.File('backend/integration_store/experiments/adm4_dnn_log1p.keras','r')
import h5py as H
f=H.File('backend/integration_store/experiments/adm4_dnn_log1p.keras','r')
mean=f['model_weights/normalization_1/mean:0'][()]; var=f['model_weights/normalization_1/variance:0'][()]
print("artifact normalization mean[hh,pop]?",mean,"var",var)
mod=keras.models.load_model('backend/integration_store/experiments/adm4_dnn_log1p.keras',compile=False)
def run(X):
    out=mod.predict(X,batch_size=256,verbose=0)
    P=np.array([o.reshape(-1) for o in out])
    print('raw P shape',P.shape)
    if P.shape[0]!=len(te): P=P.T
    return P
Xc=np.array([[hh.get(v,0.0),pop.get(v,0.0)] for v in te],dtype=np.float32) # correct order
Xw=np.array([[pop.get(v,0.0),hh.get(v,0.0)] for v in te],dtype=np.float32) # wrong order
for nm,X in [('correct[hh,pop]',Xc),('swapped[pop,hh]',Xw)]:
    P=run(X)
    for tn,arr in [('log-space',P),('expm1',np.expm1(P)),('expm1clip60',np.expm1(np.clip(P,0,60)))]:
        e=np.mean(np.abs(Y-arr),axis=0); r=np.abs(e-tab_log)/np.maximum(tab_log,1e-9)
        print(f"{nm} {tn:12s}: exact={int((r<1e-6).sum()):3d} <1%={int((r<0.01).sum()):3d} med={np.median(r):.3f}")
Pw=run(Xw)
e=np.mean(np.abs(Y-np.expm1(Pw)),axis=0); r=np.abs(e-tab_log)/np.maximum(tab_log,1e-9)
bad=[(eligible[i],float(e[i]),float(tab_log[i]),float(r[i])) for i in np.argsort(-r)[:8]]
print("worst log matches:",[(b[0][:45],round(b[3],2)) for b in bad])
# strict win/tie/loss using artifact with swapped order vs baseline (train median)
med=np.array([np.median([tgt[t].get(v,0.0) for v in tr]) for t in eligible])
mm=np.mean(np.abs(Y-med[None,:]),axis=0)
for nm,arr in [('artifact correct-order expm1',np.expm1(run(Xc))),('artifact swapped-order expm1',np.expm1(Pw)),('table log1p',tab_log),('table raw',tab_raw)]:
    w=int((arr<mm-1e-6).sum()); t=int((np.abs(arr-mm)<=1e-6).sum()); l=int((arr>mm+1e-6).sum())
    print(f"{nm:30s} WIN={w} TIE={t} LOSS={l}")
print("baseline==zero for",int((np.abs(mm-np.mean(np.abs(Y),axis=0))<0.21).sum()),"targets")
