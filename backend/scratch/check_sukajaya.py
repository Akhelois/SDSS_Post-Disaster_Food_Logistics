import json, sys, time
sys.path.insert(0, ".")
from integration.store import IntegrationStore
from services.region_allocation import build_allocation

codes = sys.argv[1:] or ["ID3201271005"]
for code in codes:
    t=time.time()
    store=IntegrationStore()
    body=build_allocation(store, code)
    dt=time.time()-t
    print(code, body.get("status"), f"{dt:.2f}s")
    print("  identity", body.get("identity",{}).get("desa"), body.get("identity",{}).get("kecamatan"))
    print("  items", body.get("items_total"), "pred_ok", body.get("predictions_available"), "pred_bad", body.get("predictions_unavailable"))
    print("  model", {k:body.get("model",{}).get(k) for k in ("loaded","model_version","active_targets_count")})
    fb=body.get("fallback") or {}
    print("  fallback level", fb.get("level"), "origin", fb.get("origin_name"), "items", len(fb.get("items") or []))
    if body.get("items"):
        it=body["items"][0]
        print("  item0", it["identity"]["item_code"], it["identity"]["horizon"], "pred", (it["prediction"] or {}).get("status"), (it["prediction"] or {}).get("reason"))
    if fb.get("items"):
        it=fb["items"][0]
        print("  fb item0", it.get("category_code"), it.get("level"), "pred", (it.get("prediction") or {}).get("status"), (it.get("prediction") or {}).get("reason"))
