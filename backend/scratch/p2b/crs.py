import pyarrow.parquet as pq, json
p='data/batas_desa/IDN_Final_WGS84.parquet'
f=pq.ParquetFile(p)
md=f.schema_arrow.metadata or {}
print("arrow metadata keys:",list(md))
geo=md.get(b'geo')
if geo:
    m=json.loads(geo.decode())
    print("geo version:",m.get('version'))
    print("primary_column:",m.get('primary_column'))
    col=m['columns'][m['primary_column']]
    print("encoding:",col.get('encoding'))
    crs=col.get('crs')
    print("crs type:",type(crs).__name__)
    if isinstance(crs,dict):
        print("crs id:",crs.get('id'))
        print("crs name:",crs.get('name'))
        print("has wkt:", 'wkt' in crs or 'projjson' in crs)
        print("axis/units in projjson:", 'coordinate_system' in str(crs))
        print(json.dumps(crs.get('id'),indent=1))
    else:
        print("crs raw:",str(crs)[:200])
else:
    print("NO geo metadata")
