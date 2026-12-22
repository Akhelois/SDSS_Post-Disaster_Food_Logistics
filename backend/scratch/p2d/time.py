import json, collections, re
d=json.load(open('output/sdss_result.geojson',encoding='utf-8'))
f=[x['properties'] for x in d['features']]
by=collections.defaultdict(list)
for p in f: by[p.get('source')].append(p)
for src,rs in sorted(by.items(), key=lambda kv:-len(kv[1])):
    ed=[r.get('event_date') for r in rs]
    pa=[r.get('processed_at') for r in rs]
    print(f"== {src}: {len(rs)}")
    print(f"   event_date present: {sum(1 for v in ed if v)} | null: {sum(1 for v in ed if not v)}")
    print(f"   processed_at present: {sum(1 for v in pa if v)}")
    tz=collections.Counter()
    for v in ed:
        s=str(v or '')
        if not s: tz['missing']+=1
        elif s.endswith('+00:00') or s.endswith('Z'): tz['utc']+=1
        elif re.search(r'[+-]\d{2}:\d{2}$', s): tz['offset']+=1
        else: tz['naive']+=1
    print(f"   tz: {dict(tz)}")
    # date formats
    fmt=collections.Counter()
    for v in ed:
        s=str(v or '')
        if not s: fmt['empty']+=1
        elif len(s)==10: fmt['date-only']+=1
        elif 'T' in s: fmt['iso-T']+=1
        elif ' ' in s: fmt['space-sep']+=1
        else: fmt['other']+=1
    print(f"   formats: {dict(fmt)}")
    # future relative to processed_at
    fut=0
    for r in rs:
        try:
            import pandas as pd
            e=pd.to_datetime(r.get('event_date')); p=pd.to_datetime(r.get('processed_at'))
            if pd.notna(e) and pd.notna(p):
                try:
                    if (e-p).total_seconds()>86400: fut+=1
                except TypeError: pass
        except Exception: pass
    print(f"   event_date > processed_at by >1d: {fut}")
