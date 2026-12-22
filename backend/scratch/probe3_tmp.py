import sys; sys.path.insert(0, "."); sys.path.insert(0, "tests")
from test_phase2y_dynamic_allocation import *
import services.region_allocation as ra
class P(Phase2YCase):
    def runTest(self): pass
p = P(); p.setUp(); p.addCleanup(p.tearDown)
p.import_needs(saddle_payload(VILLAGE_A, [{**BERAS, "base": 10}]), kode=VILLAGE_A)
p.publish_population(ADM4_A, value=300.0)
calls = p.stub_inference({"beras_kg": 987.0})
from services import region_prediction as rp
orig = ra.predict_or_load
def wrapped(*a, **k):
    print("predict_or_load called; inputs=", k.get("inputs"), "reason=", k.get("reason"))
    return orig(*a, **k)
ra.predict_or_load = wrapped
alloc = ra.build_allocation(p.store, ADM4_A, **p.ledgers(affected_kk=10.0, damage=50.0))
print("calls:", len(calls))
print("inputs_reason:", alloc.get("inputs_reason"))
print("input_support:", alloc.get("input_support"))
