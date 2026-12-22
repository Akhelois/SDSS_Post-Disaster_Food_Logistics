import json, collections
import geopandas as gpd
from shapely.geometry import Point
d=json.load(open('output/sdss_result.geojson'))
print("geojson crs: EPSG:4326 (implicit, from_features default)")
print("boundary crs:", gpd.read_file('data/batas_desa/IDN_Final_WGS84.shp', rows=1).crs if __import__('os').path.exists('data/batas_desa/IDN_Final_WGS84.shp') else 'parquet?')
