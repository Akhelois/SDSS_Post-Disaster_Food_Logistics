# Phase 2J-V Actual Fallback Render Report

Tanggal: 2026-12-17

## 1. Trace `evaluate_region()` → `RegionEvaluation.jsx` untuk Gebang Raya (`ID3671042002`)
- **`backend/services/region_evaluation.py`** (`evaluate_region(store, "ID3671042002")`):
  - `sadd.status`: `"SADD_FALLBACK"`
  - `sadd.level`: `"provinsi"` (`level_label`: `"Provinsi"`)
  - `sadd.origin_code`: `"ID36"`, `sadd.origin_name`: `"Banten"`
  - `sadd.as_village_need`: `False` (`"rujukan induk, bukan kebutuhan desa"`)
  - `sadd.categories_total`: `71`, `sadd.rows_total`: `214`, `len(sadd.categories)`: `71`
  - `dnn.status`: `"NO_LOCAL_NEEDS_ROW"` (terpisah dari `SADD_FALLBACK`; tidak menyebut 214 target sebagai prediksi desa dan tidak menggunakan formula cadangan).
- **`frontend/src/components/RegionEvaluation.jsx`**:
  - `SaddPanel` membaca `sadd.status`, `sadd.level_label`, `sadd.origin_name`, `sadd.origin_code`, `sadd.categories_total`, `sadd.rows_total`, dan merender seluruh `71` kategori pada `sadd.categories`.
  - Teks `17 komoditas tetap` sudah dihapus pada Phase 2J-U.

## 2. Verifikasi
- **Vite Production Build**: `770 modules transformed`, `823ms`, exit code `0`.
- **Backend Regression Tests**: `53 passed in 25.49s`.
