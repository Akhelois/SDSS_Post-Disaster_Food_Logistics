import json
from integration.dnn_lookup import record, summary
codes = ["ID3508130005","ID1371110021","ID6208021004","ID8106010010","ID3671042002","ID1905030010"]
for c in codes:
    r = record(c)
    if not r:
        print(c, "NO_BATCH_RECORD"); continue
    preds = r.get("predictions") or {}
    print(c, r.get("status"), "heads", len(preds), "nonzero", len(r.get("nonzero_predictions") or {}), "pop", (r.get("features") or {}).get("vector", [None])[0])
print("summary", json.dumps(summary(), ensure_ascii=False)[:400])
