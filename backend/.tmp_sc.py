import json
from integration.store import IntegrationStore
from integration.dnn_lookup import record
from services.region_allocation import build_allocation
from services.region_evaluation import allocation_lookup
store = IntegrationStore(paths=None)
code = "ID6201060001"
b = record(code)
alloc = build_allocation(store, code, lookup=allocation_lookup(b))
print("STATUS", alloc.get("status"), "| inputs", alloc.get("inputs"))
preds = [i for i in alloc["items"] if (i.get("prediction") or {}).get("status") == "available"]
print("predicted rows", len(preds), "items", len(alloc["items"]))
print(json.dumps(preds[0]["prediction"], ensure_ascii=False)[:1200])
