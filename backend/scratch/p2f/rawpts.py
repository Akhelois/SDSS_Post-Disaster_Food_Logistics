import sys, os as _o
sys.path.insert(0,_o.getcwd())
import main, pandas as pd, geopandas as gpd
from shapely.geometry import Point, Polygon
from services.petabencana import fetch_petabencana_reports
g=main.load_geodata(main.OUTPUT_GEOJSON); pb=fetch_petabencana_reports(hours=72)
df=pd.concat([g,pb],ignore_index=True); df=df[df['confidence']>=0.2]
gdf=main.gdf_desa; adm=[c for c in gdf.columns if c.startswith('ADM')]
pts=gpd.GeoDataFrame(df,geometry=[main.Point(a,b) for a,b in zip(df['lon'],df['lat'])],crs='EPSG:4326')
clean=pts[[c for c in pts.columns if c not in adm and c!='index_right']]
j=gpd.sjoin(clean,gdf[['geometry']+adm],how='left',predicate='within'); j=j[~j.index.duplicated(keep='first')]
mk=(j['source'].isin(['BMKG','PetaBencana']))|j['index_right'].notna(); j=j[mk].copy()
j['_desa_idx']=j['index_right']
dc=next((c for c in ['ADM4_EN','ADM3_EN','ADM2_EN'] if c in j.columns and j[c].notna().any()),None)
fb=j[dc].isna()|(j[dc]=='Tidak Diketahui'); j.loc[fb,dc]=j.loc[fb,'wilayah']; j[dc]=j[dc].fillna('Tidak Diketahui')
v=j[j[dc]!='Tidak Diketahui']
agg=v.groupby('_desa_idx').agg(count=('lat','count'),has_bmkg=('source',lambda x: any(str(t).upper()=='BMKG' for t in x if pd.notna(t))),has_pb=('source',lambda x: any(str(t).lower()=='petabencana' for t in x if pd.notna(t)))).reset_index()
kept=0; lost=0; lostrows=0; empty=0
for _,row in agg.iterrows():
    idx=int(row['_desa_idx']); n=int(row['count'])
    poly=main.desa_to_polygon(gdf.geometry.iloc[idx])
    if poly is None: continue
    if n<2 and not row['has_bmkg'] and not row['has_pb']: continue
    fp=Polygon(poly).buffer(0.0001)
    sub=v[v['_desa_idx']==idx]
    rp=[(r['lon'],r['lat']) for _,r in sub.iterrows() if fp.contains(Point(r['lon'],r['lat']))]
    if not rp: empty+=1; lostrows+=n; continue
    kept+=1
print("kept zones (after raw_pts check):",kept,"| empty raw_pts zones:",empty,"| records in those:",lostrows)
print("target: 828 zones / 11904 records")
