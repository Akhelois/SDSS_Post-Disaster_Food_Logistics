import os
os.environ["TF_FORCE_GPU_ALLOW_GROWTH"] = "true"
import json
from integration.xbd_damage_train import train
r = train(epochs=14, batch_size=2, max_scenes=120)
print("RESULT", json.dumps({k: r[k] for k in ("status", "test", "input_dependence", "criteria")}))
