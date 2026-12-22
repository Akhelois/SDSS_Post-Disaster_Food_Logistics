import json, collections
import geopandas as gpd, os
from shapely.geometry import Point
d=json.load(open('output/sdss_result.geojson'))
feats=d['features']
n0=len(feats)
print("stage0 geojson features:",n0)
# stage1: geometry point
pts=[f for f in feats if f.get('geometry') and f['geometry'].get('type')=='Point']
print("stage1 point geometry:",len(pts))
# stage2: confidence >= 0.2
conf=[f for f in pts if (f['properties'].get('confidence') or 0)>=0.2]
print("stage2 confidence>=0.2:",len(conf))
# stage3: within join
base='data/batas_desa'; parq=os.path.join(base,'IDN_Final_WGS84.parquet')
gdf=gpd.read_parquet(parq) if os.path.exists(parq) else gpd.read_file(os.path.join(base,'IDN_Final_WGS84.shp'))
sidx=gdf.sindex
inside=[]; outside=[]
for f in conf:
    g=f['geometry']; p=Point(g['coordinates'][0],g['coordinates'][1])
    h=list(sidx.query(p,predicate='within'))
    (inside if len(h)==1 else outside).append(f)
print("stage3 within single:",len(inside)," outside:",len(outside))
# stage4: mask_keep = source in (BMKG,PetaBencana) OR index_right notna
keep=[f for f in inside if True]
print("stage4 kept (all inside have index_right):",len(keep))
# stage5: desa_col != 'Tidak Diketahui'
vd=[f for f in keep if (f['properties'].get('ADM4_EN') or f['properties'].get('ADM3_EN') or '') != 'Tidak Diketahui']
print("stage5 after desa_col filter:",len(vd))
print("=> note: ADM cols in geojson empty, so desa_col falls back to wilayah; see report")
# simulate: desa_col = wilayah
vd2=[f for f in keep if (f['properties'].get('wilayah') or 'Tidak Diketahui') != 'Tidak Diketahui']
print("stage5b with wilayah column:",len(vd2))
for f in outside[:3]:
    print("  outside sample:",f['properties'].get('source'),f['properties'].get('wilayah'))
