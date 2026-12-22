# Phase 2J-AG — Actual Model Validation, Per-ADM4 Accuracy & Visual Evaluation Dashboard

Tanggal: 2026-12-17
Lanjutan dari Phase 2J-AF. Semua angka di bawah diukur pada perangkat ini; tidak ada metrik yang direkayasa.

---

## 1. Model dan Dataset yang Diuji

| Item | Nilai terukur |
|---|---|
| Model produksi | `backend/model/model_sdss.h5`, hash `15111febdba088e1`, 49.403.201 parameter |
| Kontrak produksi | input `256×256×6` (pre RGB + post RGB), uint8 → float32/255, sigmoid |
| Dataset | xBD Indonesia, 2.799 scene post-disaster; **2.799 pasangan pre nyata (0 self-pair)** |
| Kelas label xBD | 0 bg, 1 bangunan utuh, 2 minor, 3 major, 4 destroyed |
| Eksperimen baru | `compact_unet_6ch`, 952.193 parameter, artefak terpisah |

## 2. Perubahan Training dan Hasil Validasi

| Aspek | Produksi (lama) | Eksperimen (baru) |
|---|---|---|
| Binarisasi label | `mask > 0` (bangunan + rusak) | `mask >= 2` (rusak saja) |
| Split | `train_test_split` pada list terurut, `random_state=42` | hash `scene_id`, irisan **0 / 0 / 0** |
| Pasangan | fallback `pre=post` bila pre hilang | menolak bila pre hilang |
| Arsitektur | ResNet50-UNet (2 encoder) | compact U-Net (1 encoder, 6 kanal) |
| Arsitektur tidak dipromosikan | — | `model_xbd_damage.keras` di folder `experiments/` |

**Dampak kesalahan label, diukur pada 2.799 target:**

| Kelas | Piksel |
|---|---|
| Background | 2.761.163.864 |
| Bangunan utuh | 128.235.816 |
| Rusak (2+3+4) | 45.564.544 |

`mask > 0` melabeli **173.800.360 px** positif — 3,8× area kerusakan sebenarnya. Kerusakan hanya 26,22% piksel bangunan dan 1,55% piksel citra.

## 3. Metrik Test Independen (Eksperimen Baru)

Run final: **25 epoch, batch 8, 300 scene** (train 247 langkah/epoch, 57 s/epoch, total 1.585 s).

| Metrik | Nilai |
|---|---|
| Test Dice | **0,2996** |
| Test IoU | **0,2729** |
| Test scene | 320 |
| Train Dice (akhir) | 0,2316 |
| Val Dice (akhir) | 0,0958 |
| Val Dice (puncak) | 0,1114 |

Kurva training (Dice): 0,031 → 0,066 (ep 14) → 0,128 (ep 20) → 0,199 (ep 24) → **0,232** (ep 25). Model belajar, bukan templat tetap.

**Uji respons input:**

| Probe | Mean abs diff |
|---|---|
| Input nol | 0,0090 |
| Input acak | **0,6734** |
| Kanal ditukar | 0,0093 |
| Std keluaran dasar | 0,0294 |

`responds_to_input: true` — berbeda tegas dari produksi (0,0000–0,0006).

**Status promosi: `NOT_PROMOTED`, `eligible_for_review: false`.** Satu-satunya kriteria gagal adalah `test_dice > 0,30` (0,2996, selisih 0,0004). Model produksi tidak disentuh.

## 4. Evaluasi Segmentasi Per ADM4

Semua **81.912** ADM4 punya record + panel (86 field-check lulus; 0 prediksi palsu).

| Status | ADM4 |
|---|---|
| `MODEL_INPUT_INVARIANT` | 81.912 |
| `PREDICTION_AVAILABLE` | 0 |
| `ACCURACY_EVALUATED` | 0 |

Untuk 20 desa yang punya masker referensi xBD, metrik test split kini **ditampilkan sebagai bukti**, dengan label eksplisit `tidak diklaim — model belum valid`. Contoh Loli Oge `ID7205080013`:

| Metrik t=0.5 | Nilai |
|---|---|
| Dice | 0,40% |
| IoU | 0,20% |
| Precision | 0,20% |
| Recall | 99,24% |
| F1 | 0,40% |
| TP / FN / FP / TN | 130 / 1 / 65.180 / 225 |
| Luas referensi / prediksi | 522,3 m² / 260.368,9 m² |

Recall 99% dengan precision 0,2% adalah tanda model menandai hampir seluruh piksel — konsisten dengan input-invariance, dan itulah gunanya menampilkan confusion matrix: angka mentah membuktikan kegagalan.

Desa tanpa referensi menampilkan `BELUM ADA GROUND TRUTH` dan tidak menampilkan metrik apa pun.

## 5. Evaluasi DNN dan Analisis 214 Target

**Defect yang diperbaiki:** `prediction.inputs` kosong di seluruh 214 baris. Sekarang setiap baris membawa:

```json
"inputs": {"population": 147.6, "households": 0.0, "affected_kk": 0.0, "damage_count": 0.0},
"inputs_order": ["population","households","affected_kk","damage_count"],
"inputs_measured": {"population": 147.6, "households": null},
"inputs_constant": {"affected_kk": 0.0, "damage_count": 0.0},
"output_clamp": null
```

**Asal nilai nol — dibuktikan, bukan diasumsikan.** Model dipanggil langsung dengan vektor `[147.6, 0, 0, 0]`:

