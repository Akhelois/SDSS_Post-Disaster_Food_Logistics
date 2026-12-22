# PHASE 2G — Regression Verification Report

Tanggal: 2026-12-16
Mode: targeted implementation + verification. **Tidak ada commit/push.**

---

## 1. Git sebelum dan sesudah

| Aspek | Sebelum | Sesudah |
|---|---|---|
| Branch / HEAD | `main` / `352dd797` | **identik** |
| Perubahan lokal pra-2G | 11 berkas `M` | **11 berkas tetap** (tidak hilang) |
| Berkas yang saya ubah | — | `frontend/src/App.jsx`, `backend/services/logistics.py` (keduanya sudah ada dalam daftar `M`) |
| Untracked | 111 berkas | bertambah laporan 2F/2G dan `backend/scratch/p2f/` |

`git diff --stat`:
```
backend/services/logistics.py |  325 +++++++--
frontend/src/App.jsx          | 1580 +++++++++++++++++------------------------
```
Angka diff besar mencerminkan pekerjaan Phase 1B–2G yang belum di-commit, bukan hanya Phase 2G.

---

## 2. Hash artefak

| Artefak | Sebelum | Sesudah | Status |
|---|---|---|---|
| `sdss_result.geojson` | `f563eafa70bd90a4…` | `462c1f534eb88a2b…` | **berubah — oleh scheduler** (12.301→12.310 fitur) |
| `spatial_provenance.json` | `4b64ece26f96b625…` | `4b64ece26f96b625…` | **identik** |
| `IDN_Final_WGS84.parquet` | `d417430ad925675f…` | `d417430ad925675f…` | **identik** |
| `dynamic_dnn_v20261209_060357.keras` | `5fed70321570443e…` | `5fed70321570443e…` | **identik** |
| `adm4_dnn_log1p.keras` | `6dfd7c59f3156f59…` | `6dfd7c59f3156f59…` | **identik** |
| `model_sdss.h5` | `15111febdba088e1…` | `15111febdba088e1…` | **identik** |
| `model_logistics.h5` | `2681d10ea542070e…` | `2681d10ea542070e…` | **identik** |

**Bukti GeoJSON bukan dari Phase 2G:** mtime `sdss_result.geojson` = `08:21:09`,
`new_event.flag` = `08:18:17`. Keduanya ditulis pipeline acquisition/scheduler, bukan
oleh `App.jsx` atau docstring `logistics.py`. Tidak ada satu pun edit Phase 2G yang
menyentuh path output.

---

## 3. Test

