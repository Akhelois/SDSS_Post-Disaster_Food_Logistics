import sys, os as _o
sys.path.insert(0,_o.getcwd())
import main, pandas as pd, geopandas as gpd
from services.petabencana import fetch_petabencana_reports
geo=main.load_geodata(main.OUTPUT_GEOJSON); pb=fetch_petabencana_reports(hours=72)
df=pd.concat([geo,pb],ignore_index=True) if pb is not None and not pb.empty else geo
df=df[df['confidence']>=0.2]
gdf=main.gdf_desa; adm=[c for c in gdf.columns if c.startswith('ADM')]
pts=gpd.GeoDataFrame(df,geometry=[main.Point(a,b) for a,b in zip(df['lon'],df['lat'])],crs='EPSG:4326')
clean=pts[[c for c in pts.columns if c not in adm and c!='index_right']]
j=gpd.sjoin(clean,gdf[['geometry']+adm],how='left',predicate='within'); j=j[~j.index.duplicated(keep='first')]
j['_desa_idx']=j['index_right']; j['island']=j.apply(lambda r: main.assign_island(r['lat'],r['lon']),axis=1)
dc=next((c for c in ['ADM4_EN','ADM3_EN','ADM2_EN'] if c in j.columns and j[c].notna().any()),None)
fb=j[dc].isna()|(j[dc]=='Tidak Diketahui'); j.loc[fb,dc]=j.loc[fb,'wilayah']; j[dc]=j[dc].fillna('Tidak Diketahui')
valid=j[j[dc]!='Tidak Diketahui']
g=valid.groupby('_desa_idx').agg(count=('lat','count')).reset_index()
kept=set()
for _,row in g.iterrows():
    idx=int(row['_desa_idx']); n=int(row['count'])
    sub=valid[valid['_desa_idx']==idx]
    bm=any(str(v).upper()=='BMKG' for v in sub['source'].dropna()); pbn=any(str(v).lower()=='petabencana' for v in sub['source'].dropna())
    if n<2 and not bm and not pbn: continue
    kept.add(idx)
print("kept idx count:",len(kept),"sum:",sum(int(g[g['_desa_idx']==i]['count'].iloc[0]) for i in kept))
main._dashboard_cache["data"]=None
d=main.get_dashboard_data(); rz=d['map_data']['red_zones']
print("payload zones:",len(rz),"sum count:",sum(z['count'] for z in rz))
# compare payload desa vs our kept
print("total_damage:",d['metrics']['total_damage'])
