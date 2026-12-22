import json, collections, geopandas as gpd, os
from shapely.geometry import Point
base='data/batas_desa'; parq=os.path.join(base,'IDN_Final_WGS84.parquet')
gdf=gpd.read_parquet(parq) if os.path.exists(parq) else gpd.read_file(os.path.join(base,'IDN_Final_WGS84.shp'))
sidx=gdf.sindex
d=json.load(open('output/sdss_result.geojson'))
rows=[]
for f in d['features']:
    g=f.get('geometry'); p=dict(f['properties'])
    if not g or g.get('type')!='Point': continue
    pt=Point(g['coordinates'][0],g['coordinates'][1]); p['_pt']=pt
    p['_lon']=round(g['coordinates'][0],5); p['_lat']=round(g['coordinates'][1],5)
    rows.append(p)
def adm(pt):
    h=list(sidx.query(pt,predicate='within'))
    return str(gdf.iloc[h[0]]['ADM4_PCODE']) if len(h)==1 else None
for r in rows: r['_adm4']=adm(r['_pt'])
# three counts per ADM4
src=collections.Counter(); uniq=collections.Counter(); grp=collections.Counter()
for r in rows:
    a=r['_adm4']
    if not a: continue
    src[a]+=1
    uniq[a]+= (1 if None else 0)  # placeholder
# unique observation = distinct (source, coord, event_date)
seen=collections.defaultdict(set)
for r in rows:
    a=r['_adm4']
    if not a: continue
    seen[a].add((r.get('source'),r['_lon'],r['_lat'],str(r.get('event_date'))))
uniq={a:len(v) for a,v in seen.items()}
# candidate event group = distinct scene_id|date per source
ge=collections.defaultdict(set)
for r in rows:
    a=r['_adm4']
    if not a: continue
    ge[a].add((r.get('source'), str(r.get('scene_id')), str(r.get('event_date'))))
grp={a:len(v) for a,v in ge.items()}
print(f"ADM4 with any point: {len(src)}")
tot_src=sum(src.values()); tot_uniq=sum(uniq.values()); tot_grp=sum(grp.values())
print(f"source_record_count total   = {tot_src}")
print(f"unique_observation_count    = {tot_uniq}")
print(f"candidate_event_group_count = {tot_grp}")
red_u=100*(1-tot_uniq/tot_src); red_g=100*(1-tot_grp/tot_src)
print(f"reduction vs source: unique {red_u:.1f}% | groups {red_g:.1f}%")
import statistics
diffs=[src[a]-uniq[a] for a in src]
print(f"per-ADM4 count change: median {statistics.median(diffs)} max {max(diffs)} zeros {sum(1 for v in diffs if v==0)}")
