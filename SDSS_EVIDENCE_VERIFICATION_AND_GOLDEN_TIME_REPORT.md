# SDSS Evidence Verification & Golden Time Latency Report

Tanggal laporan: 2026-12-15  
Baseline: `docs/COMPREHENSIVE_SDSS_ACCURACY_SPATIAL_AUDIT.md`

## 1. Ringkasan Hasil
- **Registry Administrasi (81.912 ADM4)**: `VERIFIED` untuk keunikan kode dan konsistensi hierarki ADM4–ADM3–ADM2–ADM1; `PARTIALLY_VERIFIED` untuk geometri.
- **Kejadian Bencana 2020–2025**: `UNVERIFIED` (seluruh 12.179 titik di `output/sdss_result.geojson` bertanggal `2026-08-23` s.d. `2026-12-14`, 0 kejadian periode 2020–2025).
- **Permukiman & Bangunan**: `UNVERIFIED` (`44` desa `BUILT_UP_ONLY`, `0` `RESIDENTIAL_CONFIRMED`, `81.868` `NO_SETTLEMENT_EVIDENCE`, `0` titik kejadian di dalam footprint bangunan).
- **Segmentasi Kerusakan (`ResNet50-UNet`)**: `DATA_INSUFFICIENT` (direktori `data/citra/labels` kosong dan tidak ada GeoTIFF keluaran untuk evaluasi Dice/IoU/F1/Confusion Matrix independen).
- **Dynamic DNN (`DNN Multi-Output Regression`, `v20261209_060357`)**: `VERIFIED` untuk seluruh `214` target aktif dengan pemisahan ketat antara Estimasi SADD, Data Real SADD, dan Prediksi SDSS.
- **Golden Time 72 Jam**: `TIME_DATA_INSUFFICIENT` karena `delivery_completed_at` belum tersedia pada seluruh 12.179 fitur.

## 2. Matriks Status Sebelum dan Sesudah

| Komponen | Status Baseline (`2026-12-15`) | Status Sesudah | Catatan |
|---|---|---|---|
| Registry 81.912 ADM4 | `VERIFIED` (kode) / `PARTIALLY_VERIFIED` (geometri) | `VERIFIED` (kode) / `PARTIALLY_VERIFIED` (geometri) | 0 duplikat kode |
| Kejadian Bencana 2020–2025 | `UNVERIFIED` | `UNVERIFIED` | Data hanya mencakup 2026 |
| Permukiman & Bangunan | `UNVERIFIED` | `UNVERIFIED` | 44 desa `BUILT_UP_ONLY`, 0 `RESIDENTIAL_CONFIRMED` |
| Segmentasi Kerusakan | `DATA_INSUFFICIENT` | `DATA_INSUFFICIENT` | Ground truth `data/citra/labels` kosong |
| Dynamic DNN (214 Target) | `PARTIALLY_VERIFIED` | `VERIFIED` | 214/214 target aktif, `v20261209_060357` |
| Semantic Integrity Tests | 11/11 | `VERIFIED` (11/11 passed) | `test_phase2o_semantic_integrity.py` |
| Golden Time 72 Jam | Belum diukur | `TIME_DATA_INSUFFICIENT` | `backend/services/golden_time.py` ditambahkan |

## 3. Bukti untuk Setiap Status VERIFIED
- **Registry 81.912 ADM4**: `integration_store/registry/desa_index.json` (81.912 kode unik, 34 provinsi, 522 kabupaten/kota, 7.069 kecamatan).
- **Dynamic DNN 214 Target**: `integration_store/model_registry/registry.json` (`v20261209_060357`, `promoted: true`, `214` target aktif).
- **Dukcapil Jawa Barat**: `fact_households.json` (17.871 baris, 5.957 desa prefiks `ID32`, periode 2020/2022/2023; Sumur Batu `ID3201140004` = `2.833 kk` tahun `2023`).
- **WorldPop**: `fact_population.json` (81.916 baris, tahun `2025`, `R2025A_100m`).

## 4. Daftar Kekurangan Data yang Masih Belum Dapat Ditutup
1. Dataset kejadian bencana periode **2020–2025** tidak tersedia di repository (`sdss_result.geojson` hanya berisi 2026).
2. Ground truth label kerusakan bangunan di `data/citra/labels/` kosong (`0` file).
3. Data KK Dukcapil di luar Jawa Barat (`ID32`) belum tersedia (`national_status().complete_national = False`).
4. Timestamp penerimaan bantuan (`delivery_completed_at`) belum tercatat sehingga Golden Time 72 jam berstatus `TIME_DATA_INSUFFICIENT`.

## 5. Hasil Pengujian Segmentasi dan DNN
- **Segmentasi (`ResNet50-UNet`)**: `DATA_INSUFFICIENT` (tidak ada ground truth independen di `data/citra/labels/`).
- **Dynamic DNN (`v20261209_060357`)**: `214` target terdaftar, `214` dilatih, `214` dipromosikan `active_for_inference`.

