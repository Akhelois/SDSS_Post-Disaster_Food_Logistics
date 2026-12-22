import sys, os as _o
sys.path.insert(0,_o.getcwd())
import main, pandas as pd, geopandas as gpd
from services.petabencana import fetch_petabencana_reports
geo=main.load_geodata(main.OUTPUT_GEOJSON)
gdf=main.gdf_desa; adm=[c for c in gdf.columns if c.startswith('ADM')]
def build(pb):
    df=pd.concat([geo,pb],ignore_index=True) if pb is not None and len(pb)>0 else geo
    df=df[df['confidence']>=0.2]
    pts=gpd.GeoDataFrame(df,geometry=[main.Point(a,b) for a,b in zip(df['lon'],df['lat'])],crs='EPSG:4326')
    clean=pts[[c for c in pts.columns if c not in adm and c!='index_right']]
    j=gpd.sjoin(clean,gdf[['geometry']+adm],how='left',predicate='within'); j=j[~j.index.duplicated(keep='first')]
    j['_desa_idx']=j['index_right']
    dc=next((c for c in ['ADM4_EN','ADM3_EN','ADM2_EN'] if c in j.columns and j[c].notna().any()),None)
    fb=j[dc].isna()|(j[dc]=='Tidak Diketahui'); j.loc[fb,dc]=j.loc[fb,'wilayah']; j[dc]=j[dc].fillna('Tidak Diketahui')
    v=j[j[dc]!='Tidak Diketahui']
    z=0;r=0
    for idx,grp in v.groupby('_desa_idx'):
        n=len(grp)
        bm=any(str(x).upper()=='BMKG' for x in grp['source'].dropna()); pbn=any(str(x).lower()=='petabencana' for x in grp['source'].dropna())
        if n<2 and not bm and not pbn: continue
        z+=1;r+=n
    return z,r
full=fetch_petabencana_reports(hours=72)
print("full PB rows:",len(full))
print("full PB columns:",list(full.columns))
# payload reported 828 zones / 11904 records
# geojson-only gives 829/11901 -> need -1 zone, +3 records
for k in range(len(full)+1):
    sub=full.iloc[:k] if k else pd.DataFrame()
    z,r=build(sub)
    if z==828: print(f"  PB={k} -> zones={z} records={r}  <-- matches zone count")
