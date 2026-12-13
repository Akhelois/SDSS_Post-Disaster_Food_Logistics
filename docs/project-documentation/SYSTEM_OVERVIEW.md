# Arsitektur Sistem (System Overview)

## 1. Komponen Utama

Sistem SDSS Logistik Pangan Pascabencana terdiri atas empat lapisan utama yang berjalan di atas penyimpanan berbasis file (GeoJSON, JSON, JSONL, Parquet/Shapefile, CSV):

1. **Lapisan Presentasi (`frontend/`)**
   - Dibangun dengan **React 19**, **Vite 8**, **Deck.gl 9.2**, **MapLibre GL 5.22**, dan **Axios**.
   - Terhubung ke backend melalui `VITE_API_URL` (default `http://127.0.0.1:8000`).
   - Menyediakan tiga tampilan navigasi utama: *Peta Operasi Spasial* (`peta`), *Matriks Komoditas* (`prediksi`), dan *Audit Model AI* (`model`).

2. **Lapisan API & Orkestrasi (`backend/main.py`, `backend/services/`, `backend/core/`)**
   - Server **FastAPI** (`SDSS Logistik Bencana API` v1.0.0) dengan `CORSMiddleware` terbuka (`allow_origins=["*"]`).
   - Mengagregasi titik bencana (`output/sdss_result.geojson` + laporan PetaBencana 72 jam), melakukan *spatial join* dengan batas desa BIG (`IDN_Final_WGS84.parquet`/`.shp`), menghitung skor prioritas MCDA (`backend/services/logistics.py`), dan menyajikan API `/api/needs` serta `/api/allocation`.

3. **Lapisan Pemantauan & Pipeline AI (`backend/scheduler/`, `backend/pipeline/`, `backend/model/`)**
   - **Background Disaster Scheduler** (`backend/scheduler/runner.py`): Berjalan otomatis saat startup FastAPI setiap 2 menit (`CHECK_INTERVAL_MINUTES = 2`) untuk memantau BMKG (gempa & cuaca ekstrem), NASA FIRMS (hotspot kebakaran hutan), dan PetaBencana.
   - **Pipeline Segmentasi** (`backend/pipeline/inference.py`, `training.py`, `model.py`): Memproses citra satelit pre/post-disaster menggunakan `model/model_sdss.h5` (ResNet50-UNet) dan melakukan *incremental training*.
   - **Prediksi Logistik** (`backend/services/region_prediction.py`, `itemized_logistics.py`): Menggunakan `model/model_logistics.h5` (DNN) untuk prediksi kebutuhan komoditas per desa.

4. **Lapisan Integrasi Data Terkelola (`backend/integration/`)**
   - Mengelola siklus *stage → validate → publish → backup → audit* melalui `IntegrationStore` (`backend/integration/store.py`) di direktori `backend/integration_store/`.
   - Tidak menggunakan database SQLite atau RDBMS; seluruh data tersimpan dalam JSON/JSONL/Parquet/CSV dengan verifikasi SHA-256.

## 2. Diagram Arsitektur Keseluruhan SDSS

```mermaid
flowchart TB
    subgraph External["Sumber Data Eksternal"]
        BMKG["BMKG TEWS & CAP RSS"]
        NASA["NASA FIRMS & GIBS"]
        PB["PetaBencana API"]
        OSM["OSM Overpass & OSRM"]
        SADD["InaLogPal SADD API"]
        WP["WorldPop API v1/v3"]
        DUK["Dukcapil (CSV/XML Offline)"]
    end

    subgraph Storage["Penyimpanan Lokal (File-Based)"]
        GEO["output/sdss_result.geojson"]
        SHP["data/batas_desa/IDN_Final_WGS84.parquet"]
        STORE["integration_store/published/*.json"]
        MODELS["model/model_sdss.h5 & model_logistics.h5"]
    end

    subgraph Backend["Backend FastAPI (backend/)"]
        SCHED["scheduler/runner.py (2 menit)"]
        PIPE["pipeline/inference.py (ResNet50-UNet)"]
        MAIN["main.py (GET /, DELETE /resolve, GET /status)"]
        ALLOC["services/allocation_api.py & needs_api.py"]
        MCDA["services/logistics.py (MCDA)"]
        DNN["services/region_prediction.py (DNN)"]
    end

    subgraph Frontend["Frontend React + Deck.gl (frontend/)"]
        APP["App.jsx (3-Column Resizable Layout)"]
        MAP["DeckMap.jsx (MapLibre + DeckGL)"]
        DETAIL["DetailAlokasi.jsx (SADD + Fallback + DNN)"]
    end

    BMKG --> SCHED
    NASA --> SCHED
    PB --> SCHED
    PB --> MAIN
    SCHED --> GEO
    SCHED --> PIPE
    PIPE --> MODELS
    PIPE --> GEO

    SADD --> STORE
    WP --> STORE
    DUK --> STORE

    GEO --> MAIN
    SHP --> MAIN
    SHP --> ALLOC
    OSM --> MAIN
    MAIN --> MCDA
    STORE --> MCDA
    STORE --> ALLOC
    MODELS --> DNN
    DNN --> ALLOC

    MAIN -->|"GET / (polling 12s)"| APP
    ALLOC -->|"GET /api/allocation/{adm4}"| DETAIL
    APP --> MAP
    APP --> DETAIL
```

## 3. Hubungan Frontend dan Backend

- **Sinkronisasi Utama (`GET /`)**: `App.jsx` melakukan polling `GET /` setiap 12 detik (serta saat mount, klik *Segarkan*, dan setelah `DELETE /resolve/{desa}`). Hasilnya disimpan sementara di `localStorage` (`sdss_data_cache_v3`).
- **Detail Alokasi On-Demand (`GET /api/allocation/{adm4}`)**: Pada `GET /`, backend sengaja mengisi `zone["allocation"] = None` untuk menjaga ukuran payload tetap ringan. Ketika pengguna memilih desa dan membuka tab *Detail Alokasi*, `DetailAlokasi.jsx` memanggil `GET /api/allocation/{adm4_code}` untuk mengambil rincian *Estimasi SADD*, *Data Real SADD*, *Prediksi Model SDSS*, basis Dukcapil/WorldPop, serta *fallback* administratif jika data desa belum tersedia.
- **Resolusi Zona (`DELETE /resolve/{desa}`)**: Menandai fitur GeoJSON desa terkait sebagai `status = "resolved"` dan membatalkan cache dashboard di backend.
