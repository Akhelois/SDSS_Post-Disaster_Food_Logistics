import json,pickle,numpy as np
from scipy.stats import spearmanr
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']
p=np.load('scratch/adm4_audit/preds_test.npy').reshape(269,112)
te=villages['test']
Y=np.array([[tgt[t].get(v,0.0) for v in te] for t in eligible])
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
raw_tab=np.array([m[t]['mae_raw_dnn'] for t in eligible])
log_tab=np.array([m[t]['mae_log1p_dnn'] for t in eligible])
med_tab=np.array([m[t]['mae_median'] for t in eligible])
med=np.array([np.median([tgt[t].get(v,0.0) for v in villages['train']]) for t in eligible])
print("train median==0 count:",int((med==0).sum()),"/112 ; nonzero:",int((med!=0).sum()))
print("median baseline reproduces table:",int((np.abs(med_tab-med)<1e-4).sum()),"/112")
print("table mae_median==mae_zero:",int((med_tab==np.array([m[t]['mae_zero'] for t in eligible])).sum()))
e_raw=np.mean(np.abs(Y-p.T),axis=1); e_inv=np.mean(np.abs(Y-np.expm1(p.T)),axis=1)
print("spearman art-raw vs table raw:",spearmanr(e_raw,raw_tab))
print("spearman art-inv vs table log:",spearmanr(np.log1p(e_inv),np.log1p(log_tab)))
print("spearman art-raw vs table log:",spearmanr(np.log1p(e_raw),np.log1p(log_tab)))
# best-model counts
print("best:",__import__('collections').Counter(m[t]['best'] for t in eligible))
# strict counts
tol=1e-9
for name,col in [('raw',raw_tab),('log1p',log_tab)]:
    w=(col<med_tab-tol).sum(); t_=(np.abs(col-med_tab)<=tol).sum(); l=(col>med_tab+tol).sum()
    print(name,"win",w,"tie",t_,"loss",l)
mn=np.minimum(raw_tab,log_tab)
print("combined min win",(mn<med_tab-tol).sum(),"tie",(np.abs(mn-med_tab)<=tol).sum(),"loss",(mn>med_tab+tol).sum())
# ties: median==0? and raw prediction zero hypothesis
ties=[i for i in range(112) if abs(raw_tab[i]-med_tab[i])<=tol]
print("raw-tie targets with train median 0:",sum(1 for i in ties if med[i]==0),"of",len(ties))
print("raw-tie where mae_raw==mae_zero:",sum(1 for i in ties if raw_tab[i]==m[t if False else eligible[i]]['mae_zero']))
print("log-tie targets with median 0:",sum(1 for i in range(112) if abs(log_tab[i]-med_tab[i])<=tol and med[i]==0))
# loss target
for i in range(112):
    if raw_tab[i]>med_tab[i]+tol: print("RAW LOSS:",eligible[i],raw_tab[i],med_tab[i],med[i])
for i in range(112):
    if log_tab[i]<med_tab[i]-tol and raw_tab[i]>med_tab[i]: print("log wins but raw loses:",eligible[i])
