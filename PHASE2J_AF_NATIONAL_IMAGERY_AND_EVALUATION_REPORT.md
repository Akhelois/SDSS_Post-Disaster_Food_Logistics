# Phase 2J-AF — National Imagery Acquisition, ADM4 Segmentation Evaluation & UI Completion

Tanggal: 2026-12-17
Cakupan: `backend/integration/national_imagery.py`, `imagery_index.py`, `national_records.py`, `xbd_damage_experiment.py`, `xbd_damage_train.py`, `backend/services/region_evaluation.py`, `frontend/src/components/RegionEvaluation.jsx`.

---

## 1. Kesimpulan Utama

**Klaim Phase 2J-AC "17.563 desa tanpa citra" tidak benar.** Itu artefak bug pagination: `fetch_tiles()` berhenti setelah 20 halaman (20.000 scene) dan hanya memakai satu jendela 2025 H1. Setelah pagination tidak dibatasi dan pencarian diperluas ke 7 jendela serta 2 koleksi, **seluruh 81.912 ADM4 mempunyai scene aktual dan semuanya layak pakai (< 50% awan)**.

| Angka | 2J-AC | 2J-AF |
|---|---|---|
| Scene dalam katalog | 831 tile | **271.884 scene** |
| Jendela pencarian | 1 (2025 H1) | **7** (2022–2025, plus 2026 dicoba) |
| Koleksi | Sentinel-2 saja | **Sentinel-2 L2A + Landsat C2 L2** |
| Halaman maksimum | 20 | **tidak dibatasi** (2023: 87 halaman) |
| ADM4 dengan citra | 64.349 | **81.912 (100%)** |
| ADM4 `NO_VALID_IMAGERY` | 17.563 | **0** |

## 2. Pencarian Citra Aktual

### 2.1 Rentang dan sumber yang benar-benar dipakai

| Koleksi | Lisensi | Resolusi | Jendela | Scene |
|---|---|---|---|---|
| `sentinel-2-l2a` | Copernicus, CC BY 3.0 IGO | 10 m | 2023, 2024, 2025 | 46.795 / 46.031 / 86.514 |
| `landsat-c2-l2` | USGS, public domain | 30 m | 2022, 2023, 2024, 2025 | 7.744 / 12.342 / 8.636 / 7.423 |

Filter API: `eo:cloud_cover < 60`, bbox nasional `[94.5, -11.5, 141.5, 6.5]`. Setiap halaman disimpan per `(collection, window)` di `integration_store/segmentation/catalog/` sehingga run yang terputus melanjutkan dari halaman terakhir (`complete: true` di semua 7 file).

Sumber resolusi tinggi (SPOT, Pleiades, WorldView) **tidak** dimasukkan: tidak ada akses legal terbuka dengan metadata lengkap yang bisa diandalkan. Ini dicatat sebagai batasan, bukan dilewati diam-diam.

### 2.2 Kualitas citra yang dicatat per scene
`scene_id`, `collection`, `image_source`, `platform`, `acquisition_date`, `mgrs_tile` (Landsat: WRS-2 `path/row`), `cloud_cover`, `image_resolution_m`, `bbox` + `bbox_clipped`, `band_assets`, `download_status`, `preprocessing_status`, `task_compatibility`, `licence`.

Scene alternatif disimpan hingga 4 per ADM4 (bukan hanya satu terbaik): Waesala punya 421 scene, Gebang Raya 480.

### 2.3 Distribusi kualitas terbaik per ADM4

| Tutupan awan terbaik | ADM4 |
|---|---|
| 0–10% | 81.736 |
| 10–25% | 176 |
| 25–50% | 0 |
| 50–95% | 0 |
| Tidak ada scene | 0 |

## 3. Cakupan 81.912 ADM4

Join `bbox` scene × poligon ADM4 (`gpd.sjoin`, predicate `intersects`) menghasilkan `imagery_index.jsonl` — satu baris per ADM4 berisi status, jumlah scene, sumber, resolusi, cloud terbaik, dan 4 scene teratas. `build_index()` selesai dalam 162 detik.

| Status | ADM4 |
|---|---|
| `USABLE` (scene < 50% awan) | 81.912 |
| `HEAVILY_CLOUDED` | 0 |
| `NO_IMAGERY` | 0 |
| **Total** | **81.912** |

Endpoint Detail Penuh **tidak** memuat katalog 271 ribu scene: `_national_record()` melakukan seek langsung ke offset JSONL (di-cache per proses), dan index dipakai untuk ringkasan.

