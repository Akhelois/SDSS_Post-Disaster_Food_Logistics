# Phase 2N Implementation Report — UI Loading, Basemap Persistence, Per-Desa Evaluation & Background Pipeline

Tanggal: 2026-12-18

## 1. Perbaikan yang Diimplementasikan
1. **Basemap Persistence ([DeckMap.jsx](file:///c:/Users/Jase.LAPTOP-UM736EL9/Documents/Binus/Thesis%20S2/SDSS_Post-Disaster_Food_Logistics/frontend/src/components/DeckMap.jsx#L121-L132))**:
   - `overrideMode` sebelumnya menggunakan `useState(null)` sehingga pilihan basemap (*Peta Terang*, *Satelit Resolusi Tinggi*, *Peta Topografi*) ter-reset saat refresh halaman. Kini disimpan persisten ke `localStorage` (`sdss_map_mode_v1`).
2. **Idempotent Skip Pemuatan Model 198 MB ([inference.py](file:///c:/Users/Jase.LAPTOP-UM736EL9/Documents/Binus/Thesis%20S2/SDSS_Post-Disaster_Food_Logistics/backend/pipeline/inference.py#L320-L331))**:
   - `main()` sebelumnya selalu memuat `model_sdss.h5` (198 MB) sebelum memeriksa apakah `evt_6.5s_106.8e_20260619_post_disaster.png` memiliki file label yang cocok. Kini memeriksa pasangan citra+label terlebih dahulu sebelum memuat model.
3. **Perbaikan Geographic CRS Centroid Warning ([runner.py](file:///c:/Users/Jase.LAPTOP-UM736EL9/Documents/Binus/Thesis%20S2/SDSS_Post-Disaster_Food_Logistics/backend/scheduler/runner.py#L88-L96))**:
   - Memproyeksikan `gdf_desa` dan titik kejadian ke `EPSG:3857` sebelum menghitung `.centroid` dan jarak terdekat, lalu mengonversi kembali ke `EPSG:4326`.

## 2. Verifikasi Tujuh Desa Uji (`evaluate_region()`)
| Kode ADM4 | Desa | Status Segmentasi | Status DNN | Prediksi Tersedia | Status SADD | Kategori |
|---|---|---|---|---:|---|---:|
| `ID1371110021` | Lubuk Buaya | `MODEL_INPUT_INVARIANT` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | 71 |
| `ID6208021004` | Terawan | `MODEL_INPUT_INVARIANT` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | 71 |
| `ID8106010010` | Waesala | `MODEL_INPUT_INVARIANT` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | 71 |
| `ID3671042002` | Gebang Raya | `MODEL_INPUT_INVARIANT` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | 71 |
| `ID5103020003` | Kuta | `MODEL_INPUT_INVARIANT` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | 71 |
| `ID7205080013` | Loli Oge | `PREDICTION_AVAILABLE` | `SADD_REFERENCE_COMPARED` | 1 | `SADD_LOCAL` | 1 |
| `ID6474020006` | Guntung | `MODEL_INPUT_INVARIANT` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | 71 |

## 3. Hasil Build & Pengujian
- **Vite Production Build**: `npm run build` di `frontend/` → **berhasil** (`vite v8.0.5`, `770 modules transformed`, `467ms`, exit code `0`).
- **Backend Regression Tests**: `55 passed` (`test_phase2l_health_and_sensitivity.py`, `test_phase2af_fallback.py`, `test_phase2am_integration.py`, `test_phase2o_semantic_integrity.py`, `test_phase2y_dynamic_allocation.py`).

## 4. Storage & Keterbatasan yang Tersisa
- Pada tahap Phase 2L sebelumnya telah dibebaskan **`421,25 MB`** dari backup tidak terpakai dan cache (`model_sdss_20260824_120316.h5`, `20261204T113934-ab030c.json`, `fact_population.json.bak-before-adm4-rekey`, `__pycache__`, `.pytest_cache`).
- Ground truth kerusakan bangunan independen di `backend/data/citra/labels/` masih kosong (`0` file) dan `fact_impact` belum dipublikasikan.
