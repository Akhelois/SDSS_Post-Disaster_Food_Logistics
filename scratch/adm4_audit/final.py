import json,pickle,numpy as np, collections, math
from scipy.stats import spearmanr
from tensorflow import keras
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']; pop=g['pop']; hh=g['hh']
te=villages['test']; tr=villages['train']
Y=np.array([[tgt[t].get(v,0.0) for v in te] for t in eligible]).T  # 269x112 actual
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
mod=keras.models.load_model('backend/integration_store/experiments/adm4_dnn_log1p.keras',compile=False)
X=np.array([[pop.get(v,0.0),hh.get(v,0.0)] for v in te],dtype=np.float32)
out=mod.predict(X,batch_size=256,verbose=0)
P=np.array([o.reshape(-1) for o in out]); P=P  # 269x112
# clip in log space at per-target max observed in train -> finite inverse
trmax=np.array([max([tgt[t].get(v,0.0) for v in tr]+[0.0]) for t in eligible])
Pclip=np.clip(P,0,np.log1p(trmax)[None,:])
PRED=np.expm1(Pclip)
# baselines
med=np.array([np.median([tgt[t].get(v,0.0) for v in tr]) for t in eligible])
medmae=np.mean(np.abs(Y-med[None,:]),axis=0)
zeromae=np.mean(np.abs(Y),axis=0)
tab_raw=np.array([m[t]['mae_raw_dnn'] for t in eligible]); tab_log=np.array([m[t]['mae_log1p_dnn'] for t in eligible])
tab_med=np.array([m[t]['mae_median'] for t in eligible]); tab_zero=np.array([m[t]['mae_zero'] for t in eligible])
print("baseline medmae maxdiff vs table:",float(np.abs(medmae-tab_med).max()))
print("baseline zeromae maxdiff vs table:",float(np.abs(zeromae-tab_zero).max()))
# artifact MAEs
art_raw=np.mean(np.abs(Y-PRED),axis=0)              # raw-space preds vs raw y
art_log=np.mean(np.abs(Y-np.clip(Pclip,0,None)),axis=0)  # log-space preds (no inverse) vs raw y
for nm,e,tab in [('artifact vs raw col',art_raw,tab_raw),('artifact vs log col',art_log,tab_log)]:
    rel=np.abs(e-tab)/np.maximum(tab,1e-9)
    print(f"{nm}: exact(<1e-6)={int((rel<1e-6).sum())} <1%={int((rel<0.01).sum())} <0.1%={int((rel<0.001).sum())}")
# which targets disagree
dis=collections.defaultdict(list)
for i,t in enumerate(eligible):
    r=abs(art_raw[i]-tab_raw[i])/max(tab_raw[i],1e-9)
    if r>1e-3: dis['raw'].append((t,round(art_raw[i],2),round(tab_raw[i],2)))
    r2=abs(art_log[i]-tab_log[i])/max(tab_log[i],1e-9)
    if r2>1e-3: dis['log'].append((t,round(art_log[i],3),round(tab_log[i],3)))
print("raw disagreements:",len(dis['raw']),dis['raw'][:6])
print("log disagreements:",len(dis['log']),dis['log'][:6])
# strict W/T/L (tol 1e-6 abs on unit MAE)
tol=1e-6
def wtl(a):
    return int((a<medmae-tol).sum()),int((np.abs(a-medmae)<=tol).sum()),int((a>medmae+tol).sum())
for nm,a in [('artifact_raw',art_raw),('artifact_log1p',art_log),('table_raw',tab_raw),('table_log1p',tab_log),
             ('table_min(raw,log)',np.minimum(tab_raw,tab_log))]:
    print(f"{nm:20s} WIN/TIE/LOSS = {wtl(a)}")
print("zero-constant heads:",int((np.all(P==0,axis=0)).sum()))
print("spearman artifact_raw vs table_raw:",spearmanr(art_raw,tab_raw).statistic)
pickle.dump(dict(P=P,Pclip=Pclip,PRED=PRED,Y=Y,med=med,medmae=medmae,zeromae=zeromae,
  tab_raw=tab_raw,tab_log=tab_log,art_raw=art_raw,art_log=art_log,eligible=eligible,te=te),open('scratch/adm4_audit/final.pkl','wb'))