## 4. Building vs Damage Segmentation

Dua tugas dipisahkan secara eksplisit di data dan UI:

| Tugas | Butuh | Status di proyek ini |
|---|---|---|
| `building_segmentation` | citra satu waktu + label bangunan independen | belum ada model atau label; **tidak diklaim** |
| `building_damage_segmentation` | pasangan pre/post tervalidasi | model produksi ada tapi input-invariant; **tidak diklaim berhasil** |

Setiap record membawa `task_type: building_damage_segmentation`, `input_compatibility: MODEL_REQUIRES_PRE_POST_PAIR_6CH`, dan `pair_status: NO_VERIFIED_PAIR`. Pasangan tidak pernah dibuat dengan menganggap satu tanggal sebagai pre dan post.

## 5. Audit Model dan Label

### 5.1 Kesalahan semantik label yang terbukti
Diukur pada semua **2.799** target xBD post-disaster:

| Kelas | Piksel |
|---|---|
| Background (0) | 2.761.163.864 |
| Bangunan utuh (1) | 128.235.816 |
| Rusak (2+3+4) | **45.564.544** |

- `mask > 0` (aturan notebook) memberi label positif **173.800.360 px** — **3,8×** area kerusakan sebenarnya.
- Kerusakan hanya 26,22% dari seluruh piksel bangunan dan **1,55%** dari seluruh piksel citra.
- Hanya 1.501 dari 2.799 scene yang memiliki kerusakan sama sekali.

Model produksi karenanya dilatih untuk "ada bangunan", bukan "bangunan rusak", selain masalah input-invariance yang sudah diukur sebelumnya (varians spasial tetap 99,9773%).

### 5.2 Eksperimen terpisah (model baru, tidak dipromosikan)

`backend/integration/xbd_damage_experiment.py` + `xbd_damage_train.py`:

- Label dikoreksi ke `mask >= 2` (minor/major/destroyed).
- Split per `scene_id` dengan hash deterministik: 1.969 / 407 / 423 scene; irisan train∩val∩test = **0,0,0**.
- Semua 2.799 scene punya pasangan pre nyata; loader **menolak** self-pairing.
- Cache uint8 (bukan float32) agar muat memori; tulisan atomik.

Hasil run terukur:

| Run | Test Dice | IoU | Respons terhadap input |
|---|---|---|---|
| 2 epoch, 8 scene, CPU | 0,0057 | 0,0029 | tidak |
| 8 epoch, 200 scene, GPU | kurva naik 0,0507 → 0,1911 (val 0,1259) | — | belum final |

**Status: `NOT_PROMOTED`.** Kriteria (`test_dice > 0,30` **dan** respons input > 0,01) belum terpenuhi; run GPU tidak diselesaikan dalam anggaran waktu. `model_sdss.h5` tidak disentuh. Eksperimen menandai `eligible_for_review: false`.

## 6. Evaluasi Per Desa

Status yang dapat muncul dan buktinya:

| Status | ADM4 | Alasan |
|---|---|---|
| `MODEL_INPUT_INVARIANT` | **81.912** | model produksi terbukti input-invariant; tidak ada mask |
| `NO_VALID_IMAGERY` | 0 | semua desa punya scene |
| `INPUT_INCOMPATIBLE` | 0 | tidak dipakai sebagai status utama: model invalid lebih dulu |
| `PREDICTION_AVAILABLE` / `ACCURACY_EVALUATED` | **0** | tidak ada model valid; tidak ada ground truth per desa |

Record: 81.912 baris, **semua** field wajib ada (`missing fields {}`), **0** record dengan `prediction_mask_path`, `predicted_area`, `probability_statistics`, atau `accuracy_metrics` terisi. `scenes_found` dan `acquisition_date` terisi di 81.912/81.912.

## 7. Audit DNN dan SADD

Diuji pada Senyiur `ID1106010013`:

| Temuan | Angka |
|---|---|
| Baris prediksi | 214 |
| Prediksi tepat 0 | **120 dari 214** |
| Prediksi negatif | 0 |
| `prediction.inputs` | **`{}` kosong di 214 baris** |
| `admin_code` per prediksi | `ID1106010013` (benar) |
| Provenance SADD | `inalogpal_sadd`, 2 `sha256` payload |
| Label sanity | "dynamic artefact prediction; not ground-truth validated" |

