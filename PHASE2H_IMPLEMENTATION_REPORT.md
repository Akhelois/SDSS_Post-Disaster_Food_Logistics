# PHASE 2H — Implementation Report

Tanggal: 2026-12-16
Mode: implementasi terbatas berdasarkan `PHASE2H_REAL_MODEL_OUTPUT_AUDIT.md`.

---

## 1. File yang diubah / dibuat

| File | Jenis | Isi |
|---|---|---|
| `frontend/src/data/modelMeasured.json` | **baru** | artefak data terukur (5,1 KB), statis, tanpa fetch |
| `frontend/src/App.jsx` | diubah | impor artefak + panel CNN/DNN dengan angka terukur |
| `backend/scratch/p2h/measure.py` | baru (scratch) | pengukuran CNN/DNN |
| `backend/scratch/p2h/cnn_warm.py` | baru (scratch) | latensi CNN warm-up |
| `backend/scratch/p2h/build_artifact.py` | baru (scratch) | ekstraksi 17 output per zona |
| `PHASE2H_MEASURED_MODEL_OUTPUT.json` | baru | snapshot 829 zona + 17 output |

Tidak ada perubahan pada backend produksi, model, MCDA, SADD, filter, atau kontrak API.

---

## 2. Sumber setiap angka (traceability)

| Angka UI | Field JSON | Sumber akhir |
|---|---|---|
| `65.310` piksel rusak | `cnn.scenes[0].n_damaged_px` | `mask > 0.5` pada inferensi `model_sdss.h5` |
| `65.536` total piksel | `scenes[0].total_px` | 256×256 |
| `99,66%` | `scenes[0].pct_damaged` | `binary.mean()*100` |
| `1` citra diproses | `cnn.post_disaster_images` | `ls data/citra/input` filter `post_disaster` |
| `10` citra tersedia | `cnn.images_on_disk` | idem |
| `0` pasangan pra | `cnn.pre_disaster_pairs` | pasangan tidak ada |
| `131,74 ms` | `cnn.latency_ms.median` | 10 run warm (`cnn_warm.py`) |
| `P95 138,63` | `latency_ms.p95` | idem |
| `49.403.201` | `cnn.params` | `count_params()` |
| `822` zona 17 output | `snapshot.zones_with_17_outputs` | payload `/` → `itemized_logistics` |
| `829` zona total | `snapshot.zones_total` | idem |
| `7` tanpa prediksi | `snapshot.zones_without_outputs` | idem |
| `53,19 ms` | `dnn.latency_ms.median` | 20 run (`measure.py`) |
| `2.559,91 ms` | `dnn.measured_batch_ms.median_ms` | `output/latency_results.json` |
| `47.633` | `dnn.params` | `count_params()` |
| 17 nilai per desa | `zone.itemized_logistics` | payload backend, model aktif |
| Input populasi | `zone.itemized_population/_source` | payload backend |

Setiap nilai dapat ditelusuri ke berkas dan fungsi nyata. Tidak ada hash desa, tidak ada
`Math.random`, tidak ada skor MCDA yang dipakai sebagai confidence.

---

## 3. Perubahan UI

### 3.1 Tab Status Evaluasi Model

**CNN** — blok "STATUS VALIDASI" diganti **"HASIL INFERENSI AKTUAL (PREDIKSI MODEL)"**
dengan 6 kartu terukur:

| Kartu | Nilai | Label pembeda |
|---|---|---|
| Piksel Prediksi Rusak | 65.310 / 65.536 + scene_id | hasil prediksi |
| Persentase Prediksi Rusak | 99,66% | "bukan kerusakan terverifikasi" |
| Citra Pasca-Bencana Diproses | 1 dari 10, 0 pasangan | pengukuran ketersediaan |
| Latensi Inferensi (median) | 131,74 ms, P95, n=10 | pengukuran komputasi |
| Akurasi Segmentasi | `Belum dapat diverifikasi` | status evaluasi |
| Total Parameter | 49.403.201 | fakta artefak |

**DNN** — blok serupa diganti dengan 6 kartu:

| Kartu | Nilai |
|---|---|
| Zona dengan 17 Output | 822 dari 829, 7 tanpa prediksi |
| Dimensi Keluaran | 17 (kg, liter, pcs, pack, box, set) |
| Latensi Vektor Tunggal | 53,19 ms, n=20 |
| Batch 81.912 Desa | 2.559,91 ms, P95, n=3 |
| Goodness of Fit | `Belum dapat diverifikasi` |
| Total Parameter | 47.633 |

