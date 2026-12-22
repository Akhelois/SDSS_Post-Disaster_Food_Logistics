import sys; sys.path.insert(0, "."); sys.path.insert(0, "tests")
from test_phase2v_needs_downstream import *
import io, contextlib, json
from integration import needs_view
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
r = doc["rows"][0]
print("row keys:", sorted(r))
print("admin_code:", r.get("admin_code"), "adm4:", r.get("adm4"))
lv = needs_view.index_by_level(doc, registry=p.registry)
print("levels:", {k: len(v) for k,v in lv.items()})
for k in lv:
    if k=='desa': print("desa codes:", list(lv[k]))
    for code, recs in list(lv[k].items())[:2]: print(" ", k, code, len(recs))
v = needs_view.village_needs(p.store, ADM4_B)
print("village_needs status:", v.get("status"), "items:", len(v.get("items", [])))
print("reason:", v.get("reason"), v.get("unavailable_reason"))
