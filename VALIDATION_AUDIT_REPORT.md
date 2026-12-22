# Validation Audit Report — SDSS Evidence, Dynamic DNN, Latency & Golden Time

Tanggal audit: 2026-12-15  
Baseline: `SDSS_EVIDENCE_VERIFICATION_AND_GOLDEN_TIME_REPORT.md`

## 1. Prioritas 1 — Validasi Dynamic DNN (`v20261209_060357`, 214 Target)

Status klaim untuk 214 target dipisahkan secara ketat sebagai berikut:

| Aspek Validasi | Status | Bukti & Alasan |
|---|---|---|
| **Model registered** | `VERIFIED` | `integration_store/model_registry/registry.json` memuat `v20261209_060357` dengan 214 target. |
| **Model active for inference** | `VERIFIED` | `active_version: "v20261209_060357"`, `promoted: true`. |
| **Inference executable** | `VERIFIED` | `infer_dynamic_batch()` menghasilkan 107/107 prediksi untuk Warasiwa (`ID8103141001`) dan 214/214 untuk Sumur Batu (`ID3201140004`). |
| **Prediction input complete** | `PARTIALLY_VERIFIED` | `population` WorldPop tersedia, `households` Dukcapil hanya ada untuk `ID32` (Sumur Batu `2.833 kk`; Warasiwa `unavailable`), `affected_kk` & `damage_count` dari `fact_impact` belum tersedia (`unavailable`). |
| **Prediction independently validated** | **`UNVERIFIED`** | **Diturunkan dari `VERIFIED`**. Tidak ada ground truth distribusi bantuan lapangan independen; metrik internal `test` split pada `registry.json` (`n_test = 46`) menunjukkan `MAE` antara `0.0` hingga `25.596.060,0` (mis. `air_minum::umum::estimasi::need_7d::liter` `MAE = 497.361,09`, `RMSE = 735.499,56`) karena pencampuran skala wilayah di `fact_needs`. |

- **Fallback SADD**: Pada Sumur Batu (`ID3201140004`), `status = "no_records"` dan `fallback.level = "provinsi"` (`ID32` Jawa Barat) tetap berstatus display-only dan **tidak** diklaim sebagai kebutuhan aktual desa.

## 2. Prioritas 2 — Audit Latency Teknis (`source_data.json` & `TechnicalLatencyTracker`)
- Seluruh angka pada `docs/figures/evidence_golden_time/source_data.json` berasal dari eksekusi aktual `time.perf_counter()` pada `IntegrationStore` dan `build_allocation()` (bukan fixture/simulasi):
  - `data_loading:cold`: `n=1`, `mean=1.3108s`, `errors=0`
  - `data_loading:warm`: `n=1`, `mean=0.000007s`, `errors=0`
  - `api_response:cold`: `n=1`, `mean=10.2078s`, `errors=0`
  - `api_response:warm`: `n=20`, `mean=0.2374s`, `P50=0.1693s`, `P90=0.2254s`, `P95=0.3082s`, `P99=1.4915s`, `min=0.0954s`, `max=1.7873s`, `errors=0`
- **Batasan SLA**: Tidak ada klaim SLA produksi yang dibuat hanya dari 20 sampel `api_response:warm`. Tahapan segmentasi citra dan akuisisi eksternal tidak diukur pada run ini karena tidak ada citra berlabel di `data/citra/labels/`.

## 3. Prioritas 3 — Audit Golden Time 72 Jam (`GoldenTimeRecord`)
- Seluruh 11 timestamp pada `backend/services/golden_time.py` (`event_occurred_at` s.d. `delivery_completed_at`) dibiarkan `null` jika tidak tersedia di sumber dan **tidak pernah** dibuat secara sintetis.
- Waktu pemrosesan sistem (`TechnicalLatencyTracker`) dipisahkan tegas dari waktu operasional distribusi bantuan (`delivery_completed_at - event_occurred_at`).
- Status aktual tetap **`TIME_DATA_INSUFFICIENT`**. Untuk menghitung kepatuhan 72 jam di lapangan, operator wajib merekam `operator_approved_at`, `dispatch_started_at`, dan `delivery_completed_at` per `event_id` & `admin_code`.

## 4. Prioritas 4 — Audit 7 Figures
- Seluruh 7 figure PNG di `docs/figures/evidence_golden_time/` cocok dengan `source_data.json` dan hasil audit 81.912 ADM4, serta secara eksplisit menampilkan `TIME_DATA_INSUFFICIENT` (0% `WITHIN_72H`) sehingga tidak menyiratkan keberhasilan Golden Time.

## 5. Prioritas 5 — Risiko & Pekerjaan yang Belum Selesai
1. **Validasi Independen Dynamic DNN (`UNVERIFIED`)**: Memerlukan pemisahan level administrasi pada dataset training dan ground truth distribusi bantuan aktual.
2. **Ground Truth Segmentasi (`DATA_INSUFFICIENT`)**: `data/citra/labels/` masih kosong.
3. **Kejadian 2020–2025 (`UNVERIFIED`)**: `sdss_result.geojson` hanya mencakup tahun 2026.
4. **Golden Time 72 Jam (`TIME_DATA_INSUFFICIENT`)**: Membutuhkan pencatatan timestamp pengiriman lapangan (`delivery_completed_at`).
