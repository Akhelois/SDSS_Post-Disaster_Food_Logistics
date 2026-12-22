import sys, os, json, time
sys.path.insert(0, os.getcwd())
import numpy as np, cv2, keras, config
from pipeline.inference import predict_mask

out = {}
t0 = time.perf_counter()
m = keras.models.load_model(config.MODEL_PATH, compile=False)
out["cnn_load_s"] = round(time.perf_counter()-t0, 3)
out["cnn_params"] = int(m.count_params())

imgs = sorted(f for f in os.listdir(config.INPUT_IMAGES) if f.endswith('.png'))
post = [f for f in imgs if 'post_disaster' in f]
scenes = []
for f in post:
    scene = f.replace('_post_disaster.png','')
    pre_path = os.path.join(config.INPUT_IMAGES, scene+'_pre_disaster.png')
    ts = time.perf_counter()
    mask = predict_mask(m, os.path.join(config.INPUT_IMAGES, f), pre_img_path=pre_path if os.path.exists(pre_path) else None)
    ms = (time.perf_counter()-ts)*1000
    binary = (mask > 0.5)
    scenes.append({
        "scene_id": scene,
        "image": f,
        "pre_image_present": os.path.exists(pre_path),
        "input_shape": list(mask.shape),
        "n_damaged_px": int(binary.sum()),
        "n_intact_px": int(binary.size - binary.sum()),
        "pct_damaged": round(float(binary.mean())*100, 4),
        "mask_min": round(float(mask.min()),6),
        "mask_max": round(float(mask.max()),6),
        "mask_mean": round(float(mask.mean()),6),
        "inference_ms": round(ms,2),
    })
out["cnn_scenes"] = scenes
out["cnn_images_available"] = len(imgs)
out["cnn_post_images"] = len(post)

# DNN real latency on a measured vector
t0=time.perf_counter()
dnn = keras.models.load_model(os.path.join('model','model_logistics.h5'), compile=False)
out["dnn_load_s"] = round(time.perf_counter()-t0,3)
x = np.array([[3.0, 3.0, 100.0, 1.0, 3.0, 10.0, 0.5]], dtype=np.float32)
dnn.predict(x, verbose=0)
lat=[]
for _ in range(20):
    t=time.perf_counter(); dnn.predict(x, verbose=0); lat.append((time.perf_counter()-t)*1000)
lat.sort()
out["dnn_latency_ms"] = {"mean":round(sum(lat)/len(lat),2),"median":round(lat[len(lat)//2],2),"p95":round(lat[int(len(lat)*0.95)],2),"n":len(lat)}
out["dnn_output_dim"] = int(dnn.output_shape[-1]) if hasattr(dnn,'output_shape') else len(dnn.outputs)

print(json.dumps(out, indent=1))
json.dump(out, open('scratch/p2h/measure.json','w'), indent=1)
