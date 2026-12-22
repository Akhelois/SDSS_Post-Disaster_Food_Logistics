# Dynamic DNN Latency Audit

Tanggal: 2026-12-15  
Sumber: `docs/figures/evidence_golden_time/source_data.json`, `DYNAMIC_DNN_BENCHMARK_REPORT.md`

## 1. Pemisahan Metrik Latency Teknis vs Golden Time 72 Jam
- **Inference Latency (`infer_dynamic_batch`, `269` desa `test`, `214` output/desa)**:
  - `mean`: `0,1057 detik`
  - `P95`: `0,0773 detik`
  - `errors`: `0`
- **API Response (`build_allocation`, `n=20` warm + `1` cold)**:
  - `cold`: `10,2078 detik`
  - `warm`: `mean = 0,2374s`, `P50 = 0,1693s`, `P90 = 0,2254s`, `P95 = 0,3082s`, `P99 = 1,4915s`, `errors = 0`.
- **Golden Time 72 Jam**: Tetap **`TIME_DATA_INSUFFICIENT`** karena `delivery_completed_at` belum tersedia; inference latency **tidak** disamakan dengan waktu penyelesaian distribusi pangan.
