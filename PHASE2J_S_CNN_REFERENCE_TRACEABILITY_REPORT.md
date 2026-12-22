# Phase 2J-S CNN Reference Traceability & Per-Region Evaluation UI Fix Report

Tanggal: 2026-12-16

## 1. Penyebab Metadata Kosong
Pada `frontend/src/components/RegionEvaluation.jsx` (baris 104–113), ketika `cnn.status === 'NO_REFERENCE_SCENE'` atau `cnn.scenes` kosong, komponen tetap merender `cnn.reference_source` (`xBD reference masks (training/targets)`) dan menampilkan tanda strip panjang (`—`) untuk `Periode`, `Scene`, `Sampel`, `Piksel`, dan `Georeferensi`.

## 2. Perbaikan Frontend
- [RegionEvaluation.jsx](file:///c:/Users/Jase.LAPTOP-UM736EL9/Documents/Binus/Thesis%20S2/SDSS_Post-Disaster_Food_Logistics/frontend/src/components/RegionEvaluation.jsx#L104-L125):
  - Ketika `cnn.status === 'NO_REFERENCE_SCENE'` atau tidak ada scene yang terhubung ke ADM4:
    - **Sumber referensi**: `Tidak ada scene referensi yang terhubung ke ADM4 ini.`
    - **Periode**: `Tidak tersedia`
    - **Scene**: `0 scene terverifikasi`
    - **Sampel**: `Tidak tersedia`
    - **Piksel**: `Tidak tersedia`
    - **Georeferensi**: `Belum tersedia`
  - Ketika scene tersedia: menampilkan metadata aktual tanpa tanda strip (`—`).

## 3. Verifikasi
- **Vite Production Build**: `npm run build` di `frontend/` → **berhasil** (`vite v8.0.5`, `770 modules transformed`, `802ms`, exit code `0`).
- **Keterbatasan yang Masih Ada**: `backend/data/citra/labels/` masih kosong (`0` label ground truth), sehingga metrik Dice/IoU/F1 per desa belum dapat dihitung.
