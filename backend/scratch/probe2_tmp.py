import sys; sys.path.insert(0, "."); sys.path.insert(0, "tests")
from test_phase2y_dynamic_allocation import *
class P(Phase2AASemanticsTest):
    def runTest(self): pass
p = P(); p.setUp(); p.addCleanup(p.tearDown)
p.import_needs(saddle_payload(VILLAGE_A, [{**BERAS, "base": 50}]), kode=VILLAGE_A)
p.publish_population(ADM4_A, value=300.0)
p.publish_households(ADM4_A, 400)
calls = p.stub_inference({"beras_kg": 987.0})
alloc = region_allocation.build_allocation(p.store, ADM4_A, **p.ledgers(affected_kk=20.0, damage=30.0))
print("calls:", len(calls), "items:", len(alloc["items"]))
for it in alloc["items"]:
    pr = it.get("prediction") or {}
    print(it["identity"].get("item_code"), pr.get("status"), pr.get("model_id"), pr.get("predicted_quantity"))
