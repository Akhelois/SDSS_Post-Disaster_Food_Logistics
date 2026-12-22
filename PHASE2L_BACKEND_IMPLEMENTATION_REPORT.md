# Phase 2L Backend-First Implementation Report

Tanggal: 2026-12-18

## 1. File Backend yang Diubah
- [main.py](file:///c:/Users/Jase.LAPTOP-UM736EL9/Documents/Binus/Thesis%20S2/SDSS_Post-Disaster_Food_Logistics/backend/main.py#L942-L958): Menambahkan endpoint `/health` (*liveness*) dan `/ready` (*readiness* untuk dashboard cache & `DynamicModelRegistry`), melengkapi `/status` dan warmup non-blocking `_warm_evaluation_model()`.
- [test_phase2l_health_and_sensitivity.py](file:///c:/Users/Jase.LAPTOP-UM736EL9/Documents/Binus/Thesis%20S2/SDSS_Post-Disaster_Food_Logistics/backend/tests/test_phase2l_health_and_sensitivity.py): Unit test `/health`, `/ready`, dan uji sensitivitas input `infer_dynamic_batch()`.

## 2. Audit Endpoint, Segmentasi & DNN Input-Sensitivity
- **Dashboard (`get_dashboard_data`)**: Mengembalikan `815` zona aktif (`active_areas: 809`, `total_damage: 12.384`, `estimated_impacts: 3.468.179,0`).
- **Segmentasi Bangunan & Kerusakan (`xbd_indonesia_batch.json`)**: `113` pasangan xBD Indonesia diproses (`107` tergeoreferensi WGS84 → `37` ADM4 unik berstatus `PREDICTION_AVAILABLE`, `dataset_split: "training_split"`). Desa tanpa pasangan citra berstatus `NO_REFERENCE_SCENE`. Evaluasi metrik independen tetap `DATA_INSUFFICIENT` karena `backend/data/citra/labels/` kosong.
- **Bukti Sensitivitas Input DNN (`v20261209_060357`, 214 Target)**:
  - `[0, 0, 0, 0]` → `beras_kg: 73,91`, `air_minum: 208,43`
  - `[100, 25, 10, 10]` → `beras_kg: 1.005.001.344,0`
  - `[5000, 1250, 100, 100]` → `beras_kg: 10.050.013.184,0`
  - `[50000, 12500, 500, 500]` → `beras_kg: 50.250.059.776,0`
  - Perubahan skala pada input non-nol menyebabkan perubahan output model; kandidat ADM4 bersih (*Raw DNN*) sebelumnya memperoleh `69` strict wins, `42` ties, `1` loss pada `112` target eligible.

## 3. Hasil Pilot Lima Desa (`evaluate_region()`)
- `ID1371110021` (Lubuk Buaya), `ID6208021004` (Terawan), `ID8106010010` (Waesala), `ID3671042002` (Gebang Raya), `ID5103020003` (Kuta): seluruhnya memiliki record evaluasi, `214` prediksi DNN (`PREDICTION_ONLY`), `71` kategori SADD fallback provinsi (`SADD_FALLBACK`), dan status segmentasi jujur tanpa metrik buatan.

## 4. Storage Cleanup (Total Dibebaskan: `421,25 MB`)
| File / Cache Dihapus | Ukuran (MB) | Alasan Aman |
|---|---:|---|
| `backend/model/backup/model_sdss_20260824_120316.h5` | 188,87 | Tidak direferensikan di kode; `model/model_sdss.h5` kanonis utuh |
| `backend/integration_store/backups/fact_needs/20261204T113934-ab030c.json` | 179,71 | Backup lama `fact_needs`; `published/fact_needs.json` utuh |
| `backend/integration_store/published/fact_population.json.bak-before-adm4-rekey` | 51,83 | Backup pre-rekey tidak direferensikan; `fact_population.json` utuh |
| `__pycache__` & `.pytest_cache` | 0,83 | Cache regenerable |

## 5. Pengujian
- `python -m pytest tests/test_phase2l_health_and_sensitivity.py tests/test_phase2af_fallback.py tests/test_phase2am_integration.py tests/test_phase2o_semantic_integrity.py tests/test_phase2y_dynamic_allocation.py -q`
- Frontend Vite build (`frontend/`): `771 modules transformed`, exit code `0`.
