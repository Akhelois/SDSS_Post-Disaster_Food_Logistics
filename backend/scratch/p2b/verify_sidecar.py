import json, hashlib, random
a=json.load(open('scratch/p2b/spatial_provenance.json',encoding='utf-8'))
h1=hashlib.sha256(json.dumps(a, sort_keys=True, separators=(',',':')).encode()).hexdigest()
# regenerate inner records sorted -> identical content set
def recsig(recs):
    return sorted(json.dumps(r,sort_keys=True,separators=(',',':')) for r in recs)
# simulate row-order change: shuffle source features, recompute keys only
src=json.load(open('output/sdss_result.geojson',encoding='utf-8'))
feats=src['features'][:500]
def key(p,lon,lat):
    payload=json.dumps({'source':p.get('source') or '','scene_id':p.get('scene_id') or '',
        'event_date':str(p.get('event_date') or ''),'processed_at':str(p.get('processed_at') or ''),
        'lon':repr(round(float(lon),7)),'lat':repr(round(float(lat),7)),
        'disaster_type':p.get('disaster_type') or '','confidence':repr(round(float(p.get('confidence') or 0.0),4))},
        sort_keys=True,separators=(',',':'))
    return hashlib.sha256(payload.encode()).hexdigest()
k1=[key(f['properties'],f['geometry']['coordinates'][0],f['geometry']['coordinates'][1]) for f in feats]
sh=feats[:]; random.Random(7).shuffle(sh)
k2=[key(f['properties'],f['geometry']['coordinates'][0],f['geometry']['coordinates'][1]) for f in sh]
print("key order-independent:", sorted(k1)==sorted(k2))
print("sidecar records:",len(a['records']),"status:",a['status_counts'])
print("official event id:",a['is_official_event_id'])
print("derived:",a['is_derived'])
# null source id policy
print("source_record_id field present:", any('source_record_id' in r for r in a['records']))
print("keys per record deterministic sample:", a['records'][0]['source_record_key'][:16])
