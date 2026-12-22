import json, collections, hashlib
d=json.load(open('output/sdss_result.geojson'))
rows=[]
for f in d['features']:
    p=dict(f['properties']); g=f['geometry']
    p['_lon']=g['coordinates'][0] if g else None
    p['_lat']=g['coordinates'][1] if g else None
    rows.append(p)
by=collections.defaultdict(list)
for r in rows: by[r.get('source')].append(r)
for src,rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
    print(f"== {src}: {len(rs)} rows")
    sig=collections.Counter(hashlib.sha256(json.dumps({k:v for k,v in r.items() if not k.startswith('_')},sort_keys=True,default=str).encode()).hexdigest() for r in rs)
    print(f"   identical full-record extra rows: {sum(c-1 for c in sig.values() if c>1)}")
    cd=collections.Counter((round(r['_lon'],5),round(r['_lat'],5),str(r.get('event_date'))) for r in rs if r['_lon'] is not None)
    print(f"   same coord+date extra rows: {sum(c-1 for c in cd.values() if c>1)}")
    co=collections.defaultdict(set)
    for r in rs:
        if r['_lon'] is not None: co[(round(r['_lon'],5),round(r['_lat'],5))].add(str(r.get('event_date')))
    print(f"   coords with >1 distinct date: {sum(1 for v in co.values() if len(v)>1)}")
    sc=collections.Counter(r.get('scene_id') for r in rs)
    print(f"   distinct scene_id {len(sc)}, repeated scene_id {sum(1 for c in sc.values() if c>1)}")
    print()
