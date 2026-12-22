import json, collections, geopandas as gpd, os
from shapely.geometry import Point
base='data/batas_desa'; parq=os.path.join(base,'IDN_Final_WGS84.parquet')
gdf=gpd.read_parquet(parq) if os.path.exists(parq) else gpd.read_file(os.path.join(base,'IDN_Final_WGS84.shp'))
sidx=gdf.sindex
d=json.load(open('output/sdss_result.geojson'))
rows=[]
for f in d['features']:
    g=f['geometry']; p=dict(f['properties'])
    p['_lon']=g['coordinates'][0]; p['_lat']=g['coordinates'][1]
    h=list(sidx.query(Point(p['_lon'],p['_lat']),predicate='within'))
    p['_in']= (len(h)==1)
    rows.append(p)
inside=[r for r in rows if r['_in']]
print("inside:",len(inside),"of",len(rows))
def keys(rs, mode):
    out=set()
    for r in rs:
        v=str(r.get('event_date') or '')
        if mode=='exact': out.add((r.get('source'), round(r['_lon'],5), round(r['_lat'],5), v))
        else: out.add((r.get('source'), round(r['_lon'],5), round(r['_lat'],5), v[:10] if v else None))
    return out
for m in ('exact','dateonly'):
    u=keys(inside,m)
    print(f"inside {m}: unique={len(u)} (Phase2B reported 1693)")
# also count uniqueness with source excluded (coords+date only)
u2={(round(r['_lon'],5),round(r['_lat'],5),str(r.get('event_date'))) for r in inside}
print("inside coords+date (ignoring source):",len(u2))
