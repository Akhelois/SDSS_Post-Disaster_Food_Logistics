# ADM4 Dataset Validation & Experiment Design Report

Tanggal: 2026-12-15  
Baseline: `DATA_REMEDIATION_AND_MODEL_READINESS_REPORT.md`  
Sumber: `backend/integration_store/published/fact_needs.json` (read-only), `backend/integration_store/cleaned/adm4_split_manifest.json`

## 1. Audit Dataset ADM4 (`113.764` Baris)
- **Jumlah baris ADM4**: `113.764` baris pada `1.844` desa unik (`ADM4`).
- **Duplikasi kunci `(admin_code, category_code, subgroup_code, section, horizon)`**: `1.075` baris (perlu deduplikasi berbasis `fetched_at` terbaru sebelum training).
- **Statistik Global Nilai**:
  - `min`: `0.0`
  - `median`: `1.0`
  - `mean`: `177.858,26`
  - `P95`: `14.210,45`
  - `P99`: `2.008.358,10`
  - `max`: `355.597.704,0`

## 2. Grouped Data Split & Audit Kebocoran Data
Split dilakukan berbasis grup `admin_code` (hash deterministik `70% / 15% / 15%`), bukan random row split:

| Subset | Jumlah Desa (ADM4) | Jumlah Baris | Overlap Antar-Subset |
|---|---:|---:|---:|
| `train` | 1.303 | 80.696 | 0 |
| `val` | 272 | 19.527 | 0 |
| `test` | 269 | 13.541 | 0 |
| **Total** | **1.844** | **113.764** | **0 (Bebas Leakage)** |

## 3. Validasi Target (`214` Target)
- **Target Layak Eksperimen (`nonzero >= 30`)**: **112** target.
- **Target Zero-Only (`100%` bernilai `0.0`)**: **102** target (terutama pada section `bencana`). Target zero-only tidak layak dievaluasi dengan model regresi karena tidak memiliki varians target.

## 4. Rancangan Eksperimen & Baseline
- **Baseline Sederhana**: Median-per-target dan `ZeroPredictor` untuk target dengan proporsi nol tinggi.
- **Metrik Evaluasi**: `MAE`, `RMSE`, `SMAPE` (pada subset `nonzero`), serta `Zero-Recall` untuk target sparse.
- **Status Model Aktif**: `v20261209_060357` **tidak diubah** dan **tidak dilakukan retraining** sebelum desain eksperimen ini disetujui.

## 5. Figures
- `docs/figures/adm4_validation/fig_adm4_grouped_split.png`
- `docs/figures/adm4_validation/fig_adm4_target_eligibility.png`
