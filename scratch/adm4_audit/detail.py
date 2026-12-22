import json,pickle,numpy as np
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']; pop=g['pop']; hh=g['hh']
p=np.load('scratch/adm4_audit/preds_test.npy').reshape(269,112)
te=villages['test']; tr=villages['train']
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
Y=np.array([[tgt[t].get(v,0.0) for v in te] for t in eligible]).T
tabmed=np.array([m[t]['mae_median'] for t in eligible]); tabzero=np.array([m[t]['mae_zero'] for t in eligible])
med=np.array([np.median([tgt[t].get(v,0.0) for v in tr]) for t in eligible])
z=np.mean(np.abs(Y),axis=0); mm=np.mean(np.abs(Y-med[None,:]),axis=0)
d=np.abs(mm-tabmed)
i=int(d.argmax()); print("worst baseline diff target",eligible[i],d[i],mm[i],tabmed[i],"train median",med[i])
print("n targets diff>1e-3:",int((d>1e-3).sum())," diff>0.01:",int((d>0.01).sum()))
# hh coverage
print("test villages with hh:",sum(1 for v in te if v in hh),"pop:",sum(1 for v in te if v in pop))
print("train villages with hh:",sum(1 for v in tr if v in hh))
# per-target train n
print("train rows per target:",__import__('collections').Counter(len([1 for v in tr if v in tgt[t]]) for t in eligible).most_common(4))
# artifact log-space MAE
logy=np.log1p(Y); e_log=np.mean(np.abs(logy-p),axis=0)
print("artifact log-space MAE median",float(np.median(e_log)),"max",float(np.max(e_log)))
tablog=np.array([m[t]['mae_log1p_dnn'] for t in eligible])
print("table log col median",float(np.median(tablog)),"max",float(np.max(tablog)))
print("log-space MAE > table log col count:",int((e_log>tablog).sum()))
# zero heads
zh=[eligible[i] for i in range(112) if np.all(p[:,i]==0)]
print("zero heads n",len(zh),"example",zh[:3])
print("zero-head categories",__import__('collections').Counter(t.split('::')[0] for t in zh))
