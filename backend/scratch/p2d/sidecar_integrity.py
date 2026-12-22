import json, hashlib, collections, geopandas as gpd
from shapely.geometry import Point
S='scratch/p2b/spatial_provenance.json'
s=json.load(open(S,encoding='utf-8'))
recs=s['records']
print("sidecar records:",len(recs))
print("feature_count declared:",s['source_snapshot']['feature_count'])
print("keys present:",sum(1 for r in recs if r.get('source_record_key')))
keys=[r['source_record_key'] for r in recs]
print("collisions:",len(keys)-len(set(keys)))
st=collections.Counter(r['spatial_match_status'] for r in recs)
print("status:",dict(st))
print("declared status_counts:",s['status_counts'])
print("unknown statuses:",set(st)-{'SINGLE_ADM4_SPATIAL_MATCH','MULTIPLE_ADM4_SPATIAL_MATCH','OUTSIDE_BOUNDARY','INVALID_GEOMETRY','UNRESOLVED'})
bad_out=[r for r in recs if r['spatial_match_status']=='OUTSIDE_BOUNDARY' and r['matched_adm4_code']]
bad_sin=[r for r in recs if r['spatial_match_status']=='SINGLE_ADM4_SPATIAL_MATCH' and not r['matched_adm4_code']]
print("OUTSIDE with adm4 (must be 0):",len(bad_out))
print("SINGLE without adm4 (must be 0):",len(bad_sin))
# hierarchy consistency
gdf=gpd.read_parquet('data/batas_desa/IDN_Final_WGS84.parquet')
codes=set(gdf['ADM4_PCODE'].astype(str))
badh=[r for r in recs if r['spatial_match_status']=='SINGLE_ADM4_SPATIAL_MATCH' and r['matched_adm4_code'] not in codes]
print("adm4 not in boundary registry:",len(badh))
