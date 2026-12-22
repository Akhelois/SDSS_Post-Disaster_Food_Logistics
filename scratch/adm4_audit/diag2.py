import json,pickle,numpy as np
from scipy.stats import pearsonr
d=pickle.load(open('scratch/adm4_audit/final.pkl','rb'))
P,Y,eligible=d['P'],d['Y'],d['eligible']; tab_raw=d['tab_raw']; tab_log=d['tab_log']
medmae=d['medmae']; zeromae=d['zeromae']
m=json.load(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json'))
# head-target association: per-head pearson r with own target vs best other target
r_own=np.array([pearsonr(P[:,i],Y[:,i]).statistic if P[:,i].std()>0 and Y[:,i].std()>0 else 0.0 for i in range(112)])
print("per-head r with own target: median",round(float(np.nanmedian(r_own)),3),"min",round(float(np.nanmin(r_own)),3),"max",round(float(np.nanmax(r_own)),3))
print("heads r>0.5:",int((r_own>0.5).sum()),"r>0.9:",int((r_own>0.9).sum()))
# count table_log == mae_zero
print("table_log==mae_zero(<=1e-6):",int((np.abs(tab_log-zeromae)<=1e-6).sum()),
      " table_raw==mae_zero:",int((np.abs(tab_raw-zeromae)<=1e-6).sum()))
print("table_raw==table_log:",int((np.abs(tab_raw-tab_log)<=1e-6).sum()))
# table_log == artifact raw-space MAE?
ar=d['art_raw']
print("table_log vs artifact(expm1 clip trainmax) <1%:",int((np.abs(tab_log-ar)/np.maximum(tab_log,1e-9)<0.01).sum()))
# ratio of table_raw / art_log(P-as-raw)
ratio=tab_raw/np.maximum(d['art_log'],1e-12)
print("ratio table_raw/art_log: median",round(float(np.median(ratio)),3),"p10",round(float(np.percentile(ratio,10)),3),"p90",round(float(np.percentile(ratio,90)),3))
# best_model column counts
import csv
rows=list(csv.DictReader(open('ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.csv')))
from collections import Counter
print("best_model counts:",Counter(r['best_model'] for r in rows))
# argmin consistency: does best_model match argmin of the three?
bad=[r['target_id'] for r in rows if r['best_model']!={'mae_raw_dnn':'RAW_DNN','mae_log1p_dnn':'LOG1P_DNN','mae_median':'MEDIAN'}[min(('mae_raw_dnn','mae_log1p_dnn','mae_median'),key=lambda k: float(r[k]))]]
print("best_model inconsistent with argmin:",len(bad),bad[:3])
# targets with n_nonzero==0 or n_test!=269
print("n_test!=269:",[r['target_id'] for r in rows if int(r['n_test'])!=269])
print("rounding: decimals present:",len(set(len(r['mae_raw_dnn'].split('.')[1]) if '.' in r['mae_raw_dnn'] else 0 for r in rows)))
# constant / zero heads list
zc=[eligible[i] for i in range(112) if np.all(P[:,i]==0)]
print("zero heads:",len(zc))
print("zero heads whose table_log==0:",int((tab_log[[eligible.index(t) for t in zc]]==0).sum()))
