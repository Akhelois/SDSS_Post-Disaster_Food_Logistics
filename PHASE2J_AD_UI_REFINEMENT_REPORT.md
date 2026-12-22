# Phase 2J-AD — UI Refinement & Segmentation Evaluation Consistency

Tanggal: 2026-12-17
Lingkup: `RegionEvaluation.jsx`, CSS panel evaluasi, satu perbaikan konsistensi badge di `region_evaluation.py`.

## 1. Masalah UI yang Ditemukan

Audit dilakukan lewat pembacaan source, CSS, payload API nyata (`evaluate_region`), dan DOM hasil render SSR (tanpa screenshot / input gambar).

| # | Masalah | Bukti |
|---|---|---|
| 1 | Semua status CNN berada dalam satu `Section` panjang, sehingga model, citra, validasi, dan akurasi menyatu tanpa urutan visual. | `CnnPanel` lama: satu header + `reason` + meta + 3 tabel + catatan. |
| 2 | Informasi model dan status berulang: `model_name` muncul di badge, di baris meta, dan di kalimat validasi. | `audit-model-badge` + `Sumber citra: … Model: (hash)` + `Validasi model: …` |
| 3 | Paragraf yang sama dicetak dua kali untuk model invalid: `reason` (dari `_apply_model_validity`) dan `model_validation.note` adalah teks identik. | Waesala: `reason` == `model_validation.note`. |
| 4 | Tabel scene, statistik probabilitas, dan per-scene bertumpuk tanpa batas tinggi; overflow horizontal pada `scene_id` panjang. | 3 tabel `.region-table` berurutan, tanpa `.region-table-scroll`. |
| 5 | Status ketersediaan citra tercampur dengan validitas model: village `NO_VALID_IMAGERY` tetap menampilkan blok input-invariant yang sama panjangnya. | `ID1101010001` (Latiung) payload: status citra + `model_validation` invariant. |
| 6 | Nama status ditampilkan mentah (`SPATIAL_MAPPING_UNVERIFIED`, `NOT_RUN`) dan badge memakai kelas `.cnn/.sadd` bukan tone semantik. | `.region-ref-status.cnn` hanya warna biru; kelas `.ok/.warn/.danger` tidak ada. |
| 7 | Baris bernilai kosong tetap dirender sebagai `—` (mis. `Threshold`, `Resolusi`, `Awan terbaik` saat tidak ada citra). | `region-meta` merangkai `—` per field opsional. |
| 8 | Badge CNN global bisa bertentangan dengan blok: badge `VALID_REFERENCE` sementara blok `MODEL_INPUT_INVARIANT`. | `cnn_badge()` menghitung ulang status dari artefak tanpa menerapkan `_apply_model_validity`; payload `ID7205080013` menunjukkan `badges.cnn = VALID_REFERENCE`, `cnn.status = MODEL_INPUT_INVARIANT`. |
| 9 | Tidak ada jalur ringkas untuk sidebar kanan: panel penuh (tabel per-scene, metrik) dirender di sidebar 320px. | `RegionStatusPanel compact` tidak pernah dipakai oleh `CnnPanel`. |
| 10 | `predicted_area` hanya tampil bila `pixel_count` ada; untuk desa referensi nilai piksel mentah ditampilkan sebagai luas prediksi tanpa penanda model invalid. | `hasPrediction` lama memakai `PREDICTION_AVAILABLE/VALID_REFERENCE`. |

## 2. File yang Diubah

| File | Perubahan |
|---|---|
| `frontend/src/components/RegionEvaluation.jsx` | Struktur panel CNN dipecah menjadi 5 bagian berurutan; helper `KV` menggantikan baris `—`; tone status semantik; label status manusiawi; dedup paragraf; mode `compact`; derived loading. |
| `frontend/src/styles/App.css` | Kelas `.region-kv`, `.region-count`, `.region-group`, `.region-cell-scene`, `.region-identity`, `.region-badge-row`, tone badge `.ok/.warn/.danger/.info`; tabel memakai scroll dan `vertical-align: top`. |
| `backend/services/region_evaluation.py` | `badges.cnn` = `cnn["status"]` (blok yang sama), `cnn_badge()` yang kini tak terpakai dihapus. |

## 3. Perbaikan yang Dilakukan

### 3.1 Urutan panel (sama untuk semua kondisi)
1. **Status Segmentasi** — badge status, ringkasan pendek, Model (nama+hash), Task, Sumber citra, Dataset split, status Inferensi, "Mask diproduksi: Ya/Tidak".
2. **Citra dan Scene** — jumlah scene, kelayakan citra (`USABLE`/`HEAVILY_CLOUDED`/`NO_IMAGERY`), tutupan awan terbaik, georeferensi, resolusi, platform, tile, lalu tabel scene (maks 3 baris di mode compact, sisanya diberi catatan).
3. **Validitas Model** — label `valid`/`belum valid`, status validasi, porsi varians spasial tetap, porsi varians dipicu input, threshold, dan satu catatan; untuk model invalid ditambahkan satu kalimat konsekuensi ("tidak ada mask, luas dan metrik tidak ditampilkan").
4. **Ground Truth dan Akurasi** — status ground truth, "Akurasi: dihitung/tidak dihitung", sumber referensi; tabel metrik **hanya** bila `cnn.status === 'VALID_REFERENCE'` dan `metrics` ada, plus piksel/luas prediksi hanya bila prediksi valid.
5. **Distribusi Probabilitas** — hanya untuk prediksi valid, dan tabel per-scene hanya di mode penuh.

