import json, collections, hashlib
d=json.load(open('output/sdss_result.geojson',encoding='utf-8'))
rows=[]
for x in d['features']:
    g=x['geometry']; p=dict(x['properties']); p['_lon']=g['coordinates'][0]; p['_lat']=g['coordinates'][1]; rows.append(p)
print("source records:",len(rows))
def A(r): return (r.get('source'), r['_lon'], r['_lat'], str(r.get('event_date')))
def B(r): return (r.get('source'), round(r['_lon'],5), round(r['_lat'],5), str(r.get('event_date')))
def C(r): return (r.get('source'), round(r['_lon'],5), round(r['_lat'],5), (str(r.get('event_date'))[:10] or None))
for n,fn in (('A',A),('B',B),('C',C)):
    u={fn(r) for r in rows}
    print(f"  {n}: unique={len(u)} reduction={100*(1-len(u)/len(rows)):.1f}%")
by=collections.defaultdict(list)
for r in rows: by[r.get('source')].append(r)
print("\nper source (B):")
for s,rs in sorted(by.items(),key=lambda kv:-len(kv[1])):
    u={B(r) for r in rs}
    print(f"  {s}: records={len(rs)} unique_B={len(u)} reduction={100*(1-len(u)/len(rs)):.1f}%")
# coord repeats
co=collections.Counter((round(r['_lon'],5),round(r['_lat'],5)) for r in rows)
print("\nrepeated coords:",sum(1 for c in co.values() if c>1),"| extra rows:",sum(c-1 for c in co.values() if c>1))
# coords with multiple dates
cd=collections.defaultdict(set)
for r in rows: cd[(round(r['_lon'],5),round(r['_lat'],5))].add(str(r.get('event_date'))[:10])
print("coords with >1 date:",sum(1 for v in cd.values() if len(v)>1))
# identical attributes
sig=collections.Counter(hashlib.sha256(json.dumps({k:v for k,v in r.items() if not k.startswith('_')},sort_keys=True,default=str).encode()).hexdigest() for r in rows)
print("attribute-identical extra rows:",sum(c-1 for c in sig.values() if c>1))
