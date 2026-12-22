import sys, os as _o
sys.path.insert(0,_o.getcwd())
import main, pandas as pd, geopandas as gpd
from services.petabencana import fetch_petabencana_reports
geo=main.load_geodata(main.OUTPUT_GEOJSON)
pb=fetch_petabencana_reports(hours=72)
df=pd.concat([geo,pb],ignore_index=True) if pb is not None and not pb.empty else geo
print("1 raw records (geojson + pb):",len(df))
df=df[df['confidence']>=0.2]
gdf=main.gdf_desa; adm=[c for c in gdf.columns if c.startswith('ADM')]
pts=gpd.GeoDataFrame(df,geometry=[main.Point(a,b) for a,b in zip(df['lon'],df['lat'])],crs='EPSG:4326')
clean=pts[[c for c in pts.columns if c not in adm and c!='index_right']]
j=gpd.sjoin(clean,gdf[['geometry']+adm],how='left',predicate='within')
j=j[~j.index.duplicated(keep='first')]
inside=j[j['index_right'].notna()]
out=j[j['index_right'].isna()]
print("2 spatial single matches:",len(inside))
print("3 outside boundary:",len(out))
j['_desa_idx']=j['index_right']
j['island']=j.apply(lambda r: main.assign_island(r['lat'],r['lon']),axis=1)
desa_col=next((c for c in ['ADM4_EN','ADM3_EN','ADM2_EN'] if c in j.columns and j[c].notna().any()),None)
fb=j[desa_col].isna()|(j[desa_col]=='Tidak Diketahui'); j.loc[fb,desa_col]=j.loc[fb,'wilayah']
j[desa_col]=j[desa_col].fillna('Tidak Diketahui')
valid=j[j[desa_col]!='Tidak Diketahui']
print("4 valid rows (df_valid):",len(valid))
g=valid.groupby('_desa_idx').size().reset_index(name='count')
print("5 zones before filter:",len(g))
keep=[]; drop=[]
for _,row in g.iterrows():
    idx=int(row['_desa_idx']); dc=int(row['count'])
    sub=valid[valid['_desa_idx']==idx]
    is_bmkg=any(str(v).upper()=='BMKG' for v in sub['source'].dropna())
    has_pb=any(str(v).lower()=='petabencana' for v in sub['source'].dropna())
    (keep if not (dc<2 and not is_bmkg and not has_pb) else drop).append((idx,dc,is_bmkg,has_pb))
print("6 zones passing filter:",len(keep))
print("7 zones dropped:",len(drop))
print("8 sum count of passing zones:",sum(k[1] for k in keep))
print("9 sum count of dropped zones:",sum(d[1] for d in drop))
print("10 total count across all zones:",sum(k[1] for k in keep)+sum(d[1] for d in drop))
