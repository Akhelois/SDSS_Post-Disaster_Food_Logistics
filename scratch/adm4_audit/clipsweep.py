import json,pickle,numpy as np
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']
te=villages['test']
Y=np.array([[tgt[t].get(v,0.0) for v in te] for t in eligible]).T
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
tab_log=np.array([m[t]['mae_log1p_dnn'] for t in eligible])
P=np.load('scratch/adm4_audit/preds_test.npy')  # shape (1, 269*112)? 
print("P",P.shape)
P=P.reshape(269,112)
caps={'log1p(355M)':np.log1p(355597704),'log1p(2e6)':np.log1p(2008358),'log1p(1e7)':np.log1p(1e7),
      'log1p(1e6)':np.log1p(1e6),'log1p(5e6)':np.log1p(5e6),'clip20':20,'clip30':30,'clip50':50}
for nm,c in caps.items():
    pr=np.expm1(np.clip(P,0,c))
    e=np.mean(np.abs(Y-pr),axis=0); rel=np.abs(e-tab_log)/np.maximum(tab_log,1e-9)
    print(f"{nm:12s} exact={int((rel<1e-6).sum()):3d} <1%={int((rel<0.01).sum()):3d} med={np.median(rel):.3f}")
# air minum check across caps
i=eligible.index('air_minum::umum::estimasi::need_7d::liter')
for c in [np.log1p(1e6),np.log1p(2e6),np.log1p(5e6),np.log1p(1e7),np.log1p(1e8),20,25,30]:
    e=np.mean(np.abs(Y[:,i]-np.expm1(np.clip(P[:,i],0,c))))
    print(f"air_minum cap {c:.3f}: mae={e:.1f} (table {tab_log[i]:.1f})")
