# Phase 2O Implementation Report — Per-Desa Model Evaluation & Dynamic SADD Integration

Tanggal: 2026-12-19

## 1. UI Preservation & Global Audit
- Desain dashboard, layout 3 kolom, navigasi, Peta Operasi Spasial, Detail Alokasi, Matriks Komoditas, dan **Audit Model Global** (termasuk komparasi BNPB vs SDSS) dipertahankan utuh.
- Global Audit Model dan Evaluasi Per Desa tetap dipisahkan; metrik Global (`Dice 73,59%`, `IoU 57,92%`, `ROC-AUC 98,39%`, `Recall 78,04%`, `Precision 69,46%`) **tidak** disalin ke desa.

## 2. Validitas Metrik Sungai Cabang (`ID6201060001`) & 8 Desa Uji (`evaluate_region()`)
| Kode ADM4 | Desa | Status Segmentasi | Metrik Per Desa | Status DNN | Prediksi | Status SADD | Kategori |
|---|---|---|---|---|---|---|---:|
| `ID6201060001` | Sungai Cabang | `MODEL_INPUT_INVARIANT` | `None` | `SADD_REFERENCE_COMPARED` | 107 | `SADD_LOCAL` | 71 |
| `ID1371110021` | Lubuk Buaya | `MODEL_INPUT_INVARIANT` | `None` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | 71 |
| `ID6208021004` | Terawan | `MODEL_INPUT_INVARIANT` | `None` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | 71 |
| `ID8106010010` | Waesala | `MODEL_INPUT_INVARIANT` | `None` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | 71 |
| `ID3671042002` | Gebang Raya | `MODEL_INPUT_INVARIANT` | `None` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | 71 |
| `ID5103020003` | Kuta | `MODEL_INPUT_INVARIANT` | `None` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | 71 |
| `ID7205080013` | Loli Oge | `PREDICTION_AVAILABLE` | `None` | `SADD_REFERENCE_COMPARED` | 1 | `SADD_LOCAL` | 1 |
| `ID6474020006` | Guntung | `MODEL_INPUT_INVARIANT` | `None` | `PREDICTION_ONLY` | 214 | `SADD_FALLBACK` | 71 |

## 3. Dynamic SADD & DNN (`214` Target Aktif)
- Jumlah `214` target aktif berasal secara dinamis dari `integration_store/model_registry/target_registry.json` & `registry.json` (`v20261209_060357`, `DNN Multi-Output Regression`), bukan batas tetap 17 item.
- `DetailAlokasi.jsx` menampilkan seluruh komoditas SADD secara dinamis dengan pemisahan ketat antara **Estimasi SADD**, **Data Real SADD**, dan **Prediksi Model SDSS**.

## 4. Hasil Build, Test & Storage
- **Vite Production Build**: `npm run build` di `frontend/` → **berhasil** (`vite v8.0.5`, `768 modules transformed`, `502ms`, exit code `0`).
- **Backend Regression Tests**: `55 passed` (`test_phase2l_health_and_sensitivity.py`, `test_phase2af_fallback.py`, `test_phase2am_integration.py`, `test_phase2o_semantic_integrity.py`, `test_phase2y_dynamic_allocation.py`).
- **Storage**: `421,25 MB` backup/cache tidak terpakai telah dibersihkan pada tahap sebelumnya tanpa menyentuh data kanonis atau model produksi.
