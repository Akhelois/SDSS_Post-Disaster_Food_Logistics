import sys; sys.path.insert(0, "."); sys.path.insert(0, "tests")
from test_phase2v_needs_downstream import *
import io, contextlib, json
from integration import needs_view
class P(DynamicItemsTest):
    def runTest(self): pass
p = P(); p.setUp(); p.addCleanup(p.tearDown)
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    p.import_needs(sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"), kode=VILLAGE_A)
    one = needs_view.village_needs(p.store, ADM4_A)
print("first:", one["items_total"], one["item_catalog"][0]["item_label"])
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    p.import_needs(multi_payload(VILLAGE_B, [
        {"name":"Beras","satuan":"Kg","base":12},
        {"name":"Air Minum","satuan":"Liter","base":30},
        {"name":"Selimut","satuan":"Lembar","base":5}]), kode=VILLAGE_B)
    three = needs_view.village_needs(p.store, ADM4_B)
doc = p.store.read_published("fact_needs")
print("doc rows:", len(doc["rows"]))
lv = needs_view.index_by_level(doc, registry=p.registry)
print("levels:", {k: len(v) for k,v in lv.items()}, {k: list(v)[:3] for k,v in lv.items()})
print("three:", three["items_total"], three.get("status"), three.get("reason"))
print("ADM4_A", ADM4_A, "ADM4_B", ADM4_B, "VILLAGE_B", VILLAGE_B)
