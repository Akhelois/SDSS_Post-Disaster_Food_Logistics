import json
from integration.store import IntegrationStore
from services.region_evaluation import evaluate_region
store = IntegrationStore(paths=None)
codes = ["ID6201060001","ID3508130005","ID1371110021","ID6208021004","ID8106010010","ID3671042002","ID1905030010"]
for c in codes:
    d = evaluate_region(store, c)
    t = d["targets"]["summary"]; dn = d["dnn"]
    print(c, d.get("name") or d.get("desa"), "| tgt", t["targets_total"], "est", t["targets_estimasi"], "real", t["targets_data_real"],
          "preds", t["predictions_available"], "pairs", t["residual_pairs_estimasi"], t["residual_pairs_data_real"],
          "| dnn", dn["status"], dn.get("predictions_available"), "cmp", dn.get("comparison_pairs"),
          "| alloc", d["allocation"]["status"])