```
225 passed, 231 warnings in 59.40s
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

**Tidak ada test yang diubah.** 0 failed.

---

## 4. Build dan lint

| Perintah | Hasil |
|---|---|
| `npx vite build` | **✓ built in 915 ms** |
| `npx eslint src/App.jsx` | **8 problems (5 errors, 3 warnings)** |

**Identik baseline 2F.** Tidak ada error baru. Lima error adalah kondisi lama:
`react-refresh/only-export-components`, `'error' unused`, `Empty block statement`,
`'metrics' unused`, `'damagePoints' unused`.

Catatan: build sempat **gagal** sekali karena struktur JSX rusak dari satu edit
(`<div>` pembuka hilang pada kartu DNN). Diperbaiki langsung; build akhir lulus.

---

## 5. Verifikasi fitur runtime

Backend dijalankan (`127.0.0.1:8000`), frontend `dist` di `127.0.0.1:5173`, diuji via
Chromium headless.

| Fitur | Status | Bukti |
|---|---|---|
| Dashboard dimuat | ✅ | 828 zona, telemetri render |
| Empat tab, urutan benar | ✅ | Peta → Matriks → Audit Model → Benchmark MCDA |
| Header populasi | ✅ | `POPULASI WILAYAH (WORLDPOP)`, `Jiwa (estimasi WorldPop)` |
| Footer netral | ✅ | `11.904 titik laporan · bukan KK terdampak` |
| Label ambang | ✅ | `Ambang Tetap 0,65 / 0,40`; `Tercile` = 0 hasil |
| Tab Audit Model | ✅ | `STATUS EVALUASI MODEL`, `Ground Truth Belum Tersedia`, semua metrik = `Tidak tersedia` |
| Sidebar lokal | ✅ | `STATUS EVALUASI MODEL Desa Cipageran`, 2 titik laporan, pilar MCDA & katalog SADD tetap tampil |
| Sidebar global | ✅ | `STATUS VALIDASI MODEL`, `Metrik akurasi belum terverifikasi` |
| Sidebar DNN | ✅ | `17 item` output tersedia, populasi `63,980 Jiwa (WorldPop 100m)` |
| Katalog SADD | ✅ | `214 baris induk · Data SADD Provinsi — Jawa Barat (ID32)` tampil |
| Pilar MCDA | ✅ | 3/3 (100%), skor operasional tersedia |
| Benchmark MCDA | ✅ | tab tetap dapat dibuka |

**Tidak ada metrik palsu tersisa.** Pencarian regex untuk seluruh nilai yang dihapus
(`98.16`, `73.11%`, `0.9836`, `4.09`, `10k Sampel`, `Tercile`, `POPULASI TERDAMPAK`,
`Evaluasi & Audit`, `Validasi Independen Test Set`) di `frontend/src/App.jsx` →
**0 hasil**.

---

## 6. Perubahan payload setelah scheduler

| Waktu | Zona | Sum count | Telemetri |
|---|---:|---:|---|
| Sebelum scheduler | 828 | 11.904 | 11.904 titik laporan |
| Sesudah scheduler | 822 | 11.909 | 11.909 titik laporan |

Zona turun 6, record naik 5. Ini konsekuensi sah dari GeoJSON 12.301→12.310
(9 fitur baru mengubah `count` per zona dan gerbang `raw_pts`). **Bukan regresi kode
Phase 2G** — tidak ada perubahan pada filter atau agregasi.

---

## 7. Perbandingan perilaku sebelum/sesudah (UI)

| Elemen | Sebelum 2G | Sesudah 2G |
|---|---|---|
| Header telemetri | POPULASI TERDAMPAK | POPULASI WILAYAH (WorldPop) |
| Metode pembobotan | Tercile Klasifikasi | Ambang Tetap 0,65 / 0,40 |
| Judul tab model | Evaluasi & Audit Kinerja Dua Model… | Status Evaluasi Model |
| Badge tab | Validasi Independen Test Set | Ground Truth Belum Tersedia |
| Metrik CNN | 12 angka konstanta | `Tidak tersedia` + alasan |
| Metrik DNN | 10 angka konstanta | `Tidak tersedia` + alasan |
| Panel "Presisi Standar vs AI" | batang vs konstanta | **dihapus** |
| Panel "Distribusi Residual" | nilai pseudo-acak | **dihapus** |
| "10k Sampel" | tampil | **dihapus** |
| Confidence dari skor MCDA | tampil sebagai confidence | **dihapus** |

---

## 8. Acceptance criteria

| Kriteria | Status |
|---|---|
| Header populasi tidak menyiratkan populasi terdampak | ✅ |
| Label Tercile sesuai ambang absolut | ✅ |
| Audit Model tidak menyajikan angka ilustratif sebagai evaluasi | ✅ |
| Tidak ada angka evaluasi/ground truth dikarang | ✅ (tidak diganti apa pun) |
| Backend, model, MCDA, SADD, 17 output tidak berubah | ✅ (hash identik) |
| Tidak ada regresi fitur berjalan | ✅ (225 passed, runtime OK) |
| Tidak ada perubahan lokal pra-implementasi hilang | ✅ (11 berkas `M` utuh) |

---

## 9. Temuan yang belum terselesaikan

1. **GeoJSON berubah oleh scheduler** selama sesi. Semua angka snapshot (828/11.904)
   berbeda dari kondisi akhir (822/11.909). Baseline laporan ini mencatat keduanya.
2. **`100.0% Sesuai` STANDARISASI PANGAN SPHERE** di telemetri atas belum diaudit —
   kemungkinan konstanta. Di luar ruang lingkup §3.
3. **`0 Berkas`** label ground truth adalah literal di UI, bukan pembacaan dinamis.
4. **Nama tab `Audit Model`** dipertahankan karena dikunci test; judul panel sudah
   dikoreksi menjadi `Status Evaluasi Model`.
