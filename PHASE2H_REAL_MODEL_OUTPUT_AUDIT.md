# PHASE 2H — Real Model Output Audit

Tanggal: 2026-12-16
Mode: audit sumber data (read-only sebelum implementasi).

---

## 1. Tujuan audit

Menentukan, untuk setiap angka yang akan ditampilkan, apakah sumbernya **terukur**,
**hasil inferensi model**, **data observasi**, atau **tidak tersedia**. Tidak ada angka
yang ditampilkan tanpa sumber yang dapat ditelusuri.

---

## 2. Inventaris sumber yang ditemukan

| Kategori | Sumber | Status |
|---|---|---|
| Artefak CNN | `backend/model/model_sdss.h5` (`config.MODEL_PATH`) | ada, hash `15111febdba088e1…` |
| Artefak DNN | `backend/model/model_logistics.h5` (`region_prediction.ARTIFACT`) | ada, hash `2681d10ea542070e…` |
| Artefak DNN dinamis | `dynamic_dnn_v20261209_060357.keras` | ada, hash `5fed70321570443e…` |
| Kandidat | `adm4_dnn_log1p.keras` | ada, hash `6dfd7c59f3156f59…` |
| Citra input | `backend/data/citra/input` | **10 PNG** (1 pasca-bencana) |
| Citra processed | `backend/data/citra/processed` | **0 berkas** |
| Label ground truth | `backend/data/citra/labels` | **0 berkas** |
| Latensi terukur | `backend/output/latency_results.json` | ada (3.110 byte) |
| Prediksi 17 output | `itemized_logistics` di payload `/` | 822 zona dari 829 |
| Scene CNN diproses | `backend/output/processed_scenes.json` | `["evt_8.1s_113.7e_20260623", "evt_7.0s_107.5e_20260803"]` |

---

## 3. Asal record `evt_*` — TERJAWAB

Phase 2E/2F menyatakan asal `evt_7.0s_107.5e_20260803` **unresolved**. Phase 2H
menemukannya:

| Bukti | Lokasi |
|---|---|
| `backend/data/citra/input/evt_7.0s_107.5e_20260803_pre_disaster.png` | nama berkas |
| `backend/output/processed_scenes.json` | berisi scene yang sama |
| `pipeline/inference.py:184` — `run_pipeline()` membaca `*post_disaster.png` dari `INPUT_IMAGES` | generator |
| `pipeline/inference.py:224` — `predicted = predict_mask(model, img_path, pre_img_path)` | inferensi |
| `GeoJSON` record `source=null`, `scene_id=evt_7.0s_107.5e_20260803`, `confidence` 0.3774 / 0.3837 | output |

**Kesimpulan:** record `evt_*` berasal dari pipeline inferensi CNN, bukan sumber sekunder.
`confidence` = rata-rata probabilitas mask (bukan skor bencana).

---

## 4. Hasil pengukuran aktual (dijalankan pada audit)

Skrip: `backend/scratch/p2h/measure.py`, `cnn_warm.py`. TensorFlow 2.10, CPU.

### 4.1 CNN

| Metrik | Nilai | Metode |
|---|---:|---|
| `count_params()` | 49.403.201 | `load_model` |
| Input | `256×256×6` | `model.inputs` |
| Output | `256×256×1` | `model.outputs` |
| Citra pasca-bencana tersedia | **1** | `ls data/citra/input` |
| Citra pra-bencana pasangan | **0** | pasangan tidak ada |
| Piksel prediksi rusak (>0,5) | **65.310** dari 65.536 (99,66%) | `mask > 0.5` |
| Mask min/mean/max | 0,4716 / 0,6241 / 0,6867 | mask kontinu |
| Latensi median (n=10, warm) | **131,74 ms** | `time.perf_counter` |
| Latensi P95 | 138,63 ms | idem |
| Mean | 129,98 ms | idem |
| Deterministik | **ya** (10 run identik) | `np.allclose` |
| Panggilan pertama | 6.565 ms (dikecualikan) | JIT + graph build |
| Load model | 6,966 s | idem |

**Catatan penting:** hasil 99,66% piksel "rusak" mencerminkan satu citra yang belum
punya pasangan pra-bencana. Input `pre` diganti duplikat `post` (`inference.py:93-95`),
sehingga model tidak dapat mendeteksi perubahan. Angka ini **keluaran model**, bukan
bukti kerusakan.

### 4.2 DNN

| Metrik | Nilai | Metode |
|---|---:|---|
| `count_params()` | 47.633 | `load_model` |
| Input / output | 7 / 17 | `model.inputs`, `outputs` |
| Latensi vektor tunggal median (n=20) | **53,19 ms** | idem |
| P95 | 62,17 ms | idem |
| Load model | 0,142 s | idem |
| Batch 81.912 desa (dari file) | median 2.559,91 ms, n=3 | `latency_results.json` |

