import sys; sys.path.insert(0, "."); sys.path.insert(0, "tests")
from test_phase2v_needs_downstream import *
import io, contextlib, json
class P(DynamicItemsTest):
    def runTest(self): pass
p = P(); p.setUp(); p.addCleanup(p.tearDown)
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    p.import_needs(sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"), kode=VILLAGE_A)
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    out = p.run_needs(multi_payload(VILLAGE_B, [
        {"name":"Beras","satuan":"Kg","base":12},
        {"name":"Air Minum","satuan":"Liter","base":30},
        {"name":"Selimut","satuan":"Lembar","base":5}]), kode=VILLAGE_B)
print("CODE", out[0])
s = out[1]
print("LEN", len(s))
print(s[-2000:])
