import sys; sys.path.insert(0, "."); sys.path.insert(0, "tests")
from test_phase2v_needs_downstream import *
import io, contextlib

class P(DynamicItemsTest):
    def runTest(self): pass

p = P(); p.setUp(); p.addCleanup(p.tearDown)
cases = [
    (VILLAGE_A, sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg")),
    (VILLAGE_B, multi_payload(VILLAGE_B, [
        {"name": "Beras", "satuan": "Kg", "base": 12},
        {"name": "Air Minum", "satuan": "Liter", "base": 30},
        {"name": "Selimut", "satuan": "Lembar", "base": 5}])) ,
]
for kode, pl in cases:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = p.run_needs(pl, kode=kode)
    print("kode", kode, "rc", rc)
    print("OUT:", buf.getvalue()[-900:])
    doc = p.store.read_published("fact_needs")
    print("rows:", len(doc["rows"]) if doc else None)
