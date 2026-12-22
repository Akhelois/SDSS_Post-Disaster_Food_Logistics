import json, sys
sys.path.insert(0,'.')
from integration.store import IntegrationStore
from services.region_evaluation import evaluate_region
store = IntegrationStore(paths=None)
codes = ["ID6201060001","ID3508130005","ID1371110021","ID6208021004","ID8106010010","ID3671042002","ID1905030010"]
out=[]
for c in codes:
    d = evaluate_region(store, c)
    out.append({"code":c,"desa":d['identity']['desa'],"sadd":d['sadd']['status'],
      "sadd_cats":d['sadd'].get('categories_total'),"dnn":d['dnn']['status'],
      "preds":d['dnn']['predictions_available'],
      "heads":(d['dnn']['model'] or {}).get('active_targets_count'),
      "targets_status":d['targets'].get('status'),"targets_total":d['targets'].get('total'),
      "residual":d['residual'].get('status'),"residual_total":d['residual'].get('total'),
      "cnn":d['badges']['cnn'],"damage":d['badges']['damage'],"building":d['badges']['building'],
      "dnn_reason":d['dnn'].get('reason','')[:120]})
json.dump(out, open('scratch/_pv_out.json','w'), indent=1, default=str)
for r in out: print(r)
