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
    zones=0; rec=0
    for idx,grp in v.groupby('_desa_idx'):
        n=len(grp)
        bm=any(str(x).upper()=='BMKG' for x in grp['source'].dropna()); pbn=any(str(x).lower()=='petabencana' for x in grp['source'].dropna())
        if n<2 and not bm and not pbn: continue
        zones+=1; rec+=n
    return len(df), zones, rec
full=fetch_petabencana_reports(hours=72)
print("with PB =",len(full),"->",build(full))
print("with PB = 0 (geojson only) ->",build(pd.DataFrame()))
# simulate 11 by slicing first 11 rows
sub=full.iloc[:11] if full is not None and len(full)>=11 else full
print("with PB =",0 if sub is None else len(sub),"->",build(sub))
