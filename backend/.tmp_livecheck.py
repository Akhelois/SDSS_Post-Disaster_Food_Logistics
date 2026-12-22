from pathlib import Path
from integration.dnn_lookup import record
from integration.dynamic_dnn.pipeline import infer_dynamic_batch
b = record("ID6201060001")
vec = b['features']['vector']
tids = list(b['predictions'])
live = infer_dynamic_batch(Path('integration_store'), tids, vec)
bad = [(t, b['predictions'][t], live.get(t)) for t in tids
       if live.get(t) is None or abs(float(b['predictions'][t]) - float(live[t])) > 1e-3]
print("tids", len(tids), "live", len(live), "mismatch", len(bad), bad[:3])
