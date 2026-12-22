# ADM4 Baseline Experiment Report

Tanggal: 2026-12-15  
Manifest Split: `ADM4_REGENERATED_SPLIT_MANIFEST.json`

## 1. Grouped Split Setelah Resolusi Duplikasi (`112.689` Baris)
- `train`: `79.848` baris (`1.303` ADM4)
- `val`: `19.398` baris (`272` ADM4)
- `test`: `13.443` baris (`269` ADM4)
- **Overlap antar-subset**: `0` (bebas *data leakage* wilayah).

## 2. Hasil Baseline pada `test` Split (`269` ADM4)
- **Median-per-target**: rata-rata `MAE = 138.926,3739`
- **ZeroPredictor**: rata-rata `MAE = 181.499,1533`
- **Kelayakan Target**: `112` target layak dievaluasi (`nonzero >= 30`), `102` target berstatus `ZERO_ONLY` (`100%` bernilai `0.0`).
- **Status Model Aktif**: `v20261209_060357` **tidak diubah** dan **tidak dilakukan retraining**.
