# ADM4 Benchmark Integrity Report

Tanggal: 2026-12-15  
Toleransi Numerik Tie: `1e-9`  
Sumber: `ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json`, `ADM4_STRICT_WIN_TIE_LOSS.csv`

## 1. Audit Strict Win / Tie / Loss (`112` Target Eligible)

| Model | Strict WIN (`MAE < Median`) | TIE (`|MAE - Median| <= 1e-9`) | LOSS (`MAE > Median`) |
|---|---:|---:|---:|
| **Raw DNN** | **69** (`61,61%`) | **42** (`37,50%`) | **1** (`0,89%`) |
| **Log1p DNN** | **25** (`22,32%`) | **27** (`24,11%`) | **60** (`53,57%`) |

- Klaim `111/112` sebelumnya menggabungkan `WIN` dan `TIE` (serta gabungan Raw + Log1p). Secara ketat, **Raw DNN** mencatat **69 strict wins**, **42 ties**, dan **1 loss**.

## 2. Keputusan Seleksi Kandidat
**Keputusan: `CONDITIONALLY ACCEPT`**
- **Raw DNN** layak dilanjutkan ke tahap validasi independen dengan syarat: (1) menyimpan artefak Raw DNN secara eksplisit jika akan dipromosikan (bukan `adm4_dnn_log1p.keras` yang kalah pada 60 target), dan (2) tetap memerlukan ground truth distribusi bantuan lapangan independen sebelum berstatus `VERIFIED`.
- Model produksi aktif `v20261209_060357` **tidak diubah**.

## 3. Artefak Output
- `ADM4_STRICT_WIN_TIE_LOSS.csv`
- `ADM4_PREDICTION_DISTRIBUTION_AUDIT.csv`
- `docs/figures/adm4_validation/fig_adm4_strict_win_tie_loss.png`
