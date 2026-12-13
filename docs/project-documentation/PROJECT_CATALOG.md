# Katalog Proyek dan Modul (Project Catalog)

Berikut adalah daftar seluruh modul yang ditemukan di dalam repository beserta fungsi, teknologi, lokasi file, dan statusnya.

## 1. Frontend (`frontend/`)

| Modul / Komponen | Lokasi | Fungsi | Teknologi | Status |
| :--- | :--- | :--- | :--- | :--- |
| Aplikasi Utama | `frontend/src/App.jsx` | State global, polling `GET /`, layout 3 kolom dengan *resizable splitters*, tab navigasi (`peta`, `prediksi`, `model`), kalkulasi MCDA sisi klien, ekspor CSV. | React 19, Axios, CSS | Aktif |
| Peta Spasial | `frontend/src/components/DeckMap.jsx` | Render peta interaktif (OSM, Esri Satellite, Esri Street), *FlyToInterpolator*, clamp batas Indonesia, tooltip hover, klik poligon. | Deck.gl 9.2, MapLibre GL 5.22, react-map-gl | Aktif |
| Detail Alokasi | `frontend/src/components/DetailAlokasi.jsx` | Menampilkan `Estimasi SADD`, `Data Real SADD`, `Prediksi Model SDSS`, selisih, basis Dukcapil/WorldPop, dan *fallback* administratif. | React, Axios | Aktif |
| Loading & Skeleton | `EmergencyLoadingScreen.jsx`, `LoadingSkeleton.jsx` | Indikator pemuatan awal dashboard. | React, CSS | Aktif |
| Komponen Legacy | `LoadingOverlay.jsx`, `LogisticsTable.jsx`, `MetricCards.jsx`, `NewsPanel.jsx`, `SidebarHeader.jsx` | Komponen UI terdahulu (tidak diimpor di `App.jsx`). `NewsPanel.jsx` memanggil API gempa BMKG langsung. | React | Tidak aktif / Legacy |

## 2. Backend API & Core (`backend/`)

| Modul | Lokasi | Fungsi | Teknologi | Status |
| :--- | :--- | :--- | :--- | :--- |
| Server API | `backend/main.py` | Entrypoint FastAPI (`GET /`, `DELETE /resolve/{desa}`, `GET /status`), startup hook scheduler & cache warmup. | FastAPI, Uvicorn | Aktif |
| Konfigurasi | `backend/config.py` | Path data/model/output, interval scheduler (2 menit), threshold magnitude & dedup. | Python | Aktif |
| Pembangun Zona | `backend/core/zone_builder.py` | Konversi geometri desa menjadi poligon terstruktur (`desa_to_polygon`) dan penghapusan overlap (`remove_overlaps`). | Shapely (`STRtree`) | Aktif |
| Detektor Bencana & Bangunan | `backend/core/disaster.py` | Deteksi tipe bencana aktif dan pengambilan footprint bangunan dari OSM Overpass (`output/building_cache.json`). | Requests, GeoPandas | Aktif |
| Layanan Logistik & MCDA | `backend/services/logistics.py` | Skor prioritas MCDA 3 pilar (kerusakan fisik, demografi terdampak, waktu kritis), penggabungan hub terdekat. | Python, IntegrationStore | Aktif |
| Layanan Geodata | `backend/services/geodata.py` | Memuat `sdss_result.geojson` dan batas desa `IDN_Final_WGS84.parquet`/`.shp` dengan `@lru_cache`. | GeoPandas, PyArrow | Aktif |
| Layanan Routing | `backend/services/routing.py` | Pemilihan moda (`air` vs `road`), jarak Haversine, snap-to-road & rute via OSRM. | Requests, `@lru_cache` | Aktif |
| Layanan Alokasi & Prediksi | `backend/services/region_allocation.py`, `region_prediction.py`, `itemized_logistics.py` | Menggabungkan `fact_needs`, `fact_population`, `fact_households`, `fact_impact` untuk Detail Alokasi serta inferensi DNN `model_logistics.h5`. | TensorFlow/Keras, Python | Aktif |
| Router API Terpisah | `backend/services/needs_api.py`, `allocation_api.py` | Menyediakan endpoint `/api/needs/*` dan `/api/allocation/*`. | FastAPI APIRouter | Aktif |
| Layanan Data Bencana | `backend/services/petabencana.py`, `nasa_earthdata.py`, `population.py` | Integrasi PetaBencana API, NASA FIRMS/GIBS, dan cache WorldPop v1 async (`worldpop_cache.json`). | Requests, Threading | Aktif |

