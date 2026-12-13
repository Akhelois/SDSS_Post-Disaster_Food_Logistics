import sys
sys.path.insert(0,".")
from integration.store import IntegrationStore
from services.region_allocation import build_allocation
s=IntegrationStore()
b=build_allocation(s,"ID1105181010")
fb=b.get("fallback") or {}
print("status",b.get("status"),"level",fb.get("level"),"origin",fb.get("origin_name"),"attributed",fb.get("attributed_to"))
from collections import Counter
print(Counter(i.get("level") for i in fb.get("items") or []))
it=(fb.get("items") or [{}])[0]
print(sorted(it.keys()))
print({k:it.get(k) for k in ("category_code","level","attributed_to","origin_name","status")})
print("pred",(it.get("prediction") or {}).get("status"))