Kedua kartu diberi catatan eksplisit: prediksi bukan kebutuhan SADD terverifikasi dan tidak
boleh dijadikan ground truth.

### 3.2 Sidebar — CNN (per desa)

Urutan panel sekarang: **Hasil Inferensi Terukur → Performa Komputasi Terukur → Status
Validasi Akurasi → Artefak**.

Isinya: scene_id, 65.310/65.536 piksel, 99,66%, status pasangan pra-bencana,
"Persentase ini adalah keluaran prediksi model, bukan kerusakan terverifikasi",
Mean/Median/P95 dengan catatan JIT dikecualikan, dan status ground truth `0 berkas`.

### 3.3 Sidebar — DNN (per desa)

Panel baru **"Prediksi 17 Item (Output Model)"**: daftar 17 baris dengan kode item, nilai
aktual, dan satuan dari `CALC_ITEMS`. Header menunjukkan `n/17`. Tinggi dibatasi 168 px
dengan scroll internal. Bila tidak ada prediksi → `Belum dijalankan: tidak ada prediksi
untuk desa ini`.

Panel info: artefak, arsitektur, parameter, **input populasi** (`63.980 jiwa (WorldPop
100m)` atau `estimated from report points`), dan **latensi vektor tunggal** terukur.

### 3.4 `localAuditData`

Ditambah dua field terukur: `itemized_population`, `itemized_pop_source`. Tidak ada field
turunan baru.

---

## 4. Angka yang sengaja TIDAK diimplementasikan

| Angka | Alasan |
|---|---|
| Luas area prediksi (m²) | resolusi spasial per citra tidak tersedia; georeferensi hilang (label 0 berkas) |
| Dice, IoU, F1, Precision, Recall | ground truth 0 berkas |
| ROC-AUC, Pixel Error, FNR, BCE | idem |
| Dice Loss | idem |
| R², Adj R², Pearson, Explained Variance | test set tidak ada |
| MAE, RMSE, MAPE, MSE | idem |
| Perbandingan DNN vs SADD | kategori/periode/tingkat administrasi tidak sebanding |
| Latensi per desa | hanya agregat yang tercatat |
| Confidence model | tidak ada sumber sahih; MCDA dilarang dipakai |

Semuanya ditampilkan sebagai `Belum dapat diverifikasi` atau tidak ditampilkan sama sekali.

---

## 5. Kesalahan yang terjadi dan diperbaiki

| # | Masalah | Dampak | Perbaikan |
|---|---|---|---|
| 1 | `modelMeasured.snapshot` tidak ada (berada di `provenance.snapshot`) | **root React crash** saat tab model dibuka | field dipromosikan ke top level JSON |
| 2 | Satu edit menyisakan `</div>` ganda | `vite build` gagal (`',' or ')' expected`) | satu edit pembetulan struktur |

Keduanya ditemukan oleh build/runtime, bukan diasumsikan benar.

---

## 6. Temuan sumber data baru (melengkapi Phase 2E/2F)

1. **Record `evt_*` terjelaskan:** berasal dari `pipeline/inference.py`. Scene
   `evt_7.0s_107.5e_20260803` punya citra input `_pre_disaster.png` dan tercatat di
   `processed_scenes.json`.
2. **Hanya 1 citra pasca-bencana** dari 10 citra di `input/`. Sembilan lainnya pra-bencana
   tanpa pasangan.
3. **Tidak ada pasangan pra/post sama sekali** → model menerima `post` dua kali
   (`inference.py:93-95`), sehingga 99,66% piksel "rusak" adalah artefak input, bukan sinyal
   kerusakan.
4. **`latency_results.json` adalah pengukuran nyata** (TensorFlow 2.10, CPU only) — dapat
   dipakai tanpa fabrikasi.

---

## 7. Temuan yang belum terselesaikan

| # | Temuan | Status |
|---|---|---|
| 1 | `modelMeasured.json` bersifat statis; perubahan payload tidak memperbarui `snapshot.*` | perlu regenerasi manual (`build_artifact.py`) atau endpoint, belum disetujui |
| 2 | Hasil inferensi CNN yang ditampilkan adalah **satu scene**, bukan per desa | per-desa tidak tersedia karena prediksi CNN tidak disimpan per ADM4 |
| 3 | `sdss_result.geojson` masih berubah oleh scheduler (12.312 → 12.316 selama sesi) | bukan akibat kode 2H |
| 4 | Luas area m² membutuhkan georeferensi yang tidak ada | butuh data baru |
| 5 | Angka 99,66% berpotensi disalahartikan sebagai kerusakan luas | mitigasi: label eksplisit di kartu, catatan, dan sidebar |