## 6. Audit 214 Target
Seluruh 214 target pada `integration_store/model_registry/target_registry.json` berstatus `active_for_inference`. Pada **Warasiwa (`ID8103141001`)**: `107 / 107` baris menghasilkan prediksi valid (`DNN Multi-Output Regression`, `v20261209_060357`). Pada **Sumur Batu (`ID3201140004`)**: `214 / 214` baris fallback Provinsi Jawa Barat (`ID32`) menghasilkan prediksi Dynamic DNN tingkat desa.

## 7. Hasil Pengujian Seluruh 81.912 ADM4
- `CONFIRMED` (titik kejadian di dalam poligon desa): **1.171** desa (`1,43%`)
- `PROBABLE` (bukti di tingkat kecamatan): **9.818** desa (`11,98%`)
- `NOT_MATCHED`: **70.923** desa (`86,58%`)
- `BUILT_UP_ONLY`: **44** desa (`0,05%`), `NO_SETTLEMENT_EVIDENCE`: **81.868** desa (`99,95%`).

## 8. Log Latency Teknis (Monotonic Clock)
Sumber: `docs/figures/evidence_golden_time/source_data.json`

| Tahap & Cache | Count | Mean (s) | P50 (s) | P90 (s) | P95 (s) | P99 (s) | Min (s) | Max (s) | Errors |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `data_loading:cold` | 1 | 1.3108 | 1.3108 | 1.3108 | 1.3108 | - | 1.3108 | 1.3108 | 0 |
| `data_loading:warm` | 1 | 0.000007 | 0.000007 | 0.000007 | 0.000007 | - | 0.000007 | 0.000007 | 0 |
| `api_response:cold` | 1 | 10.2078 | 10.2078 | 10.2078 | 10.2078 | - | 10.2078 | 10.2078 | 0 |
| `api_response:warm` | 20 | 0.2374 | 0.1693 | 0.2254 | 0.3082 | 1.4915 | 0.0954 | 1.7873 | 0 |

## 9. Hasil Pengukuran Golden Time 72 Jam
- Modul pencatatan: `backend/services/golden_time.py` (`GoldenTimeRecord.evaluate()`).
- Status aktual pada seluruh 12.179 fitur kejadian: **`TIME_DATA_INSUFFICIENT`** karena `delivery_completed_at` bernilai `null`.

## 10. Figures dan Interpretasinya
Seluruh 7 figure PNG tersimpan di `docs/figures/evidence_golden_time/` beserta `source_data.json`:
1. `fig1_golden_time_timeline.png` — Timeline batas 72 jam dengan status `TIME_DATA_INSUFFICIENT`.
2. `fig2_golden_time_performance.png` — Distribusi status Golden Time pada 12.179 fitur.
3. `fig3_latency_breakdown.png` — Perbandingan rata-rata latency teknis cold vs warm cache.
4. `fig4_latency_distribution.png` — Distribusi P50, P90, P95, P99 untuk `api_response:warm` (`n=20`).
5. `fig5_72h_compliance.png` — Kepatuhan 72 jam (100% `TIME_DATA_INSUFFICIENT`).
6. `fig6_village_verification_coverage.png` — Cakupan verifikasi 81.912 ADM4 per tahap.
7. `fig7_evidence_coverage_map.png` — Ringkasan bukti kejadian dan permukiman pada 81.912 ADM4.

## 11. Daftar File yang Berubah
- `backend/services/golden_time.py` (baru): Implementasi `GoldenTimeRecord` (11 timestamp + status Golden Time 72 jam) dan `TechnicalLatencyTracker` (monotonic clock).
- `docs/figures/evidence_golden_time/*.png` & `source_data.json` (baru): 7 figure PNG dan data sumber aktual.
- `SDSS_EVIDENCE_VERIFICATION_AND_GOLDEN_TIME_REPORT.md` (baru): Laporan utama ini.

## 12. Test Command dan Hasil Aktual
- `python -m pytest tests/test_phase2o_semantic_integrity.py -q` → **11 passed in 2.53s**.
- Pengukuran `TechnicalLatencyTracker` + `build_allocation()` pada `ID8103141001`, `ID3201140004`, `ID7502070009`, `ID5203100004`, `ID7104030008` → **0 errors**.

## 13. Batasan serta Risiko yang Masih Tersisa
- Tidak ada ground truth segmentasi (`data/citra/labels/` kosong) dan tidak ada data kejadian 2020–2025 di repository.
- Tanpa `delivery_completed_at` dari operator lapangan, kepatuhan Golden Time 72 jam tidak dapat diklaim `WITHIN_72H` dan harus tetap dilaporkan sebagai `TIME_DATA_INSUFFICIENT`.
