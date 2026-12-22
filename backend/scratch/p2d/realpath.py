import sys, os as _o
sys.path.insert(0,_o.getcwd())
import pandas as pd, geopandas as gpd, os
from shapely.geometry import Point
import main
df_raw = main.load_geodata(main.OUTPUT_GEOJSON)
print("load_geodata rows:", len(df_raw))
print("columns sample:", [c for c in df_raw.columns if c.startswith('ADM')][:6])
print("ADM4_EN notna:", int(df_raw['ADM4_EN'].notna().sum()) if 'ADM4_EN' in df_raw else 'no col')
print("wilayah notna:", int(df_raw['wilayah'].notna().sum()) if 'wilayah' in df_raw else 'no col')
