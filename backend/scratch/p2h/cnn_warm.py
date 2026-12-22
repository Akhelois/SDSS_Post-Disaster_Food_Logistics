import sys, os, json, time
sys.path.insert(0, os.getcwd())
import numpy as np, keras, config
from pipeline.inference import predict_mask

m = keras.models.load_model(config.MODEL_PATH, compile=False)
img = 'evt_6.5s_106.8e_20260619_post_disaster.png'
p = os.path.join(config.INPUT_IMAGES, img)
predict_mask(m, p)   # warm-up: JIT + graph build, excluded from timing
lat, masks = [], []
for _ in range(10):
    t = time.perf_counter(); mk = predict_mask(m, p); lat.append((time.perf_counter()-t)*1000)
    masks.append(mk)
lat.sort()
mask = masks[-1]
binary = mask > 0.5
print(json.dumps({
 "first_call_excluded": True,
 "n_timed": 10,
 "mean_ms": round(sum(lat)/len(lat),2), "median_ms": round(lat[len(lat)//2],2),
 "p95_ms": round(lat[int(len(lat)*0.95)],2), "min_ms": round(lat[0],2), "max_ms": round(lat[-1],2),
 "deterministic": all(np.allclose(masks[0], x) for x in masks),
 "n_damaged_px": int(binary.sum()), "n_intact_px": int(binary.size-binary.sum()),
 "pct_damaged": round(float(binary.mean())*100,4),
 "input_hw": list(mask.shape), "params": int(m.count_params()),
}, indent=1))
