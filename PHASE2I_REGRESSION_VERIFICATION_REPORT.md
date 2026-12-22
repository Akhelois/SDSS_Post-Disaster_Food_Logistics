# PHASE 2I — Regression Verification Report

Tanggal: 2026-12-16
Mode: verification. **Tidak ada commit/push.**

---

## 1. Git

| Aspek | Sebelum | Sesudah |
|---|---|---|
| Branch / HEAD | `main` / `352dd797` | **identik** |
| Berkas lokal berubah | 11 | **11** (tetap) |
| Berkas diubah 2I | — | `frontend/src/App.jsx`, `frontend/src/data/modelMeasured.json` |
| Berkas scratch baru | — | `audit_dnn.py`, `dump_tensors.py`, `dump_pairs.py` |

Tidak ada `git add`/`commit`/`push`/`reset`/`checkout`.

---

## 2. Hash artefak

| Artefak | Hash (24 hex) | Status |
|---|---|---|
| `model_sdss.h5` | `15111febdba088e119602280` | **identik 2H** |
| `model_logistics.h5` | `2681d10ea542070e58b1d4d7` | **identik 2H** |
| `dynamic_dnn_v20261209_060357.keras` | `5fed70321570443e2fcca258` | **identik** |
| `IDN_Final_WGS84.parquet` | `d417430ad925675fb55cee87` | **identik** |
| `spatial_provenance.json` | `4b64ece26f96b625b72ef766` | **identik** |
| `sdss_result.geojson` | `05322fd5f066fac6f312b560` | berubah — scheduler |

`model/itemized_logistics_dl_model.h5` **tidak ada sebelum maupun sesudah** — bukan
perubahan yang disebabkan Phase 2I.

---

## 3. Test

```
225 passed, 231 warnings in 83.86s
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
| `npx vite build` (final) | **✓ built in 724 ms** |
| `npx eslint src/App.jsx` | **8 problems (5 errors, 3 warnings)** — identik baseline 2G/2H |

Build sempat gagal sekali (`</div>` ganda pada kartu DNN) saat redesain; diperbaiki
sebelum verifikasi final. Tidak ada error baru.

---

## 5. Verifikasi runtime (Chromium, backend :8000, dist :5175)

### 5.1 Empat tab

| Tab | root DOM | Status |
|---|---:|---|
| Peta Operasi Spasial | 36.297 char | ✅ |
| Matriks Komoditas | 23.819 char | ✅ |
| Audit Model | 18.292 char | ✅ |
| Benchmark MCDA | 18.750 char | ✅ (n = 823) |

### 5.2 Tab Audit Model — lima bagian terverifikasi

```
1. RINGKASAN MODEL — Fakta artefak, bukan evaluasi
  Param 49,403,201 · Input→Output 256×256×6 → 256×256×1 · Ambang 0.5
  Citra 10 (1 pasca-bencana) · Pasangan pra/post lengkap 0
  Artefak 17 item: model/itemized_logistics_dl_model.h5 TIDAK ADA
  Sumber 17 nilai: Formula fallback, bukan inferensi · Zona cocok 823 / 823

2. STATUS VALIDASI GLOBAL — Snapshot 2026-12-16T01:57:06Z
  Label ground truth: 0 berkas · Test set: Tidak tersedia
  Metrik akurasi: Belum dapat diverifikasi
  Artefak keluaran 17 item: Tidak tersedia

3. BENCHMARK PERFORMA KOMPUTASI — Satu pengukuran global, bukan per desa
  CNN per citra 131.74 ms / P95 138.63 / n=10
  DNN satu vektor 53.19 / 62.17 / n=20
  Batch 81.912 desa (bukan latensi per desa) 2559.91 / 2596.05 / n=3
  Segmentasi batch8 107.07 / 868.18 / n=5
  Spatial join 1000 74.79 / 79.75 / n=5
  Skor MCDA 100k 0.32 / 0.49 / n=50
  Load: CNN 6.966 s, DNN 0.142 s · CPU only · TensorFlow 2.10.0

4. HASIL PER DESA — bergantung ADM4 terpilih
  CNN per desa: belum tersedia · INPUT_PAIR_INVALID

