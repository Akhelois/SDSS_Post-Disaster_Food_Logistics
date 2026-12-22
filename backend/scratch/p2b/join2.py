import json, collections
from shapely.geometry import Point, shape
from shapely.prepared import prep
import geopandas as gpd
import pandas as pd, os
base='data/batas_desa'
parq=os.path.join(base,'IDN_Final_WGS84.parquet')
gdf=gpd.read_parquet(parq) if os.path.exists(parq) else gpd.read_file(os.path.join(base,'IDN_Final_WGS84.shp'))
print("boundary crs:", gdf.crs)
print("boundary rows:", len(gdf))
print("boundary geom valid:", int(gdf.geometry.is_valid.sum()), "of", len(gdf))
d=json.load(open('output/sdss_result.geojson'))
pts=[]
for f in d['features']:
    g=f.get('geometry')
    if not g or g.get('type')!='Point': continue
    pts.append((f['properties'], Point(g['coordinates'][0],g['coordinates'][1])))
print("points:",len(pts))
# spatial index
sidx=gdf.sindex
cls=collections.Counter(); codes=collections.Counter()
for props,p in pts:
    hits=list(sidx.query(p, predicate='within'))
    if len(hits)==1:
        cls['EXACT_SINGLE_MATCH']+=1
        codes[str(gdf.iloc[hits[0]]['ADM4_PCODE'])]+=1
    elif len(hits)>1:
        cls['MULTIPLE_MATCH']+=1
    else:
        cls['OUTSIDE_BOUNDARY']+=1
print("classification:",dict(cls))
print("distinct ADM4 matched:",len(codes))
