import json, collections
d=json.load(open('output/sdss_result.geojson'))
rows=[]
for f in d['features']:
    g=f['geometry']; p=dict(f['properties'])
    p['_lon']=g['coordinates'][0]; p['_lat']=g['coordinates'][1]
    rows.append(p)
print("rows:",len(rows))
def A(r):  # exact coords + exact event_date string
    return (r.get('source'), r['_lon'], r['_lat'], str(r.get('event_date')))
def B(r):  # rounded 5dp + exact event_date
    return (r.get('source'), round(r['_lon'],5), round(r['_lat'],5), str(r.get('event_date')))
def C(r):  # rounded 5dp + date-only normalized
    v=str(r.get('event_date') or '')
    return (r.get('source'), round(r['_lon'],5), round(r['_lat'],5), v[:10] if v else None)
for name,fn in (("A exact+exact",A),("B round5+exact",B),("C round5+dateonly",C)):
    u={fn(r) for r in rows}
    print(f"{name}: unique={len(u)} reduction={100*(1-len(u)/len(rows)):.1f}% merged={len(rows)-len(u)}")
# timezone effect on 'date-only'
tz=collections.Counter()
for r in rows:
    v=str(r.get('event_date') or '')
    if not v: tz['missing']+=1
    elif v.endswith('+00:00') or v.endswith('Z'): tz['utc']+=1
    elif '+' in v[10:] or v[19:].startswith('+'): tz['offset']+=1
    else: tz['naive']+=1
print("event_date tz:",dict(tz))
# how many would change date if UTC->Jakarta? check utc rows only
utc=[r for r in rows if str(r.get('event_date') or '').endswith('+00:00')]
print("utc rows:",len(utc),"| date-only(direct) vs date-only(+7h) may differ")
