import sys; sys.path.insert(0, "."); sys.path.insert(0, "tests")
from test_phase2y_dynamic_allocation import *
from services import region_allocation as ra
class P(Phase2YCase):
    def runTest(self): pass
p = P(); p.setUp(); p.addCleanup(p.tearDown)
p.import_needs(saddle_payload(VILLAGE_A, [{**BERAS, "base": 10}]), kode=VILLAGE_A)
p.publish_population(ADM4_A, value=300.0)
calls = p.stub_inference({"beras_kg": 987.0})
alloc = ra.build_allocation(p.store, ADM4_A, **p.ledgers(affected_kk=10.0, damage=50.0))
print("calls:", len(calls))
print("pred:", alloc["items"][0]["prediction"]["status"], alloc["items"][0]["prediction"]["reason"])
print("model:", alloc.get("model"))
