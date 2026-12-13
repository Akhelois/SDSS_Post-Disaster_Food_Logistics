# Analisis Spasial dan GIS (Spatial Analysis)

## 1. Sumber Data Geospasial
- **Batas Administrasi Desa BIG**: `backend/data/batas_desa/IDN_Final_WGS84.parquet` (~229.9 MB) dan `.shp` (~257.1 MB) dalam sistem koordinat `EPSG:4326`, memuat 81.912 `ADM4_PCODE` unik (`backend/integration/registry.py`).
- **Titik Kerusakan & Bencana**: `backend/output/sdss_result.geojson` (~7.36 MB), berisi fitur titik hasil segmentasi citra satelit (`pipeline/inference.py`), laporan BMKG, hotspot NASA FIRMS, dan laporan PetaBencana.

## 2. Alur Pengolahan Spasial dan Pemetaan Wilayah

```mermaid
flowchart LR
    PTS["Titik Bencana (sdss_result.geojson + PetaBencana)"] --> CONF["Filter confidence >= 0.2 & status != resolved"]
    CONF --> SJOIN["gpd.sjoin(predicate='within') dengan IDN_Final_WGS84"]
    SJOIN --> POLY["core/zone_builder.py: desa_to_polygon()"]
    POLY --> OVER["remove_overlaps() via Shapely STRtree"]
    OVER --> BLD["core/disaster.py: OSM Overpass building footprints"]
    BLD --> MAP["DeckMap.jsx (Deck.gl PolygonLayer + MapLibre GL)"]
```

1. **Pemuatan & Proyeksi (`backend/services/geodata.py`)**: `load_geodata()` membaca `sdss_result.geojson`, membuang fitur dengan `status == 'resolved'`, serta memproyeksikan centroid ke `EPSG:3857` lalu kembali ke `EPSG:4326` untuk mendapatkan `lat`/`lon`.
2. **Spatial Join & Pembentukan Poligon (`backend/main.py`, `backend/core/zone_builder.py`)**:
   - Titik bencana di-join secara spasial (`gpd.sjoin(..., predicate='within')`) ke poligon desa `IDN_Final_WGS84`.
   - `desa_to_polygon()` menyederhanakan geometri (`simplify_tol=0.0005`) dan melakukan *buffer/shrink* (`shrink_m=50`) agar batas antar-zona terlihat rapi.
   - `remove_overlaps()` menggunakan `shapely.strtree.STRtree` untuk menghilangkan tumpang tindih antar-poligon zona.
3. **Footprint Bangunan (`backend/core/disaster.py`)**: `get_buildings_for_zone()` mengambil poligon bangunan dari OSM Overpass API dalam radius 400–500 m (di-cache 3600 detik di `output/building_cache.json`).
4. **Routing Logistik (`backend/services/routing.py`)**: Menghitung jarak Haversine (`haversine_distance_m`), menentukan moda transportasi (`choose_route_mode`: `'air'` vs `'road'` berdasarkan kesamaan pulau dan ambang jarak 60 km / 2500 m), serta memanggil OSRM (`router.project-osrm.org`) untuk `snap_to_road()` dan `get_route_info()`.

## 3. Visualisasi GIS di Frontend (`frontend/src/components/DeckMap.jsx`)
- Menggunakan **Deck.gl** (`PolygonLayer`) di atas **MapLibre GL** dengan 3 pilihan *basemap*: Peta Terang (OSM), Satelit Resolusi Tinggi (Esri World Imagery), dan Peta Topografi (Esri World Street Map).
- Menampilkan 4 layer utama: `desa-boundary-layer`, `damage-fill-layer` (diwarnai merah/oranye/kuning sesuai prioritas MCDA `Kritis`/`Siaga`/`Waspada`), `damage-hulls-layer` (ekstrusi 3D), dan `building-footprints-layer` (ekstrusi 3D).
- Kamera dibatasi pada bounding box Indonesia (`lon: [94, 141]`, `lat: [-11, 6]`) dan mendukung animasi `FlyToInterpolator` saat pengguna memilih desa.
