# Phase 2J-AB Batch ResNet50-UNet Inference, ADM4 Mapping & UI Integration Report

Tanggal: 2026-12-17

## 1. Koreksi Terhadap Artefak Fase 2J-AB Sebelumnya

Artefak cache `backend/integration_store/segmentation/xbd_indonesia_batch.json` yang ada saat fase ini dimulai **tidak konsisten dengan datanya sendiri** dan diperbaiki:

| Klaim artefak lama | Fakta terukur |
|---|---|
| `113` pasangan, `113` scene unik | `113` pasangan, tetapi hanya `107` scene unik di `adm4_index` (6 scene hilang tanpa catatan) |
| `113` scene Indonesia `palu-tsunami` **dan** `sunda-tsunami` | `0` citra `sunda-tsunami` ada di `training/images/`; seluruh `113` pasangan adalah `palu-tsunami` |
| `107` scene `VERIFIED_WGS84` | `111` scene tergeoreferensi, `2` scene tanpa anchor affine, `6` scene tanpa irisan ADM4 |
| `37` ADM4 | `38` ADM4 (satu scene dapat beririsan dengan lebih dari satu desa) |

Artefak lama juga melaporkan statistik probabilitas yang hampir identik untuk seluruh scene tetapi tidak pernah menyatakannya. Batch baru mencatat pengukuran itu secara eksplisit sebagai diagnostik (lihat §3).

## 2. Inventarisasi 113 Pasangan Indonesia

Sumber: `training/images/` + `training/labels/` (tidak ada unduhan dataset baru).

- Total scene xBD di `training/images/`: `2.799` (semua memiliki pasangan pre+post).
- Pasangan keluarga Indonesia (`palu-tsunami`): **`113`** — 100% dari yang diminta ATT.
- Pasangan `sunda-tsunami`: **`0`**. Tidak ada scene Banten/Jawa dalam dataset, sehingga Gebang Raya tidak dapat memiliki cakupan citra.
- Label `_post_disaster.json` tersedia untuk seluruh `113` scene.

## 3. Batch Inference — Modul & Kontrak

Modul baru: `backend/integration/segmentation_batch.py`.

- Model dimuat **satu kali** untuk seluruh batch (`model_load_sec` = `5,35 s`), bukan per scene.
- Preprocessing identik dengan kontrak produksi `pipeline.inference.predict_mask`: BGR→RGB, resize `256×256`, `/255`, gabung `[pre, post]` pada kanal → `256×256×6`.
- Model, bobot, arsitektur, threshold tidak diubah. Hash model `15111febdba088e1` (SHA-256, 16 hex awal `backend/model/model_sdss.h5`).
- Scene yang gagal dibaca/inferensi dicatat di `failed_scenes` dan batch lanjut. Hasil: `0` gagal.
- Setiap scene menulis mask `prediction_mask_path` pada threshold `0.5` ke `backend/integration_store/segmentation/masks/`.

### Hasil batch

| Metrik | Nilai |
|---|---|
| Total pasangan diperiksa | 113 |
| Inferensi berhasil | 113 |
| Gagal | 0 |
| Scene tergeoreferensi (`VERIFIED_WGS84`) | 111 |
| Scene tanpa anchor affine (`GEOREFERENCE_UNAVAILABLE`) | 2 (`palu-tsunami_00000049`, `palu-tsunami_00000077` — label tanpa fitur `xy`/`lng_lat`) |
| Scene tanpa irisan ADM4 | 6 |
| Scene beririsan >1 ADM4 | 46 |
| ADM4 unik dengan prediksi | 38 |
| Total waktu batch | 59,32 s |

## 4. Validasi Statistik Probabilitas & Diagnostik Input-Invariance

Statistik per scene (min/max/mean/median/std, jumlah piksel ≥0.2/0.5/0.9) terverifikasi untuk scene `palu-tsunami_00000000`: `min=0.4717`, `max=0.6868`, `mean=0.6239`, `median=0.6381`, `std=0.0372`, `≥0.2=65.536`, `≥0.5=65.310`, `≥0.9=0`. Ini mereproduksi angka Fase 2J-AA dengan preprocessing yang sama.

**Diagnostik wajib:** seluruh 107+ scene lain menghasilkan statistik yang hampir identik, dan uji langsung membuktikan keluaran model **tidak bergantung pada input**:

