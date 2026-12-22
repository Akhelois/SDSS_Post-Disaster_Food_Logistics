import sys, os as _o
sys.path.insert(0,_o.getcwd())
import main, pandas as pd
df = main.load_geodata(main.OUTPUT_GEOJSON)
gdf_desa = main.gdf_desa
adm_cols=[c for c in gdf_desa.columns if c.startswith('ADM')]
gdf_points = main.gpd.GeoDataFrame(df, geometry=[main.Point(lo,la) for lo,la in zip(df['lon'],df['lat'])], crs="EPSG:4326")
import geopandas as gpd
clean=gdf_points[[c for c in gdf_points.columns if c not in adm_cols and c!='index_right']]
joined=gpd.sjoin(clean, gdf_desa[['geometry']+adm_cols], how='left', predicate='within')
joined=joined[~joined.index.duplicated(keep='first')]
print("after sjoin:",len(joined))
print("index_right notna:",int(joined['index_right'].notna().sum()))
desa_col=next((c for c in ['ADM4_EN','ADM3_EN','ADM2_EN'] if c in joined.columns and joined[c].notna().any()),None)
print("chosen desa_col:",desa_col)
fb=joined[desa_col].isna() | (joined[desa_col]=='Tidak Diketahui')
print("rows needing wilayah fallback:",int(fb.sum()))
joined.loc[fb,desa_col]=joined.loc[fb,'wilayah']
joined[desa_col]=joined[desa_col].fillna('Tidak Diketahui')
valid=joined[joined[desa_col]!='Tidak Diketahui']
print("df_valid rows:",len(valid))
dropped=joined[joined[desa_col]=='Tidak Diketahui']
print("dropped rows:",len(dropped))
for _,r in dropped.iterrows():
    print("  dropped:",r.get('source'),r.get('scene_id'),"adm4_en:",r.get('ADM4_EN'),"wilayah:",r.get('wilayah'),"index_right:",r.get('index_right'))
