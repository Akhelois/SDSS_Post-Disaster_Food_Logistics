# Phase 2J-AC National ADM4 Segmentation Coverage & ResNet50-UNet Model Validity Report

Tanggal: 2026-12-17

## 1. Penyebab Input-Invariance Model (terukur, bukan dugaan)

Audit pada `backend/model/model_sdss.h5` (`SHA-256` awal `15111febdba088e1`, tidak diubah) memakai lima probe melalui preprocessing kontrak yang sama:

| Probe | max abs diff vs scene Palu | mean abs diff | korelasi |
|---|---:|---:|---:|
| `palu_post_only` (post digandakan) | 0,000054 | 0,000006 | 1,0000 |
| `zero_input` | 0,006062 | 0,000617 | 0,99979 |
| `channel_swapped` (pre/post tertukar) | 0,004045 | 0,000438 | 0,99988 |
| `random_input` | 0,005077 | 0,000814 | 0,99962 |
| `other_scene` (hurricane-michael) | 0,005177 | 0,000649 | 0,99974 |

**Dekomposisi varians** atas tiga probe (Palu, nol, acak):

| Komponen | Nilai |
|---|---:|
| Varians total keluaran | 0,001385 |
| Varians templat spasial tetap | **99,9773%** |
| Varians yang dipicu input | **0,0227%** |

Penyebabnya bertingkat, dan ketiganya terverifikasi:

1. **Label training salah semantik.** `pipeline/model.py` dan notebook memakai `TARGETS_DIR = training/targets`, dengan binarisasi `mask = (mask > 0)`. Target xBD memuat kelas `{0,1,3,4}`; aturan `> 0` memasukkan **bangunan utuh (kelas 1) sebagai damage**. Fraction positif `palu-tsunami_00000000_post_disaster_target.png` = 6,54% untuk scene yang hanya punya 10 bangunan rusak dari 91.
2. **Model collapse ke templat spasial.** Setelah belajar bahwa "bangunan = damage", jaringan mengoptimalkan prediksi keberadaan bangunan yang hampir konstan di seluruh chip (xBD chips mirip komposisinya). Keluaran berkorelasi 0,023 dengan prior target rata-rata — praktis tidak membawa informasi bangunan maupun kerusakan.
3. **Inferensi bukan penyebab.** Encoder ResNet50 tetap responsif (diff antar-input hingga 3,52 pada `bridge_fusion`), dan decoder berbeda antar input hingga `conv2d_9`. Keruntuhan terjadi di lapisan `output_mask`: bobotnya mengecilkan seluruh sinyal menjadi logit yang didominasi bias spasial.

Preprocessing training vs inference **konsisten** (BGR→RGB, resize 256×256, `/255`, `[pre,post]`); bukan sumber masalah. Urutan kanal juga benar. Bukan kesalahan implementasi inferensi.

**Kesimpulan:** model mengalami *model collapse* akibat label yang salah semantik, bukan preprocessing, bukan kanal, bukan kode inferensi.

## 2. Validitas Model Saat Ini

Verdict terukur: **`MODEL_INPUT_INVARIANT`** (`backend/integration_store/segmentation/model_validity.json`).

- Range probabilitas hanya `0,4716 – 0,6869` pada seluruh input, termasuk input nol.
- Karena itu, hasil 38 ADM4 Palu dari Fase 2J-AB **tidak lagi ditampilkan sebagai `PREDICTION_AVAILABLE`**. Status diturunkan menjadi `MODEL_INPUT_INVARIANT` dengan `measured_status` asli tetap tercatat.
- Tidak ada mask baru yang dibuat dari model ini. Mask lama tetap ada sebagai artefak historis (tidak dihapus).
- Task type model tetap `building_damage_segmentation`; tidak diklaim sebagai segmentasi bangunan umum.

## 3. Sumber Citra Nasional yang Berhasil Diakses

| Sumber | Akses | Bukti |
|---|---|---|
| **Sentinel-2 L2A** via Microsoft Planetary Computer STAC | **berhasil** | 831 tile MGRS beririsan dengan Indonesia pada 2025-01-01/2025-06-30 |
| COG raster (B02/B03/B04/SCL, 10 m) | **berhasil dibaca** | SAS token `sentinel-2-l2a` + `rasterio` window read |
| Landsat C2 L2 via Planetary Computer | terdaftar (extent global), belum diunduh | koleksi tercantum |
| Google Earth Engine | **gagal** | `EEException: Not signed up for Earth Engine` |

