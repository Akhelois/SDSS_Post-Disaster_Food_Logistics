import sys; sys.path.insert(0, "."); sys.path.insert(0, "tests")
from test_phase2v_needs_downstream import *
import io, contextlib, json
class P(DynamicItemsTest):
    def runTest(self): pass
p = P(); p.setUp(); p.addCleanup(p.tearDown)
pl = multi_payload(VILLAGE_B, [
    {"name":"Beras","satuan":"Kg","base":12},
    {"name":"Air Minum","satuan":"Liter","base":30},
    {"name":"Selimut","satuan":"Lembar","base":5}])
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    p.run_needs(pl, kode=VILLAGE_B)
doc = p.store.read_published("fact_needs")
print("rows len:", len(doc["rows"]))
print(json.dumps(doc["rows"], indent=1)[:1200])