### 3.2 Status yang dibedakan
| Status | Tone | Label UI |
|---|---|---|
| `MODEL_INPUT_INVARIANT` | danger | Model tidak valid (input-invariant) |
| `NO_VALID_IMAGERY` | info | Tidak ada citra layak pakai |
| `INPUT_INCOMPATIBLE` | danger | Input tidak kompatibel |
| `INFERENCE_FAILED` | danger | Inferensi gagal |
| `SPATIAL_MAPPING_UNVERIFIED` | warn | Pemetaan spasial belum terverifikasi; nilai tampil "Belum terverifikasi" |
| `GROUND_TRUTH_UNAVAILABLE` | info | Ground truth tidak tersedia |
| `ACCURACY_EVALUATED` / `VALID_REFERENCE` | ok | Akurasi dievaluasi / Referensi valid |

Tone diverifikasi dengan kontras WCAG AA: `#064E3B`/`#ECFDF5` 9.23, `#B45309`/`#FFFBEB` 8.75, `#881337`/`#FFF1F2` 8.71, `#334155`/`#F8FAFC` 10.35.

### 3.3 Waesala (`ID8106010010`) — satu tampilan ringkas
- Status Segmentasi: *Model tidak valid (input-invariant)*; inferensi *Tidak dijalankan*; mask *Tidak*.
- Citra dan Scene: 1 scene, Sentinel-2C, tile 52MCB, 10 m, awan terbaik 43.9%, georeferensi *Belum terverifikasi*.
- Validitas Model: varians spasial tetap 99.977%, dipicu input 0.0227%, satu paragraf penjelasan.
- Ground Truth dan Akurasi: *Ground truth tidak tersedia*, *Akurasi: tidak dihitung*, tanpa tabel metrik.

## 4. Verifikasi Data dan DOM

- Payload dirender menjadi DOM statis dengan `react-dom/server` melalui Vite SSR; tidak ada screenshot, image input, atau inspeksi visual.
- Desa diuji: `ID8106010010` (Waesala, input-invariant), `ID1101010001` (Latiung, tanpa citra), `ID7205080013` (update referensi → input-invariant), plus satu payload sintetik `VALID_REFERENCE` untuk memastikan jalur metrik tetap benar.
- Hasil DOM:
  - Keempat bagian `1 · … 4 · …` tampil pada setiap kondisi; bagian 5 hanya untuk prediksi valid.
  - Tidak ada duplikat teks: setiap segmen >20 karakter unik dalam satu panel (dicek dengan penghitung frekuensi).
  - Badge CNN untuk ketiga desa = status blok (`MODEL_INPUT_INVARIANT`, `NO_VALID_IMAGERY`, `MODEL_INPUT_INVARIANT`).
  - Mode compact lebih pendek (Waesala 1732 vs 1828 karakter), tabel scene dibatasi 3 baris, per-scene dan catatan MCDA disembunyikan.
- Konsistensi payload (tanpa mengubah data):
  - `ID8106010010`: piksel `null`, `predicted_area` `null`, `metrics` `null`.
  - `ID1101010001`: piksel `null`, `metrics` `null`, 0 scene.
  - `ID7205080013`: `metrics` ada, `predicted_area` `null`; UI menampilkan "Mask diproduksi: Tidak" dan tidak menampilkan luas prediksi.
- Test pergantian desa: `useEvaluation` kini menurunkan `loading` dari kecocokan `state.code === adm4`, sehingga respons desa lama tidak pernah tampil untuk desa baru; lint `react-hooks/set-state-in-effect` bersih.
- DNN & SADD: struktur tabel, label, dan sumber tidak berubah; hanya meta baris dipindah ke `KV` (nilai sama). `DnnPanel`/`SaddPanel` tetap dirender dari payload yang sama.

## 5. Hasil Regression Test

```
python -m pytest tests/test_phase2am_integration.py tests/test_phase2o_semantic_integrity.py \
  tests/test_phase2y_dynamic_allocation.py tests/test_phase2af_fallback.py \
  tests/test_phase2a_sadd_empty_state.py -q
→ 71 passed, 229 warnings in 27.25s
```

(`test_phase2w_regional_identity.py` gagal karena fixture `backend/scratch/sadd_getdata5.json` tidak ada — kegagalan pre-existing, tidak terkait perubahan ini.)

## 6. Hasil Build

```
cd frontend && npm run build
→ vite v8.0.5, 770 modules transformed, ✓ built in 870ms
```

`npx eslint src/components/RegionEvaluation.jsx` → 0 problem.

## 7. Konfirmasi Tidak Ada Perubahan Model/Data/Logika

- Model, bobot, preprocessing, threshold, artefak, dan hasil audit tidak diubah.
- Tidak ada mask atau prediksi sintetik yang dibuat.
- Logika DNN, SADD, dan MCDA tidak disentuh; perubahan backend hanya pada nilai `badges.cnn` agar sama dengan blok CNN, dan penghapusan `cnn_badge()` yang menjadi mati.
- Data sumber (`regionEvaluation.json`, `adm4_segmentation.jsonl`, `model_validity.json`) tidak dimodifikasi.
