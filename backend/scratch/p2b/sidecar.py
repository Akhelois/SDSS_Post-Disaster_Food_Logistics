"""Regenerable spatial provenance sidecar (audit-only, never in production)."""
import hashlib, json, os, collections
import geopandas as gpd
from shapely.geometry import Point

BOUNDARY = 'data/batas_desa/IDN_Final_WGS84.parquet'
GEOJSON = 'output/sdss_result.geojson'
OUT = 'scratch/p2b/spatial_provenance.json'
MATCHING_METHOD = 'geopandas.sjoin predicate=within, single hit'
ALGO_VERSION = 'spatial-provenance/1.0'

def sha256_file(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()

def record_key(props, lon, lat):
    payload = json.dumps({
        'source': props.get('source') or '',
        'scene_id': props.get('scene_id') or '',
        'event_date': str(props.get('event_date') or ''),
        'processed_at': str(props.get('processed_at') or ''),
        'lon': repr(round(float(lon), 7)),
        'lat': repr(round(float(lat), 7)),
        'disaster_type': props.get('disaster_type') or '',
        'confidence': repr(round(float(props.get('confidence') or 0.0), 4)),
    }, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()

boundary_sha = sha256_file(BOUNDARY)
gdf = gpd.read_parquet(BOUNDARY)
sidx = gdf.sindex
doc = json.load(open(GEOJSON, encoding='utf-8'))

records = []
for f in doc.get('features', []):
    g = f.get('geometry') or {}
    p = f.get('properties') or {}
    if g.get('type') != 'Point':
        records.append({
            'source_record_key': record_key(p, 0.0, 0.0),
            'source': p.get('source'),
            'original_lon': None, 'original_lat': None,
            'spatial_match_status': 'INVALID_GEOMETRY',
            'matched_adm4_code': None, 'matched_adm3_code': None,
            'matched_adm2_code': None, 'matched_adm1_code': None,
            'source_event_date': p.get('event_date'),
            'processed_at': p.get('processed_at'),
        })
        continue
    lon, lat = g['coordinates'][0], g['coordinates'][1]
    hits = list(sidx.query(Point(lon, lat), predicate='within'))
    if len(hits) == 1:
        code = str(gdf.iloc[hits[0]]['ADM4_PCODE'])
        status = 'SINGLE_ADM4_SPATIAL_MATCH'
        a4, a3, a2, a1 = code, code[:2]+code[2:7], code[:2]+code[2:6], code[:4]
    elif len(hits) > 1:
        status = 'MULTIPLE_ADM4_SPATIAL_MATCH'
        a4 = a3 = a2 = a1 = None
    else:
        status = 'OUTSIDE_BOUNDARY'
        a4 = a3 = a2 = a1 = None
    records.append({
        'source_record_key': record_key(p, lon, lat),
        'source': p.get('source'),
        'original_lon': lon, 'original_lat': lat,
        'spatial_match_status': status,
        'matched_adm4_code': a4, 'matched_adm3_code': a3,
        'matched_adm2_code': a2, 'matched_adm1_code': a1,
        'source_event_date': p.get('event_date'),
        'processed_at': p.get('processed_at'),
    })

records.sort(key=lambda r: (r['source_record_key'], r['spatial_match_status']))
status_counts = collections.Counter(r['spatial_match_status'] for r in records)
keys = [r['source_record_key'] for r in records]
dup_keys = len(keys) - len(set(keys))

payload = {
    'provenance_version': ALGO_VERSION,
    'source_snapshot': {
        'geojson_file': GEOJSON,
        'geojson_sha256': sha256_file(GEOJSON),
        'feature_count': len(records),
    },
    'boundary': {
        'dataset_id': os.path.basename(BOUNDARY),
        'sha256': boundary_sha,
        'crs': 'EPSG:4326',
        'row_count': int(len(gdf)),
    },
    'matching': {
        'method': MATCHING_METHOD,
        'predicate': 'within',
        'crs_source': 'EPSG:4326',
        'crs_boundary': 'EPSG:4326',
        'algorithm_version': ALGO_VERSION,
    },
    'is_derived': True,
    'is_official_event_id': False,
    'notes': 'Derived audit artifact. Not an official event identity. Not consumed by production.',
    'status_counts': dict(sorted(status_counts.items())),
    'source_record_key_collisions': dup_keys,
    'records': records,
}
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, 'w', encoding='utf-8') as f:
    json.dump(payload, f, ensure_ascii=False, separators=(',', ':'))
print('records:', len(records))
print('status:', dict(status_counts))
print('collisions:', dup_keys)
print('boundary sha256:', boundary_sha)
print('written:', OUT, os.path.getsize(OUT), 'bytes')
