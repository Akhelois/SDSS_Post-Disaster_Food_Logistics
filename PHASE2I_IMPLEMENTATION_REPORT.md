# PHASE 2I — Implementation Report

Tanggal: 2026-12-16
Mode: targeted correction + UI refinement, berdasarkan `PHASE2I_MODEL_OUTPUT_IDENTITY_AUDIT.md`.

---

## 1. File yang berubah

| File | Jenis | Isi |
|---|---|---|
| `frontend/src/data/modelMeasured.json` | ditulis ulang (schema 2) | provenance koreksi: fallback, pair invalid, artefak hilang |
| `frontend/src/App.jsx` | diubah | tab model didesain ulang, sidebar dipisah per ruang lingkup |
| `backend/scratch/p2h/{audit_dnn,dump_tensors,dump_pairs}.py` | baru (scratch) | skrip audit read-only |

Tidak ada perubahan backend produksi, model, MCDA, SADD, filter, kontrak API.

---

## 2. Koreksi yang diterapkan

### 2.1 Tab Status Evaluasi Model — struktur lima bagian

| Bagian | Isi |
|---|---|
| 1. Ringkasan Model | Dua tabel fakta artefak (CNN & itemized). Termasuk `pasangan pra/post = 0`, `artefak diharapkan: tidak ada`, `sumber 17 nilai: formula fallback` |
| 2. Status Validasi Global | Tabel 4 baris: label GT, test set, metrik akurasi, artefak 17 item |
| 3. Benchmark Performa Komputasi | Tabel 6 operasi × (median, P95, n) + pemuatan model + lingkungan |
| 4. Hasil Per Desa | Penjelasan bahwa 17 nilai berasal dari formula; CNN per desa belum tersedia |
| 5. Catatan Keterbatasan | 4 butir, termasuk `INPUT_PAIR_INVALID` |

Panel MCDA metodologis tetap dipertahankan di bawahnya.

### 2.2 Sidebar CNN

Sebelum: 6 kartu hasil inferensi global (65.310 px, 99,66%, latensi, dll.) ditampilkan
seolah-olah hasil desa.

Sesudah: satu panel **"Segmentasi Per Desa — Belum tersedia"** dengan alasan eksplisit
bahwa mask global tidak dipakai sebagai hasil desa. Status validasi akurasi dan fakta
artefak tetap ada.

### 2.3 Sidebar DNN

| Sebelum | Sesudah |
|---|---|
| "Prediksi 17 Item (Output Model)" | **"Nilai Logistik (Formula Cadangan)"** |
| "Status Validasi Akurasi" | **"Status Inferensi — Belum tervalidasi"** dengan penjelasan formula |
| Badge: `2 titik laporan · 63.980 Jiwa (WorldPop 100m)` | `2 KK · 9 jiwa` (input yang benar-benar dipakai formula) |
| Info: artefak model, arsitektur, parameter, latensi global | Metode formula, artefak diharapkan, status artefak, input KK, input populasi, dimensi |
| Footer: "Nilai prediksi model untuk N titik laporan" | "Bukan keluaran model dan bukan kebutuhan SADD. Desa dengan affected_kk dan durasi sama memperoleh nilai sama." |

**Latensi global dihapus dari sidebar** (dipindah seluruhnya ke tab model §3).

### 2.4 `modelMeasured.json` schema 2

Field baru/berubah:

| Field | Nilai |
|---|---|
| `snapshot.zones_with_outputs` | 823 |
| `cnn.complete_pairs` | **0** |
| `cnn.scene.pair_status` | `INPUT_PAIR_INVALID` |
| `cnn.scene.pair_reason` | penjelasan kanal pra-bencana digandakan |
| `cnn.scene.per_village_available` | `false` |
| `itemized.expected_artifact` | `model/itemized_logistics_dl_model.h5` |
| `itemized.artifact_present` | `false` |
| `itemized.model_loaded` | `false` |
| `itemized.outputs_source` | `formula_fallback` |
| `itemized.fallback_rule` | rumus lengkap |
| `itemized.zones_matching_fallback` | 823 |
| `dnn_reference.used_by_payload` | `false` |

---

## 3. Pemisahan tiga ruang lingkup