| Uji | Hasil |
|---|---|
| Dice(mask scene, mask input nol) | `1.0` |
| Korelasi(mask scene, mask input nol) | `0.9998` |
| Dice(mask `[pre,post]`, mask `[post,pre]` tertukar) | `1.0` |
| Dice antar scene berbeda (`00000000` vs `00000040`) | `1.0` |

Konsekuensi yang dinyatakan di artefak dan UI: probabilitas ≈ 0,47–0,69 konstan, praktis seluruh `65.536` piksel melewati threshold `0.2` dan `0.5`, dan `0` piksel melewati `0.9`. Mask ini **bukan** deteksi kerusakan bangunan. Masker prediksi tetap disimpan sebagai keluaran mentah model; bukan divalidasi sebagai kerusakan. Threshold tidak diubah.

## 5. Spatial Mapping ke ADM4

- Georeferensi scene diturunkan dari affine `uid`-matched poligon `xy`↔`lng_lat` pada label (`integration.georeference_audit.scene_affine`), bukan dari nama lokasi.
- Scene `palu-tsunami_00000000`: affine `0.498 m/px`, residual p95 `0.28 mm`, `880` pasangan anchor, CRS `EPSG:4326`.
- Overlay ADM4 dilakukan dengan `geopandas.sjoin` (predikat `intersects`) antara footprint WGS84 scene dan `IDN_Final_WGS84.parquet`; relasi banyak-ke-banyak disimpan eksplisit di `adm4_codes`.
- Scene `palu-tsunami_00000000` hanya beririsan dengan `ID7205080031` (Loli Saluran). Tidak ada pemetaan berdasarkan nama.
- `ID3671042002` (Gebang Raya, Banten) tidak beririsan dengan scene mana pun — bbox Palu `~119.79E, -0.79S` vs Banten `~106.59E, -6.17S`.

## 6. Pemisahan Prediksi vs Evaluasi

Setiap baris scene mencatat `dataset_split`. Split diturunkan dari `integration.model_evaluation.held_out_test_split()` (`random_state=42`), bukan diasumsikan:

| Split | Scene |
|---|---|
| `training_split` | 92 |
| `test_split` | 21 |

Status yang digunakan:

- `PREDICTION_AVAILABLE` — inferensi aktual tersedia (dipakai untuk 38 desa).
- `IN_SAMPLE_PREDICTION` — penanda `prediction.status` pada desa yang scene-nya training split.
- `NO_VALID_SCENE` — tidak ada scene beririsan (dipakai untuk desa tanpa cakupan).
- `SPATIAL_MAPPING_UNVERIFIED` — tetap ada untuk scene yang tidak lolos audit georeferensi.
- `GROUND_TRUTH_UNAVAILABLE` — `accuracy: null` selalu, tidak ada metrik Dice/IoU dari batch.

Desa dengan scene hanya dari `test_split` tidak ada pada batch ini, sehingga tidak ada desa yang mengklaim evaluasi independen dari jalur batch.

## 7. Persistensi & Endpoint

Artefak: `backend/integration_store/segmentation/xbd_indonesia_batch.json` — menyimpan `scene_id`, `adm4_codes`, `model_name`, `model_hash`, `dataset_split`, `inference_status`, `threshold`, `probability_statistics`, `prediction_pixel_count`, `prediction_mask_path`, `georeference_status`, `georeference`, `inference_sec`, `inference_timestamp`, plus `diagnostic` dan `accuracy: null`.

Endpoint `GET /api/allocation/evaluation/{adm4_code}` (`services/allocation_api.py` → `services/region_evaluation.py:cnn_block`) sekarang membaca artefak batch berdasarkan `adm4_code`:

- Agregasi hanya dari scene yang benar-benar beririsan dengan ADM4 tersebut (`adm4_index[code]`).
- Tidak ada fallback ke desa lain; desa tanpa baris mendapat `NO_VALID_SCENE`.
- `cnn_badge` selalu konsisten dengan `cnn_block` (badge tidak lagi menyimpang).
- Identitas desa memakai fallback batas ADM4 untuk desa yang tidak punya baris alokasi (Gebang Raya kini tampil "Gebang Raya · Kota Tangerang").
- Jalur artefak referensi lama (`regionEvaluation.json`, held-out test split) tetap diprioritaskan untuk 20 desa yang memilikinya, dengan `dataset_split: test_split` eksplisit.

## 8. Integrasi Frontend

`frontend/src/components/RegionEvaluation.jsx`:

