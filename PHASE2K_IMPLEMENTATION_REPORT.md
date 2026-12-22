# Phase 2K Implementation Report — Map Focus, Per-Desa Evaluation, DNN Coverage & Storage Cleanup

Tanggal: 2026-12-18

## 1. Root Cause Bug Zoom Peta & Perbaikan
- **Penyebab (`frontend/src/components/DeckMap.jsx`, baris 104–123)**: `useEffect(() => { ... }, [fitBounds])` selalu memanggil `setViewState` ke bounding box seluruh Indonesia setiap kali `fitBounds` berubah referensi akibat polling 12 detik atau rerender `App.jsx`, sehingga kamera yang sudah fokus ke desa terpilih (`flyToTarget`, zoom `13.5`) langsung terpental kembali ke tampilan nasional.
- **Perbaikan ([DeckMap.jsx](file:///c:/Users/Jase.LAPTOP-UM736EL9/Documents/Binus/Thesis%20S2/SDSS_Post-Disaster_Food_Logistics/frontend/src/components/DeckMap.jsx#L86-L132))**: Menambahkan `hasAppliedInitialFitRef` agar `applyBounds(fitBounds)` hanya dijalankan **sekali** saat inisialisasi awal ketika belum ada `flyToTarget`. Setelah desa dipilih atau initial fit selesai, polling dan rerender tidak lagi mengubah kamera.

## 2. Evaluasi Lima Desa Pengujian (`evaluate_region()`)
| Kode ADM4 | Desa | Status Segmentasi | Status DNN | Prediksi Tersedia | Status SADD | Sumber SADD (Kategori) |
|---|---|---|---|---:|---|---|
| `ID1371110021` | Lubuk Buaya | `MODEL_INPUT_INVARIANT` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | Sumatera Barat (71) |
| `ID6208021004` | Terawan | `MODEL_INPUT_INVARIANT` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | Kalimantan Tengah (71) |
| `ID8106010010` | Waesala | `MODEL_INPUT_INVARIANT` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | Maluku (71) |
| `ID3671042002` | Gebang Raya | `MODEL_INPUT_INVARIANT` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | Banten (71) |
| `ID5103020003` | Kuta | `MODEL_INPUT_INVARIANT` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | Bali (71) |

## 3. Audit Storage & Pembersihan Cache Aman
- **Ukuran Direktori Terbesar**: `training` (`8.215,57 MB`, xBD 5.598 citra + 5.598 label), `backend` (`2.376,31 MB`, model + parquet + integration_store), `frontend` (`586,87 MB`, `node_modules` + build).
- **Pembersihan yang Dilakukan**: Menghapus cache yang dapat dibuat ulang (`__pycache__` dan `.pytest_cache`), membebaskan **`0,83 MB`**. Tidak ada dataset, model, konfigurasi, maupun backup yang dihapus.

## 4. Hasil Build & Pengujian
- **Vite Production Build**: `npm run build` di `frontend/` → **berhasil** (`vite v8.0.5`, `771 modules transformed`, `790ms`, exit code `0`).
- **Backend Regression Tests**: `53 passed` (`test_phase2af_fallback.py`, `test_phase2am_integration.py`, `test_phase2o_semantic_integrity.py`, `test_phase2y_dynamic_allocation.py`).

## 5. Keterbatasan yang Masih Ada
- Ground truth label segmentasi independen di `backend/data/citra/labels/` masih kosong (`0` file) dan `fact_impact` belum dipublikasikan.
- `training/` (`8,2 GB`) dan `backend/` (`2,3 GB`) dipertahankan utuh sesuai larangan penghapusan dataset dan model.
