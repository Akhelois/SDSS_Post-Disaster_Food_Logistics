import json,pickle,numpy as np
from tensorflow import keras
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb'))
villages=g['villages']; tgt=g['tgt']; eligible=g['eligible']; pop=g['pop']; hh=g['hh']
model=keras.models.load_model('backend/integration_store/experiments/adm4_dnn_log1p.keras',compile=False)
te=villages['test']
X=np.array([[hh.get(v,0.0),pop.get(v,0.0)] for v in te],dtype=np.float32)
preds=model.predict(X,batch_size=256,verbose=0)
print("types",type(preds), len(preds) if isinstance(preds,list) else preds.shape)
# model outputs dense_5 only per config output_layers? model.predict returns list if multi-output
P = preds if isinstance(preds,list) else [preds]
print("nheads",len(P), [p.shape for p in P[:3]])
np.save('scratch/adm4_audit/preds_test.npy',np.array([p.reshape(-1) for p in P]))
print("log-space min/max",float(np.min(P)),float(np.max(P)))
inv=np.expm1(np.array([p.reshape(-1) for p in P]))
print("inverse min",float(inv.min()),"max",float(inv.max()))
json.dump(eligible,open('scratch/adm4_audit/eligible.json','w'))
