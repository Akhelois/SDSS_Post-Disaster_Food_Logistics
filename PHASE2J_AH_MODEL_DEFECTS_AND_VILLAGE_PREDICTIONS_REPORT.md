# Phase 2J-AH — Resolve Segmentation & DNN Model Defects, Actual Village Predictions

Tanggal: 2026-12-17. Semua angka diukur pada perangkat ini.

---

## 1. Hasil Utama

| Target ATT | Status |
|---|---|
| Model segmentasi baru lolos validasi independen | **LULUS** — test Dice **0,4129**, IoU 0,3508, F1 0,4602, respons input terbukti |
| Prediksi nyata untuk desa dengan input kompatibel | **38 desa**, 167 scene, mask PNG + luas area |
| 81.912 ADM4 punya record evaluasi | **81.912** (38 `PREDICTION_AVAILABLE`, 81.874 `MODEL_INPUT_INVARIANT`) |
| DNN diperbaiki dan dievaluasi | **Ya** — 214 target, prediksi nol turun dari 62% ke **0%** |
| Provenance fitur per desa | **Ya** — vektor + `measured`/`constant` per baris |
| Populasi tanpa desimal | **Ya** — `21.507`, `4.009`, `9.263`, `34.624`, `1.841` |
| Visualisasi terlihat di aplikasi | **Ya** — 30 screenshot, DOM terukur |
| Screenshot 4 desa wajib | **Ya** — Lubuk Buaya, Senyiur, Waesala, Gebang Raya |

## 2. Segmentasi — Model Baru

### 2.1 Training
Dataset penuh: **2.799 scene**, split per `scene_id` (sha256): 1.969 / 407 / 423, irisan **0/0/0**. Label **`mask >= 2`** (minor/major/destroyed).

Perbaikan dari run 2J-AG:
| Aspek | 2J-AG | 2J-AH |
|---|---|---|
| Scene train | 300 | **1.969** (semua) |
| Loss | BCE biasa | weighted BCE (pos_weight 8) + soft Dice |
| Augmentasi | tidak ada | flip H/V + brightness jitter, pre & post identik |
| Checkpoint | epoch terakhir | **val Dice terbaik**, MonitorCheckpoint |
| LR schedule | tetap | ReduceLROnPlateau |
| Epoch | 25 | 45 (early stopping patience 8) |
| Metrik test | Dice, IoU | + Precision, Recall, F1, confusion matrix, recall per kelas |

### 2.2 Hasil test independen (423 scene, tidak pernah dipakai training/pemilihan checkpoint)

| Metrik | Nilai |
|---|---|
| Dice (mean per scene) | **0,4129** |
| IoU | **0,3508** |
| Precision | 0,4695 |
| Recall | 0,6690 |
| F1 | **0,4602** |
| Dice micro (agregat piksel) | 0,4885 |
| TP / FP / FN / TN | 273.486 / 402.833 / 169.950 / 26.875.459 |

Perbandingan dengan run sebelumnya: Dice 0,2996 → **0,4129** (+38%).

**Recall per kelas kerusakan xBD (bukti label 2/3/4 benar-benar dipelajari):**

| Kelas | Recall |
|---|---|
| 2 (minor) | 0,5198 |
| 3 (major) | 0,6886 |
| 4 (destroyed) | 0,6370 |

**Respons input (model produksi: ~0,0000):**

| Probe | Mean abs diff |
|---|---|
| Input nol | 0,003134 |
| Input acak | **0,010934** |
| Kanal ditukar | 0,003452 |

`responds_to_input: true`; `base_output_std` 0,0124 (bukan templat tetap).

**Kriteria: semuanya terpenuhi → `eligible_for_promotion: true`.**

Artefak: `integration_store/segmentation/experiments/model_xbd_damage_best.keras` (11,2 MB), checkpoint `ckpt_xbd_damage_best.keras`, config `config_full.json`, laporan `report_full.json`. Model produksi `model_sdss.h5` **tidak diubah**.

## 3. Prediksi Per Desa

Pipeline `backend/integration/adm4_prediction.py`:

| Angka | Nilai |
|---|---|
| Desa dengan pasangan pre/post xBD nyata | **38** |
| Desa yang mendapat prediksi | **38** |
| Scene diproses | 167 |
| Mask dihasilkan | 167 PNG |
| Waktu | 21,9 detik |
| Threshold | 0,5 |
| Resolusi grid | 3,987 m²/piksel |

Contoh hasil:

| Desa | Luas prediksi | Scene | p̄ |
|---|---|---|---|
| Loli Saluran `ID7205080031` | 1.738,3 m² | 4 | — |
| Loli Oge `ID7205080013` | 2.216,8 m² | 6 | 0,0059 |

**43 dari 167 scene menghasilkan mask kosong** (tidak ada kerusakan di atas threshold). Itu keluaran model yang sah, bukan kegagalan — dan dicatat apa adanya.

81.874 desa lain hanya punya citra single-epoch (Sentinel-2/Landsat) yang tidak dapat menjawab pertanyaan berpasangan. Statusnya `MODEL_INPUT_INVARIANT` dengan `pair_status: NO_VERIFIED_PAIR`, bukan prediksi palsu.

### 3.1 Gate yang diperbaiki
`_apply_model_validity` sebelumnya menurunkan **semua** blok berdasarkan verdict model produksi. Sekarang keyakinannya per-model:

- Blok dengan `model_validated: true` dan nama model ≠ model produksi **tidak** diturunkan.
- Blok dari `ResNet50-UNet` tetap diturunkan ke `MODEL_INPUT_INVARIANT`.
- Record nasional diutamakan di atas artefak referensi lama, sehingga desa yang punya prediksi tervalidasi menampilkannya.

## 4. DNN — Model Baru `v20261217_221340`

### 4.1 Defect yang diperbaiki

| Defect (2J-AG) | Perbaikan |
|---|---|
| `prediction.inputs` kosong | vektor + `inputs_measured` + `inputs_constant` per baris |
| `affected_kk`, `damage_count` konstan 0 saat training | **dibuang** dari fitur, dicatat di `excluded_features` |
| 133/214 keluaran tepat 0 | output linear + loss Huber → **0% prediksi nol** |
| Target mencampur adm1/adm2 | hanya `granularity == "adm4"` |

Audit data target: dari 122.762 baris, `air_minum::…::need_7d` punya 606 baris dengan **563 nol** dan 44 baris adm1/adm2 yang sebelumnya dicampur. Hanya baris desa yang dipakai.

### 4.2 Hasil (214 target, split per provinsi, 87.303 train / 9.844 test)

| Metrik | Nilai |
|---|---|
| Target terlatih | 214 |
| MAE rata-rata | 50.060,7 |
| MAE median | 1.054,4 |
| Target MAE > 1 | 214 |
| R² positif | 37 |
| R² negatif | 64 |
| Prediksi nol | **0,0%** |
| Aktual nol | 47,66% |

**Ini perbaikan yang jujur tetapi belum cukup.** Nol hilang, tapi R² negatif pada 64 target bernilai besar: `lauk_pauk_kkal` aktual 131 juta kkal tidak dapat dijelaskan oleh populasi + KK saja. Model v2 **tidak dipromosikan** (`NOT_PROMOTED`); artefak aktif produksi tetap `v20261209_060357`.

## 5. Populasi Tanpa Desimal

| Lokasi | Sebelum | Sesudah |
|---|---|---|
| Fitur DNN di Evaluasi Per Desa | `21.507,03` | **`21.507`** |
| Detail Alokasi | `populasi 1.840,84` | **`populasi 1.841 jiwa`** |
| `formatInt` App | `toLocaleString()` | `Math.round().toLocaleString('id-ID')` |
| DeckMap | sudah round | tetap |

Terverifikasi di DOM: Lubuk Buaya `21.507`, Senyiur `4.009`, Waesala `9.263`, Gebang Raya `34.624`, Loli Saluran `1.841`.

Angka pecahan yang tersisa hanya luas (m²) dan Dice — bukan populasi.

## 6. UI

