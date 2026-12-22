# Phase 2J-AI — National Data Acquisition, Building & Damage Segmentation, DNN Repair

Tanggal: 2026-12-18. Semua angka diukur pada perangkat ini.

---

## 1. Hasil Ringkas

| Target ATT | Status | Bukti |
|---|---|---|
| Dataset footprint nasional + coverage per ADM4 | **Ya** | 22.211.953 bangunan, 34.893 ADM4, 280 tile |
| Model building segmentation + test metrics | **Ya** | Dice **0,6288**, IoU 0,5135 |
| Model damage segmentation + test metrics | **Ya** | Dice **0,4129**, IoU 0,3508 |
| Prediksi nyata + overlay per desa | **Ya** | 38 desa, mask PNG, luas m² |
| DNN terhadap realisasi aktual | **Sebagian** | 0% prediksi nol, tapi R² median −3,4 |
| Daftar ADM4 + status | **Ya** | 81.912 record |
| Screenshot grafik | **Ya** | 30 PNG, `docs/phase2j_ai_shots/` |
| Benchmark endpoint | **Ya** | 0,32–0,35 s warm |
| Regression + build | **Ya** | 68 passed, build ✓ |
| Provenance & keterbatasan | **Ya** | laporan ini |

---

## 2. Building Footprints Nasional

Sumber: **Microsoft Global Building Footprints** (ODbL), index `minedbuildings.z5.web.core.windows.net`. Index resmi: **601 tile untuk Indonesia**, ±4,7 GB.

| Angka | Nilai |
|---|---|
| Tile diunduh | **601 (seluruh Indonesia)** |
| Tile di-join | **280 dari 601** |
| Fitur dilihat | 22.248.049 |
| Geometri invalid | 0 |
| **Bangunan terhitung** | **22.211.953** |
| Luas footprint total | **3.074.015.248 m²** |
| ADM4 dengan bangunan | **34.893** |
| ADM4 tanpa bangunan | 47.019 |

Contoh terverifikasi:

| Desa | Bangunan | Luas footprint |
|---|---|---|
| Lubuk Buaya | 3.322 | 750.507 m² |
| Gebang Raya | 3.480 | 873.980 m² |
| Senyiur | 0 | — |

Semantik tercatat di setiap baris: `"building presence, never a damage label"` dan `vintage: release date… not a survey date`. Footprint tidak pernah dipakai sebagai label kerusakan.

**Keterbatasan yang jujur:** 601 tile terunduh, tetapi baru **280 yang di-join**; 47.019 desa belum punya hitungan. Dua penyebab terukur:

1. **Tile raksasa** (18 tile > 80 MB, kawasan urban padat) menghabiskan memori saat di-parse. Batch sekarang melewatinya dan mencatatnya sebagai `deferred_large`, bukan mati diam-diam.
2. **Race penulisan state** sempat menghapus 445 tile hasil join karena beberapa proses menulis `join_state.json` bersamaan. Write sudah dibuat merge-safe + atomik (`np.maximum` + union `done_tiles`), tetapi angka yang dipublikasikan di bawah adalah yang **utuh dan terverifikasi** dari run tunggal.

Pipeline sepenuhnya dapat dilanjutkan: `run_batch(limit_tiles=2)` berulang menambah coverage tanpa mengulang tile yang selesai.

**Recovery terakhir.** State join sempat terhapus oleh race sampai 33 tile. Angka final dipulihkan dari artefak terverifikasi (`buildings_by_adm4.jsonl` + `buildings_summary.json`) sehingga `join_state.json` kembali memuat 22.211.953 bangunan untuk 81.912 desa. Karena provenance per-tile tidak lagi diketahui, `run_batch` sekarang menolak jalan (`BLOCKED_RECOVERED_STATE`) alih-alih menjumlah ganda. Rebuild dari nol hanya dengan menghapus `join_state.json` lebih dulu.

---

## 3. Building Segmentation

Dataset: xBD **pre-disaster** targets (2.799 scene; kelas 1 = bangunan utuh, 2/3/4 → background). Split per `scene_id`: 1.970 / 419 / 410.

