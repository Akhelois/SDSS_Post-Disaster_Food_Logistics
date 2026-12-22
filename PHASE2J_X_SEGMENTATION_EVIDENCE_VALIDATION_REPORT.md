# Phase 2J-X ResNet50-UNet Segmentation Evidence & Result Validation Report

Tanggal: 2026-12-17

## 1. Kondisi Aktual Artefak `ResNet50-UNet`
- **Artefak Aktif**: `backend/model/model_sdss.h5` (~198,0 MB), arsitektur `DualResNet50_UNet_6ch` (`256×256×6 → 256×256×1`, tidak diubah).
- **Scene & Ground Truth**: `backend/output/processed_scenes.json` mencatat `2` scene terproses dan `backend/data/citra/input/` berisi `10` citra, sedangkan `backend/data/citra/labels/` berisi `0` file masker referensi ground truth.
- **Metrik Segmentasi per Desa**: Belum dapat dihitung (`NO_REFERENCE_SCENE` / `NO_GROUND_TRUTH`); tidak ada metrik Dice/IoU/F1 buatan yang ditampilkan.

## 2. Perbaikan yang Dilakukan
1. **Terminologi UI ([RegionEvaluation.jsx](file:///c:/Users/Jase.LAPTOP-UM736EL9/Documents/Binus/Thesis%20S2/SDSS_Post-Disaster_Food_Logistics/frontend/src/components/RegionEvaluation.jsx#L100-L271))**:
   - Mengubah judul panel menjadi **`Evaluasi Segmentasi Bangunan`** dan badge ringkasan menjadi **`ResNet50-UNet: ...`** (identitas `ResNet50-UNet · 256×256×6 → 256×256×1`).
2. **Perbaikan `NaN` pada `predictions_available` ([region_evaluation.py](file:///c:/Users/Jase.LAPTOP-UM736EL9/Documents/Binus/Thesis%20S2/SDSS_Post-Disaster_Food_Logistics/backend/services/region_evaluation.py#L304))**:
   - Mengubah `predictions = len(fb_preds)` (integer) pada cabang fallback di `_dnn_block()`, sehingga `predictions_available` tidak lagi mengembalikan `list` yang menyebabkan `NaN` di UI.

## 3. Hasil Pengujian
- **Vite Production Build**: `npm run build` di `frontend/` → **berhasil** (`vite v8.0.5`, `770 modules transformed`, `801ms`, exit code `0`).
- **Backend Regression Tests**: `53 passed` (`test_phase2af_fallback.py`, `test_phase2am_integration.py`, `test_phase2o_semantic_integrity.py`, `test_phase2y_dynamic_allocation.py`).
