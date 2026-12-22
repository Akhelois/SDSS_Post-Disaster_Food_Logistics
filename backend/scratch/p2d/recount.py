import sys, os as _o
sys.path.insert(0,_o.getcwd())
import main, pandas as pd, geopandas as gpd
df=main.load_geodata(main.OUTPUT_GEOJSON)
gdf=main.gdf_desa
adm=[c for c in gdf.columns if c.startswith('ADM')]
pts=gpd.GeoDataFrame(df,geometry=[main.Point(a,b) for a,b in zip(df['lon'],df['lat'])],crs='EPSG:4326')
clean=pts[[c for c in pts.columns if c not in adm and c!='index_right']]
j=gpd.sjoin(clean,gdf[['geometry']+adm],how='left',predicate='within')
j=j[~j.index.duplicated(keep='first')]
inside=j[j['index_right'].notna()]
outside=j[j['index_right'].isna()]
print("geojson features:",len(df))
print("joined rows:",len(j),"| inside:",len(inside),"| outside:",len(outside))
print("distinct ADM4_PCODE inside:",inside['ADM4_PCODE'].nunique())
print("sum of per-ADM4 counts:",int(inside.groupby('index_right').size().sum()))
