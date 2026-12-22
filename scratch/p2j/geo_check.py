import json, glob, re, math
import numpy as np

def pts(w):
    n = [float(v) for v in re.findall(r"-?\d+\.?\d*", w)]
    return [(n[i], n[i+1]) for i in range(0, len(n)-1, 2)]

def affine(p):
    d = json.load(open(p))
    xy = {f['properties']['uid']: f['wkt'] for f in d['features']['xy']}
    ll = {f['properties']['uid']: f['wkt'] for f in d['features']['lng_lat']}
    A, B, us = [], [], []
    for u in xy:
        if u not in ll: continue
        a, b = pts(xy[u]), pts(ll[u])
        if len(a) != len(b): continue
        A.extend([[x, y, 1.0] for x, y in a]); B.extend(b)
    if len(A) < 3: return None, None
    A = np.array(A, float); B = np.array(B, float)
    coef, *_ = np.linalg.lstsq(A, B, rcond=None)
    res = float(np.abs(A @ coef - B).max())
    return coef, res

out = []
for dis in ['palu-tsunami', 'hurricane-michael', 'hurricane-florence', 'santa-rosa-wildfire']:
    files = sorted(glob.glob(f'training/labels/{dis}_*_post_disaster.json'))
    ext = []
    for f in files:
        coef, res = affine(f)
        if coef is None: continue
        c = np.array([[0,0,1],[1024,0,1],[0,1024,1],[1024,1024,1]], float) @ coef
        ext.append((f.split('_')[-3], c[:,0].min(), c[:,0].max(), c[:,1].min(), c[:,1].max(), res))
    touch = 0; touch_rows = 1e9
    for i in range(len(ext)):
        for j in range(i+1, len(ext)):
            a, b = ext[i], ext[j]
            ovx = (min(a[2],b[2]) - max(a[1],b[1])) / (a[2]-a[1])
            ovy = (min(a[4],b[4]) - max(a[3],b[3])) / (a[4]-a[3])
            gx = max(b[1]-a[2], a[1]-b[2]); gy = max(b[3]-a[4], a[3]-b[4])
            if ovx > 0.98 and abs(gy) < 1e-3:
                touch += 1; touch_rows = min(touch_rows, 1024)
            if ovy > 0.98 and abs(gx) < 1e-3:
                touch += 1
    out.append({"disaster": dis, "scenes": len(ext), "adjacent_pairs": touch,
                "max_affine_residual_deg": max(e[5] for e in ext) if ext else None})
    print(out[-1])

# footprint continuity: tiles adjacent within 0.1 px of 1024 grid
print("ALL", out)
