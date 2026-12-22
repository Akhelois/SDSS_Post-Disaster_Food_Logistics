# Phase 2J-U Root Cause Report

Tanggal: 2026-12-17

- **Komponen Penyebab**: `RegionDnnPanel` di `frontend/src/components/RegionEvaluation.jsx` (baris 202–207) masih merender blok `itemized` (`17 komoditas tetap`) di dalam panel Evaluasi Per Desa, sehingga menimbulkan kesan bahwa kebutuhan bantuan dibatasi 17 komoditas.
- **Data Fallback Gebang Raya (`ID3671042002`)**: Backend `build_allocation()` sudah mengembalikan `status: "no_records"` dengan `fallback.level: "provinsi"`, `fallback.origin_name: "Banten"`, `fallback.attributed_to: "ID36"`, dan `fallback.items: 214` baris (`71` komoditas) dari `fact_needs`.
