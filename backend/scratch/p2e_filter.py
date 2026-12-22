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
j['_desa_idx']=j['index_right']
dc=next((c for c in ['ADM4_EN','ADM3_EN','ADM2_EN'] if c in j.columns and j[c].notna().any()),None)
fb=j[dc].isna()|(j[dc]=='Tidak Diketahui'); j.loc[fb,dc]=j.loc[fb,'wilayah']; j[dc]=j[dc].fillna('Tidak Diketahui')
valid=j[j[dc]!='Tidak Diketahui']
def run(th):
    kept=0; dropped=0; zones=0; dropped_zones=0
    for idx,grp in valid.groupby('_desa_idx'):
        n=len(grp)
        bm=any(str(v).upper()=='BMKG' for v in grp['source'].dropna())
        pbn=any(str(v).lower()=='petabencana' for v in grp['source'].dropna())
        if n<th and not bm and not pbn: dropped+=n; dropped_zones+=1
        else: kept+=n; zones+=1
    return zones,dropped_zones,kept,dropped
print("threshold | zones_kept | zones_dropped | records_kept | records_dropped")
for t in (1,2,3):
    z,dz,k,d=run(t)
    print(f"  {t}       | {z:10d} | {dz:13d} | {k:12d} | {d:15d}")
