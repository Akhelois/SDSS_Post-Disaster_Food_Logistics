# Phase 2K-R Recovery Report

Tanggal: 2026-12-18

## 1. Root Cause Daftar Wilayah Kosong, Populasi Tidak Tersedia, & Evaluasi Kosong
1. **Proses Backend (`uvicorn` port `8000`) Terhenti**: `main.get_dashboard_data()` sebenarnya mengembalikan **`815` zona (`active_areas: 809`, `total_damage: 12.384`, `estimated_impacts: 3.468.179,0`)** dengan `ERR: None`. Namun karena server `uvicorn` di `http://127.0.0.1:8000` terhenti, request frontend gagal dan `data` bernilai `null`.
2. **Error Disamarkan sebagai Empty State (`frontend/src/App.jsx`)**: Ketika `error` aktif dan `sortedZones.length === 0`, panel **Wilayah & Posko** tetap menampilkan `"Tidak Ada Wilayah Ditemukan"` alih-alih pesan error API dan tombol coba lagi.
3. **Pemulihan**:
   - Menyalakan kembali server FastAPI `uvicorn` (`http://127.0.0.1:8000`) dan Vite dev server (`http://127.0.0.1:5174/`).
   - Memperbaiki [App.jsx](file:///c:/Users/Jase.LAPTOP-UM736EL9/Documents/Binus/Thesis%20S2/SDSS_Post-Disaster_Food_Logistics/frontend/src/App.jsx#L1060-L1085) agar menampilkan banner `"Gagal Memuat Data Wilayah"` beserta detail `error` dan tombol **`Coba Lagi`** ketika koneksi backend gagal.

## 2. Zoom Peta & Evaluasi Lima Desa
- **Zoom Peta ([DeckMap.jsx](file:///c:/Users/Jase.LAPTOP-UM736EL9/Documents/Binus/Thesis%20S2/SDSS_Post-Disaster_Food_Logistics/frontend/src/components/DeckMap.jsx#L86-L132))**: `hasAppliedInitialFitRef` mencegah polling 12 detik mereset kamera desa terpilih ke seluruh Indonesia.
- **Evaluasi 5 Desa**: `ID1371110021` (Lubuk Buaya), `ID6208021004` (Terawan), `ID8106010010` (Waesala), `ID3671042002` (Gebang Raya), dan `ID5103020003` (Kuta) masing-masing memiliki `evaluate_region()` lengkap dengan `214` prediksi DNN (`PREDICTION_ONLY`) dan `71` kategori SADD fallback provinsi (`SADD_FALLBACK`).

## 3. Audit Storage & Pembersihan Aman
- Pemeriksaan SHA-256 terhadap dua kandidat backup besar (`backend/model/backup/model_sdss_20260824_120316.h5` `188,87 MB` dan `fact_population.json.bak-before-adm4-rekey` `51,83 MB`) menunjukkan hash keduanya **berbeda** dari file aktif, sehingga keduanya **dipertahankan** sesuai aturan ketat (*jika status meragukan, pertahankan*). Total penghapusan pada tahap sebelumnya: `0,83 MB` (`__pycache__` + `.pytest_cache`).

## 4. Hasil Build & Pengujian
- **Vite Production Build**: `npm run build` di `frontend/` → **berhasil** (`vite v8.0.5`, `771 modules transformed`, exit code `0`).
- **Backend Regression Tests**: `53 passed` (`test_phase2af_fallback.py`, `test_phase2am_integration.py`, `test_phase2o_semantic_integrity.py`, `test_phase2y_dynamic_allocation.py`).
