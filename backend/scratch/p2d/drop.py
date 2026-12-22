import sys, os as _o
sys.path.insert(0,_o.getcwd())
import main, pandas as pd, geopandas as gpd, json
df=main.load_geodata(main.OUTPUT_GEOJSON); gdf=main.gdf_desa
adm=[c for c in gdf.columns if c.startswith('ADM')]
pts=gpd.GeoDataFrame(df,geometry=[main.Point(a,b) for a,b in zip(df['lon'],df['lat'])],crs='EPSG:4326')
clean=pts[[c for c in pts.columns if c not in adm and c!='index_right']]
j=gpd.sjoin(clean,gdf[['geometry']+adm],how='left',predicate='within')
j=j[~j.index.duplicated(keep='first')]
j['_desa_idx']=j['index_right']
j['island']=j.apply(lambda r: main.assign_island(r['lat'],r['lon']),axis=1)
desa_col=next((c for c in ['ADM4_EN','ADM3_EN','ADM2_EN'] if c in j.columns and j[c].notna().any()),None)
fb=j[desa_col].isna()|(j[desa_col]=='Tidak Diketahui'); j.loc[fb,desa_col]=j.loc[fb,'wilayah']
j[desa_col]=j[desa_col].fillna('Tidak Diketahui')
valid=j[j[desa_col]!='Tidak Diketahui']
print("valid rows into groups:",len(valid))
g=valid.groupby('_desa_idx').agg(count=('lat','count')).reset_index()
print("groups:",len(g),"sum counts:",int(g['count'].sum()))
# which groups get skipped later? reproduce polygon/keep conditions
skip=[]
for _,row in g.iterrows():
    idx=int(row['_desa_idx'])
    try:
        geom=gdf.geometry.iloc[idx]
    except Exception as e:
        skip.append((idx,'no geom',row['count'])); continue
    poly=main.desa_to_polygon(geom)
    if poly is None: skip.append((idx,'polygon None',row['count'])); continue
    dc=int(row['count'])
    sub=valid[valid['_desa_idx']==idx]
    is_bmkg=any(str(v).upper()=='BMKG' for v in sub['source'].dropna())
    has_pb=any(str(v).lower()=='petabencana' for v in sub['source'].dropna())
    if dc<2 and not is_bmkg and not has_pb: skip.append((idx,'dc<2 no bmkg/pb',dc)); continue
print("groups skipped before overlap:",len(skip),"dropped rows:",sum(s[2] for s in skip))
print("sum after skip:",int(g['count'].sum())-sum(s[2] for s in skip))