## 3. Scheduler & Pipeline AI (`backend/scheduler/`, `backend/pipeline/`, `backend/model/`)

| Modul | Lokasi | Fungsi | Status |
| :--- | :--- | :--- | :--- |
| Disaster Scheduler | `backend/scheduler/runner.py`, `bmkg.py` | Polling BMKG (gempa & CAP cuaca), NASA FIRMS, PetaBencana tiap 2 menit; memicu `pipeline.inference`. | Aktif (otomatis saat startup) |
| Pipeline Segmentasi | `backend/pipeline/model.py`, `inference.py`, `training.py` | Arsitektur `DualResNet50_UNet_6ch`, inferensi citra pre/post-disaster, dan *incremental training* `model_sdss.h5`. | Aktif (dipicu scheduler) |
| Artefak & Notebook Model | `backend/model/` | Berisi `model_sdss.h5` (~198 MB), `model_logistics.h5` (~646 KB), notebook training, serta notebook pembanding (ANN/MLP, DCN, HGB, RF, VGG16, ViT, ConvNeXt, SigLIP, Xception). | Tersimpan di disk |

## 4. Governed Data Integration (`backend/integration/`)

| Modul | Lokasi | Fungsi | Status |
| :--- | :--- | :--- | :--- |
| Store & Validasi | `store.py`, `validation.py`, `sources.py`, `paths.py` | Siklus *stage → validate → publish → backup → audit* pada `backend/integration_store/` dengan verifikasi SHA-256. | Aktif |
| InaLogPal SADD | `backend/integration/inalogpal_sadd/` (`access.py`, `http_client.py`, `region_enumerator.py`, `acquire.py`, `crosswalk.py`, `fallback.py`, `cron.py`, `export.py`, `batch.py`) | Akuisisi data kebutuhan SADD via HTTP API & ekspor manual, crosswalk Kemendagri–BPS, fallback administratif `DESA → KECAMATAN → KABUPATEN/KOTA → PROVINSI`. | Terimplementasi; cron digate `SADD_ACCESS_ENABLED=1` & `SADD_AUTHORIZATION` |
| WorldPop v3 | `backend/integration/worldpop/` (`identity.py`, `boundary.py`, `planner.py`, `client.py`, `population.py`, `ingest.py`, `runner.py`, `ledger.py`) | Sinkronisasi populasi resolusi 100m berbasis `ADM4_PCODE` ke `fact_population`. | Terimplementasi; `fact_population.json` tersedia (~54.35 MB) |
| Dukcapil | `backend/integration/dukcapil/` (`jabar.py`, `demak.py`, `national.py`, `columns.py`) | Adapter data KK (`fact_households`). Jabar CSV aktif; Demak ditolak (kode tidak cocok); Nasional digate otorisasi `E4`. | Parsial (hanya Jabar yang terpublikasi) |
| Needs View & Calculator | `needs_view.py`, `region_hierarchy.py`, `region_catalog.py`, `calculator.py`, `integrated.py` | Query kebutuhan per desa + fallback, cakupan nasional, dan kalkulasi fitur batch. | Aktif |
| Integration Scheduler | `backend/integration/scheduler.py`, `jobs.py` | Orkestrator job integrasi terjadwal. | Nonaktif secara default (`auto_start_on_app_startup: False`) |
