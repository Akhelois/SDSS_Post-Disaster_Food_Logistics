import pyarrow.parquet as pq, json
p='data/batas_desa/IDN_Final_WGS84.parquet'
md=pq.ParquetFile(p).schema_arrow.metadata
m=json.loads(md[b'geo'].decode())
col=m['columns']['geometry']
crs=col['crs']
pj=crs.get('projjson')
print("projjson present:", bool(pj))
if pj:
    print("type:",pj.get('type'))
    print("name:",pj.get('name'))
    print("id:",pj.get('id'))
    print("coordinate_system:",json.dumps(pj.get('coordinate_system'))[:200])
    ax=pj.get('coordinate_system',{}).get('axis',[])
    print("axis order:",[(a.get('name'),a.get('direction')) for a in ax])
    print("CS unit:",pj.get('coordinate_system',{}).get('subtype'))
