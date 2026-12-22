# PHASE 2H — Regression Verification Report

Tanggal: 2026-12-16
Mode: verification. **Tidak ada commit/push.**

---

## 1. Git

| Aspek | Sebelum | Sesudah |
|---|---|---|
| Branch / HEAD | `main` / `352dd797` | **identik** |
| Perubahan lokal pra-2H | 11 berkas `M` | **tetap** (termasuk `frontend/src/components/DetailAlokasi.jsx`) |
| Berkas diubah 2H | — | `frontend/src/App.jsx` |
| Berkas baru 2H | — | `frontend/src/data/modelMeasured.json`, 3 skrip scratch, 1 artefak JSON |

Tidak ada `git add`, `commit`, `push`, `reset`, atau `checkout`.

---

## 2. Hash artefak model dan data

| Artefak | Sebelum 2H | Sesudah 2H | Status |
|---|---|---|---|
| `model_sdss.h5` | `15111febdba088e1…` | `15111febdba088e1…` | **identik** |
| `model_logistics.h5` | `2681d10ea542070e…` | `2681d10ea542070e…` | **identik** |
| `dynamic_dnn_v20261209_060357.keras` | `5fed70321570443e…` | `5fed70321570443e…` | **identik** |
| `adm4_dnn_log1p.keras` | `6dfd7c59f3156f59…` | `6dfd7c59f3156f59…` | **identik** |
| `IDN_Final_WGS84.parquet` | `d417430ad925675f…` | `d417430ad925675f…` | **identik** |
| `spatial_provenance.json` | `4b64ece26f96b625…` | `4b64ece26f96b625…` | **identik** |
| `sdss_result.geojson` | `462c1f534eb88a2b…` (12.310) | `b6648c706e6234ac…` (12.316) | **berubah — scheduler** |

**Bukti GeoJSON bukan dari 2H:** mtime `08:37:39`; hanya bertambah (12.310 → 12.316).
Tidak ada kode 2H yang menulis `backend/output/`. Phase 2H hanya membaca payload lewat
`get_dashboard_data()`.

---

## 3. Test

```
225 passed, 231 warnings in 51.09s
```

| Berkas | Status |
|---|---|
| `test_phase2a_sadd_empty_state.py` | passed |
| `test_phase1fc_drilldown_sadd.py` | passed |
| `test_phase1fr_regression_recovery.py` | passed |
| `test_phase1h_snapshot_provenance.py` | passed |
| `test_phase1c_mcda_completeness.py` | passed |
| `test_phase2y_dynamic_allocation.py` | passed |
| `test_phase2af_fallback.py` | passed |
| `test_phase1f_benchmark_tab.py` | passed |
| `test_phase2c_spatial_provenance.py` | passed |

0 failed. Tidak ada test diubah.

---

## 4. Build dan lint

| Perintah | Hasil |
|---|---|
| `npx vite build` (final) | **✓ built in 859 ms** |
| `npx eslint src/App.jsx` | **8 problems (5 errors, 3 warnings)** — identik baseline |

Build gagal **dua kali** selama implementasi:
1. `</div>` ganda → `',' or ')' expected` di line 2423.
2. Runtime: `modelMeasured.snapshot` undefined → root React crash.

Keduanya diperbaiki sebelum verifikasi final. Tidak ada error build/lint baru.

---

## 5. Verifikasi runtime (Chromium, backend :8000, dist :5174)

| Fitur | Status | Bukti |
|---|---|---|
| Peta Operasi Spasial | ✅ | root 36.297 char, daftar zona tampil |
| Matriks Komoditas | ✅ | root 23.801 char |
| Audit Model | ✅ | root 15.305 char, semua angka terukur |
| Benchmark MCDA | ✅ | root 18.749 char, teks "zona masuk benchmark" ada |
| Detail desa (Cipageran) | ✅ | sidebar CNN & DNN lengkap |
| 17 keluaran DNN | ✅ | `17/17` + 17 baris nilai + satuan |
| Katalog SADD | ✅ | `KATALOG SADD · CIPAGERAN / ID3277030004 · 214 baris induk / Data SADD Provinsi — Jawa Barat (ID32)` |
| Fallback SADD | ✅ | pesan eksplisit "referensi induk, bukan data desa ini" |
| Skor MCDA | ✅ | tidak berubah (generator tetap; hanya UI dibaca) |
| Angka palsu | ✅ | grep nilai lama = **0 hasil** |

