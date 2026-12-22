import sys, os as _o
sys.path.insert(0,_o.getcwd())
import main, pandas as pd, geopandas as gpd
from services.petabencana import fetch_petabencana_reports
g=main.load_geodata(main.OUTPUT_GEOJSON); pb=fetch_petabencana_reports(hours=72)
df=pd.concat([g,pb],ignore_index=True); n0=len(df)
df=df[df['confidence']>=0.2]; n1=len(df)
gdf=main.gdf_desa; adm=[c for c in gdf.columns if c.startswith('ADM')]
pts=gpd.GeoDataFrame(df,geometry=[main.Point(a,b) for a,b in zip(df['lon'],df['lat'])],crs='EPSG:4326')
clean=pts[[c for c in pts.columns if c not in adm and c!='index_right']]
j=gpd.sjoin(clean,gdf[['geometry']+adm],how='left',predicate='within'); j=j[~j.index.duplicated(keep='first')]; n2=len(j)
mk=(j['source'].isin(['BMKG','PetaBencana']))|j['index_right'].notna(); kept=j[mk]; n3=len(kept)
j2=kept.copy()
j2['_desa_idx']=j2['index_right']
dc=next((c for c in ['ADM4_EN','ADM3_EN','ADM2_EN'] if c in j2.columns and j2[c].notna().any()),None)
fb=j2[dc].isna()|(j2[dc]=='Tidak Diketahui'); j2.loc[fb,dc]=j2.loc[fb,'wilayah']; j2[dc]=j2[dc].fillna('Tidak Diketahui')
v=j2[j2[dc]!='Tidak Diketahui']; n4=len(v)
z=0;r=0
for idx,grp in v.groupby('_desa_idx'):
    n=len(grp)
    bm=any(str(x).upper()=='BMKG' for x in grp['source'].dropna()); pbn=any(str(x).lower()=='petabencana' for x in grp['source'].dropna())
    if n<2 and not bm and not pbn: continue
    z+=1;r+=n
print(f"1 geojson+PB         : {n0}")
print(f"2 conf>=0.2          : {n1}")
print(f"3 after sjoin        : {n2}")
print(f"4 after mask_keep    : {n3}   <- total_damage")
print(f"5 after desa_col     : {n4}")
print(f"6 zones kept         : {z}")
print(f"7 sum count          : {r}   <- sum(zona.count)")
