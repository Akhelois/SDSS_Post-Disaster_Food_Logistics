# Controlled ADM4 Dynamic DNN Retraining Report

Tanggal: 2026-12-15  
Model Produksi Aktif: `v20261209_060357` (**tidak diubah**)  
Artefak Kandidat Eksperimen: `backend/integration_store/experiments/adm4_dnn_log1p.keras`  
Dataset: `112` target eligible ADM4 pada grouped split (`train=1.303`, `val=272`, `test=269` ADM4, `seed=42`)

## 1. Hasil Perbandingan pada `test` Split (`112` Target Eligible)

| Model / Konfigurasi | Target Terbaik (`MAE` Terendah) | Persentase Menang |
|---|---:|---:|
| **DNN (Raw Target, EarlyStopping)** | **89** | **79,46%** |
| **DNN (`log1p` Target, EarlyStopping)** | **22** | **19,64%** |
| **Median-per-target (Train Only)** | **1** | **0,89%** |
| **Total Target Eligible** | **112** | **100%** |

- **Peningkatan Signifikan**: Dengan memisahkan data `ADM4` dari `ADM1/ADM2/ADM3`, kandidat Dynamic DNN mengungguli `Median-per-target` pada **`111 / 112` target (`99,11%`)**, dibandingkan hanya `13 / 214` pada model `v20261209_060357` sebelumnya.

## 2. Pengendalian & Rekomendasi
- Model aktif `v20261209_060357` dan data asli `fact_needs.json` **tidak diubah**.
- **Rekomendasi**: Kandidat eksperimen **layak** melanjutkan ke tahap **validasi independen** dengan data lapangan (`fact_impact` dan distribusi bantuan aktual), namun belum dapat diklaim `VERIFIED` secara operasional sebelum validasi independen tersedia.

## 3. Artefak Output
- `ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.csv`
- `ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json`
- `ADM4_DYNAMIC_DNN_EXPERIMENT_MANIFEST.json`
- `docs/figures/adm4_validation/fig_adm4_retraining_comparison.png`