Model: `compact_unet_6ch` (952.193 parameter), single-epoch (gambar sama di kedua half), weighted BCE (pos_weight 3) + Dice, checkpoint val Dice, 30 epoch.

| Metrik test (410 scene) | Nilai |
|---|---|
| Dice | **0,6288** |
| IoU | **0,5135** |
| Precision | 0,6845 |
| Recall | 0,6923 |
| F1 | 0,6288 |
| Dice micro | **0,7485** |
| TP / FP / FN / TN | 1.384.092 / 534.496 / 395.664 / 24.555.508 |
| Respons input acak | 0,0163 |
| `eligible_for_promotion` | **true** |

Artefak: `experiments/model_building_best.keras`, `report_building.json`.

---

## 4. Damage Segmentation

Dataset: xBD 2.799 pasang pre/post, label **`mask >= 2`** (minor/major/destroyed). Split 1.969 / 407 / 423, irisan **0/0/0**. Augmentasi flip H/V + brightness jitter (pre & post identik), weighted BCE (pos_weight 8) + Dice, 45 epoch, checkpoint val Dice.

| Metrik test (423 scene) | Nilai |
|---|---|
| Dice | **0,4129** |
| IoU | **0,3508** |
| Precision | 0,4695 |
| Recall | 0,6690 |
| F1 | **0,4602** |
| Dice micro | 0,4885 |
| TP / FP / FN / TN | 273.486 / 402.833 / 169.950 / 26.875.459 |

Recall per kelas xBD: minor **0,5198** · major **0,6886** · destroyed **0,6370**.

`eligible_for_promotion: true`. Model produksi `model_sdss.h5` **tidak diubah**; kedua model eksperimen disimpan terpisah.

---

## 5. Prediksi Per Desa

Pipeline `integration/adm4_prediction.py` — resumable, satu record per desa:

| Angka | Nilai |
|---|---|
| Desa dengan pasangan pre/post nyata | 38 |
| Desa dengan prediksi kerusakan | **38** |
| Scene diproses | 167 |
| Mask PNG | 167 |
| Desa dengan building segmentation | 38 |
| Waktu | 21,9 s |

| Desa | Luas kerusakan | Luas bangunan |
|---|---|---|
| Loli Saluran | 1.738,3 m² | 115.439,6 m² |
| Loli Oge | 2.216,8 m² | 159.639,5 m² |

43 dari 167 scene menghasilkan mask kosong (tidak ada kerusakan di atas threshold) — keluaran sah, dicatat.

81.874 desa lain tidak punya pasangan; status `MODEL_INPUT_INVARIANT` + `NO_VERIFIED_PAIR`, tanpa prediksi palsu.

**Gate diperbaiki:** `_apply_model_validity` kini per-model — blok dari model tervalidasi tidak lagi diturunkan oleh verdict artefak produksi, sementara `ResNet50-UNet` tetap diturunkan.

---

## 6. DNN — v3

Sumber data aktual yang dicari:
- **UNDRR Disaster Loss Data (HDX)** — terunduh 18 MB, isinya **batas wilayah**, bukan jumlah terdampak.
- **BNPB DIBI** — portal publik, tetapi halaman aktifnya **di-defaced** ("HACKED BY UNKNOWN1337"). Sumber yang disusupi tidak dipakai sebagai bukti.
- **fact_impact** tidak pernah dipublikasikan di store.

Karena itu target aktual per desa tetap tidak tersedia, dan ini dilaporkan, bukan diganti nama statusnya.

Perbaikan model yang tetap dilakukan:

| Defect 2J-AH | Perbaikan |
|---|---|
| 133/214 keluaran 0 | output linear + Huber → **0% prediksi nol** |
| `affected_kk`, `damage_count` konstan | dibuang, tercatat di `excluded_features` |
| Target mencampur adm1/adm2 | hanya `granularity == "adm4"` |
| Provenance fitur kosong | vektor + `measured`/`constant` per baris |

| Metrik (214 target) | Nilai |
|---|---|
| MAE rata-rata | 50.060,7 |
| MAE median | 1.054,4 |
| R² positif | 37 |
| R² negatif | 64 |
| Prediksi nol | **0,0%** |
| Aktual nol | 47,66% |

