# Dynamic DNN vs Baseline Benchmark Report

Tanggal: 2026-12-15  
Model Dievaluasi: `DNN Multi-Output Regression` (`v20261209_060357`, tidak diubah/retrain)  
Test Set: `269` desa ADM4 (`13.443` baris) dari `ADM4_REGENERATED_SPLIT_MANIFEST.json` (0% overlap dengan `train`)

## 1. Ringkasan Perbandingan (`Dynamic DNN` vs `Median-per-target` & `ZeroPredictor`)
- **Total target dievaluasi**: `214` (`112` target `nonzero >= 30`, `102` target `ZERO_ONLY`).
- **Dynamic DNN lebih baik (`MAE DNN < MAE Median`)**: **13 / 214** target (`6,07%`).
- **Median-per-target lebih baik atau sama (`MAE Median <= MAE DNN`)**: **201 / 214** target (`93,93%`).
- **Kesimpulan Ilmiah**: Model aktif `v20261209_060357` **belum mengungguli** baseline `Median-per-target` pada level desa ADM4, karena `v20261209_060357` dilatih pada `fact_needs` sebelum pemisahan skala `ADM1/ADM2/ADM3` vs `ADM4`, serta karena `102` target berstatus `ZERO_ONLY`.

## 2. Latency Benchmark (`infer_dynamic_batch`, 269 Desa Test)
- **Mean latency per desa (214 target)**: `0,1057 detik`
- **P95 latency per desa**: `0,0773 detik`
- **Error**: `0`

## 3. Artefak & Figures
- Per-target metrics JSON: `docs/figures/adm4_validation/dynamic_dnn_per_target_metrics.json`
- Figure perbandingan: `docs/figures/adm4_validation/fig_dnn_vs_baseline_mae.png`
