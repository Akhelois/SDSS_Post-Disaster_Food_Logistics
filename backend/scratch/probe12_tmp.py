import sys, json, statistics
from pathlib import Path
sys.path.insert(0, ".")
from integration.dynamic_dnn.pipeline import infer_dynamic_batch
root = Path("integration_store")
tids = ["beras::umum::bencana::need_7d::kg","air_minum::umum::bencana::need_7d::liter"]
for vec in ([300,3,10,50],[1000,300,20,30],[3000,700,0,0],[20000,6000,50,100],[50000,15000,200,200]):
    print(vec, infer_dynamic_batch(root, tids, vec))
# observed y range from published fact_needs for beras need_7d
doc = json.load(open("integration_store/published/fact_needs.json"))
ys = [r["value"] for r in doc["rows"] if r.get("category_code")=="beras" and r.get("horizon")=="need_7d"]
print("rows", len(doc["rows"]), "beras7d n:", len(ys))
if ys:
    ys.sort(); print("min", ys[0], "p50", ys[len(ys)//2], "p99", ys[int(len(ys)*.99)], "max", ys[-1])
