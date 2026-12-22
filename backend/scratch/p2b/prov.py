import json, collections, os
d=json.load(open('output/sdss_result.geojson'))
f=[x['properties'] for x in d['features']]
print("total:",len(f))
for k in ('source','scene_id','event_date','processed_at','confidence','disaster_type'):
    n=sum(1 for p in f if p.get(k) not in (None,''))
    print(f"  {k}: {n}/{len(f)} ({n/len(f)*100:.1f}%)")
print("\nrecords with NO source:",sum(1 for p in f if not p.get('source')))
print("records with no event_date:",sum(1 for p in f if not p.get('event_date')))
# reconstructability: has source + scene_id
recon=sum(1 for p in f if p.get('source') and p.get('scene_id'))
print("reconstructable (source+scene_id):",recon)
print("has source but no scene_id:",sum(1 for p in f if p.get('source') and not p.get('scene_id')))
# timezone check on event_date
tz=collections.Counter()
for p in f:
    v=str(p.get('event_date') or '')
    if not v: tz['missing']+=1
    elif v.endswith('+00:00') or v.endswith('Z'): tz['utc']+=1
    elif '+' in v[10:] or v.endswith('+07:00'): tz['offset']+=1
    else: tz['naive']+=1
print("event_date tz:",dict(tz))
