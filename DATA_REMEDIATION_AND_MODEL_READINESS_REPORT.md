# Data Remediation & Model Readiness Report

Tanggal: 2026-12-15  
Baseline: `DATA_QUALITY_CLOSURE_REPORT.md`

## 1. SADD Data Remediation (`fact_needs.json`, Batch `20261204T115845-84ec32`)
Data asli `backend/integration_store/published/fact_needs.json` (`122.762` baris) tidak diubah maupun dihapus. Hasil pemisahan dan audit tersimpan pada `backend/integration_store/cleaned/sadd_remediation_manifest.json`:

- **Pemisahan Level Administratif**:
  - `ADM4` (Desa): **113.764** baris (`92,67%`)
  - `ADM3` (Kecamatan): **642** baris (`0,52%`)
  - `ADM2` (Kabupaten/Kota): **1.080** baris (`0,88%`)
  - `ADM1` (Provinsi): **7.276** baris (`5,93%`)
  - `other`: **0** baris
- **Audit Nilai Nol (`54.149` baris)**:
  - Section `bencana`: **54.128** baris (*source zero* dari laporan bencana SADD).
  - Section `estimasi`: **21** baris.
- **Audit Konsistensi Satuan**: `unit_conflicts_count = 0` di seluruh 214 target.

## 2. Impact Data (`affected_kk` & `damage_count`)
- `fact_impact` masih berstatus **`unavailable`** (`fact_impact not published`). Tidak ada nilai buatan yang ditambahkan.

## 3. Historical Disaster Data (2020–2025)
- `output/sdss_result.geojson` hanya berisi `12.179` fitur bertanggal `2026-08-23` s.d. `2026-12-14` (`0` kejadian 2020–2025). Status tetap **`UNVERIFIED`** untuk periode 2020–2025.

## 4. Segmentation (`data/citra/`)
- Terdapat `10` citra input di `backend/data/citra/input/` dan `0` label ground truth di `backend/data/citra/labels/`. Status tetap **`DATA_INSUFFICIENT`**.

## 5. Model Readiness
- **Kesiapan Dataset Dynamic DNN**:
  - Dataset `ADM4` (`113.764` baris, `0` konflik satuan) **layak** untuk pemisahan `train / validation / test` berbasis grup wilayah **hanya jika** baris `ADM1`/`ADM2`/`ADM3` (`8.998` baris) dipisahkan agar tidak mencampur skala provinsi ke level desa.
  - Model aktif `v20261209_060357` **tidak diubah** dan **tidak dilakukan retraining** pada tahap ini.
- **Kesiapan Model Segmentasi**: Belum siap dievaluasi secara kuantitatif sampai anotasi ground truth independen tersedia.

## 6. QA & Test Results
- `python -m pytest tests/test_phase2af_fallback.py tests/test_phase2am_integration.py tests/test_phase2o_semantic_integrity.py tests/test_dynamic_dnn_pipeline.py -q` → **29 passed in 18.61s**.
- Manifest remediation: `backend/integration_store/cleaned/sadd_remediation_manifest.json`.