Tidak ada klaim cakupan nasional sebelum inventarisasi: tile diambil dari pencarian STAC nyata, disimpan di `stac_tiles.json` (13 MB) dan di-cache agar dapat dilanjutkan.

## 4. Cakupan Citra per ADM4

Katalog `imagery_catalog.json` (154 MB, JSON) berisi 81.912 entri:

| Status kegunaan | ADM4 |
|---|---:|
| `USABLE` (awan terbaik < 50%) | **20.852** |
| `HEAVILY_CLOUDED` (ada scene, awan ≥ 50%) | 43.497 |
| `NO_IMAGERY` (tidak ada scene beririsan) | **17.563** |
| Total | 81.912 |

Field per ADM4: `adm4_code`, `image_source`, `acquisition_date`, `image_resolution`, `crs`, `coverage_geometry_ref`, `pre_image_status`, `post_image_status`, `input_compatibility`, `imagery_status`, `best_cloud_cover`, `imagery_usability`, `scenes`.

Temuan penting: hanya 20.852 desa memiliki scene di bawah 50% awan dalam jendela pencarian. Itu batas nyata, bukan asumsi.

## 5. Kompatibilitas Input

Kontrak model: `256×256×6`, kanal `[pre_R,pre_G,pre_B,post_R,post_G,post_B]`, RGB, `/255`, output sigmoid `256×256×1`.

| Aspek | xBD (kontrak) | Sentinel-2 L2A (nasional) |
|---|---|---|
| Resolusi | ±0,5 m/px (WorldView-2) | 10 m/px |
| Band | R,G,B 8-bit | B02/B03/B04 16-bit |
| Pasangan waktu | pre + post bencana | satu epoch per tile |
| Domain | komersial, high-res | multispektral, 10 m |

**Status: `INPUT_INCOMPATIBLE`.** Selisih GSD 20× dan tidak adanya pasangan pre/post bencana berarti Sentinel-2 tidak dapat dimasukkan langsung. Tidak ada citra pre-disaster palsu yang dibuat dengan menggandakan post-disaster (guardrail §4).

## 6. Tugas Segmentasi: Bangunan vs Kerusakan

| Tugas | Kebutuhan | Status di repo |
|---|---|---|
| A. Building segmentation | citra satu waktu + label footprint | **belum ada model** |
| B. Building damage segmentation | pasangan pre/post + label kerusakan | ada artefak, tetapi **tidak valid** |

Model saat ini hanya dirancang untuk B. Tidak ada klaim bahwa citra satu waktu dapat mendeteksi kerusakan.

## 7. Record per ADM4 (81.912)

`adm4_segmentation.jsonl` (106 MB, satu objek per baris, mengikuti preseden `integration/store.py`) + `adm4_segmentation_index.json` (8,6 MB) untuk ringkasan dan validity.

Field wajib terpenuhi untuk **seluruh 81.912**: `adm4_code`, `segmentation_status`, `task_type`, `model_name`, `model_hash`, `image_source`, `scene_ids`, `inference_status`, `prediction_mask_path`, `threshold`, `probability_statistics`, `prediction_pixel_count`, `predicted_area`, `crs`, `georeference_status`, `ground_truth_status`, `accuracy_metrics`, `generated_at`, plus `reason`, `best_cloud_cover`, `imagery_usability`.

`predicted_area` selalu `null` (tidak ada georeferensi per piksel yang tervalidasi dan tidak ada prediksi valid). Tidak ada piksel yang disebut jumlah bangunan.

Status akhir:

| `segmentation_status` | ADM4 |
|---|---:|
| `NO_VALID_IMAGERY` | 61.060 |
| `MODEL_INPUT_INVARIANT` | 20.852 |
| `PREDICTION_AVAILABLE` | **0** |
| `INPUT_INCOMPATIBLE` | 0 (dilaporkan sebagai detail per record) |

