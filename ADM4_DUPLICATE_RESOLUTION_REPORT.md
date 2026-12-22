# ADM4 Duplicate Resolution Report

Tanggal: 2026-12-15  
Baseline: `ADM4_DATASET_VALIDATION_REPORT.md`  
Manifest: `ADM4_CLEAN_DATASET_MANIFEST.json`

## 1. Hasil Resolusi Duplikasi
- **Baris ADM4 mentah (`fact_needs.json`, read-only)**: `113.764` baris.
- **Kunci unik `(admin_code, category_code, subgroup_code, section, horizon)`**: `112.689`.
- **Grup duplikat diselesaikan via `fetched_at` terbaru**: `1.043` grup (`1.075` baris duplikat).
- **Konflik yang dikarantina**: `0` baris.
- **Total baris bersih (`clean_rows`)**: **`112.689`** baris.
- **Figure**: `docs/figures/adm4_validation/fig_adm4_duplicate_resolution.png`.
