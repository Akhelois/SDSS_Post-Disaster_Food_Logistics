import json,pickle,numpy as np
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']
p=np.load('scratch/adm4_audit/preds_test.npy').reshape(269,112)
te=villages['test']
Y=np.array([[tgt[t].get(v,0.0) for v in te] for t in eligible]).T  # 269x112
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
tab_raw=np.array([m[t]['mae_raw_dnn'] for t in eligible]); tab_log=np.array([m[t]['mae_log1p_dnn'] for t in eligible])
zero=np.mean(np.abs(Y),axis=0)
# H1: log column = MAE( y_raw , log-space preds ) (missing inverse)
h1=np.mean(np.abs(Y-p),axis=0)
rel=np.abs(h1-tab_log)/np.maximum(tab_log,1e-9)
print("H1 log-space-pred vs raw-y  exact:",int((rel<1e-6).sum()),"within1%:",int((rel<0.01).sum()),"med:",float(np.median(rel)))
print("  sample h1",h1[:4],"tab",tab_log[:4])
# H2: raw column == zero predictor
print("H2 raw==zero:",int((np.abs(tab_raw-zero)<1e-3).sum()),"/112")
rel2=np.abs(tab_raw-zero)/np.maximum(zero,1e-9)
print("   raw vs zero rel: within1%",int((rel2<0.01).sum()),"med",float(np.median(rel2)))
# H3: raw column equals mean(y)?
print("mean y sample",np.mean(Y,axis=0)[:4])
# H4: does tab_raw equal something from p clipped?
for nm,arr in [('p',p),('expm1',np.expm1(p)),('exp',np.exp(p))]:
    e=np.mean(np.abs(Y-arr),axis=0); r=np.abs(e-tab_log)/np.maximum(tab_log,1e-9)
    print("H1b",nm,"exact",int((r<1e-6).sum()),"within1%",int((r<0.01).sum()))