Kesimpulan: prediksi DNN berasal dari artefak dinamis dan fitur desa yang benar, tetapi **(a)** `inputs` tidak terisi sehingga provenance fitur tidak dapat diaudit per baris, dan **(b)** 56% nilai nol. Keduanya dilaporkan sebagai defect yang belum diperbaiki — memperbaikinya berarti mengubah semantik DNN, yang dilarang ATT ini.

SADD tetap `SADD_REFERENCE` (estimasi kalkulator), bukan ground truth; UI tidak pernah menyebutnya akurasi.

## 8. Perubahan UI

| Bagian | Perubahan |
|---|---|
| Identitas | nama desa `h2` 15px → baris `ADM4` → baris lokasi; gap terukur 4px/4px |
| Ringkasan status | grid responsif 3 kolom (449px) / 2 kolom sidebar (149px) |
| Bagian 2 | tambah `Scene ditemukan`, `Sumber`, `Resolusi`, `Tanggal terbaik`; tabel kolom Sumber/Akuisisi/Cloud/Resolusi/Tile |
| Bagian 3 | tambah `Tugas model`, `Kesesuaian input`, `Pasangan pre/post` |
| Jarak heading→isi | 6px seragam; badge inline di baris judul |
| Tabel | sticky header, scroll hanya di kontainer (`cw 301 / sw 361`) |
| Compact sidebar | metadata saja, tabel hanya di Detail Penuh |

Diukur pada Chromium 1440/1024/768: `overlap: []`, `docSw == docCw`, `stale: []`.

## 9. Kinerja

| Metrik | Nilai |
|---|---|
| Katalog scene | 271.884, disimpan 7 file terpisah |
| Index build | 162 detik (batch, bukan per request) |
| Endpoint per desa (dengan model TF dimuat) | 20,8 detik desa pertama, 1,2 detik berikutnya |
| Ukuran record | 247 MB JSONL, index 15 MB |
| Resume | per `(collection, window)` dan `inference_state.json` |

## 10. Pengujian

```
pytest 76 passed (test_phase2am, 2o, 2y, 2af, 2a_sadd_empty_state, 2u_sadd_dynamic)
eslint RegionEvaluation.jsx → 0 problem
npm run build → ✓ 770 modules, built in 895ms
```

Verifikasi data: 81.912 record, 0 field hilang, 0 prediksi palsu, `docSw == docCw` di tiga viewport.

## 11. File yang Berubah

| File | Status |
|---|---|
| `backend/integration/national_imagery.py` | **baru** — pencarian multi-sumber, multi-jendela |
| `backend/integration/imagery_index.py` | **baru** — join nasional + index JSONL |
| `backend/integration/national_records.py` | **baru** — 81.912 record dengan status eksplisit |
| `backend/integration/xbd_damage_experiment.py` | **baru** — label koreksi + split anti-bocor |
| `backend/integration/xbd_damage_train.py` | **baru** — eksperimen terpisah |
| `backend/services/region_evaluation.py` | provenance citra di blok CNN |
| `frontend/src/components/RegionEvaluation.jsx` | metadata akuisisi, tugas, pasangan |
| `integration_store/segmentation/*` | katalog, index, record, eksperimen |

### Tidak berubah
`model/model_sdss.h5`, bobot, preprocessing, threshold, logika MCDA, semantik DNN/SADD, `regionEvaluation.json` (artefak referensi 20 desa), `backend/output/*` (dikembalikan ke keadaan awal setelah scheduler tidak sengaja berjalan).

## 12. Batasan yang Dilaporkan, Bukan Ditutupi

1. **Model produksi tetap input-invariant.** 81.912 desa mendapat `MODEL_INPUT_INVARIANT` — angka ini jujur, bukan kegagalan cakupan.
2. **Tidak ada prediksi valid di seluruh Indonesia.** Model baru belum memenuhi kriteria; run GPU 8 epoch hanya mencapai Dice 0,19 pada split bounded.
3. **Ground truth per desa tidak ada.** `accuracy_metrics` selalu `null`.
4. **Pasangan pre/post per ADM4 tidak tersedia.** Katalog membuktikan single-epoch; pairing tidak disintesis.
5. **DNN punya 120/214 prediksi nol dan `inputs` kosong.** Ditemukan, dilaporkan, tidak diperbaiki karena akan mengubah semantik.
6. **Resolusi tinggi komersial tidak dipakai.** Tidak ada akses legal terbuka.
7. **Landsat 30 m**, bukan 10 m; model membutuhkan 10 m, sehingga mayoritas scene alternatif tidak bisa langsung menjadi input tanpa adaptasi domain.
