import json, glob, requests
import numpy as np
import rasterio
from rasterio.windows import from_bounds
from rasterio.warp import transform_bounds

href=None
for p in glob.glob('integration_store/segmentation/catalog/sentinel-2-l2a*.json'):
    d=json.load(open(p))
    for s in d['scenes']:
        if s['scene_id'].startswith('S2A_MSIL2A_20220329T032541_R018_T47MPV') and s.get('band_assets',{}).get('B04'):
            href=s['band_assets']['B04']; break
    if href: break
signed=requests.get('https://planetarycomputer.microsoft.com/api/sas/v1/sign',params={'href':href},timeout=60).json()['href']
bounds=[100.309,-0.843,100.332,-0.812]
with rasterio.open(signed) as src:
    print('CRS', src.crs, 'SIZE', src.width, src.height)
    b=transform_bounds('EPSG:4326', src.crs, *bounds)
    win=from_bounds(*b, transform=src.transform)
    data=src.read(1, window=win)
    print('SHAPE', data.shape, 'DTYPE', data.dtype, 'MIN', int(data.min()), 'MAX', int(data.max()))