Tidak ada ADM4 yang dipaksa `PREDICTION_AVAILABLE`. Status lain (`INFERENCE_FAILED`, `SPATIAL_MAPPING_UNVERIFIED`, `GROUND_TRUTH_UNAVAILABLE`, `ACCURACY_EVALUATED`) tersedia di kosakata dan dipakai pada field spesifik.

## 8. Endpoint

`GET /api/allocation/evaluation/{adm4_code}` — urutan resolusi: artefak referensi → batch xBD → record nasional → `NO_VALID_SCENE`. Semua jalur melewati `_apply_model_validity`, sehingga prediksi dari model invariant tidak bisa lolos sebagai `PREDICTION_AVAILABLE`.

Record nasional dibaca per kode lewat offset JSONL (bukan memuat 106 MB per request; indeks 8,6 MB dimuat sekali).

Verifikasi respons (server lokal, port 8018):

| ADM4 | Desa | Provinsi | Badge | Scene | Awan | GT |
|---|---|---|---|---|---:|---|
| `ID7205080031` | Loli Saluran | Sulawesi Tengah | `MODEL_INPUT_INVARIANT` (measured: `PREDICTION_AVAILABLE`) | 4 | — | `GROUND_TRUTH_UNAVAILABLE` |
| `ID3671042002` | Gebang Raya | Banten | `NO_VALID_IMAGERY` | 1 (100% awan) | 100,0 | `GROUND_TRUTH_UNAVAILABLE` |
| `ID8106010010` | Waesala | Maluku | `MODEL_INPUT_INVARIANT` | 1 | 43,9 | `GROUND_TRUTH_UNAVAILABLE` |
| `ID3216010008` | Cileduk | Jawa Barat | `NO_VALID_IMAGERY` | 2 (63,6% awan) | 63,6 | `GROUND_TRUTH_UNAVAILABLE` |
| `ID6471030006` | Graha Indah | Kalimantan Timur | `NO_VALID_IMAGERY` | 0 | — | `GROUND_TRUTH_UNAVAILABLE` |
| `ID1105181010` | Abeuk Geulanteu | Aceh | `MODEL_INPUT_INVARIANT` | 1 | 24,9 | `GROUND_TRUTH_UNAVAILABLE` |

## 9. UI (`RegionEvaluation.jsx`)

- Panel segmentasi **selalu tampil** untuk desa mana pun; badge dan alasan selalu ada.
- Menampilkan `model_name` + `task_type`, hash, sumber citra, tabel scene (akuisisi, platform, tile, cloud %, resolusi), status georeferensi, status inferensi, dan status ketersediaan citra.
- Blok **Validasi model** terpisah: verdict, porsi varians spasial tetap (99,977%), porsi dipicu input (0,0227%), penjelasan.
- Blok **Ground truth** terpisah; akurasi tidak dihitung dan tidak ditampilkan tanpa referensi.
- Kosakata baru: `NO_VALID_IMAGERY`, `MODEL_INPUT_INVARIANT`, `MODEL_VALIDATION_REQUIRED`, `INPUT_INCOMPATIBLE`, `INFERENCE_FAILED`, `ACCURACY_EVALUATED`.
- Panel DNN, SADD, MCDA tidak diubah.

Verifikasi DOM (Chromium, 4 desa berbeda) mengonfirmasi teks aktual:
- Gebang Raya: "Belum ada citra untuk ADM4 ini" + "tutupan awan terbaik 100,0% melebihi ambang 50%".
- Loli Saluran: "Model belum valid (input-invariant)" dengan `measured_status` Palu tercatat.
- Graha Indah: "Belum ada citra Sentinel-2 L2A yang beririsan".
- Waesala: `MODEL_INPUT_INVARIANT`, awan 43,9%.

## 10. Pengujian

| Uji | Hasil |
|---|---|
| ADM4 total | **81.912** (dari `IDN_Final_WGS84.parquet`) |
| ADM4 dengan record | **81.912** |
| ADM4 dengan citra beririsan | 64.349 |
| ADM4 dengan citra layak (awan <50%) | 20.852 |
| ADM4 tanpa citra | 17.563 |
| ADM4 dengan inferensi valid | **0** (model invalid — bukan kegagalan pipeline) |
| ADM4 dengan output mask nasional | **0** (tidak dibuat karena model tidak valid) |
| ADM4 dengan georeferensi | 0 nasional (`SPATIAL_MAPPING_UNVERIFIED`); batch xBD: `VERIFIED_WGS84` |
| Konsistensi saat desa diganti | terverifikasi 4 desa, tidak ada hasil desa lain muncul |
| `pytest` (5 file evaluasi + georeferencing) | **62 passed** |
| `npm run build` | **770 modul, ✓ built in 832ms** |