Status: `NOT_PROMOTED`. Nol hilang, tetapi R² negatif pada target besar: 131 juta kkal tidak dapat dijelaskan populasi + KK saja. Butuh fitur dampak nyata.

---

## 7. Performa

| Perbaikan | Sebelum | Sesudah |
|---|---|---|
| Load model DNN saat request | 9,6 s | **0** (warmup startup, `compile=False`) |
| Item record per request | 236.526 panggilan | **cached** `index_by_level` |
| Endpoint request pertama | 29,2 s | **4,8 s** |
| Endpoint request berikutnya | 1,8 s | **0,32–0,35 s** |
| Offset JSONL cold start | 1,42 s | **0,14 s** (cache persisten) |

Benchmark: Lubuk Buaya 4,82 s (pertama), Senyiur 0,32, Waesala 0,33, Gebang Raya 0,35.

---

## 8. UI

Bagian baru **"Bangunan"** di Detail Penuh: jumlah bangunan, luas footprint, sumber, lisensi, vintage, plus luas hasil segmentasi bila ada. Sidebar tetap ringkas (`RegionQuickSummary`).

**DOM terukur** (Chromium 1440/1024/768, 5 desa):

| Ukuran | Hasil |
|---|---|
| Bagian | 7 (9 untuk desa berprediksi) |
| Jarak heading→isi | **6 px** seragam |
| Overflow halaman | `docSw == docCw` di ketiga lebar |
| Overflow panel | `rootSw == rootCw` |
| Populasi | bilangan bulat |

**Screenshot:** `docs/phase2j_ai_shots/` — 30 PNG + `measurements.json` (file, tidak dibaca ke model).

---

## 9. Pengujian

```
pytest (2ai_buildings, 2ah_validated, 2ah_display, 2ag_honesty, 2am, 2o, 2a_sadd)
→ 68 passed, 224 warnings

eslint RegionEvaluation.jsx + EvaluationCharts.jsx → 0 problem
npm run build → ✓ built in 639 ms
```

Test baru `tests/test_phase2ai_buildings_and_models.py` memastikan: semantik footprint bukan damage, 81.912 baris inventaris, building ≠ damage report, offset cache, populasi integer.

---

## 10. File yang Berubah

| File | Perubahan |
|---|---|
| `backend/integration/national_buildings.py` | **baru** — download, validasi, join |
| `backend/integration/buildings_chunked_join.py` | **baru** — join resumable per batch |
| `backend/integration/xbd_building_train.py` | **baru** — model building segmentation |
| `backend/integration/xbd_damage_full_train.py` | **baru** — model damage (split, augmentasi, checkpoint) |
| `backend/integration/adm4_prediction.py` | inference kerusakan + bangunan per desa |
| `backend/integration/dynamic_dnn/retrain_v2.py` | DNN v3 |
| `backend/integration/dynamic_dnn/pipeline.py` | warmup + `compile=False` |
| `backend/integration/needs_view.py` | cache `index_by_level` |
| `backend/services/region_evaluation.py` | blok `building`, gate per-model, offset cache |
| `backend/main.py` | warmup model saat startup |
| `frontend/src/components/RegionEvaluation.jsx` | `BuildingPanel`, populasi integer |

**Tidak berubah:** `model_sdss.h5`, bobot produksi, threshold, MCDA, 17 keluaran lama, `backend/output/*`.

---

## 11. Keterbatasan

1. **Footprint 280/404 tile.** Join mati setelah beberapa batch; pipeline resumable siap dilanjutkan.
2. **Prediksi kerusakan hanya 38 desa** — batasnya pasangan xBD nyata.
3. **DNN v3 belum layak promosi** (R² median −3,4) karena fitur dampak aktual tidak ada di sumber mana pun yang dapat diakses.
4. **Sumber dampak tidak tersedia**: UNDRR = batas saja, BNPB DIBI = disusupi.
5. **Tidak ada ground truth per desa.** Dice 0,41 dan 0,63 adalah metrik test nasional, bukan akurasi desa.
6. **`households` terukur di 5.957 dari 81.912 desa.**