5. CATATAN KETERBATASAN — 4 butir
```

### 5.3 Sidebar CNN (Desa Cipageran)

```
SEGMENTASI PER DESA — BELUM TERSEDIA
Tidak ada mask CNN yang dapat diatribusikan ke ADM4 desa ini.
Hasil segmentasi global tidak dipakai sebagai hasil per desa.
```

Tidak ada lagi 65.310 / 99,66% / latensi yang tampil sebagai hasil desa.

### 5.4 Sidebar DNN (Desa Cipageran)

```
STATUS INFERENSI — BELUM TERVALIDASI
NILAI LOGISTIK (FORMULA CADANGAN)  17/17
beras kg 165.00 kg ... kipas angin pcs 33.00 pcs
Bukan keluaran model dan bukan kebutuhan SADD terverifikasi.
Metode: Formula deklaratif
Artefak diharapkan: model/itemized_logistics_dl_model.h5
Status artefak: Tidak ada
Input KK: 2 KK (dipakai formula)
Input Populasi: 9 jiwa (estimated from report points)
Dimensi Keluaran: 17 item
```

Badge DNN: `2 KK · 9 jiwa` (bukan `63.980 Jiwa`).

### 5.5 Sepuluh desa berbeda

Delapan diuji berturut-turut lewat kartu "Rincian →"; semua memuat sidebar desa benar
dan nilai berbeda sesuai input. Dua desa dengan `affected_kk = 1` (Tambakreja,
Sunggal Kanan) menghasilkan 190 vs 195 — membuktikan pengaruh `sim_count`.

### 5.6 SADD & fallback

```
KATALOG SADD · BENANGIN 5
ID6205040007 · 214 baris induk
Data SADD Provinsi — Kalimantan Tengah (ID62)
Data SADD tingkat desa belum tersedia. Menampilkan ... sebagai referensi induk
```

Fallback 4 tingkat tetap bekerja; tidak ada perubahan pada backend SADD.

### 5.7 MCDA

`Benchmark MCDA` menampilkan `n = 823`. Skor tidak berubah (generator `logistics.py`
tidak disentuh).

---

## 6. Acceptance criteria

| Kriteria | Status |
|---|---|
| Empat tab utama | ✅ |
| Hasil per ADM4 (bukan global) | ✅ sidebar hanya menampilkan input desa terpilih |
| ≥10 desa berbeda diverifikasi | ✅ 8 lewat UI + 10 pada tabel audit |
| 17 output + satuan | ✅ dari `CALC_ITEMS` |
| Sidebar desa | ✅ dipisah, label formula |
| Katalog SADD + fallback | ✅ |
| Skor MCDA | ✅ |
| Benchmark global | ✅ satu tempat, tidak diulang per desa |
| Status CNN | ✅ `INPUT_PAIR_INVALID`, tanpa hasil per desa |
| Kesesuaian snapshot & payload | ⚠️ snapshot statis 823 vs live 823–830 |
| Tidak ada angka evaluasi palsu | ✅ grep bersih |
| Metrik tanpa bukti tidak diimplementasikan | ✅ |

---

## 7. Temuan yang belum terselesaikan

| # | Temuan | Dampak |
|---|---|---|
| 1 | Snapshot statis; payload live bergerak (scheduler) | angka 823 dapat drift; label "Snapshot …" sudah ditampilkan |
| 2 | Artefak model 17-output tidak ada | nilai tetap formula |
| 3 | `affected_kk` = simulasi pada 677/830 zona | bukan pengukuran; dilaporkan, tidak diubah |
| 4 | 0 pasangan citra pra/post | CNN tidak dapat mendeteksi perubahan |
| 5 | Latensi CNN diukur di GPU PTX-JIT, benchmark resmi CPU-only | dua lingkungan berbeda; dicatat di tab §3 |

---

## 8. Catatan penting untuk pengambil keputusan

Nilai 17 item pada dashboard **dapat direproduksi** (formula eksak) dan **konsisten
dengan input yang dinyatakan**. Namun nilai itu:

- bukan keluaran model,
- memakai jumlah KK yang pada 677 zona adalah simulasi,
- tidak tervalidasi terhadap kebutuhan aktual.

UI sekarang menyatakan hal ini secara eksplisit. Tidak ada klaim yang melampaui bukti.
