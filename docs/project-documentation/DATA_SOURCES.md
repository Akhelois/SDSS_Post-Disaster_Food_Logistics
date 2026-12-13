# Sumber Data dan Penyimpanan (Data Sources)

## 1. Sumber Data Eksternal & Internal

### 1.1 InaLogPal SADD (Kementerian Sosial RI / BNPB)
- **Sumber**: `https://inalogpal.bnpb.go.id/api-sadd/api` (diatur di `backend/integration/inalogpal_sadd/http_client.py` dan `access.py`).
- **Format**: JSON dari endpoint `get-kategori`, `child-items`, `provinsi`, `kabupaten/{id}`, `kecamatan/{id}`, `kelurahan/{id}`, `get-bencana`, dan `POST get-data/{category_id}` (serta dukungan ekspor manual Excel/JSON via `export.py`).
- **Pengambilan & Gate**:
  - Cron (`cron.py`) dan `HttpClient` terkunci di balik `SADD_ACCESS_ENABLED=1` serta file otorisasi JSON pada `SADD_AUTHORIZATION` (`authorized: true`, `holder` terisi, `expires` belum kedaluwarsa).
  - *Crosswalk* (`crosswalk.py`): Menghubungkan `kode_wilayah` Kemendagri dengan `ADM4_PCODE` BPS melalui pencocokan nama berjenjang (`provinsi`, `kabupaten`, `kecamatan`, `desa`) yang unik; desa yang ambigu dicatat di `gaps` dan tidak ditebak.
- **Validasi & Penyimpanan**: Divalidasi oleh `validation.py` (`source_payload_sha256`, `identity_evidence`, satuan, skema) dan dipublikasikan ke `backend/integration_store/published/fact_needs.json` (~200.28 MB).
- **Keterbatasan**: Endpoint `/api-sadd/api/desa/{id}` mengembalikan 404 (tercatat di `REFUTED_ENDPOINTS`); beberapa wilayah belum memiliki data tingkat desa sehingga bergantung pada fallback administratif.

### 1.2 WorldPop (Populasi Resolusi 100m)
Terdapat dua jalur integrasi WorldPop di repository:
1. **Governed Pipeline v3 (`backend/integration/worldpop/`)**:
   - Mengakses `https://api.worldpop.org/v3/catalog`, `/v3/batch`, dan `/v3/population` (`WorldPop Global2`, tahun `2015..2030`).
   - Dicocokkan secara ketat menggunakan `ADM4_PCODE` (`^ID\d{10}$`) dan geometri dari `IDN_Final_WGS84.parquet`.
   - Geometri yang melebihi batas vertex (`/v3/batch` `MAX_VERTICES=50_000`, misalnya `ID6403120001` Sepatin) dipecah menjadi *disjoint chunks* melalui `/v3/population`.
   - Disimpan ke `backend/integration_store/published/fact_population.json` (~54.35 MB) dengan state di `backend/integration_store.worldpop/`.
2. **Legacy Async Cache v1 (`backend/services/population.py`)**:
   - Mengakses `https://api.worldpop.org/v1/services/stats` (`dataset="wpgppop"`, `year=2020`) secara asynchronous di background thread.
   - Dicocokkan berdasarkan string nama desa (`desa_name.strip().lower()`) dan disimpan di `backend/output/worldpop_cache.json`.

### 1.3 Dukcapil (Data Kepala Keluarga)
- **Modul**: `backend/integration/dukcapil/` (`jabar.py`, `demak.py`, `national.py`).
- **Format & Penyimpanan**: Disimpan ke `backend/integration_store/published/fact_households.json` (~6.96 MB) dengan satuan `kk`.
- **Keterbatasan**:
  - `jabar.py` memproses CSV Open Data Jawa Barat (27 kabupaten, tahun 2020/2022/2023) menggunakan `bps_kode_desa_kelurahan`.
  - `demak.py` memparsing XML `demak_kk.xls`, tetapi seluruh baris ditahan di `unmatched` dan ditolak untuk publikasi karena akhiran kode 4 digit tidak sesuai urutan BPS.
  - `national.py` digate oleh `NATIONAL_AUTHORIZATION_GATE = "E4"` dan saat ini `national_status()` melaporkan `complete_national = False`.

### 1.4 Sumber Data Bencana & Geospasial
- **BMKG (`backend/scheduler/bmkg.py`)**:
  - Gempa: `autogempa.json`, `gempaterkini.json`, `gempadirasakan.json` (filter `magnitude >= 4.0` atau `Dirasakan`).
  - Cuaca Ekstrem: CAP RSS `https://www.bmkg.go.id/alerts/nowcast/id` + XML CAP 1.2 (filter `Moderate`, `Severe`, `Extreme` di area permukiman `<= 2000m` dari poligon desa).
- **NASA FIRMS & GIBS (`backend/services/nasa_earthdata.py`)**:
  - Hotspot 24 jam VIIRS SNPP & NOAA-20 Asia Tenggara (filter bounding box Indonesia `lon 95..141`, `lat -11..6`, `frp >= 15.0` atau `confidence == "high"`).
- **PetaBencana (`backend/services/petabencana.py`)**:
  - `https://api.petabencana.id/reports` (72 jam terakhir, status `confirmed`, cache 120 detik di `main.py`).
- **BIG Indonesia & OSM (`backend/data/batas_desa/`, `backend/core/disaster.py`, `backend/services/routing.py`)**:
  - Batas administrasi desa: `IDN_Final_WGS84.parquet` (~229.9 MB) dan `.shp` (~257.1 MB), mencakup 81.912 `ADM4_PCODE` unik.
  - Footprint bangunan dari OSM Overpass API (`output/building_cache.json`, TTL 3600 detik) dan routing jalan dari OSRM (`router.project-osrm.org`).

## 2. Ringkasan Penyimpanan (Tanpa SQLite/RDBMS)

| Lokasi | Format | Isi Utama |
| :--- | :--- | :--- |
| `backend/output/sdss_result.geojson` | GeoJSON | Titik kerusakan/bencana aktif dan status `resolved` (~7.36 MB). |
| `backend/integration_store/published/` | JSON | `fact_needs.json` (~200.28 MB), `fact_population.json` (~54.35 MB), `fact_households.json` (~6.96 MB). |
| `backend/integration_store/registry/` | JSON | `desa_index.json` (16 MB), `kemendagri_crosswalk.json` (31 MB), `region_hierarchy.json` (2.6 MB). |
| `backend/integration_store/audit/` | JSONL | `sync_run.jsonl` (23.7 MB), `sadd_imports.jsonl`. |
| `backend/output/*.json` | JSON | `building_cache.json`, `worldpop_cache.json`, `processed_events.json`, `processed_scenes.json`, `new_event.flag`. |