| Ruang lingkup | Lokasi | Contoh isi |
|---|---|---|
| **Global evaluasi model** | tab §1, §2 | artefak, parameter, dimensi, ketersediaan GT |
| **Global benchmark komputasi** | tab §3 (satu kali) | median/P95/n, load time, lingkungan |
| **Per desa** | sidebar kanan | ADM4, input, 17 nilai formula, status |

Tidak ada angka global yang diulang di sidebar. Tidak ada angka desa di tab global.

---

## 4. Status CNN yang benar

| Aspek | Status |
|---|---|
| Scene diproses | 1 (`evt_6.5s_106.8e_20260619`) |
| Pasangan pra/post | **0 dari 10** |
| `pair_status` | **`INPUT_PAIR_INVALID`** |
| Kanal pra-bencana | Digandakan dari citra pasca-bencana (`inference.py:93-95`) |
| Piksel > 0,5 | 65.310 / 65.536 (99,66%) — **tidak bermakna** |
| Atribusi ADM4 | **tidak ada** |
| Hasil per desa | **belum tersedia** |

Angka 99,66% tetap ada di tab §5 sebagai catatan keterbatasan, dengan label tegas
"bukan bukti kerusakan". Tidak ditampilkan sebagai hasil desa.

---

## 5. Perubahan UI: sebelum vs sesudah

| Aspek | Sebelum (2H) | Sesudah (2I) |
|---|---|---|
| Jumlah kartu kecil | 12 kartu | 0 kartu; 3 tabel |
| Duplikasi latensi | Tab + sidebar setiap desa | **hanya tab** |
| Label nilai 17 | "Prediksi 17 Item (Output Model)" | "Nilai Logistik (Formula Cadangan)" |
| Input yang ditampilkan | `pop` WorldPop (63.980) | `itemized_population` (9 jiwa) |
| CNN per desa | 6 kartu global | 1 panel "Belum tersedia" |
| Benchmark 81.912 desa | Dikartukan di desa | Tabel global, berlabel "bukan latensi per desa" |
| Hierarki heading | campur | 1→2→3→4→5 |
| Scroll | padat | tabel ringkas, scroll minimal |

---

## 6. Verifikasi nilai per desa (runtime)

Delapan desa dipilih berturut-turut di UI:

| Desa | Input KK | beras_kg |
|---|---:|---:|
| Cipageran | 2 | 165,00 |
| Tambakreja | 1 | 190,00 |
| Senyiur | 220 | 3.190,00 |
| Simpang Tiga Jaya | 88 | 660,00 |
| Sungai Cabang | 715 | 10.725,00 |
| Sunggal Kanan | 1 | 195,00 |
| Beringin Jaya | (berbeda) | 68,00 |
| Benangin 5 | 98 | 784,00 |

Nilai berbeda **karena `affected_kk` berbeda** — bukan karena model. Dua desa dengan
`affected_kk = 1` memperoleh nilai berbeda (190 vs 195) karena `sim_count` berbeda
(38 vs 39). Ini membuktikan nilai digerakkan simulasi, bukan laporan.

---

## 7. Temuan yang belum terselesaikan

| # | Temuan | Status |
|---|---|---|
| 1 | `model/itemized_logistics_dl_model.h5` tidak ada | butuh penyediaan artefak; di luar cakupan 2I |
| 2 | `affected_kk` = `sim_count` (simulasi) | perilaku produksi; dilarang diubah tanpa persetujuan |
| 3 | 0 pasangan citra pra/post | butuh data baru |
| 4 | Snapshot `modelMeasured.json` statis (823 zona) | payload live 823–830 saat sesi |
| 5 | `sdss_result.geojson` terus bertambah oleh scheduler | bukan akibat kode 2I |

---

## 8. Guardrails

| Larangan | Status |
|---|---|
| Arsitektur/bobot/preprocessing/threshold model | tidak diubah |
| 7 fitur input DNN, 17 keluaran | tidak diubah |
| Formula MCDA & bobot | tidak diubah |
| Filter dashboard, data sumber, SADD, fallback | tidak diubah |
| Kontrak API, scheduler, GeoJSON, boundary, sidecar | tidak diubah |
| Metrik sintetis/pseudo-random | tidak ada |
| Deduplikasi data sumber | tidak dilakukan |
| Commit/push | tidak dilakukan |