Tambahan Phase 2J-AH:
- **`RegionQuickSummary`** — sidebar kini ringkasan (citra, akuisisi, prediksi logistik, pembanding, ground truth), bukan dump teknis.
- **`5 · Hasil Prediksi`** — luas prediksi, piksel, scene, model tervalidasi, daftar scene + luas + p̄ per scene.
- **Bagian 6** distribusi probabilitas, renumber dari 5.
- Blok fitur DNN menandai *terukur* / *tidak terukur* / *konstan saat training*.

**Pengukuran DOM** (Chromium 1440/1024/768, 5 desa × Detail Penuh/Sidebar):

| Ukuran | Hasil |
|---|---|
| Jarak heading→isi | **6 px** di semua bagian, semua viewport |
| Overflow halaman | `docSw == docCw` di 1440, 1024, 768 |
| Overflow panel | `rootSw == rootCw` |
| Tabel | `cw 1358/1358` desktop; `cw 942/942`; `cw 686/686` |
| Populasi | integer di 5 desa × 3 viewport |

**Screenshot:** `docs/phase2j_ah_shots/` — 30 file + `measurements.json`:
`{desktop,narrow,mobile}_{Lubuk_Buaya,Senyiur,Waesala,Gebang_Raya,Loli_Saluran}[_sidebar].png`.

Screenshot disimpan sebagai file; model tidak membacanya (tidak ada vision).

## 7. Pengujian

```
pytest (2am, 2o, 2y, 2af, 2a_sadd_empty_state, 2u_sadd_dynamic,
        2ag_evaluation_honesty, 2ah_validated_predictions,
        2ah_display_and_gate, dynamic_dnn_pipeline)
→ 107 passed, 232 warnings in 33.52s

eslint RegionEvaluation.jsx + EvaluationCharts.jsx → 0 problem
npm run build → ✓ built in 895ms
```

**Test baru (19):**

| Test | Assertion |
|---|---|
| `test_experiment_report_meets_every_criterion` | 6 kriteria true |
| `test_test_metrics_are_reported_and_above_thresholds` | Dice>0,30, IoU>0,20, F1>0,40, TP>0 |
| `test_checkpoint_selection_never_reads_test` | monitor `val_dice_coef` |
| `test_predictions_come_from_a_validated_model` | mask PNG ada, piksel ≥ 0 |
| `test_every_predicted_village_has_area_and_mask` | 38 desa lengkap |
| `test_villages_without_a_pair_never_gain_a_prediction` | 81.874 desa tetap null |
| `test_model_aware_gate_does_not_downgrade_validated_blocks` | gate baru |
| `test_gate_still_downgrades_the_invariant_production_model` | guardrail lama utuh |
| `test_retrained_model_removes_constant_features` | hanya 2 fitur |
| `test_nonzero_prediction_share_improved` | < 30% |
| `test_training_rows_are_village_scope_only` | filter adm4 |
| `test_population_feature_renders_as_integer` | Math.round |
| `test_detail_alokasi_uses_people_formatter` | formatPeople |
| `test_app_formatint_rounds...` (4 test populasi) | id-ID + round |
| `test_promotion_requires_all_criteria` | gate konsisten |

## 8. Keterbatasan yang Masih Ada

1. **DNN v2 belum layak promosi.** R² median −3,4; 64 target negatif. Prediksi nol hilang, tetapi model tidak menjelaskan target besar. Butuh fitur dampak nyata (KK terdampak, jumlah bangunan rusak) yang kini konstan/kosong di data sumber.
2. **Hanya 38 desa dapat prediksi kerusakan.** Batasnya adalah pasangan xBD nyata; 81.874 desa memiliki citra single-epoch saja.
3. **43 mask kosong** — model tidak menemukan kerusakan di atas threshold pada scene tersebut.
4. **Tidak ada ground truth per desa.** Akurasi tingkat desa tidak diklaim; Dice 0,41 adalah metrik test nasional.
5. **`households` terukur di 5.957 dari 81.912 desa.** Sisanya masuk dengan nilai 0 sesuai pipeline training.
6. **Model produksi masih `model_sdss.h5`.** Promosi eksperimen memerlukan keputusan manual (mekanisme registry sudah menandai `ELIGIBLE`).
