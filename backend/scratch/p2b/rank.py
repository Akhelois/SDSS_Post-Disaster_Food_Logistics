import sys, os as _os
sys.path.insert(0, _os.getcwd())
import json, collections, geopandas as gpd, os
from shapely.geometry import Point
from unittest import mock
from services import logistics
base='data/batas_desa'; parq=os.path.join(base,'IDN_Final_WGS84.parquet')
gdf=gpd.read_parquet(parq) if os.path.exists(parq) else gpd.read_file(os.path.join(base,'IDN_Final_WGS84.shp'))
sidx=gdf.sindex
d=json.load(open('output/sdss_result.geojson'))
rows=[]
for f in d['features']:
    g=f.get('geometry'); p=dict(f['properties'])
    if not g or g.get('type')!='Point': continue
    p['_pt']=Point(g['coordinates'][0],g['coordinates'][1]); p['_lon']=round(g['coordinates'][0],5); p['_lat']=round(g['coordinates'][1],5)
    rows.append(p)
for r in rows:
    h=list(sidx.query(r['_pt'],predicate='within'))
    r['_adm4']=str(gdf.iloc[h[0]]['ADM4_PCODE']) if len(h)==1 else None
src=collections.Counter(r['_adm4'] for r in rows if r['_adm4'])
seen=collections.defaultdict(set)
for r in rows:
    if r['_adm4']: seen[r['_adm4']].add((r.get('source'),r['_lon'],r['_lat'],str(r.get('event_date'))))
uniq={a:len(v) for a,v in seen.items()}
# use a fixed synthetic population and elapsed=None-safe: only compare damage pillar effect
def score(counts, pop=5000.0, elapsed=10.0):
    zs=[{"desa":a,"count":c,"elapsed_hours":elapsed} for a,c in counts.items()]
    with mock.patch.object(logistics,'get_population_for_desa',lambda n,p:pop):
        out=logistics.calculate_priority_scores(zs)
    return {z['desa']:z['priority_score'] for z in out if z['priority_score'] is not None}
base_s=score(src); alt_s=score(uniq)
common=set(base_s)&set(alt_s)
# rank correlation
def ranks(m):
    order=sorted(m, key=lambda k:-m[k]); return {k:i+1 for i,k in enumerate(order)}
rb, ra = ranks(base_s), ranks(alt_s)
diffs=[abs(rb[k]-ra[k]) for k in common]
import statistics
print(f"zones scored: baseline {len(base_s)} alt {len(uniq and alt_s)}")
print(f"rank Spearman approx: mean abs rank shift {statistics.mean(diffs):.1f}, max {max(diffs)}")
print(f"top-10 overlap: {len(set(sorted(base_s,key=lambda k:-base_s[k])[:10]) & set(sorted(alt_s,key=lambda k:-alt_s[k])[:10]))}/10")
