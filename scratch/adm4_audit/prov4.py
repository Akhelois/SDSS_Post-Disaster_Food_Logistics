import json,pickle,numpy as np
d=pickle.load(open('scratch/adm4_audit/final.pkl','rb'))
P,Y,eligible,tab_log,tab_raw=d['P'],d['Y'],d['eligible'],d['tab_log'],d['tab_raw']
e=np.mean(np.abs(Y-np.expm1(P)),axis=0)
rel=np.abs(e-tab_log)/np.maximum(tab_log,1e-9)
bad=np.where(rel>=0.01)[0]
print("mismatches:",len(bad))
for j in bad:
    print(f" {eligible[j][:60]:60s} mine={e[j]:.6g} table={tab_log[j]:.6g} Pmax={P[:,j].max():.4f}")
# what cap reproduces table exactly for these?
for j in bad:
    cs=np.linspace(0,40,40001)
    v=np.array([np.mean(np.abs(Y[:,j]-np.expm1(np.clip(P[:,j],0,c)))) for c in cs])
    k=int(np.argmin(np.abs(v-tab_log[j])))
    print(f"  {eligible[j][:40]:40s} bestcap={cs[k]:.4f} val={v[k]:.6g} table={tab_log[j]:.6g} rel={abs(v[k]-tab_log[j])/tab_log[j]:.2e}")
print("float32 max log1p inverse sanity:",np.expm1(np.float32(79.679)))
print("count expm1(P) > 1e30:",int((np.expm1(P)>1e30).sum()),"targets:",int((np.expm1(P)>1e30).any(axis=0).sum()))
