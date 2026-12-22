import json, hashlib, collections
import geopandas as gpd, os
from shapely.geometry import Point
BOUNDARY='data/batas_desa/IDN_Final_WGS84.parquet'
GEO='output/sdss_result.geojson'
gdf=gpd.read_parquet(BOUNDARY); sidx=gdf.sindex
doc=json.load(open(GEO,encoding='utf-8'))
feats=doc['features']
print("features:",len(feats))
def key(p,lon,lat):
    pl=json.dumps({'source':p.get('source') or '','scene_id':p.get('scene_id') or '',
        'event_date':str(p.get('event_date') or ''),'processed_at':str(p.get('processed_at') or ''),
        'lon':repr(round(float(lon),7)),'lat':repr(round(float(lat),7)),
        'disaster_type':p.get('disaster_type') or '','confidence':repr(round(float(p.get('confidence') or 0.0),4))},
        sort_keys=True,separators=(',',':'))
    return hashlib.sha256(pl.encode()).hexdigest()
rows=[]
for f in feats:
    g=f['geometry']; p=dict(f['properties'])
    lon,lat=g['coordinates'][0],g['coordinates'][1]
    h=list(sidx.query(Point(lon,lat),predicate='within'))
    code=str(gdf.iloc[h[0]]['ADM4_PCODE']) if len(h)==1 else None
    rows.append(dict(props=p,lon=lon,lat=lat,adm4=code,nhits=len(h),key=key(p,lon,lat)))
no_wil=[r for r in rows if (r['props'].get('wilayah') or 'Tidak Diketahui')=='Tidak Diketahui']
print("records with wilayah == 'Tidak Diketahui':",len(no_wil))
for r in no_wil:
    p=r['props']
    print(json.dumps({k:p.get(k) for k in ('source','scene_id','event_date','processed_at','confidence','disaster_type','wilayah','ADM4_EN','ADM3_EN','ADM2_EN','ADM1_EN','ADM4_PCODE')},ensure_ascii=False,indent=1))
    print("  lon/lat:",r['lon'],r['lat'],"| nhits:",r['nhits'],"| adm4:",r['adm4'],"| key:",r['key'][:16])