### 5.1 Teks terverifikasi di tab model

```
HASIL INFERENSI AKTUAL (PREDIKSI MODEL)
65,310 Piksel Prediksi Rusak — dari 65,536 piksel · evt_6.5s_106.8e_20260619
99.66% Persentase Prediksi Rusak — Keluaran prediksi model, bukan kerusakan terverifikasi
1 Citra Pasca-Bencana Diproses — dari 10 citra tersedia · 0 pasangan pra-bencana
131.74 ms Latensi Inferensi (median) — P95 138.63 ms · n=10 · citra 256×256
Belum dapat diverifikasi Akurasi Segmentasi — F1, IoU, ROC-AUC, presisi, recall tidak dihitung · ground truth 0 berkas
49,403,201 Total Parameter
822 Zona dengan 17 Output — dari 829 zona · 7 tanpa prediksi
53.19 ms Latensi Vektor Tunggal (median) — P95 62.17 ms · n=20
2559.91 ms Batch 81.912 Desa (median) — P95 2596.05 ms · n=3
Belum dapat diverifikasi Goodness of Fit — R², MAE, RMSE, MAPE tidak dihitung · test set tidak tersedia
```

### 5.2 Teks terverifikasi di sidebar (Desa Cipageran)

```
PREDIKSI 17 ITEM (OUTPUT MODEL)   17/17
beras kg 165.00 kg · minyak liter 33.00 liter · gula kg 33.00 kg · indomie pcs 165.00 pcs
… (13 baris lain, masing-masing dengan satuan)
Nilai prediksi model untuk 2 titik laporan, bukan kebutuhan SADD terverifikasi.
Input Populasi: 9 jiwa (estimated from report points)
Latensi Vektor Tunggal: 53.19 ms (median, n=20)
```

---

## 6. Konsistensi angka terhadap sumber

| Angka UI | Nilai di sumber | Cocok |
|---|---|---|
| 65.310 piksel | `scratch/p2h/measure.json` → 65310 | ✅ |
| 99,66% | 99.6552 | ✅ |
| 131,74 ms | `cnn_warm.py` median | ✅ |
| 822 / 829 | `PHASE2H_MEASURED_MODEL_OUTPUT.json` | ✅ |
| 53,19 ms | `measure.json` dnn median | ✅ |
| 2.559,91 ms | `latency_results.json` | ✅ |
| 49.403.201 / 47.633 | `count_params()` | ✅ |

Tidak ada angka yang tidak dapat direproduksi dari berkas sumbernya.

---

## 7. Acceptance criteria

| Kriteria | Status |
|---|---|
| Empat tab berfungsi | ✅ |
| Detail desa berfungsi | ✅ |
| 17 keluaran DNN tersedia & tampil | ✅ (N=822 zona, 17/17 per desa) |
| Katalog SADD + fallback berfungsi | ✅ |
| Skor MCDA tidak berubah | ✅ (hash generator tidak disentuh) |
| Tidak ada angka evaluasi palsu | ✅ (grep bersih, 0 hasil) |
| Hasil aktual dapat ditelusuri | ✅ (tabel sumber di §2 implementasi) |
| Metrik tanpa bukti tidak diimplementasikan | ✅ (luas m², Dice, R², dsb.) |

---

## 8. Temuan yang belum terselesaikan

| # | Temuan | Dampak |
|---|---|---|
| 1 | `modelMeasured.json` statis — `snapshot.*` tidak auto-update | angka 822/829 bisa drift dari payload live |
| 2 | `sdss_result.geojson` bertambah selama sesi (12.310 → 12.316) | bukan regresi 2H; angka snapshot mencatat kondisi saat ekstraksi |
| 3 | Latensi CNN diukur di GPU-less JIT environment (TensorFlow 2.10 CPU) | `latency_results.json` menyatakan CPU only; pengukuran 2H di mesin dengan GPU 5070 (PTX JIT) → median 131,74 ms |
| 4 | 99,66% prediksi tinggi karena tidak ada pasangan pra-bencana | risiko salah tafsir; dimitigasi label eksplisit |
| 5 | Luas area m² tidak dapat dihitung | butuh georeferensi per citra |
