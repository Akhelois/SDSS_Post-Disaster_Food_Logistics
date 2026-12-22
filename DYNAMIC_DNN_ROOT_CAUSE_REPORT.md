# Dynamic DNN Root Cause Report

Tanggal: 2026-12-15  
Sumber: `DYNAMIC_DNN_TARGET_DIAGNOSTICS.csv`, `DYNAMIC_DNN_BENCHMARK_REPORT.md`

## 1. Ringkasan Penyebab Kegagalan (13/214 Menang vs Median-per-target)
1. **Pencampuran Skala Wilayah pada Training `v20261209_060357`**: Model aktif dilatih sebelum pemisahan `ADM1/ADM2/ADM3` (`8.998` baris skala provinsi/kabupaten/kecamatan) dari `ADM4` (`113.764` baris desa), sehingga bobot model tertarik ke skala jutaan/miliaran.
2. **Dominasi Target `ZERO_ONLY` (`102 / 214` target)**: Pada `102` target section `bencana` yang 100% bernilai `0.0`, `Median-per-target` memprediksi `0.0` persis (`MAE = 0.0`).
3. **Ketiadaan Fitur Dampak Bencana (`fact_impact`) & Cakupan Dukcapil Parsial**: `affected_kk` dan `damage_count` belum tersedia (`unavailable`), dan Dukcapil `fact_households` hanya tersedia pada prefiks `ID32` (`7,27%` desa nasional), sehingga fitur input kurang informatif untuk membedakan kebutuhan antar-desa.
4. **Distribusi Sangat Skewed**: Nilai target ADM4 memiliki `median = 1.0`, `P95 = 14.210,45`, `max = 355.597.704,0`.