## 11. Contoh Output Aktual Lintas Provinsi

Scene Sentinel-2 nyata per provinsi (dari katalog):

| Provinsi | ADM4 | Desa | Scene | Akuisisi | Awan |
|---|---|---|---|---|---:|
| Aceh | `ID1110050006` | Abeuk Budi | `S2A_MSIL2A_20250629T035201_R104_T47NKF_…` | 2025-06-29 | 24,9% |
| Banten | `ID3671040011` | Alam Jaya | `S2B_MSIL2A_20250627T025529_R032_T48MXU_…` | 2025-06-27 | 100,0% |
| Jawa Barat | `ID3276030009` | Abadijaya | `S2B_MSIL2A_20250627T025529_R032_T48MYT_…` | 2025-06-27 | 63,6% |
| Sulawesi Tengah | `ID7201030012` | Abason | `S2B_MSIL2A_20250629T021209_R060_T51MWU_…` | 2025-06-29 | 76,7% |
| Maluku | `ID8101052002` | Abat | `S2B_MSIL2A_20250627T013659_R031_T52MGS_…` | 2025-06-27 | 100,0% |
| Nusa Tenggara Barat | `ID5205010005` | Adu | `S2C_MSIL2A_20250627T020711_R103_T50LPR_…` | 2025-06-27 | 84,6% |
| Kalimantan Timur | `ID6402082013` | Abit | `S2B_MSIL2A_20250628T022539_R046_T50MLE_…` | 2025-06-28 | 100,0% |

## 12. Rekomendasi Eksperimen Model (proposal terpisah, tidak dijalankan)

Model saat ini **tidak** dapat dipakai untuk prediksi nasional. Rekomendasi eksperimen, tanpa mengubah `model_sdss.h5`:

1. **Perbaikan label (prasyarat).** Binarisasi kerusakan harus `mask ∈ {2,3,4}`, bukan `mask > 0`. Tanpa ini, training ulang akan mengulang collapse yang sama.
2. **Model damage (task B).** Latih ulang arsitektur `DualResNet50_UNet_6ch` dengan label yang benar, split 70/15/15 `random_state=42`, evaluasi Dice/IoU/F1 pada test split yang belum dipakai. Target awal: Dice > 0,5 pada test split.
3. **Model bangunan (task A).** Untuk cakupan 81.912 ADM4, model segmentasi bangunan satu-waktu (Sentinel-2 10 m atau citra resolusi tinggi komersial) dengan label footprint (Microsoft/Google Open Buildings atau Digital Earth). Ini yang membuat cakupan nasional realistis.
4. **Adaptasi domain.** Jika memakai Sentinel-2: komposit RGB 10 m, normalisasi eksplisit, dan fine-tuning pada pasangan xBD yang di-resample, dengan evaluasi terpisah dari model xBD asli.
5. **Pasangan temporal.** Untuk kerusakan, pasangan pre/post per bencana tetap wajib; Sentinel-2 satu epoch tidak dapat menggantikannya.

## 13. Batasan yang Tidak Disamarkan

1. Model input-invariant; semua 81.912 record menyatakan itu, bukan menyembunyikannya dengan output seragam.
2. Hanya 20.852 desa punya citra Sentinel-2 di bawah 50% awan pada jendela pencarian 2025 H1; jendela lain dapat menambah cakupan, tetapi belum diuji.
3. Sentinel-2 tidak kompatibel dengan kontrak `256×256×6` (GSD 10 m vs 0,5 m, tanpa pasangan pre/post).
4. Tidak ada akurasi yang diklaim; `accuracy_metrics` selalu `null`.
5. Artefak besar (106 MB JSONL, 154 MB katalog) belum di-commit; jangan commit/push sesuai guardrail.
