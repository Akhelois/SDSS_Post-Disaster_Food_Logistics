import json,pickle,numpy as np,csv,collections
from scipy.stats import spearmanr
d=pickle.load(open('scratch/adm4_audit/final.pkl','rb'))
P,Y,eligible,tab_raw,tab_log,medmae,zeromae=d['P'],d['Y'],d['eligible'],d['tab_raw'],d['tab_log'],d['medmae'],d['zeromae']
g=pickle.load(open('scratch/adm4_audit/grid.pkl','rb')); tgt=g['tgt']; tr=g['villages']['train']
CLIP=20.0
PRED=np.expm1(np.clip(P,0,CLIP))
art=np.mean(np.abs(Y-PRED),axis=0)
rel=np.abs(art-tab_log)/np.maximum(tab_log,1e-9)
print("art(log1p,clip20) vs table log: exact=%d <1e-3=%d maxrel=%.2e"%((rel<1e-6).sum(),(rel<1e-3).sum(),rel.max()))
# ties: table is 4dp -> tolerance = 5e-5 rounding half-unit; use exact 4dp equality as tie
def wtl(a,b,tol):
    return int((a<b-tol).sum()),int((np.abs(a-b)<=tol).sum()),int((a>b+tol).sum())
print("\n-- W/T/L vs median baseline (median==zero for 111/112) --")
for nm,a in [('TABLE raw',tab_raw),('TABLE log1p',tab_log),('ARTIFACT log1p(clip20)',art),
             ('TABLE min(raw,log)',np.minimum(tab_raw,tab_log))]:
    print(f"{nm:26s} exact-tol1e-4: {wtl(a,medmae,1e-4)}")
print("\n-- ties in table: entries exactly equal to baseline at 4dp --")
print("raw  ties==mae_median:",int((np.abs(tab_raw-medmae)<1e-9).sum()))
print("log  ties==mae_median:",int((np.abs(tab_log-medmae)<1e-9).sum()))
print("\n-- distinct MAE values / repeats --")
c=collections.Counter(np.round(tab_raw,4)); print("top repeated raw MAE:",c.most_common(5))
print("raw MAE == mae_zero count:",int((np.abs(tab_raw-zeromae)<1e-9).sum()),"log:",int((np.abs(tab_log-zeromae)<1e-9).sum()))
print("\n-- artifact distribution audit --")
out=[]
for i,t in enumerate(eligible):
    pr=PRED[:,i]; u=len(np.unique(pr))
    out.append(dict(target_id=t,n_test=len(pr),n_unique_pred=u,
      const=int(u==1),all_zero=int(np.all(pr==0)),
      pred_min=float(pr.min()),pred_med=float(np.median(pr)),pred_p95=float(np.percentile(pr,95)),pred_max=float(pr.max()),
      act_min=float(Y[:,i].min()),act_med=float(np.median(Y[:,i])),act_p95=float(np.percentile(Y[:,i],95)),act_max=float(Y[:,i].max()),
      n_negative_pred=int((pr<0).sum()),n_nonfinite=int((~np.isfinite(pr)).sum()),
      n_clipped=int((P[:,i]>CLIP).sum()),
      mae_artifact=float(art[i]),mae_table_log1p=float(tab_log[i]),mae_table_raw=float(tab_raw[i]),
      mae_median=float(medmae[i]),mae_zero=float(zeromae[i]),
      bias=float(np.mean(pr)-np.mean(Y[:,i])),
      smape_nonzero=float(np.mean(2*np.abs(pr-Y[:,i])/(np.abs(pr)+np.abs(Y[:,i]))) if np.any(Y[:,i]!=0) else 0.0),
      spearman=float(spearmanr(pr,Y[:,i]).statistic) if np.std(pr)>0 else 0.0))
pickle.dump(out,open('scratch/adm4_audit/audit.pkl','wb'))
print("constant heads:",sum(o['const'] for o in out),"all-zero:",sum(o['all_zero'] for o in out))
print("any negative pred:",sum(o['n_negative_pred']>0 for o in out),"any nonfinite:",sum(o['n_nonfinite']>0 for o in out))
print("targets clipped at 20:",sum(o['n_clipped']>0 for o in out),"total clipped cells:",sum(o['n_clipped'] for o in out))
print("spearman med:",round(float(np.median([o['spearman'] for o in out])),3))
