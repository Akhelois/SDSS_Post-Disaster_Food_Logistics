import json
import sys
sys.path.insert(0, ".")

from tests.test_phase2y_dynamic_allocation import Phase2YCase, VILLAGE_A, ADM4_A, BERAS, saddle_payload
from services import region_allocation, region_prediction


class T(Phase2YCase):
    def runTest(self):
        pass


t = T()
t.setUp()
try:
    t.import_needs(saddle_payload(VILLAGE_A, [{**BERAS, "base": 10}]), kode=VILLAGE_A)
    t.publish_population(ADM4_A, value=300.0)
    calls = t.stub_inference({"beras_kg": 987.0})
    print("patched?", region_prediction.model_capability.__module__, region_prediction.model_capability)
    a = region_allocation.build_allocation(t.store, ADM4_A, **t.ledgers(affected_kk=10.0, damage=50.0))
    print("calls", len(calls))
    pred = a["items"][0]["prediction"]
    print("status", pred.get("status"), "reason", pred.get("reason"))
    print("category", pred.get("prediction_category"))
    print("inputs", a.get("inputs"))
finally:
    t.doCleanups()
