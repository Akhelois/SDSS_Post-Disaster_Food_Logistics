import sys; sys.path.insert(0, "."); sys.path.insert(0, "tests")
import json
from test_phase2y_dynamic_allocation import *
class P(Phase2YCase):
    def runTest(self): pass
if __name__ == "__main__":
    p = P(); p.setUp(); p.addCleanup(p.tearDown)
    p.import_needs(saddle_payload(VILLAGE_A, [{**BERAS, "base": 10}]), kode=VILLAGE_A)
    p.publish_population(ADM4_A, value=300.0)
    calls = p.stub_inference({"beras_kg": 987.0})
    alloc = region_allocation.build_allocation(p.store, ADM4_A, **p.ledgers(affected_kk=10.0, damage=50.0))
    print("calls:", len(calls))
    print("items:", len(alloc["items"]))
    for it in alloc["items"][:3]:
        print(json.dumps(it["prediction"], indent=1)[:1500])
