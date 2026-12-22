# Data Quality & Evidence Closure Report

Tanggal: 2026-12-15  
Baseline: `VALIDATION_AUDIT_REPORT.md`

## 1. Dynamic DNN Data Quality (`fact_needs`, 214 Target)
- **Total baris `fact_needs.json`**: `122.762` baris (`batch_id: 20261204T115845-84ec32`).
- **Nilai nol (`value == 0`)**: `54.149` baris (`44,11%`); **nilai null**: `0` baris.
- **Pemisahan level administrasi**: Berdasarkan indeks `needs_view.index_by_level()`, cakupan wilayah `fact_needs` terdiri atas `1.844` desa (`ADM4`), `3` kecamatan (`ADM3`), `15` kabupaten/kota (`ADM2`), dan `34` provinsi (`ADM1`).
- **Temuan kualitas**: Pencampuran skala nilai antarlevel administrasi (desa vs provinsi) dalam satu target menyebabkan `MAE` tinggi pada target `estimasi` (`v20261209_060357`, `MAE` hingga `25.596.060,0`). Model aktif **tidak** diubah dan **tidak** dilatih ulang sebelum dataset dipisahkan per level administrasi.

## 2. Real Impact Data (`affected_kk` & `damage_count`)
- **`fact_impact`**: Belum dipublikasikan (`impact_document.status = "unavailable"`, `reason: "fact_impact not published"`).
- **Keterbatasan**: `affected_kk` dan `damage_count` dari sumber resmi (BNPB DIBI / survei lapangan terverifikasi) belum tersedia untuk wilayah uji (`ID8103141001` Warasiwa maupun `ID3201140004` Sumur Batu), dan tetap dipertahankan sebagai `unavailable` (tidak diganti dengan total KK Dukcapil atau populasi WorldPop).

## 3. Disaster Event 2020–2025
- **`output/sdss_result.geojson`**: Seluruh `12.179` fitur bertanggal `2026-08-23` s.d. `2026-12-14` (`0` kejadian periode `2020–2025`).
- **Status**: `UNVERIFIED` untuk periode `2020–2025`; memerlukan ingest dataset historis resmi BNPB/BPBD 2020–2025 dengan `event_id`, tanggal, koordinat, jenis bencana, dan kode administrasi.

## 4. Segmentation Ground Truth
- **`backend/data/citra/input/`**: `10` file citra.
- **`backend/data/citra/labels/`**: `0` file label ground truth.
- **Status**: `DATA_INSUFFICIENT`. Metrik Dice, IoU, Precision, Recall, F1-score, dan Confusion Matrix tidak dapat diklaim tanpa anotasi independen pada `data/citra/labels/`.

## 5. Golden Time 72 Jam & Latency Teknis
- **Golden Time (`backend/services/golden_time.py`)**: Tetap berstatus **`TIME_DATA_INSUFFICIENT`** karena `delivery_completed_at` belum tersedia pada data operasional (tidak ada timestamp sintetis yang dibuat).
- **Benchmark Latency (`docs/figures/evidence_golden_time/source_data.json`)**:
  - `data_loading:cold`: `1,3108s` | `data_loading:warm`: `0,000007s`
  - `api_response:cold`: `10,2078s` | `api_response:warm` (`n=20`): `mean = 0,2374s`, `P50 = 0,1693s`, `P90 = 0,2254s`, `P95 = 0,3082s`, `P99 = 1,4915s`, `0` error.
  - Figures aktual tersimpan di `docs/figures/evidence_golden_time/fig1_*.png` s.d. `fig7_*.png`.

## 6. Dataset Inventory, Provenance & Kekurangan yang Belum Tertutup

| Dataset | Lokasi | Jumlah Baris | Provenance / Batch | Status Cakupan |
|---|---|---:|---|---|
| Registry ADM4 | `integration_store/registry/desa_index.json` | 81.912 | BIG `IDN_Final_WGS84` | `VERIFIED` (kode) |
| WorldPop | `integration_store/published/fact_population.json` | 81.916 | `R2025A_100m`, tahun `2025` | Nasional (`81.912` ADM4) |
| Dukcapil KK | `integration_store/published/fact_households.json` | 17.871 | `20261130T192216-f689dc` | Hanya `ID32` (Jawa Barat, `5.957` desa) |
| SADD InaLogPal | `integration_store/published/fact_needs.json` | 122.762 | `20261204T115845-84ec32` | `1.844` ADM4, `3` ADM3, `15` ADM2, `34` ADM1 |
| Impact (`fact_impact`) | - | 0 | - | **Belum tersedia** |
| Kejadian 2020–2025 | `output/sdss_result.geojson` | 0 (2020–2025) | `12.179` baris tahun `2026` | **Belum tersedia untuk 2020–2025** |
| Label Segmentasi | `backend/data/citra/labels/` | 0 | `10` citra di `input/` | **Belum tersedia** |

## 7. Bukti Test
- `python -m pytest tests/test_phase2af_fallback.py tests/test_phase2am_integration.py tests/test_phase2o_semantic_integrity.py tests/test_dynamic_dnn_pipeline.py -q` → **29 passed in 18.61s**.
