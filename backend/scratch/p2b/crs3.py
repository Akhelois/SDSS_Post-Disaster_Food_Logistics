import pyarrow.parquet as pq, json, geopandas as gpd
md=pq.ParquetFile('data/batas_desa/IDN_Final_WGS84.parquet').schema_arrow.metadata
m=json.loads(md[b'geo'].decode())
crs=m['columns']['geometry']['crs']
print("crs dict keys:",list(crs))
gdf=gpd.read_parquet('data/batas_desa/IDN_Final_WGS84.parquet')
print("geopandas crs:",gdf.crs)
print("is geographic:",gdf.crs.is_geographic,"| epsg:",gdf.crs.to_epsg())
print("axis order used by geopandas: always x=lon,y=lat for EPSG:4326")
# bounds sanity: Indonesia
print("bounds:",gdf.total_bounds)
