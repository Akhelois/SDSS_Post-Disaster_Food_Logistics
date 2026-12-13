# Dokumentasi Proyek SDSS Logistik Pangan Pascabencana

Dokumentasi ini memetakan secara menyeluruh arsitektur, modul, sumber data, model AI, alur kerja, endpoint API, serta status implementasi aktual pada repository `SDSS_Post-Disaster_Food_Logistics`. Seluruh isi disusun berdasarkan pembacaan langsung kode sumber, konfigurasi, dan artefak yang ada di repository tanpa mengubah file sumber apa pun.

## Daftar Dokumen

| Dokumen | Deskripsi |
| :--- | :--- |
| [SYSTEM_OVERVIEW.md](SYSTEM_OVERVIEW.md) | Arsitektur sistem secara menyeluruh, komponen utama, hubungan frontend–backend, dan aliran data. |
| [PROJECT_CATALOG.md](PROJECT_CATALOG.md) | Katalog lengkap modul frontend, backend, integrasi, pipeline AI, dan skrip pendukung beserta statusnya. |
| [DATA_SOURCES.md](DATA_SOURCES.md) | Sumber data eksternal/internal (InaLogPal SADD, WorldPop, Dukcapil, BMKG, NASA FIRMS, PetaBencana, BIG, OSM), format, validasi, dan penyimpanan. |
| [AI_MODELS.md](AI_MODELS.md) | Penjelasan model ResNet50-UNet (segmentasi kerusakan), model produksi DNN (prediksi logistik), serta model pembanding historis (ANN/MLP, DCN, HGB, RF). |
| [PIPELINE_WORKFLOW.md](PIPELINE_WORKFLOW.md) | Alur pipeline aktual dari akuisisi citra & data hingga inferensi, incremental training, dan publikasi dataset. |
| [LOGISTICS_WORKFLOW.md](LOGISTICS_WORKFLOW.md) | Alur SADD, populasi WorldPop, KK Dukcapil, estimasi kebutuhan, prediksi DNN, MCDA, dan Detail Alokasi (perbedaan aktual vs estimasi vs prediksi). |
| [SPATIAL_ANALYSIS.md](SPATIAL_ANALYSIS.md) | Proses segmentasi kerusakan, pengolahan citra, spatial join batas desa BIG, pembuatan poligon zona, routing OSRM, dan keluaran GIS. |
| [API_REFERENCE.md](API_REFERENCE.md) | Inventarisasi endpoint API internal FastAPI dan endpoint eksternal yang dipanggil sistem. |
| [HOW_WE_WORK.md](HOW_WE_WORK.md) | Alur kerja sistem bertahap dari data acquisition sampai decision support beserta diagram alur. |
| [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) | Status implementasi, cakupan pengujian (`backend/tests/`), fitur yang terverifikasi, dalam pengembangan, belum tersedia, atau terhambat otorisasi. |

## Gambaran Umum Singkat

Sistem Pendukung Keputusan Spasial (*Spatial Decision Support System* / SDSS) ini mengintegrasikan:
1. **Frontend Dashboard** (`frontend/`): Aplikasi React 19 + Vite 8 + Deck.gl + MapLibre GL dengan peta interaktif 3 kolom yang dapat di-resize, tab *Wilayah & Posko*, *Detail Alokasi*, *Statistik*, *Matriks Komoditas*, dan *Audit Model AI*.
2. **Backend API & Scheduler** (`backend/main.py`, `backend/services/`, `backend/scheduler/`): Server FastAPI yang melayani agregasi zona terdampak (`GET /`), resolusi zona (`DELETE /resolve/{desa}`), status scheduler (`GET /status`), API kebutuhan SADD (`/api/needs/*`), dan API Detail Alokasi (`/api/allocation/*`), serta background scheduler pemantau bencana setiap 2 menit.
3. **Model AI**:
   - **ResNet50-UNet** (`backend/pipeline/model.py`, `backend/model/model_sdss.h5`): Segmentasi kerusakan bangunan dari citra satelit pre/post-disaster (input 6-channel `256x256x6`).
   - **DNN Produksi** (`backend/services/region_prediction.py`, `backend/model/model_logistics.h5`): Prediksi kuantitas 17 komoditas logistik pangan per desa dengan pengecekan *input support envelope* dan konversi horizon waktu.
4. **Governed Data Integration** (`backend/integration/`): Penyimpanan tervalidasi berbasis file (`IntegrationStore` di `backend/integration_store/`) untuk dataset `fact_needs`, `fact_population`, `fact_households`, dan `fact_impact` dengan mekanisme *staging*, validasi skema/provenance, *atomic publish*, backup SHA-256, dan audit trail.