| Pemeriksaan | Hasil |
|---|---|
| Keluaran mentah artefak | 133 dari 214 tepat 0,0 |
| Setelah `max(0, raw)` | 120 (tidak ada nilai negatif yang di-clamp) |
| `output_clamp` | `null` di semua baris → **nol berasal dari model, bukan masking** |

Karena itu nol **tidak diubah** — sesuai guardrail.

**Perbandingan SADD (bukan ground truth):** dari 122.762 baris `fact_needs`, 1.844 desa punya baris lokal ADM4. Contoh Loli Saluran: 1 pasangan liter, MAE 170.209, RMSE 170.209, bias −170.209, R² **`null`** (n=1 — R² tidak didefinisikan, tidak diisi 0).

Di UI, desa dengan hanya SADD induk menampilkan `BELUM ADA GROUND TRUTH` dan alasan spesifik; tidak ada angka akurasi.

## 6. Ketersediaan Ground Truth

| Ketersediaan | Jumlah |
|---|---|
| Masker referensi xBD (test split) | 20 desa |
| Ground truth independen per desa | **0** |
| SADD estimasi lokal (pembanding, bukan GT) | 1.844 desa |
| SADD induk saja | sisanya |

`accuracy_metrics` tetap `null` di seluruh 81.912 record.

## 7. UI — Dashboard Evaluasi

Lima bagian: Ringkasan (identitas + 3 status), Segmentasi (4 sub-bagian), DNN, SADD, MCDA.

Ditambahkan (`EvaluationCharts.jsx`):
- `MetricBars` — Dice/IoU/Precision/Recall/F1 dan MAE/RMSE/|Bias|/nol.
- `ConfusionMatrix` — TP/FN/FP/TN berwarna semantik.
- `ActualVsPredicted` — plot DOM absolut (bukan elemen vektor, mengikuti aturan repo).
- `ResidualBars` — selisih bertanda over/under.
- `ZeroShare` — porsi prediksi nol.
- Blok fitur DNN: populasi *terukur*, rumah tangga *tidak terukur*, affected KK & damage *konstan saat training*.

`DnnPanel` kini menerima `compact`: sidebar menyembunyikan plot dan tabel rinci.

**Pengukuran DOM (Chromium 1440/1024/768, 3 desa × 2 tampilan):**

| Ukuran | Hasil |
|---|---|
| Jarak heading→isi | **6 px** di semua 6 bagian |
| Elemen bertumpuk | `[]` |
| Overflow halaman | `docSw == docCw` di 1440, 1024, 768 |
| Panel overflow | `rootSw == rootCw` |
| Tabel | `cw 1358/1358` di Detail Penuh; `cw 301, sw 339` di sidebar (scroll internal) |

**Screenshot** (disimpan sebagai file, tidak dibaca ke model): `docs/phase2j_ag_shots/` — 12 file, `{desktop,narrow,mobile}_{ID7205080031,ID8106010010}[_sidebar].png`.

## 8. Test, Build, Regression

```
pytest (2am, 2o, 2y, 2af, 2a_sadd_empty_state, 2u_sadd_dynamic, 2ag_honesty)
→ 86 passed, 229 warnings in 28.99s

eslint RegionEvaluation.jsx + EvaluationCharts.jsx → 0 problem
npm run build → ✓ 771 modules, built in 654ms
```

**Test baru `tests/test_phase2ag_evaluation_honesty.py` (10 test):**

| Test | Assertion |
|---|---|
| `test_all_81912_adm4_have_a_record` | 81.912 record + index |
| `test_every_record_has_the_required_fields` | 25 field wajib |
| `test_no_record_carries_a_prediction_without_inference` | mask/area/stats null saat `NOT_RUN` |
| `test_no_record_claims_accuracy_without_ground_truth` | `accuracy_metrics` null |
| `test_invalid_model_is_never_reported_as_prediction_available` | tidak ada `PREDICTION_AVAILABLE` |
| `test_experiment_is_not_promoted_without_passing_criteria` | `NOT_PROMOTED` |
| `test_experiment_never_self_pairs_or_leaks` | irisan split 0; label `mask >= 2` |
| `test_missing_features_are_not_zero_filled_as_measured` | `households` tetap `None` |
| `test_zero_predictions_are_not_coerced` | 0,0 dipertahankan |
| `test_dnn_feature_vector_is_reported_per_row` | 4 fitur terekam |

Satu test lama (`test_svg_usages_are_css_or_assets_only`) sempat gagal karena plot awal memakai elemen vektor; chart ditulis ulang dengan DOM/CSS dan test kembali lulus.

## 9. Keterbatasan yang Masih Ada

1. **Dice 0,2996 < 0,30.** Eksperimen butuh lebih banyak epoch/scene untuk lolos; run 25 epoch pada 300 scene belum cukup.
2. **Model produksi tidak diganti.** Tidak ada model valid yang bisa dipromosikan.
3. **Tidak ada ground truth per desa.** 81.912 record tetap `GROUND_TRUTH_UNAVAILABLE`; 20 desa punya masker referensi test-split saja.
4. **DNN: 133/214 keluaran tepat nol.** Ini perilaku artefak; memperbaikinya berarti melatih ulang model DNN, di luar izin ATT.
5. **`households` tidak terukur** untuk sebagian desa, sehingga prediksi DNN tidak dapat diandalkan skala fitur.
6. **1.844 desa pembanding SADD**, 1 pasangan/desa pada contoh — sampel terlalu kecil untuk R².
7. **Resolusi tinggi komersial tidak tersedia**; Landsat 30 m tidak cocok langsung dengan kontrak 10 m.