### 4.3 Performa komputasi lain (dari `latency_results.json`)

| Operasi | Median |
|---|---:|
| Segmentasi batch1 | 286,06 ms (n=10) |
| Segmentasi batch8 per tile | 107,07 ms (n=5) |
| Threshold mask | 0,06 ms (n=50) |
| Spatial join 1.000 titik | 74,79 ms (n=5) |
| Skor MCDA 100k desa | 0,32 ms (n=50) |
| Load shapefile desa | 3,72 s (36.513 poligon) |

`meta`: TensorFlow 2.10.0, **CPU only**, waktu akuisisi citra & API eksternal dikecualikan.

---

## 5. Matriks kelayakan angka

| Angka yang diminta §2/§3 | Sumber | Tampil? |
|---|---|---|
| Jumlah citra diproses | `input` = 1 post | ✅ ya |
| Dimensi input/output | `model.inputs/outputs` | ✅ ya |
| Piksel prediksi rusak | mask > 0,5 | ✅ ya |
| Piksel kelas tidak rusak | 226 | ✅ ya (turunan) |
| Persentase piksel rusak | `binary.mean()` | ✅ ya, label "prediksi model" |
| Luas indikatif area | **resolusi spasial tidak diketahui** | ❌ **tidak** — tidak ada georeferensi per piksel untuk citra 256×256 hasil resize |
| Waktu inferensi | terukur | ✅ ya |
| Jumlah desa berhasil diproses | 822 zona (17 output) | ✅ ya |
| 17 nilai per desa | `itemized_logistics` | ✅ ya |
| Status fitur input | `itemized_population`, `itemized_pop_source` | ✅ ya |
| Waktu inferensi per desa | **tidak dicatat per desa** | ⚠️ hanya latensi agregat |
| Pembanding SADD | dataset SADD beda kategori/periode/tingkat | ❌ **tidak dibandingkan** |
| Dice/IoU/F1/Precision/Recall | **tidak ada ground truth** | ❌ **tidak** |
| MAE/RMSE/R²/MAPE | **tidak ada test set** | ❌ **tidak** |
| Confusion matrix | **tidak ada label** | ❌ **tidak** |

---

## 6. Mengapa luas indikatif tidak ditampilkan

`predict_mask` melakukan `cv2.resize(post_img, (256,256))`. Citra asli tidak menyimpan
metadata resolusi spasial (m/px) per berkas yang dapat dihubungkan ke koordinat
geografis. `mask_to_points` menurunkan koordinat lewat `bbox` geotransform dari label
JSON — dan label **0 berkas**. Tanpa `m/px`, luas piksel tidak dapat dikonversi ke m²
yang sah. **Tidak diimplementasikan.**

---

## 7. Mengapa metrik akurasi tidak dapat dihitung

| Kebutuhan | Ketersediaan |
|---|---|
| Label ground truth biner | **0 berkas** |
| Test set manifest | **tidak ada** |
| Label kerusakan bangunan terverifikasi | **tidak ada** di GeoJSON |
| `fact_impact` | 0 baris |
| Validasi lapangan | tidak ada |

Tidak ada satu pun dari kebutuhan di atas. Status: **UNVERIFIED**.
`Belum dapat diverifikasi` adalah satu-satunya label yang sah.

---

## 8. Data yang perlu disediakan agar evaluasi akurasi mungkin

| # | Kebutuhan | Untuk |
|---|---|---|
| 1 | Label biner per piksel (mask kerusakan) untuk ≥1 scene | Dice, IoU, F1, precision, recall, BCE |
| 2 | Test split manifest (scene_id yang tidak dipakai training) | klaim evaluasi independen |
| 3 | Pasangan pra/post per scene | inferensi multi-temporal yang bermakna |
| 4 | Georeferensi per citra (bbox + m/px) | luas area dalam m² |
| 5 | Ground truth kebutuhan logistik per desa (distribusi aktual) | MAE, RMSE, R², MAPE DNN |
| 6 | `fact_impact` terisi (kerusakan/KK terdampak terverifikasi) | validasi pilar MCDA |

Tanpa #1–#2, metrik segmentasi tidak dapat diklaim. Tanpa #5, metrik regresi tidak dapat
diklaim.

---

## 9. Kesimpulan audit

**Dapat ditampilkan (terukur):** jumlah piksel prediksi, persentase prediksi (dilabeli
prediksi model), jumlah citra, dimensi tensor, parameter, latensi, determinisme, jumlah
zona dengan 17 output, 17 nilai per desa, sumber input populasi.

**Tidak dapat ditampilkan:** semua metrik akurasi (Dice/IoU/F1/P/R/R²/MAE/RMSE/MAPE),
luas area dalam m², perbandingan dengan SADD, latensi per desa.

**Tidak ada angka sintetis yang diperlukan.**