- `CnnPanel` menampilkan scene yang digunakan, dataset split, model+hash, threshold, total piksel, statistik probabilitas (min/max/mean/median/std), jumlah piksel ≥0.2/0.5/0.9, tabel per scene, dan diagnostik input-invariance.
- Ground truth dan akurasi ditampilkan terpisah; akurasi tidak pernah ditampilkan tanpa ground truth.
- Desa tanpa scene menampilkan "Belum ada citra xBD yang mencakup wilayah ADM4 ini." dan badge `NO_VALID_SCENE` — bukan `Tidak ada scene referensi`.
- Pernyataan "test split" untuk sumber training split dihapus; split ditampilkan faktual.
- Kosakata status diperluas (`PREDICTION_AVAILABLE`, `IN_SAMPLE_PREDICTION`, `NO_VALID_SCENE`, `GROUND_TRUTH_UNAVAILABLE`, `REFERENCE_MASK_AVAILABLE`).

## 9. Verifikasi Regresi (dijalankan)

| # | Uji | Hasil |
|---|---|---|
| 1 | Loli Saluran `ID7205080031` | `PREDICTION_AVAILABLE`, 4 scene Palu, `261.240` px, `VERIFIED_WGS84`, `metrics: null` |
| 2 | Gebang Raya `ID3671042002` | `NO_VALID_SCENE`, `scenes: []`, tidak ada scene Palu |
| 3 | Desa tanpa scene (`ID8103141001`) | menampilkan "Belum ada citra xBD yang mencakup wilayah ADM4 ini." |
| 4 | Pergantian desa | `ID7205080031` → `ID3671042002` → `ID8103141001` → `ID7205080031` memperbarui panel; DOM diverifikasi |
| 5 | Tidak tertukar antar-ADM4 | `ID7205080013` (Loli Oge) memakai jalur referensi test split dengan scene `00000108`, bukan hasil batch desa lain |
| 6 | Dashboard & SADD | halaman Peta Operasi Spasial memuat 3.883.093 WorldPop, 207 desa kritis, panel SADD 71 kategori/214 baris |
| 7 | Build & tests | `npm run build` → 770 modul, `✓ built in 856ms`; `pytest` → **62 passed** |
| 8 | Endpoint & DOM aktual | respons `curl` dan teks DOM diverifikasi untuk keempat kode di atas |

## 10. Cakupan

| Item | Jumlah |
|---|---|
| Pasangan diperiksa | 113 |
| Inferensi berhasil | 113 |
| Gagal | 0 |
| Scene georeferensi valid | 111 |
| Scene belum terpetakan | 6 (`00000003`, `00000007`, `00000016`, `00000049`, `00000077`, `00000110`) |
| ADM4 unik dengan prediksi | **38** dari 81.912 |

38 ADM4 (semuanya Sulawesi Tengah, keluarga `palu-tsunami`): `ID7205080013`, `ID7205080031`, `ID7210110007`, `ID7210120008`, `ID7210120009`, `ID7210120010`, `ID7210120012`, `ID7210120013`, `ID7210150009`, `ID7271010004`, `ID7271010005`, `ID7271010006`, `ID7271010007`, `ID7271010008`, `ID7271010011`, `ID7271011001`, `ID7271012001`, `ID7271012002`, `ID7271012003`, `ID7271012004`, `ID7271012005`, `ID7271012006`, `ID7271020005`, `ID7271030001`, `ID7271030002`, `ID7271030003`, `ID7271030004`, `ID7271031001`, `ID7271031006`, `ID7271031007`, `ID7271031008`, `ID7271040001`, `ID7271040002`, `ID7271040003`, `ID7271040009`, `ID7271041001`, `ID7271041003`, `ID7271041004`.

**81.874 desa tidak memiliki cakupan citra xBD** dan tetap berstatus `NO_VALID_SCENE`. Tidak ada klaim prediksi untuk desa tersebut.

## 11. Batasan yang Tidak Disembunyikan

1. Model `model_sdss.h5` input-invariant: mask tidak dapat dianggap kerusakan bangunan terdeteksi. Diagnostik tercatat dan ditampilkan di UI.
2. `sunda-tsunami` tidak ada di dataset; Banten tidak dapat dievaluasi dari sumber ini.
3. Tidak ada metrik akurasi dari jalur batch; `accuracy` selalu `null`.
4. Artefak referensi lama (`regionEvaluation.json`) mengklaim `scene_count: 1` dengan `Dice 0.40%` — dilaporkan sebagai metrik artefak, bukan akurasi operasional.
